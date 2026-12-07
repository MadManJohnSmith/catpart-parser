#!/usr/bin/env python3
"""Evaluate the dyn-56 identity resolution tier against the dev corpus.

The dyn-46 ladder classified 5,653 dev ``missing-file`` records: 162 resolved,
5 ambiguous and 5,486 absent (127 of them path-shaped).  This probe measures
whether CATIA *identity* recovers any of the absent names, using the opt-in
tier of :mod:`catpart.assembly.resolve`:

- the identity block's save-time document name
  (``catpart.identity.parse_document_name``);
- the root product name (the framed name after the single ``ASMPRODUCT``);
- the root PartNumber (the value after the single ``_PartNumber``, through
  ``_Definition`` when present), both decoded by
  ``catpart.parametric.spec_tree``.

Only a unique identity candidate resolves; several stop as ``ambiguous``; a
path-shaped reference is never matched by identity.  Each sibling document is
read once, bounded to :data:`IDENTITY_SCAN_BYTES` (the identity block and the
root property records sit in the first kilobytes of every measured file).

Outputs (``docs/evidence/data/``):

- ``assembly-identity-resolution-summary.csv`` -- one metric per row;
- ``assembly-identity-resolution-samples.csv`` -- resolved/ambiguous records
  and up to three remaining-absent samples per product.

The held-out split is filtered out before any path is built and is never
opened.  No binary or runtime JSONL is written.

Run::

    ulimit -Sv 8000000
    .venv/bin/python -I scripts/triage/eval_assembly_identity_resolution.py
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import eval_assembly_graph as eag  # noqa: E402
from catpart.assembly import build_assembly_graph  # noqa: E402
from catpart.assembly.resolve import (  # noqa: E402
    AMBIGUOUS,
    EXACT,
    IDENTITY,
    IDENTITY_SCAN_BYTES,
    NORMALISED,
    Resolver,
    identity_key,
    identity_sources,
)

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DATA_DIR = ROOT / "docs" / "evidence" / "data"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")

SUMMARY_CSV = "assembly-identity-resolution-summary.csv"
SAMPLES_CSV = "assembly-identity-resolution-samples.csv"
SUMMARY_HEADER = ["metric", "value", "note"]
SAMPLES_HEADER = ["product", "reference", "outcome", "rule", "candidate", "source"]

OUTCOME_RESOLVED = "identity-resolved"
OUTCOME_AMBIGUOUS = "identity-ambiguous"
OUTCOME_ABSENT = "identity-absent"
ABSENT_SAMPLES_PER_PRODUCT = 3

_PART_NUMBER = re.compile(r"^no file (?:named|at relative path) '(.*)'$")


def select_dev_products(rows):
    return eag.select_dev_products(rows)


def part_number(detail: str) -> str:
    match = _PART_NUMBER.match(detail or "")
    return match.group(1) if match else ""


class DocumentIdentities:
    """Per-file identity sources and per-directory indexes, read once.

    One bounded prefix read per document.  The directory index maps relative
    POSIX paths to identity names exactly as the graph's ``_FileIndex`` does.
    """

    def __init__(self) -> None:
        self._sources: dict[Path, list[tuple[str, str]]] = {}
        self._dirs: dict[Path, tuple[list[str], dict[str, list[str]]]] = {}
        self.documents: set[Path] = set()

    def sources(self, path: Path) -> list[tuple[str, str]]:
        if path not in self._sources:
            try:
                with open(path, "rb") as fh:
                    data = fh.read(IDENTITY_SCAN_BYTES)
            except OSError:
                self._sources[path] = []
            else:
                self._sources[path] = identity_sources(data)
        return self._sources[path]

    def directory(self, root: Path) -> tuple[list[str], dict[str, list[str]]]:
        if root not in self._dirs:
            paths: list[str] = []
            mapping: dict[str, list[str]] = {}
            for path in sorted(root.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in (
                    ".catpart", ".catproduct",
                ):
                    continue
                rel = path.relative_to(root).as_posix()
                paths.append(rel)
                self.documents.add(path)
                names = [name for name, _source in self.sources(path)]
                if names:
                    mapping[rel] = names
            self._dirs[root] = (paths, mapping)
        return self._dirs[root]

    def source_of(self, root: Path, candidate: str, reference: str) -> str:
        key = identity_key(reference)
        for name, source in self.sources(root / candidate):
            if identity_key(name) == key:
                return source
        return ""


def run(args) -> int:
    rows = select_dev_products(list(csv.DictReader(MANIFEST.open(newline=""))))
    documents = DocumentIdentities()
    counts: collections.Counter = collections.Counter(
        {metric: 0 for metric in (
            "missing_file_total", "ladder_exact", "ladder_normalised",
            "ladder_ambiguous", "ladder_absent", "absent_path",
            "absent_basename", "identity_resolved", "identity_ambiguous",
            "identity_remaining_absent",
        )}
    )
    sources: collections.Counter = collections.Counter()
    samples: list[dict] = []
    for index, row in enumerate(rows):
        path = args.corpus_root / row["local_path"]
        graph = build_assembly_graph(path, resolve_parts=False, resolution="exact")
        paths, mapping = documents.directory(path.parent)
        ladder = Resolver(paths)
        identity = Resolver(paths, identity_loader=lambda m=mapping: m)
        absent_samples = 0
        for record in graph.unresolved:
            if record["kind"] != "missing-file":
                continue
            reference = part_number(record["detail"]) or record["reference"]
            counts["missing_file_total"] += 1
            resolution = ladder.resolve(reference)
            if resolution.status == EXACT:
                counts["ladder_exact"] += 1
            elif resolution.status == NORMALISED:
                counts["ladder_normalised"] += 1
            elif resolution.status == AMBIGUOUS:
                counts["ladder_ambiguous"] += 1
            else:
                counts["ladder_absent"] += 1
                if "/" in reference.replace("\\", "/"):
                    counts["absent_path"] += 1
                    continue
                counts["absent_basename"] += 1
                tier = identity.resolve(reference)
                if tier.status == NORMALISED and tier.candidate is not None:
                    source = documents.source_of(
                        path.parent, tier.candidate, reference
                    )
                    counts["identity_resolved"] += 1
                    sources[source] += 1
                    samples.append({
                        "product": row["path"],
                        "reference": reference,
                        "outcome": OUTCOME_RESOLVED,
                        "rule": IDENTITY,
                        "candidate": tier.candidate,
                        "source": source,
                    })
                elif tier.status == AMBIGUOUS:
                    counts["identity_ambiguous"] += 1
                    samples.append({
                        "product": row["path"],
                        "reference": reference,
                        "outcome": OUTCOME_AMBIGUOUS,
                        "rule": IDENTITY,
                        "candidate": "",
                        "source": "",
                    })
                else:
                    counts["identity_remaining_absent"] += 1
                    if absent_samples < ABSENT_SAMPLES_PER_PRODUCT:
                        absent_samples += 1
                        samples.append({
                            "product": row["path"],
                            "reference": reference,
                            "outcome": OUTCOME_ABSENT,
                            "rule": "",
                            "candidate": "",
                            "source": "",
                        })
        if (index + 1) % 10 == 0:
            print(f"  [{index + 1}/{len(rows)}] {row['sha256'][:16]}", flush=True)

    counts["dev_products"] = len(rows)
    counts["identity_documents"] = len(documents.documents)
    for source, count in sorted(sources.items()):
        counts[f"identity_resolved:{source or 'unknown'}"] = count

    summary_rows = [
        {"metric": metric, "value": value, "note": _note(metric)}
        for metric, value in sorted(counts.items())
    ]
    _write(DATA_DIR / SUMMARY_CSV, SUMMARY_HEADER, summary_rows)
    _write(DATA_DIR / SAMPLES_CSV, SAMPLES_HEADER, samples)
    print(
        f"identity: absent {counts['ladder_absent']} (path {counts['absent_path']}, "
        f"basename {counts['absent_basename']}) -> resolved "
        f"{counts['identity_resolved']}, ambiguous {counts['identity_ambiguous']}, "
        f"remaining absent {counts['identity_remaining_absent']}"
    )
    print("identity sources: " + "; ".join(
        f"{source or 'unknown'}:{count}" for source, count in sorted(sources.items())
    ))
    return 0


def _note(metric: str) -> str:
    return {
        "dev_products": "dev product rows of the manifest (held-out never opened)",
        "missing_file_total": "dyn-36 missing-file records reproduced with resolution=exact",
        "ladder_exact": "resolved by the dyn-46 exact stage",
        "ladder_normalised": "resolved by the dyn-46 normalisation ladder",
        "ladder_ambiguous": "several candidates at the first matching ladder stage",
        "ladder_absent": "no ladder candidate",
        "absent_path": "path-shaped absent references (never identity-matched)",
        "absent_basename": "absent basename references offered to the identity tier",
        "identity_resolved": "absent references resolved by a unique identity candidate",
        "identity_ambiguous": "absent references with several identity candidates",
        "identity_remaining_absent": "absent references no document identity claims",
        "identity_documents": "sibling CATPart/CATProduct documents probed once",
        "identity_resolved:identity-block": "resolved by the identity-block document name",
        "identity_resolved:root-product": "resolved by the root product name",
        "identity_resolved:root-part-number": "resolved by the root PartNumber",
    }.get(metric, "")


def _write(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Measure the identity resolution tier on the dev corpus."
    )
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
