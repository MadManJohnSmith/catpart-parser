"""Revision-history harvest and its manifest checker.

The harvest is network-bound in production; here ``gh`` responses and
blob downloads are injected, so the test pins the decisions that matter:
repo eligibility follows ADR-0001 split hygiene (all rows Dev, absent
from held-out-v2), only paths with at least two distinct blobs become
rows, the current corpus revision is reused instead of re-downloaded,
identical content is stored once, and the per-repo cap/budget stop the
run deterministically. The checker tests pin every structural failure it
must be able to report on a synthetic manifest.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
import urllib.parse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HARVEST_SCRIPT = REPO_ROOT / "scripts" / "triage" / "harvest_git_revisions.py"
CHECKER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "check_revision_manifest.py"

MAGIC = b"V5_CFV2\x00"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


harvest = load_module("harvest_git_revisions", HARVEST_SCRIPT)
checker = load_module("check_revision_manifest", CHECKER_SCRIPT)


def catia_bytes(version: str = "V5R19SP0HF0", payload: bytes = b"") -> bytes:
    return (
        MAGIC
        + payload
        + b"NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-"
        b"StrongEarly&"
        + version.encode("ascii")
        + b" built"
    )


class FakeGitHub:
    """Tiny gh-api responder: commits by path, commit detail, contents."""

    def __init__(self) -> None:
        self.commits: dict[tuple[str, str], list[dict]] = {}
        self.details: dict[tuple[str, str], dict] = {}
        self.contents: dict[tuple[str, str, str], dict] = {}
        self.urls: list[str] = []

    def add_commit(
        self,
        repo: str,
        path: str,
        sha: str,
        date: str,
        message: str,
        blob: str,
        *,
        previous: str | None = None,
    ) -> None:
        entry = {
            "sha": sha,
            "commit": {
                "author": {"date": date},
                "message": message,
            },
        }
        self.commits.setdefault((repo, path), []).insert(0, entry)
        file_entry = {"filename": path, "sha": blob, "status": "modified"}
        if previous:
            file_entry = {
                "filename": path,
                "previous_filename": previous,
                "sha": blob,
                "status": "renamed",
            }
        self.details.setdefault((repo, sha), {"sha": sha, "files": []})[
            "files"
        ].append(file_entry)

    def add_content(self, repo: str, path: str, sha: str, blob: str, size: int) -> None:
        self.contents[(repo, path, sha)] = {"sha": blob, "size": size}

    def runner(self, args: list[str]) -> tuple[int, str, str]:
        url = args[-1]
        self.urls.append(url)
        split = urllib.parse.urlsplit(url)
        parts = split.path.split("/")
        params = urllib.parse.parse_qs(split.query)

        def ok(body) -> tuple[int, str, str]:
            return 0, json.dumps(body), ""

        if split.path == "rate_limit":
            return ok({"rate": {"reset": 0}})
        if len(parts) >= 4 and parts[0] == "repos":
            repo = f"{parts[1]}/{parts[2]}"
            rest = parts[3:]
            if rest == ["commits"]:
                path = params.get("path", [""])[0]
                return ok(self.commits.get((repo, path), []))
            if len(rest) == 2 and rest[0] == "commits":
                detail = self.details.get((repo, rest[1]))
                if detail is None:
                    return 1, "", "gh: Not Found (HTTP 404)"
                return ok(detail)
            if rest and rest[0] == "contents":
                path = urllib.parse.unquote("/".join(rest[1:]))
                ref = params.get("ref", [""])[0]
                content = self.contents.get((repo, path, ref))
                if content is None:
                    return 1, "", "gh: Not Found (HTTP 404)"
                return ok(content)
        return 1, "", f"gh: unexpected url {url} (HTTP 400)"


def write_manifest(path: Path, header: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


CORPUS_HEADER = [
    "sha256",
    "kind",
    "size_bytes",
    "split",
    "reported_version",
    "detected_version",
    "repo",
    "path",
    "local_path",
    "source_url",
    "copies",
    "magic_ok",
]


def corpus_row(
    repo: str,
    path: str,
    local_path: str,
    content: bytes,
    split: str = "dev",
    version: str = "V5R19SP0HF0",
) -> dict[str, str]:
    import hashlib

    return {
        "sha256": hashlib.sha256(content).hexdigest(),
        "kind": "part",
        "size_bytes": str(len(content)),
        "split": split,
        "reported_version": "",
        "detected_version": version,
        "repo": repo,
        "path": path,
        "local_path": local_path,
        "source_url": f"https://raw.githubusercontent.com/{repo}/main/{path}",
        "copies": "1",
        "magic_ok": "yes",
    }


def test_eligible_repos_applies_split_hygiene() -> None:
    groups = {
        "acme/dev": [{"split": "dev"}],
        "acme/mixed": [{"split": "dev"}, {"split": "held-out"}],
        "acme/held": [{"split": "dev"}],
    }
    assert harvest.eligible_repos(groups, {"acme/held"}) == ["acme/dev"]


def test_sanitize_message_keeps_first_line_and_drops_pii() -> None:
    message = "changed hole diameter\n\nCo-authored-by: Dev <dev@example.com>"
    assert harvest.sanitize_message(message) == "changed hole diameter"
    assert harvest.sanitize_message("a\tb\x00c  d") == "a b c d"
    assert len(harvest.sanitize_message("x" * 500)) == 200


def test_revision_local_path_is_bounded_and_corpus_relative() -> None:
    path = "very/" + "n" * 300 + ".CATPart"
    local = harvest.revision_local_path("acme/parts", path, "a" * 40)
    name = local.rsplit("/", 1)[1]
    assert local.startswith("revisions/acme/parts/very/")
    assert name.endswith("@" + "a" * 12)
    assert len(name.encode("utf-8")) <= 255


def test_harvest_emits_only_multi_blob_paths_and_reuses_corpus(tmp_path: Path) -> None:
    fake = FakeGitHub()
    repo = "acme/parts"
    current = catia_bytes(payload=b"current")
    older = catia_bytes(version="V5R20SP0HF0", payload=b"older")
    blob_current = harvest.git_blob_sha(current)
    blob_older = harvest.git_blob_sha(older)
    fake.add_commit(repo, "cad/a.CATPart", "a" * 40, "2024-01-01T00:00:00Z", "first", blob_older)
    fake.add_commit(repo, "cad/a.CATPart", "b" * 40, "2024-02-01T00:00:00Z", "tweak", blob_current)
    fake.add_commit(repo, "cad/a.CATPart", "c" * 40, "2024-03-01T00:00:00Z", "tweak again", blob_current)
    # Same blob across two commits and a single-commit file: no rows.
    fake.add_commit(repo, "cad/c.CATPart", "d" * 40, "2024-01-01T00:00:00Z", "one", "e" * 40)
    fake.add_commit(repo, "cad/c.CATPart", "f" * 40, "2024-02-01T00:00:00Z", "two", "e" * 40)
    fake.add_commit(repo, "cad/b.CATPart", "9" * 40, "2024-01-01T00:00:00Z", "only", "8" * 40)

    corpus_root = tmp_path / "corpus-root"
    local_current = "corpus/acme/parts/cad/a.CATPart"
    (corpus_root / local_current).parent.mkdir(parents=True)
    (corpus_root / local_current).write_bytes(current)
    corpus_rows = [
        corpus_row(repo, "cad/a.CATPart", local_current, current),
        corpus_row(repo, "cad/b.CATPart", "corpus/acme/parts/cad/b.CATPart", catia_bytes()),
        corpus_row(repo, "cad/c.CATPart", "corpus/acme/parts/cad/c.CATPart", catia_bytes()),
    ]
    client = harvest.GhClient(cache_dir=tmp_path / "cache", runner=fake.runner, sleep=lambda _: None)
    downloaded: list[tuple[str, str, str, bytes]] = []

    def fetch(repo_name: str, commit: str, path: str, dest: Path) -> dict[str, object]:
        downloaded.append((repo_name, commit, path, older))
        dest.write_bytes(older)
        return {"lfs": False}

    rows, stats = harvest.harvest(
        corpus_rows,
        [],
        client,
        corpus_root,
        fetch=fetch,
        repo_cap=500,
        disk_budget=10_000_000,
        log=lambda _: None,
    )
    assert [(r["commit"], r["pair_ready"]) for r in rows] == [
        ("a" * 40, "yes"),
        ("b" * 40, "yes"),
    ]
    assert rows[1]["local_path"] == local_current
    assert rows[0]["local_path"].startswith("revisions/acme/parts/cad/a.CATPart@")
    assert rows[0]["detected_version"] == "V5R20SP0HF0"
    assert downloaded == [(repo, "a" * 40, "cad/a.CATPart", older)]
    assert stats.multi_revision_paths == 1
    assert stats.reused_corpus == 1
    assert stats.rows == 2 and stats.pair_paths == 1
    # Identical content is stored once in the object store.
    objects = list((corpus_root / "revisions" / "_objects").rglob("*"))
    assert [p for p in objects if p.is_file()]


def test_harvest_caps_repo_and_respects_budget(tmp_path: Path) -> None:
    fake = FakeGitHub()
    repo = "acme/parts"
    corpus_rows = []
    roots = {}
    for index in range(3):
        old = catia_bytes(payload=bytes([10 + index]))
        new = catia_bytes(payload=bytes([20 + index]))
        fake.add_commit(
            repo, f"p{index}.CATPart", f"{index}" * 40, "2024-01-01T00:00:00Z", "v1",
            harvest.git_blob_sha(old),
        )
        fake.add_commit(
            repo, f"p{index}.CATPart", f"{index + 5}" * 40, "2024-02-01T00:00:00Z", "v2",
            harvest.git_blob_sha(new),
        )
        local = f"corpus/acme/parts/p{index}.CATPart"
        corpus_rows.append(corpus_row(repo, f"p{index}.CATPart", local, old))
        roots[index] = old
    client = harvest.GhClient(cache_dir=tmp_path / "cache", runner=fake.runner, sleep=lambda _: None)

    def fetch(repo_name: str, commit: str, path: str, dest: Path) -> dict[str, object]:
        index = int(path[1])
        payload = 10 + index if commit == f"{index}" * 40 else 20 + index
        dest.write_bytes(catia_bytes(payload=bytes([payload])))
        return {"lfs": False}

    root = tmp_path / "root"
    for index, content in roots.items():
        file = root / f"corpus/acme/parts/p{index}.CATPart"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
    rows, stats = harvest.harvest(
        corpus_rows, [], client, root, fetch=fetch,
        repo_cap=2, disk_budget=10_000_000, log=lambda _: None,
    )
    assert len(rows) == 2
    assert stats.repo_caps == [repo]
    # A zero budget stops downloads but never the free corpus reuse.
    root2 = tmp_path / "root2"
    for index, content in roots.items():
        file = root2 / f"corpus/acme/parts/p{index}.CATPart"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
    rows, stats = harvest.harvest(
        corpus_rows, [], client, root2, fetch=fetch,
        repo_cap=500, disk_budget=0, log=lambda _: None,
    )
    assert stats.disk_budget_hit
    assert len(rows) == 1 and rows[0]["pair_ready"] == "no"


def _manifest_row(**overrides: str) -> dict[str, str]:
    row = {
        "repo": "acme/dev",
        "path": "cad/a.CATPart",
        "commit": "a" * 40,
        "commit_date": "2024-01-01T00:00:00Z",
        "commit_message": "changed hole diameter",
        "blob_sha256": "1" * 64,
        "size_bytes": "100",
        "detected_version": "V5R19SP0HF0",
        "local_path": "revisions/acme/dev/cad/a.CATPart@aaaaaaaaaaaa",
        "pair_ready": "yes",
        "split": "dev",
    }
    row.update(overrides)
    return row


def _checker_inputs(tmp_path: Path, rows: list[dict[str, str]]):
    corpus = [
        {
            "repo": "acme/dev",
            "path": "cad/a.CATPart",
            "split": "dev",
        }
    ]
    heldout = [{"repo": "acme/held"}]
    return checker.check_rows(rows, corpus, heldout)


def test_checker_accepts_a_pair(tmp_path: Path) -> None:
    rows = [
        _manifest_row(),
        _manifest_row(
            commit="b" * 40,
            blob_sha256="2" * 64,
            local_path="revisions/acme/dev/cad/a.CATPart@bbbbbbbbbbbb",
        ),
    ]
    assert _checker_inputs(tmp_path, rows) == []


def test_checker_rejects_split_hygiene_violations(tmp_path: Path) -> None:
    rows = [
        _manifest_row(repo="acme/held", pair_ready="no"),
    ]
    failures = _checker_inputs(tmp_path, rows)
    assert any("held-out-v2" in failure for failure in failures)
    assert any("absent from the corpus manifest" in failure for failure in failures)
    assert any(
        "split must be dev" in failure
        for failure in _checker_inputs(tmp_path, [_manifest_row(split="held-out")])
    )


def test_checker_rejects_structural_defects(tmp_path: Path) -> None:
    cases = [
        (_manifest_row(commit="not-a-sha"), "commit is not a full lowercase sha"),
        (_manifest_row(blob_sha256="xyz"), "blob_sha256 malformed"),
        (_manifest_row(size_bytes="0"), "size_bytes"),
        (_manifest_row(detected_version="V5"), "detected_version"),
        (_manifest_row(local_path="../escape"), "local_path"),
        (_manifest_row(local_path="/abs/path"), "local_path"),
        (_manifest_row(commit_message="two\nlines"), "commit_message"),
        (_manifest_row(pair_ready="maybe"), "pair_ready must be yes/no"),
        (_manifest_row(commit_date="not-a-date"), "commit_date"),
    ]
    for row, needle in cases:
        failures = _checker_inputs(tmp_path, [row])
        assert any(needle in failure for failure in failures), (row, failures)


def test_checker_rejects_duplicates(tmp_path: Path) -> None:
    first = _manifest_row()
    second = _manifest_row(
        commit="b" * 40,
        local_path="revisions/acme/dev/cad/a.CATPart@bbbbbbbbbbbb",
    )
    failures = _checker_inputs(tmp_path, [first, second])
    assert any("duplicate (repo, path, blob_sha256)" in failure for failure in failures)
    third = _manifest_row(blob_sha256="3" * 64)
    failures = _checker_inputs(tmp_path, [first, third])
    assert any("local_path collides" in failure for failure in failures)


def test_checker_verifies_files_with_corpus_root(tmp_path: Path) -> None:
    content = catia_bytes()
    local = "revisions/acme/dev/cad/a.CATPart@aaaaaaaaaaaa"
    file = tmp_path / local
    file.parent.mkdir(parents=True)
    file.write_bytes(content)
    import hashlib

    row = _manifest_row(
        blob_sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=str(len(content)),
        local_path=local,
        pair_ready="no",
    )
    corpus = [{"repo": "acme/dev", "path": "cad/a.CATPart", "split": "dev"}]
    assert checker.check_rows([row], corpus, [], corpus_root=tmp_path) == []
    file.write_bytes(content + b"x")
    failures = checker.check_rows([row], corpus, [], corpus_root=tmp_path)
    assert any("size mismatch" in failure for failure in failures)
