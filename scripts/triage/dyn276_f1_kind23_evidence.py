#!/usr/bin/env python3
"""Evidence inventory for the 0xf1 kind-2 (torus) and kind-3 (corner) laws (dyn-276).

Research only, fail-closed: reads the committed dyn-140 0xf1 shadow census
CSVs (plus the dyn-129 census for context) and decides, per law, whether any
committed seam row carries an evaluation that could prove or refute it.  It
never reads a corpus payload and never touches the decoder.

Outputs (deterministic, byte-identical):

* ``dyn-276-f1-kind23-seams.csv`` -- every kind-2/kind-3 seam row from the
  dyn-140 census with its blocker and whether the edge is shared with an
  evaluable kind-1 seam.
* ``dyn-276-f1-kind23-summary.csv`` -- one row per kind (2, 3) with the
  evidence budget: seams, files, faces, surfaces, evaluable rows, residuals.
* ``dyn-276-f1-law-verdicts.csv`` -- one row per claimed law (torus kind-2
  path map, corner-patch kind-3), its verdict and the exact missing input.

Usage::

    python scripts/triage/dyn276_f1_kind23_evidence.py
    python scripts/triage/dyn276_f1_kind23_evidence.py --summary
    python scripts/triage/dyn276_f1_kind23_evidence.py --check
    python scripts/triage/dyn276_f1_kind23_evidence.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import csv
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs/evidence/data"
SEAMS = DATA_DIR / "dyn-140-f1-shadow-seams.csv"
FILES = DATA_DIR / "dyn-140-f1-shadow-files.csv"
CENSUS129 = DATA_DIR / "dyn-129-census.csv"

OUT_SEAMS = "dyn-276-f1-kind23-seams.csv"
OUT_SUMMARY = "dyn-276-f1-kind23-summary.csv"
OUT_VERDICTS = "dyn-276-f1-law-verdicts.csv"

KINDS = ("2", "3")

SEAM_COLUMNS = (
    "kind",
    "sha256",
    "path",
    "face_id",
    "surface_id",
    "edge_id",
    "blocker",
    "n_candidates",
    "residual",
    "shares_edge_with_evaluable_kind1",
    "other_kinds_on_edge",
)

SUMMARY_COLUMNS = (
    "kind",
    "seams",
    "files",
    "faces",
    "surfaces",
    "edges",
    "evaluable",
    "exact",
    "rows_with_residual",
    "max_n_candidates",
    "blocker",
    "files_with_kind1",
    "seams_sharing_edge_with_kind1",
    "files_with_evaluable_kind1",
    "seams_sharing_edge_with_evaluable_kind1",
    "evidence_state",
)

VERDICT_COLUMNS = (
    "law_id",
    "claimed_law",
    "claim_source",
    "evidence_rows",
    "evidence_rows_evaluable",
    "evidence_rows_with_residual",
    "verdict",
    "missing_input",
    "exact_gap",
    "refutable_by",
    "ship_decision",
)

LAWS = (
    {
        "law_id": "torus-kind2-path",
        "kind": "2",
        "claimed_law": (
            "kind-2 0xf1 fillet on the ref0 torus (0xcc: centre, orthonormal "
            "frame, R_major 38 / R_minor 2) maps theta = u/R_major, phi = v/2"
        ),
        "claim_source": "docs/agents/l2-route-map.md (Frontier item 1)",
        "missing_input": (
            "0xcc torus payload parser + torus parameter map + paired "
            "p-curve endpoint ground truth"
        ),
        "exact_gap": (
            "The dyn-140 census assigns blocker=torus-path-kind2 before "
            "reading the edge, so no kind-2 p-curve is ever evaluated on a "
            "torus. No committed CSV carries the 0xcc centre/frame/radii, "
            "the kind-2 p-curve (u, v) parameters or a kind-2 3D residual. "
            "Testing theta=u/R_major, phi=v/2 needs (a) a 0xcc payload "
            "parser, (b) a torus parameter map, (c) paired endpoint truth "
            "for at least one kind-2 seam."
        ),
        "refutable_by": (
            "one kind-2 seam whose torus-evaluated endpoints miss the "
            "paired p-curve endpoints by more than 1e-6, or a 0xcc payload "
            "without a consistent centre/frame/radii"
        ),
    },
    {
        "law_id": "corner-patch-kind3",
        "kind": "3",
        "claimed_law": (
            "kind-3 0xf1 corner patch on the ref0 class-0xcb record "
            "(153 B, axes scaled by the minor radius)"
        ),
        "claim_source": "docs/agents/l2-route-map.md (Frontier item 1)",
        "missing_input": (
            "0xcb corner record parser + patch parameter map + paired "
            "p-curve endpoint ground truth"
        ),
        "exact_gap": (
            "The dyn-140 census assigns blocker=corner-patch-kind3 before "
            "reading the edge, so no kind-3 p-curve is ever evaluated on a "
            "corner patch. No committed CSV carries the 0xcb axes/scale or "
            "a kind-3 3D residual. Testing the corner-patch law needs (a) a "
            "0xcb record parser, (b) a patch parameter map, (c) paired "
            "endpoint truth for at least one kind-3 seam."
        ),
        "refutable_by": (
            "one kind-3 seam whose corner-patch-evaluated endpoints miss "
            "the paired p-curve endpoints by more than 1e-6, or a 0xcb "
            "record whose axes are not scaled by the minor radius"
        ),
    },
)


def read_rows(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def evidence_state(rows):
    """Classify a kind's rows: no measurable evidence, or something to test."""
    if any(row["evaluable"] == "1" for row in rows):
        return "evaluable"
    if any(row["residual"] for row in rows):
        return "residual-without-evaluable"
    return "none"


