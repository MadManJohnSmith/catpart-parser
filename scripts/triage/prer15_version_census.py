#!/usr/bin/env python3
"""Corpus census: pre-R15 version recovery over the manifest unknown bucket.

Audit debt #7 (docs/evidence/2026-11-29-phase4-fidelity-and-laws.md §5):
the Dev parts reported as carrying no version marker do carry release
tokens in two anchored pre-R15 string forms (``CATIAV5Rnn`` property
values and ``V5Rnn-<tag>`` build tags; no CNEXTINFOS anywhere in their
64 KB head). This census re-runs catpart.version over every manifest
row's 64 KB head and reports:

1. the no-regression check — every row whose stored ``detected_version``
   is non-empty must still detect identically (the pre-R15 law only
   fires on the stored-unknown bucket);
2. the recovery table — how many stored-unknown rows recover a version,
   broken down by release, split/kind, window and winner form;
3. the mixed-form rows (anchored tokens both <= R14 and >= R15) and a
   byte-context sample per R15+ recovery;
4. the composition of the stored-empty rows (``magic_ok`` flag), so the
   audit's "240 Dev parts" denominator stays recomposable.

Read-only with respect to the corpus AND the manifest (unlike
backfill_version.py, nothing is rewritten — the manifest column stays
the CNEXTINFOS-marker record until a maintainer backfill decision).

Run with the project environment (the core is stdlib-only per ADR-0002):

    .venv/bin/python -I scripts/triage/prer15_version_census.py [--selftest]
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from catpart.version import detect_version_with_window, prer15_candidates

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
HEAD = 65536

# Pinned synthetic cases: the observed pre-R15 classes plus the
# discriminating negatives (identifier-embedded token, bare token).
_SELFTEST_CASES = [
    (b"\x14\x00MinimalVersionToRead\x0e\x00\x00\x00\x0a\x00\x00\x00CATIAV5R11\x0f\x00LastSaveVersion", "V5R11"),
    (b"\x12\x00\x00\x00  V5R12-HCN:052003\x80\x80", "V5R12"),
    (b"\x20\x00\x00\x00V5R8-Dassault Systemes 2001-", "V5R8"),
    (b"\x00\x01V6\x00\x00\x0a\x00\x00\x00V5R10-TYCX", "V5R10"),
    (b"4-MfgBatchV5R11_Drilling_Rotabl\x00\x00V5R14\x00", "unknown"),
    (b"\x00V5R14\x00", "unknown"),
]


def selftest() -> int:
    for data, expected in _SELFTEST_CASES:
        got = detect_version_with_window(data)[0]
        status = "ok" if got == expected else "FAIL"
        print(f"selftest {status}: {data[:48]!r} -> {got} (expected {expected})")
        if got != expected:
            return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    ap.add_argument("--selftest", action="store_true", help="run the pinned cases and exit")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    with args.manifest.open(newline="") as fh:
        rows = list(csv.DictReader(fh))

    n_checked = 0
    diffs = []
    missing = 0
    stored_unknown = Counter()
    recovered = Counter()
    releases = Counter()
    windows = Counter()
    forms = Counter()
    mixed = []
    r15_samples = []
    empty_rows = Counter()

    for row in rows:
        path = args.corpus_root / row["local_path"]
        try:
            with path.open("rb") as fh:
                head = fh.read(HEAD)
        except OSError:
            missing += 1
            continue
        version, window = detect_version_with_window(head)
        key = (row["split"], row["kind"])
        old = row["detected_version"]
        if old and old != "unknown":
            # Marker-era record: the pre-R15 law must not touch it.
            n_checked += 1
            if old != version:
                diffs.append((row["path"], old, version))
            continue
        if row["magic_ok"] != "yes":
            empty_rows[("magic_ok=no",) + key] += 1
            continue
        stored_unknown[key] += 1
        if version == "unknown":
            continue
        recovered[key] += 1
        releases[(key, version)] += 1
        windows[window] += 1
        view = head[: 8192 if window == "8k" else HEAD]
        cands = prer15_candidates(view)
        if cands:
            start, release = cands[0]
            forms["property CATIAV5Rnn" if head[start - 5 : start] == b"CATIA" else "build-tag V5Rnn-"] += 1
            if len({r <= 14 for _, r in cands}) > 1:
                mixed.append((row["path"], version))
            if release >= 15 and len(r15_samples) < 6:
                ctx = head[max(0, start - 40) : start + 48]
                r15_samples.append((row["path"], version, ctx.decode("latin-1").replace("\n", "\\n")))

    print("== no-regression check ==")
    print(f"detected rows re-checked: {n_checked} | differing: {len(diffs)} | files missing: {missing}")
    for path, old, new in diffs[:10]:
        print(f"  DIFF: {path} stored={old} now={new}")

    print("== stored-unknown bucket (magic_ok=yes, stored detected_version empty/unknown) ==")
    total_stored = sum(stored_unknown.values())
    total_recovered = sum(recovered.values())
    print(f"stored: {total_stored} | recovered: {total_recovered} | still unknown: {total_stored - total_recovered}")
    for key in sorted(stored_unknown):
        print(f"  {key[0]}/{key[1]}: stored {stored_unknown[key]} | recovered {recovered[key]}")

    hist_part = Counter()
    hist_dev = Counter()
    hist_other = Counter()
    for ((split, kind), version), n in releases.items():
        if split != "dev":
            hist_other[version] += n
        else:
            hist_dev[version] += n
            if kind == "part":
                hist_part[version] += n

    print("== release histogram, dev parts ==")
    for version in sorted(hist_part):
        print(f"  {version}: {hist_part[version]}")
    part_stored = stored_unknown[("dev", "part")]
    part_recovered = sum(hist_part.values())
    print(f"  dev-part total: stored {part_stored} | recovered {part_recovered} | still unknown {part_stored - part_recovered}")

    print("== release histogram, all dev (parts + products) ==")
    for version in sorted(hist_dev):
        print(f"  {version}: {hist_dev[version]}")
    print("== release histogram, non-dev ==")
    for version in sorted(hist_other):
        print(f"  {version}: {hist_other[version]}")

    print("== pre-R15 window split of recoveries ==")
    print(f"  8k: {windows['8k']} | 64k: {windows['64k']}")
    print("== winner form ==")
    for name, n in sorted(forms.items()):
        print(f"  {name}: {n}")

    print("== mixed-form rows (anchored tokens both <= R14 and >= R15; leftmost decides) ==")
    for path, version in mixed:
        print(f"  {path} -> {version}")

    print("== R15+ winner byte contexts ==")
    for path, version, ctx in r15_samples:
        print(f"  {version} | {path[:64]}")
        print(f"    {ctx!r}")

    print("== stored-empty composition (detected_version empty) ==")
    for key in sorted(empty_rows):
        print(f"  {key[0]} {key[1]}/{key[2]}: {empty_rows[key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
