#!/usr/bin/env python3
"""Harvest real CATIA revision histories from the corpus source repositories.

The corpus manifest records the public GitHub repo and path every CATIA file
came from (``manifests/corpus-manifest.csv``). Several of those repos keep
the same ``.CATPart``/``.CATProduct`` across commits, which gives the design
history track true before/after pairs: the same file at two points in time.
This script lists the commits touching each manifest path through the
authenticated ``gh api``, resolves the git blob sha of the file at each
commit, and downloads every distinct historical blob to::

    /home/alan/dev/catpart-corpus/revisions/<repo>/<path>@<short-commit>

It writes ``manifests/revision-manifest.csv`` (one row per verified
revision) and keeps API responses under
``/home/alan/dev/catpart-corpus/revisions/_cache/`` so an interrupted run
resumes without spending rate limit twice.

Split hygiene (ADR-0001: splits are grouped by repo/author):

- only repos whose EVERY corpus-manifest row is ``split == "dev"`` are
  harvested;
- repos named in ``manifests/heldout-v2-manifest.csv`` are skipped even if
  they also appear in the dev manifest;
- every emitted row carries ``split = dev``;
- CATIA binaries are never committed: they stay under the corpus root,
  only this CSV and the evidence note are committed.

Bounds: at most ``--repo-cap`` revisions per repo (default 500) and
``--disk-budget`` bytes of new revision content (default 5 GiB). Both are
recorded in the run log and the evidence note when hit. Identical content
is hardlinked from a content-addressed object store, so duplicate copies
across repos/paths cost disk once.

Integrity: each downloaded blob is checked against the git blob sha GitHub
reported for it (``sha1("blob <size>\\0" + content)``), its sha256 is
recorded, and only files whose first 8 bytes are ``V5_CFV2\\0`` are
emitted. Git-LFS backed blobs are resolved through the media endpoint and
verified against the pointer's sha256 oid.

Usage (from the worktree root, with the project venv)::

    .venv/bin/python scripts/triage/harvest_git_revisions.py --dry-run
    .venv/bin/python scripts/triage/harvest_git_revisions.py

Reads are public and unauthenticated-equivalent (``gh``'s own auth only for
metadata; raw content is fetched without credentials); nothing is written
to GitHub.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parents[2]
CORPUS_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
HELDOUT_MANIFEST = ROOT / "manifests" / "heldout-v2-manifest.csv"
OUT_MANIFEST = ROOT / "manifests" / "revision-manifest.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")

MAGIC = b"V5_CFV2\x00"
MAGIC_SIZE = len(MAGIC)
VERSION_HEAD = 65536
LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"
DEFAULT_REPO_CAP = 500
DEFAULT_DISK_BUDGET = 5 * 1024**3
MAX_RENAMES = 5
SHORT_SHA = 12
MAX_MESSAGE = 200

MANIFEST_COLUMNS = [
    "repo",
    "path",
    "commit",
    "commit_date",
    "commit_message",
    "blob_sha256",
    "size_bytes",
    "detected_version",
    "local_path",
    "pair_ready",
    "split",
]

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


# ---------------------------------------------------------------------------
# Manifest helpers
# ---------------------------------------------------------------------------


def read_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def heldout_repos(rows: Iterable[dict[str, str]]) -> set[str]:
    """Every repo named by the held-out manifest (any split/band)."""
    return {r["repo"] for r in rows if r.get("repo")}


def group_by_repo(rows: Iterable[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        groups.setdefault(row["repo"], []).append(row)
    return groups


def eligible_repos(
    groups: dict[str, list[dict[str, str]]], heldout: set[str]
) -> list[str]:
    """Repos safe to harvest: all rows Dev and absent from held-out-v2."""
    return sorted(
        repo
        for repo, rows in groups.items()
        if repo not in heldout and rows and all(r["split"] == "dev" for r in rows)
    )


# ---------------------------------------------------------------------------
# Small byte helpers
# ---------------------------------------------------------------------------


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def git_blob_sha_file(path: Path, chunk: int = 1 << 20) -> str:
    size = path.stat().st_size
    digest = hashlib.sha1(b"blob %d\x00" % size)
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def head_bytes(path: Path, limit: int = VERSION_HEAD) -> bytes:
    with path.open("rb") as fh:
        return fh.read(limit)


def is_catia(head: bytes) -> bool:
    return head[:MAGIC_SIZE] == MAGIC


def detect_version_head(head: bytes) -> str:
    from catpart.version import detect_version

    return detect_version(head)


def sanitize_message(message: str) -> str:
    """First line, no control chars, no e-mail addresses, length-capped.

    Commit messages are free labels for the design-history model later
    ("changed hole diameter"), so they are kept verbatim otherwise.
    """
    first = ""
    for line in (message or "").splitlines():
        if line.strip():
            first = line
            break
    first = _CONTROL_RE.sub(" ", first)
    first = _EMAIL_RE.sub("[email]", first)
    first = re.sub(r"\s+", " ", first).strip()
    return (first or "(empty message)")[:MAX_MESSAGE]


def safe_component(name: str, suffix: str, limit: int = 255) -> str:
    """Filesystem component ``name + suffix`` capped at NAME_MAX bytes."""
    room = limit - len(suffix.encode("utf-8"))
    trimmed = ""
    used = 0
    for char in name:
        used += len(char.encode("utf-8"))
        if used > room:
            break
        trimmed += char
    return trimmed + suffix


def revision_local_path(repo: str, path: str, commit: str) -> str:
    """Corpus-root-relative path for one historical blob."""
    directory, _, name = path.rpartition("/")
    suffix = "@" + commit[:SHORT_SHA]
    parts = ["revisions", repo]
    if directory:
        parts.append(directory)
    parts.append(safe_component(name, suffix))
    return "/".join(parts)


# ---------------------------------------------------------------------------
# gh API client with an on-disk response cache
# ---------------------------------------------------------------------------


class GhError(RuntimeError):
    pass


def default_runner(args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(args, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


@dataclass
class GhClient:
    """Minimal cached wrapper around ``gh api``.

    ``runner`` is injectable so tests can pin responses without a network
    or a GitHub login; it returns ``(returncode, stdout, stderr)``.
    """

    cache_dir: Path
    runner: Callable[[list[str]], tuple[int, str, str]] = default_runner
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.time
    max_retries: int = 6
    calls: int = 0
    cache_hits: int = 0
    _memo: dict[str, object] = field(default_factory=dict, repr=False)

    def _url(self, endpoint: str, params: dict[str, object] | None) -> str:
        if not params:
            return endpoint
        query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        return f"{endpoint}?{query}"

    def _cache_path(self, url: str) -> Path:
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.cache_dir / key[:2] / f"{key}.json"

    def _run(self, url: str) -> tuple[int, str, str]:
        self.calls += 1
        return self.runner(
            ["gh", "api", "-H", "Accept: application/vnd.github+json", url]
        )

    def _remember(self, cache_path: Path, status: int, body: object) -> None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"status": status, "body": body}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(cache_path)

    @staticmethod
    def _rate_limited(stderr: str) -> bool:
        text = stderr.lower()
        return (
            "rate limit" in text
            or "secondary rate" in text
            or "403" in text
            or "429" in text
        )

    @staticmethod
    def _transient(stderr: str) -> bool:
        text = stderr.lower()
        return any(
            marker in text
            for marker in (
                "http 500",
                "http 502",
                "http 503",
                "http 504",
                "server error",
                "bad gateway",
                "timeout",
                "connection reset",
                "connection refused",
            )
        )

    def _sleep_for_rate_limit(self) -> None:
        reset = self.now() + 60.0
        rc, out, _ = self._run("rate_limit")
        if rc == 0:
            try:
                reset = float(json.loads(out)["rate"]["reset"])
            except (KeyError, TypeError, ValueError):
                pass
        wait = max(1.0, reset - self.now() + 2.0)
        print(f"  rate limit: sleeping {wait:.0f}s", flush=True)
        self.sleep(wait)

    def is_cached(self, endpoint: str, params: dict[str, object] | None = None) -> bool:
        url = self._url(endpoint, params)
        return url in self._memo or self._cache_path(url).is_file()

    def api(self, endpoint: str, params: dict[str, object] | None = None):
        url = self._url(endpoint, params)
        if url in self._memo:
            return self._memo[url]
        cache_path = self._cache_path(url)
        if cache_path.is_file():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            self.cache_hits += 1
            body = cached["body"] if cached["status"] == 200 else None
            self._memo[url] = body
            return body
        for attempt in range(self.max_retries):
            rc, out, err = self._run(url)
            if rc == 0:
                body = json.loads(out)
                self._remember(cache_path, 200, body)
                self._memo[url] = body
                return body
            if "404" in err or "Not Found" in err:
                self._remember(cache_path, 404, None)
                self._memo[url] = None
                return None
            if self._rate_limited(err):
                self._sleep_for_rate_limit()
                continue
            if self._transient(err):
                wait = min(60.0, 5.0 * (attempt + 1))
                print(f"  transient gh error ({err.strip()[:80]}); retrying in {wait:.0f}s", flush=True)
                self.sleep(wait)
                continue
            raise GhError(f"gh api {url} failed: {err.strip()[:500]}")
        raise GhError(f"gh api {url} still failing after retries")

    def paginate(
        self, endpoint: str, params: dict[str, object] | None = None
    ) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            query = dict(params or {})
            query.update(per_page=100, page=page)
            body = self.api(endpoint, query)
            if not body:
                break
            out.extend(body)
            if len(body) < 100:
                break
            page += 1
        return out


# ---------------------------------------------------------------------------
# History resolution
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Revision:
    commit: str
    date: str
    message: str
    blob: str
    path: str


def commit_date(raw: dict) -> str:
    return raw["commit"]["author"]["date"]


def path_history(
    client: GhClient, repo: str, path: str, max_renames: int = MAX_RENAMES
) -> dict[str, tuple[dict, str]]:
    """Commits touching ``path``, oldest rename first, as sha -> (raw, path).

    GitHub's commits-by-path listing is the primary source. Renames are
    followed only when cheap: the oldest listed commit's detail is read
    (it is cached and needed later anyway) and, if it renamed the file,
    the previous path is listed too, up to ``max_renames`` hops.
    """
    commits: dict[str, tuple[dict, str]] = {}
    seen_paths: list[str] = []
    current = path
    for _ in range(max_renames + 1):
        if current in seen_paths:
            break
        seen_paths.append(current)
        batch = client.paginate(f"repos/{repo}/commits", {"path": current})
        for raw in batch:
            commits.setdefault(raw["sha"], (raw, current))
        if not batch:
            break
        oldest = batch[-1]["sha"]
        # Follow a rename only when cheap: a multi-commit path already
        # needs the oldest commit's detail for blob resolution, and a
        # cached detail costs nothing. Single-commit paths skip the hop.
        if len(batch) > 1 or client.is_cached(f"repos/{repo}/commits/{oldest}"):
            previous = renamed_from(client, repo, oldest, current)
            if previous and previous not in seen_paths:
                current = previous
                continue
        break
    return commits


def renamed_from(client: GhClient, repo: str, sha: str, path: str) -> str | None:
    detail = client.api(f"repos/{repo}/commits/{sha}")
    if not detail:
        return None
    for entry in detail.get("files") or []:
        if entry.get("status") == "renamed" and entry.get("filename") == path:
            return entry.get("previous_filename")
    return None


def blob_at(client: GhClient, repo: str, sha: str, path: str) -> str | None:
    """Git blob sha of ``path`` at commit ``sha``.

    Commit detail carries the blob sha for its files, but GitHub caps
    that list at 300 entries (large import commits) and merge commits can
    omit files; the contents endpoint is the fallback for exactly those.
    """
    detail = client.api(f"repos/{repo}/commits/{sha}")
    if detail:
        for entry in detail.get("files") or []:
            if entry.get("filename") == path:
                blob = entry.get("sha")
                if blob:
                    return blob
    content = client.api(
        f"repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}", {"ref": sha}
    )
    if isinstance(content, dict):
        return content.get("sha")
    return None


def revision_sequence(client: GhClient, repo: str, path: str) -> list[Revision]:
    commits = path_history(client, repo, path)
    ordered = sorted(commits.values(), key=lambda item: (commit_date(item[0]), item[0]["sha"]))
    sequence: list[Revision] = []
    for raw, commit_path in ordered:
        sha = raw["sha"]
        blob = blob_at(client, repo, sha, commit_path)
        if not blob:
            continue
        sequence.append(
            Revision(
                commit=sha,
                date=commit_date(raw),
                message=sanitize_message(raw["commit"]["message"]),
                blob=blob,
                path=commit_path,
            )
        )
    return sequence


# ---------------------------------------------------------------------------
# Content download (public, unauthenticated)
# ---------------------------------------------------------------------------


def _stream_url(url: str, dest: Path, timeout: int = 180) -> None:
    request = urllib.request.Request(
        url, headers={"User-Agent": "catpart-parser-revision-harvest"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response, dest.open(
        "wb"
    ) as fh:
        shutil.copyfileobj(response, fh, length=1 << 20)


def _parse_lfs_pointer(path: Path) -> tuple[str, int] | None:
    text = path.read_text(encoding="utf-8", errors="replace")[:500]
    oid = size = None
    for line in text.splitlines():
        if line.startswith("oid sha256:"):
            oid = line.split(":", 1)[1].strip()
        elif line.startswith("size "):
            size = int(line.split(" ", 1)[1].strip())
    if oid and size is not None:
        return oid, size
    return None


def fetch_blob(
    repo: str, commit: str, path: str, dest: Path, timeout: int = 180
) -> dict[str, object]:
    """Download one historical blob; returns LFS metadata when applicable."""
    quoted = urllib.parse.quote(path, safe="/")
    _stream_url(
        f"https://raw.githubusercontent.com/{repo}/{commit}/{quoted}", dest, timeout
    )
    head = head_bytes(dest, 200)
    if not head.startswith(LFS_POINTER_PREFIX):
        return {"lfs": False}
    pointer = _parse_lfs_pointer(dest)
    if pointer is None:
        raise GhError(f"unparseable LFS pointer for {repo}:{path}@{commit}")
    oid, size = pointer
    _stream_url(
        f"https://media.githubusercontent.com/media/{repo}/{commit}/{quoted}",
        dest,
        timeout,
    )
    if dest.stat().st_size != size:
        raise GhError(f"LFS size mismatch for {repo}:{path}@{commit}")
    if sha256_file(dest) != oid:
        raise GhError(f"LFS oid mismatch for {repo}:{path}@{commit}")
    return {"lfs": True, "oid": oid}


# ---------------------------------------------------------------------------
# Harvest
# ---------------------------------------------------------------------------


@dataclass
class Candidate:
    repo: str
    path: str
    corpus_row: dict[str, str]
    revisions: dict[str, Revision]  # git blob sha -> first revision carrying it
    current_git_blob: str | None
    sort_size: int


@dataclass
class HarvestStats:
    eligible_repos: int = 0
    paths_examined: int = 0
    multi_revision_paths: int = 0
    revisions_found: int = 0
    rows: int = 0
    pair_paths: int = 0
    downloaded_bytes: int = 0
    downloaded_files: int = 0
    reused_corpus: int = 0
    reused_existing: int = 0
    duplicate_content: int = 0
    skipped_magic: int = 0
    skipped_blob_mismatch: int = 0
    failed_downloads: int = 0
    repo_caps: list[str] = field(default_factory=list)
    disk_budget_hit: bool = False
    per_repo: Counter = field(default_factory=Counter)


def build_candidates(
    repos: list[str],
    groups: dict[str, list[dict[str, str]]],
    client: GhClient,
    corpus_root: Path,
    log: Callable[[str], None] = print,
) -> tuple[list[Candidate], HarvestStats]:
    stats = HarvestStats(eligible_repos=len(repos))
    candidates: list[Candidate] = []
    for repo in repos:
        repo_rows = sorted(groups[repo], key=lambda row: row["path"])
        found = 0
        for row in repo_rows:
            stats.paths_examined += 1
            path = row["path"]
            sequence = revision_sequence(client, repo, path)
            distinct: dict[str, Revision] = {}
            for revision in sequence:
                distinct.setdefault(revision.blob, revision)
            if len(distinct) < 2:
                continue
            found += 1
            stats.multi_revision_paths += 1
            stats.revisions_found += len(distinct)
            current_file = corpus_root / row["local_path"]
            current_git = (
                git_blob_sha_file(current_file) if current_file.is_file() else None
            )
            candidates.append(
                Candidate(
                    repo=repo,
                    path=path,
                    corpus_row=row,
                    revisions=distinct,
                    current_git_blob=current_git,
                    sort_size=int(row["size_bytes"] or 0),
                )
            )
        log(
            f"{repo}: {len(repo_rows)} paths, {found} with >=2 distinct blobs "
            f"({client.calls} gh calls, {client.cache_hits} cache hits)"
        )
    return candidates, stats


def materialize(
    data_path: Path,
    sha256: str,
    local_path: str,
    corpus_root: Path,
    objects_dir: Path,
    stats: HarvestStats,
) -> None:
    """Move ``data_path`` into the object store and hardlink it into place."""
    dest = corpus_root / local_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    object_path = objects_dir / sha256[:2] / sha256
    if object_path.is_file():
        if dest.exists():
            dest.unlink()
        os.link(object_path, dest)
        return
    object_path.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    if data_path.stat().st_dev == object_path.parent.stat().st_dev:
        data_path.replace(object_path)
    else:  # pragma: no cover - same /home filesystem in practice
        shutil.move(str(data_path), object_path)
    os.link(object_path, dest)
    stats.downloaded_bytes += object_path.stat().st_size
    stats.downloaded_files += 1


def harvest(
    corpus_rows: list[dict[str, str]],
    heldout_rows: list[dict[str, str]],
    client: GhClient,
    corpus_root: Path,
    fetch: Callable[[str, str, str, Path], dict[str, object]] = fetch_blob,
    repo_cap: int = DEFAULT_REPO_CAP,
    disk_budget: int = DEFAULT_DISK_BUDGET,
    log: Callable[[str], None] = print,
) -> tuple[list[dict[str, str]], HarvestStats]:
    groups = group_by_repo(corpus_rows)
    repos = eligible_repos(groups, heldout_repos(heldout_rows))
    candidates, stats = build_candidates(repos, groups, client, corpus_root, log)
    objects_dir = corpus_root / "revisions" / "_objects"
    tmp_dir = corpus_root / "revisions" / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # Small files first: within a fixed disk budget that maximizes the
    # number of revision pairs harvested.
    candidates.sort(key=lambda c: (c.sort_size, c.repo, c.path))
    rows: list[dict[str, str]] = []
    per_repo: Counter = Counter()
    capped: set[str] = set()
    emitted_content: dict[tuple[str, str], set[str]] = {}
    for candidate in candidates:
        if stats.disk_budget_hit:
            break
        repo = candidate.repo
        if per_repo[repo] >= repo_cap:
            capped.add(repo)
            continue
        revisions = sorted(
            candidate.revisions.items(), key=lambda item: (item[1].date, item[1].commit)
        )
        for blob, revision in revisions:
            if per_repo[repo] >= repo_cap:
                capped.add(repo)
                break
            row = candidate.corpus_row
            if blob == candidate.current_git_blob:
                # The manifest already holds this revision: reuse it.
                local_path = row["local_path"]
                corpus_file = corpus_root / local_path
                head = head_bytes(corpus_file) if corpus_file.is_file() else b""
                if not is_catia(head):
                    stats.skipped_magic += 1
                    continue
                sha256 = row["sha256"]
                size = int(row["size_bytes"])
                version = row["detected_version"] or detect_version_head(head)
                stats.reused_corpus += 1
            else:
                local_path = revision_local_path(repo, candidate.path, revision.commit)
                dest = corpus_root / local_path
                head = head_bytes(dest) if dest.is_file() else b""
                if dest.is_file() and is_catia(head):
                    # A previous verified run already materialized it.
                    sha256 = sha256_file(dest)
                    size = dest.stat().st_size
                    version = detect_version_head(head)
                    stats.reused_existing += 1
                else:
                    fd, tmp_name = tempfile.mkstemp(
                        prefix="rev-", suffix=".CATPart", dir=tmp_dir
                    )
                    os.close(fd)
                    tmp = Path(tmp_name)
                    try:
                        try:
                            meta = fetch(repo, revision.commit, revision.path, tmp)
                        except Exception as exc:  # noqa: BLE001 - report and continue
                            stats.failed_downloads += 1
                            log(f"  download failed {repo}:{candidate.path}@{revision.commit[:10]}: {exc}")
                            continue
                        size = tmp.stat().st_size
                        if stats.downloaded_bytes + size > disk_budget:
                            stats.disk_budget_hit = True
                            break
                        head = head_bytes(tmp)
                        if not is_catia(head):
                            stats.skipped_magic += 1
                            continue
                        if not meta.get("lfs") and git_blob_sha_file(tmp) != blob:
                            stats.skipped_blob_mismatch += 1
                            continue
                        sha256 = sha256_file(tmp)
                        version = detect_version_head(head)
                        materialize(
                            tmp, sha256, local_path, corpus_root, objects_dir, stats
                        )
                    finally:
                        tmp.unlink(missing_ok=True)
            content_key = (repo, candidate.path)
            if sha256 in emitted_content.get(content_key, set()):
                # Same bytes at two git blobs (LFS vs plain storage, or a
                # rewrite that preserved content): one revision is enough.
                stats.duplicate_content += 1
                continue
            emitted_content.setdefault(content_key, set()).add(sha256)
            rows.append(
                {
                    "repo": repo,
                    "path": candidate.path,
                    "commit": revision.commit,
                    "commit_date": revision.date,
                    "commit_message": revision.message,
                    "blob_sha256": sha256,
                    "size_bytes": str(size),
                    "detected_version": version,
                    "local_path": local_path,
                    "pair_ready": "no",
                    "split": "dev",
                }
            )
            per_repo[repo] += 1
            stats.per_repo[repo] += 1
    stats.repo_caps = sorted(capped)
    counts = Counter((r["repo"], r["path"]) for r in rows)
    for row in rows:
        row["pair_ready"] = "yes" if counts[(row["repo"], row["path"])] >= 2 else "no"
    stats.rows = len(rows)
    stats.pair_paths = sum(1 for value in counts.values() if value >= 2)
    rows.sort(
        key=lambda r: (r["repo"], r["path"], r["commit_date"], r["commit"], r["blob_sha256"])
    )
    return rows, stats


def write_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=MANIFEST_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def print_stats(stats: HarvestStats, log: Callable[[str], None] = print) -> None:
    log(
        "harvest: "
        f"repos={stats.eligible_repos} paths={stats.paths_examined} "
        f"multi={stats.multi_revision_paths} revisions_found={stats.revisions_found} "
        f"rows={stats.rows} pairs={stats.pair_paths} "
        f"downloaded={stats.downloaded_files} files / "
        f"{stats.downloaded_bytes / (1024**3):.2f} GiB "
        f"reused_corpus={stats.reused_corpus} "
        f"reused_existing={stats.reused_existing} "
        f"duplicate_content={stats.duplicate_content} "
        f"skipped_magic={stats.skipped_magic} "
        f"blob_mismatch={stats.skipped_blob_mismatch} "
        f"failed={stats.failed_downloads}"
    )
    if stats.repo_caps:
        log(f"harvest: repo cap {DEFAULT_REPO_CAP} hit for: {', '.join(stats.repo_caps)}")
    if stats.disk_budget_hit:
        log("harvest: disk budget hit")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="harvest_git_revisions",
        description="Harvest CATIA revision histories from the corpus source repos.",
    )
    ap.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    ap.add_argument("--corpus-manifest", type=Path, default=CORPUS_MANIFEST)
    ap.add_argument("--heldout-manifest", type=Path, default=HELDOUT_MANIFEST)
    ap.add_argument("--out", type=Path, default=OUT_MANIFEST)
    ap.add_argument("--cache-dir", type=Path, default=None)
    ap.add_argument("--repo-cap", type=int, default=DEFAULT_REPO_CAP)
    ap.add_argument("--disk-budget", type=int, default=DEFAULT_DISK_BUDGET)
    ap.add_argument("--repos", default="", help="comma-separated repo allow-list")
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="resolve history only; write no manifest and download nothing",
    )
    args = ap.parse_args(argv)

    corpus_rows = read_manifest(args.corpus_manifest)
    heldout_rows = read_manifest(args.heldout_manifest)
    if args.repos:
        allow = {r.strip() for r in args.repos.split(",") if r.strip()}
        corpus_rows = [r for r in corpus_rows if r["repo"] in allow]
    cache_dir = args.cache_dir or (args.corpus_root / "revisions" / "_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    client = GhClient(cache_dir=cache_dir)
    if args.dry_run:
        groups = group_by_repo(corpus_rows)
        repos = eligible_repos(groups, heldout_repos(heldout_rows))
        candidates, stats = build_candidates(repos, groups, client, args.corpus_root)
        stats.rows = 0
        print_stats(stats)
        for candidate in sorted(candidates, key=lambda c: (-len(c.revisions), c.repo, c.path))[:20]:
            print(
                f"  {candidate.repo} {candidate.path}: "
                f"{len(candidate.revisions)} revisions"
            )
        return 0
    rows, stats = harvest(
        corpus_rows,
        heldout_rows,
        client,
        args.corpus_root,
        repo_cap=args.repo_cap,
        disk_budget=args.disk_budget,
    )
    write_manifest(args.out, rows)
    print_stats(stats)
    print(f"harvest: wrote {args.out} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