def law_verdict(state):
    if state == "none":
        return "UNPROVEN-UNREFUTED (no evaluable seam)"
    return "TESTABLE (evaluable seams exist; law not adjudicated here)"


def build():
    seams = read_rows(SEAMS)
    files = read_rows(FILES)
    census129 = read_rows(CENSUS129)

    # Every committed dyn-129 0xf1 row must be one of the dyn-140 files.
    dyn140_shas = {row["sha256"] for row in files}
    f1_census = [row for row in census129 if row["disposition"] == "e5-candidate-0xf1"]
    missing = [row["sha256"] for row in f1_census if row["sha256"] not in dyn140_shas]
    if missing:
        raise SystemExit(f"dyn-129 0xf1 rows missing from dyn-140 files CSV: {missing}")

    kinds_by_edge = collections.defaultdict(set)
    for row in seams:
        kinds_by_edge[(row["sha256"], row["edge_id"])].add(row["f1_kind"])
    kind1_edges = {
        (row["sha256"], row["edge_id"]) for row in seams if row["f1_kind"] == "1"
    }
    evaluable_kind1 = {
        (row["sha256"], row["edge_id"])
        for row in seams
        if row["f1_kind"] == "1" and row["evaluable"] == "1"
    }

    seam_rows = []
    kind_rows = {}
    for kind in KINDS:
        rows = [row for row in seams if row["f1_kind"] == kind]
        kind_rows[kind] = rows
        for row in rows:
            key = (row["sha256"], row["edge_id"])
            others = sorted(kinds_by_edge[key] - {kind})
            seam_rows.append(
                {
                    "kind": kind,
                    "sha256": row["sha256"],
                    "path": row["path"],
                    "face_id": row["face_id"],
                    "surface_id": row["surface_id"],
                    "edge_id": row["edge_id"],
                    "blocker": row["blocker"],
                    "n_candidates": row["n_candidates"],
                    "residual": row["residual"],
                    "shares_edge_with_evaluable_kind1": "1" if key in evaluable_kind1 else "0",
                    "other_kinds_on_edge": ";".join(others),
                }
            )
    seam_rows.sort(key=lambda row: (row["kind"], row["sha256"], row["face_id"], row["edge_id"]))

    file_kind1 = {row["sha256"] for row in seams if row["f1_kind"] == "1"}
    file_kind1_evaluable = {
        row["sha256"] for row in seams if row["f1_kind"] == "1" and row["evaluable"] == "1"
    }
    summary_rows = []
    for kind in KINDS:
        rows = kind_rows[kind]
        edges = {(row["sha256"], row["edge_id"]) for row in rows}
        shared = edges & kind1_edges
        shared_evaluable = edges & evaluable_kind1
        blockers = sorted({row["blocker"] for row in rows})
        if len(blockers) != 1:
            raise SystemExit(f"kind {kind}: expected one blocker, got {blockers}")
        summary_rows.append(
            {
                "kind": kind,
                "seams": str(len(rows)),
                "files": str(len({row["sha256"] for row in rows})),
                "faces": str(len({row["face_id"] for row in rows})),
                "surfaces": str(len({row["surface_id"] for row in rows})),
                "edges": str(len(edges)),
                "evaluable": str(sum(1 for row in rows if row["evaluable"] == "1")),
                "exact": str(sum(1 for row in rows if row["exact"] == "1")),
                "rows_with_residual": str(sum(1 for row in rows if row["residual"])),
                "max_n_candidates": str(max(int(row["n_candidates"]) for row in rows)),
                "blocker": blockers[0],
                "files_with_kind1": str(len({row["sha256"] for row in rows} & file_kind1)),
                "seams_sharing_edge_with_kind1": str(len(shared)),
                "files_with_evaluable_kind1": str(
                    len({row["sha256"] for row in rows} & file_kind1_evaluable)
                ),
                "seams_sharing_edge_with_evaluable_kind1": str(len(shared_evaluable)),
                "evidence_state": evidence_state(rows),
            }
        )

    verdict_rows = []
    for law in LAWS:
        rows = kind_rows[law["kind"]]
        state = evidence_state(rows)
        verdict_rows.append(
            {
                "law_id": law["law_id"],
                "claimed_law": law["claimed_law"],
                "claim_source": law["claim_source"],
                "evidence_rows": str(len(rows)),
                "evidence_rows_evaluable": str(sum(1 for row in rows if row["evaluable"] == "1")),
                "evidence_rows_with_residual": str(sum(1 for row in rows if row["residual"])),
                "verdict": law_verdict(state),
                "missing_input": law["missing_input"],
                "exact_gap": law["exact_gap"],
                "refutable_by": law["refutable_by"],
                "ship_decision": "DO-NOT-SHIP (fail-closed)",
            }
        )

    return seam_rows, summary_rows, verdict_rows


def write_csvs(out_dir: Path):
    seam_rows, summary_rows, verdict_rows = build()
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in (
        (OUT_SEAMS, SEAM_COLUMNS, seam_rows),
        (OUT_SUMMARY, SUMMARY_COLUMNS, summary_rows),
        (OUT_VERDICTS, VERDICT_COLUMNS, verdict_rows),
    ):
        with (out_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return len(seam_rows), len(summary_rows), len(verdict_rows)


def check(out_dir: Path = DATA_DIR):
    for path in (SEAMS, FILES, CENSUS129):
        if not path.is_file():
            raise SystemExit(f"missing source {path}")
    expected = {
        OUT_SEAMS: SEAM_COLUMNS,
        OUT_SUMMARY: SUMMARY_COLUMNS,
        OUT_VERDICTS: VERDICT_COLUMNS,
    }
    for name, columns in expected.items():
        path = out_dir / name
        if not path.is_file():
            raise SystemExit(f"missing {path}")
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            if tuple(header) != columns:
                raise SystemExit(f"{path}: header mismatch")
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(columns):
                    raise SystemExit(f"{path}:{line_no}: width {len(row)}")
    with tempfile.TemporaryDirectory() as tmp:
        write_csvs(Path(tmp))
        for name in expected:
            if (out_dir / name).read_bytes() != (Path(tmp) / name).read_bytes():
                raise SystemExit(f"{out_dir / name}: does not reproduce from sources")
    print(f"ok: {OUT_SEAMS}, {OUT_SUMMARY}, {OUT_VERDICTS} reproduce")
    return 0


def selftest():
    blocked = [{"evaluable": "0", "residual": ""}]
    evaluable = [{"evaluable": "1", "residual": "1e-15"}]
    residual_only = [{"evaluable": "0", "residual": "1e-3"}]
    assert evidence_state(blocked) == "none"
    assert evidence_state(evaluable) == "evaluable"
    assert evidence_state(residual_only) == "residual-without-evaluable"
    assert law_verdict("none").startswith("UNPROVEN-UNREFUTED")
    assert law_verdict("evaluable").startswith("TESTABLE")
    print("ok: selftest (blocked/none, evaluable, residual-only fixtures)")
    return 0


def summary():
    _, summary_rows, verdict_rows = build()
    for row in summary_rows:
        print(
            f"kind {row['kind']}: seams={row['seams']} files={row['files']} "
            f"faces={row['faces']} surfaces={row['surfaces']} edges={row['edges']} "
            f"evaluable={row['evaluable']} exact={row['exact']} "
            f"residual_rows={row['rows_with_residual']} max_candidates={row['max_n_candidates']} "
            f"blocker={row['blocker']} state={row['evidence_state']}"
        )
    for row in verdict_rows:
        print(f"{row['law_id']}: {row['verdict']} -- {row['ship_decision']}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if args.check:
        return check(args.out_dir)
    if args.summary:
        return summary()
    counts = write_csvs(args.out_dir)
    print(f"wrote {counts[0]} seam rows, {counts[1]} kind rows, {counts[2]} law rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
