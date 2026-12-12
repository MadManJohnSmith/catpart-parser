#!/usr/bin/env python3
"""Independent recount of the dyn-133 doc scoreboards against their sources.

dyn-133 (PR #195, commit b5344ca, merged 43fc6f6) changed three documents:
``README.md``, ``README.es.md`` and ``docs/exact-step-progress.md``. This
script re-reads those artifacts at HEAD, locates every occurrence of the
figures below, and compares each one with a value re-derived from the
committed source (CSV, fitness report or evidence note). It never writes to
the artifacts or to ``site/``.

Sources:

* ``docs/evidence/data/dyn-125-dev-summary.csv`` and
  ``docs/evidence/data/dyn-125-dev-parts.csv`` -- whole-Dev exact STEP.
* ``fitness/reports/20261212T020324Z-9a461f.json`` -- accepted L2 run.
* ``docs/evidence/data/issue83-wave6-summary.csv`` and
  ``issue83-wave6-per-step.csv`` -- TR-1700 wave-6 re-evaluation.
* ``docs/evidence/data/dyn-129-census.csv``,
  ``reference-plane-only-parts.csv`` -- the honest L2 ceiling.
* ``docs/evidence/data/dyn81-record-set-exact-summary.csv`` -- record-set probe.
* ``docs/evidence/2026-11-18-phase7-close.md`` -- the dated Phase 7 baseline.

Output: ``docs/evidence/data/dyn-180-dyn133-recount-checks.csv`` (one row per
artifact occurrence). ``--check`` exits non-zero when an occurrence's verdict
differs from the documented verdict or when a claim matches no artifact line.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
ARTIFACTS = ("README.md", "README.es.md", "docs/exact-step-progress.md")
OUT = DATA / "dyn-180-dyn133-recount-checks.csv"


@dataclass(frozen=True)
class Claim:
    check_id: str
    family: str
    claim: str
    pattern: str
    kind: str  # pair | pct | int | float6
    expected_key: str
    source: str
    source_kind: str  # csv | fitness-report | evidence-doc
    artifacts: tuple[str, ...] = ARTIFACTS
    documented_verdict: str = "match"
    detail: str = ""


CLAIMS = (
    # dyn-125 whole-Dev exact STEP
    Claim("dyn125_exact_pair", "dyn-125 exact STEP", "530 exact of 1,381",
          r"530\s*(?:exact(?:as)?\s*(?:of|de)\s*|/\s*)1,381", "pair",
          "dyn125_exact_pair", "dyn-125-dev-summary.csv:all_dev_parts exact_ok/denominator", "csv"),
    Claim("dyn125_pct", "dyn-125 exact STEP", "38.38%",
          r"38\.38\s*%", "pct", "dyn125_pct",
          "dyn-125-dev-summary.csv:all_dev_parts pct", "csv"),
    Claim("dyn125_wave5", "dyn-125 exact STEP", "wave 5 = 502",
          r"(?:wave 5|Wave 5)[^\n]{0,50}?(?P<v>502)", "int", "dyn125_wave5",
          "dyn-125-dev-summary.csv:all_dev_parts wave5_exact_ok", "csv"),
    Claim("dyn125_wave5_pct", "dyn-125 exact STEP", "wave 5 = 36.35%",
          r"36\.35\s*%", "pct", "dyn125_wave5_pct",
          "dyn-125-dev-summary.csv:all_dev_parts wave5_pct", "csv"),
    Claim("dyn125_max_tol", "dyn-125 exact STEP", "max applied tolerance 8.617412",
          r"(?:max|m\u00e1x\.?)\s*:?\s*(?P<v>8\.\d+)", "float6", "dyn125_max_tol",
          "dyn-125-dev-parts.csv:max(volume_tol_rel) over exact_ok", "csv"),
    Claim("dyn125_n_rel", "dyn-125 exact STEP", "335 exact rows above 1e-4 relative volume error",
          r"(?P<v>335)\s+(?:exact rows|filas exactas)[^\n]{0,40}?(?:1e-4|error relativo)", "int",
          "dyn125_n_rel", "dyn-125-dev-parts.csv:count(rel_volume_err > 1e-4) over exact_ok", "csv"),
    Claim("dyn125_n_tol", "dyn-125 exact STEP", "39 exact rows with applied tolerance above 0.1",
          r"(?P<v>39)\s+(?:exact rows|filas exactas)[^\n]{0,40}?(?:tolerance|tolerancia)", "int",
          "dyn125_n_tol", "dyn-125-dev-parts.csv:count(volume_tol_rel > 0.1) over exact_ok", "csv"),
    # dyn-81 record-set probe
    Claim("dyn81_candidates", "dyn-81 record-set probe", "92/92 candidates",
          r"(?P<v>92/92)", "pair", "dyn81_candidates",
          "dyn81-record-set-exact-summary.csv:dyn76-record-sets exact_ok/rows", "csv"),
    Claim("dyn81_controls", "dyn-81 record-set probe", "2 controls",
          r"(?:\+\s*2\s*(?:controls|controles)|\*\*2/2 controls\*\*)", "int", "dyn81_controls",
          "dyn81-record-set-exact-summary.csv:controls exact_ok", "csv"),
    Claim("dyn81_faces", "dyn-81 record-set probe", "984 emitted faces",
          r"(?P<v>984)\s+(?:emitted faces|caras emitidas)", "int", "dyn81_faces",
          "dyn81-record-set-exact-summary.csv:sum(face_count)", "csv"),
    Claim("dyn81_rows", "dyn-81 record-set probe", "94 rows",
          r"(?P<v>94)\s+(?:rows|filas)", "int", "dyn81_rows",
          "dyn81-record-set-exact-summary.csv:sum(rows)", "csv"),
    # TR-1700 wave-6
    Claim("wave6_zero", "TR-1700 wave-6", "0/9 STEP files over 50%",
          r"(?P<v>0/9)", "pair", "wave6_zero",
          "issue83-wave6-summary.csv:steps_over_50_{strict,halfcyl}/steps_evaluated", "csv"),
    Claim("wave6_halfcyl_pair", "TR-1700 wave-6", "14,098/442,668 half-cylinder faces",
          r"14[,.]098/442[,.]668", "pair", "wave6_halfcyl_pair",
          "issue83-wave6-summary.csv:faces matched_halfcyl/oracle_total", "csv"),
    Claim("wave6_halfcyl_pct", "TR-1700 wave-6", "3.18%",
          r"3\.18\s*%", "pct", "wave6_halfcyl_pct",
          "issue83-wave6-summary.csv:faces matched_halfcyl/oracle_total", "csv"),
    # L2 headline (accepted run 9a461f)
    Claim("l2_pass_pair", "L2 mesh export", "1,280/1,381",
          r"1,280/1,381", "pair", "l2_pass_pair",
          "20261212T020324Z-9a461f.json:splits.dev.l2 pass/parts", "fitness-report"),
    Claim("l2_pct", "L2 mesh export", "92.69%",
          r"92\.69\s*%", "pct", "l2_pct",
          "20261212T020324Z-9a461f.json:splits.dev.l2 pass/parts", "fitness-report"),
    Claim("l2_heldout", "L2 mesh export", "61/61 held-out",
          r"(?P<v>61/61)", "pair", "l2_heldout",
          "20261212T020324Z-9a461f.json:splits.held-out.l2 pass/parts", "fitness-report"),
    Claim("l2_all_row", "L2 mesh export", "All row: 1,381 parts, 1,280 pass",
          r"\|\s*\*\*(?:All|Todas)\*\*\s*\|\s*\*\*1,381\*\*\s*\|\s*\*\*1,280\*\*", "pair",
          "l2_all_row", "20261212T020324Z-9a461f.json:splits.dev.l2 parts/pass", "fitness-report"),
    Claim("l2_all_row_fail", "L2 mesh export", "All row: 101 fail",
          r"\|\s*\*\*(?:All|Todas)\*\*[^\n]*\|\s*\*\*(?P<v>101)\*\*\s*\|$", "int",
          "l2_fail", "20261212T020324Z-9a461f.json:splits.dev.l2 fail", "fitness-report"),
    # Honest L2 ceiling (dyn-129 census)
    Claim("dyn129_fail", "L2 honest ceiling", "132 failing Dev parts",
          r"(?P<v>132)\s+(?:failing Dev parts|piezas Dev que fallan)", "int",
          "dyn129_fail", "20261212T020324Z-9a461f.json:splits.dev.l2 fail", "fitness-report",
          documented_verdict="mismatch",
          detail="132 = 1,381 - 1,249 from baseline A (20261129T192008Z-6b280b); the pinned accepted run has 101 L2 failures"),
    Claim("dyn129_refplane", "L2 honest ceiling", "44 reference-plane-only parts",
          r"(?P<v>44)\s+(?:hold only|solo)", "int", "dyn129_refplane",
          "reference-plane-only-parts.csv:verdict=reference-plane-only", "csv"),
    Claim("dyn129_stubs", "L2 honest ceiling", "4 non-CATPart stubs",
          r"(?P<v>4)\s+(?:are non-CATPart\s+stubs|son stubs)", "int", "dyn129_stubs",
          "dyn-129-census.csv:disposition=stub and l2_status=fail", "csv"),
    Claim("dyn129_negatives", "L2 honest ceiling", "48 documented negatives",
          r"(?P<v>48)\s+(?:are documented negatives|son negativos documentados)", "int",
          "dyn129_negatives", "reference-plane-only-parts.csv + dyn-129-census.csv:union of sha256", "csv"),
    Claim("dyn129_ceiling_pair", "L2 honest ceiling", "1,333/1,381",
          r"1,333/1,381", "pair", "dyn129_ceiling_pair",
          "20261212T020324Z-9a461f.json parts - 48 negatives", "fitness-report"),
    Claim("dyn129_ceiling_pct", "L2 honest ceiling", "96.52%",
          r"96\.52\s*%", "pct", "dyn129_ceiling_pct",
          "20261212T020324Z-9a461f.json parts - 48 negatives", "fitness-report"),
    # Dated Phase 7 baseline, cross-referenced only
    Claim("phase7_exact", "Phase 7 baseline", "0/1,442 exact STEP",
          r"0/1,442", "pair", "phase7_exact",
          "2026-11-18-phase7-close.md:exact mode 0/1,442", "evidence-doc"),
    Claim("phase7_closed", "Phase 7 baseline", "0/76 closed shells",
          r"0/76", "pair", "phase7_closed",
          "2026-11-18-phase7-close.md:closed-shell pairing law", "evidence-doc"),
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def derive_expected() -> dict[str, str]:
    """Re-derive every expected value from the committed sources."""
    expected: dict[str, str] = {}

    # dyn-125 whole-Dev exact STEP.
    summary = {row["row"]: row for row in read_csv(DATA / "dyn-125-dev-summary.csv")}
    all_dev = summary["all_dev_parts"]
    parts = read_csv(DATA / "dyn-125-dev-parts.csv")
    exact = [row for row in parts if row["status"] == "exact_ok"]
    expected["dyn125_exact_pair"] = f'{int(all_dev["exact_ok"])}/{int(all_dev["denominator"])}'
    expected["dyn125_pct"] = f'{float(all_dev["pct"]):.2f}'
    expected["dyn125_wave5"] = str(int(all_dev["wave5_exact_ok"]))
    expected["dyn125_wave5_pct"] = f'{float(all_dev["wave5_pct"]):.2f}'
    expected["dyn125_max_tol"] = f'{max(float(row["volume_tol_rel"]) for row in exact):.6f}'
    expected["dyn125_n_rel"] = str(sum(float(row["rel_volume_err"]) > 1e-4 for row in exact))
    expected["dyn125_n_tol"] = str(sum(float(row["volume_tol_rel"]) > 0.1 for row in exact))

    # dyn-81 record-set probe.
    dyn81 = read_csv(DATA / "dyn81-record-set-exact-summary.csv")
    candidates = [row for row in dyn81 if row["cohort_role"] == "dyn76-record-sets"]
    controls = [row for row in dyn81 if "control" in row["cohort_role"]]
    expected["dyn81_candidates"] = (
        f'{sum(int(row["exact_ok"]) for row in candidates)}/'
        f'{sum(int(row["rows"]) for row in candidates)}'
    )
    expected["dyn81_controls"] = str(sum(int(row["exact_ok"]) for row in controls))
    expected["dyn81_faces"] = str(sum(int(row["face_count"]) for row in dyn81))
    expected["dyn81_rows"] = str(sum(int(row["rows"]) for row in dyn81))

    # TR-1700 wave-6.
    wave6 = {(row["section"], row["key"]): row for row in read_csv(DATA / "issue83-wave6-summary.csv")}
    steps = int(wave6[("verdict", "steps_evaluated")]["wave6_count"])
    strict = int(wave6[("verdict", "steps_over_50_strict")]["wave6_count"])
    halfcyl = int(wave6[("verdict", "steps_over_50_halfcyl")]["wave6_count"])
    matched = int(wave6[("faces", "matched_halfcyl")]["wave6_count"])
    oracle = int(wave6[("faces", "oracle_total")]["wave6_count"])
    per_step = read_csv(DATA / "issue83-wave6-per-step.csv")
    if strict or halfcyl:
        raise SystemExit(f"wave-6 summary no longer reports 0/{steps}: {strict}, {halfcyl}")
    if len(per_step) != steps or sum(int(row["faces_matched_halfcyl"]) for row in per_step) != matched:
        raise SystemExit("wave-6 per-step CSV does not reconcile with the summary")
    if any(int(row["issue83_step_strict"]) or int(row["issue83_step_halfcyl"]) for row in per_step):
        raise SystemExit("wave-6 per-step CSV has a STEP file over 50%")
    expected["wave6_zero"] = f"{strict}/{steps}"
    expected["wave6_halfcyl_pair"] = f"{matched}/{oracle}"
    expected["wave6_halfcyl_pct"] = f"{matched / oracle * 100:.2f}"

    # Accepted L2 run and the honest ceiling.
    report = read_json(ROOT / "fitness" / "reports" / "20261212T020324Z-9a461f.json")
    l2 = report["splits"]["dev"]["l2"]
    heldout = report["splits"]["held-out"]["l2"]
    expected["l2_pass_pair"] = f'{l2["pass"]}/{l2["parts"]}'
    expected["l2_pct"] = f'{l2["pass"] / l2["parts"] * 100:.2f}'
    expected["l2_heldout"] = f'{heldout["pass"]}/{heldout["parts"]}'
    expected["l2_all_row"] = f'{l2["parts"]}/{l2["pass"]}'
    expected["l2_fail"] = str(l2["fail"])
    expected["dyn129_fail"] = str(l2["fail"])

    census = read_csv(DATA / "dyn-129-census.csv")
    failures = [row for row in census if row["l2_status"] == "fail"]
    reference = {
        row["sha256"]
        for row in read_csv(DATA / "reference-plane-only-parts.csv")
        if row["verdict"] == "reference-plane-only"
    }
    reference_failures = [row for row in failures if row["sha256"] in reference]
    stub_failures = [row for row in failures if row["disposition"] == "stub"]
    negatives = {row["sha256"] for row in reference_failures} | {row["sha256"] for row in stub_failures}
    if len(reference_failures) != len(reference) or len(negatives) != len(reference) + len(stub_failures):
        raise SystemExit("dyn-129 negatives do not reconcile (44 + 4)")
    expected["dyn129_refplane"] = str(len(reference))
    expected["dyn129_stubs"] = str(len(stub_failures))
    expected["dyn129_negatives"] = str(len(negatives))
    expected["dyn129_ceiling_pair"] = f'{l2["parts"] - len(negatives)}/{l2["parts"]}'
    expected["dyn129_ceiling_pct"] = f'{(l2["parts"] - len(negatives)) / l2["parts"] * 100:.2f}'

    # Dated Phase 7 baseline (doc cross-reference, not re-measured).
    phase7 = (ROOT / "docs" / "evidence" / "2026-11-18-phase7-close.md").read_text(encoding="utf-8")
    match = re.search(r"exact mode: (\d+)/([\d,]+)", phase7)
    if match is None:
        raise SystemExit("Phase 7 close note no longer states the exact-mode figure")
    expected["phase7_exact"] = f"{match.group(1)}/{match.group(2).replace(',', '')}"
    match = re.search(r"\*\*(\d+)/(\d+)\*\* closed shells", phase7)
    if match is None:
        raise SystemExit("Phase 7 close note no longer states the closed-shell figure")
    expected["phase7_closed"] = f"{match.group(1)}/{match.group(2)}"

    return expected


def normalize(kind: str, text: str) -> str | None:
    if kind == "pair":
        numbers = re.findall(r"\d[\d,.]*", text)
        if len(numbers) != 2:
            return None
        return "/".join(number.replace(",", "").replace(".", "") for number in numbers)
    if kind == "pct":
        match = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        return None if match is None else f"{float(match.group(1)):.2f}"
    if kind == "int":
        match = re.search(r"\d+", text)
        return None if match is None else str(int(match.group(0)))
    if kind == "float6":
        match = re.search(r"\d+\.\d+", text)
        return None if match is None else f"{float(match.group(0)):.6f}"
    raise ValueError(f"unknown kind {kind}")


def collect() -> list[dict[str, str]]:
    expected = derive_expected()
    rows: list[dict[str, str]] = []
    for claim in CLAIMS:
        want = expected[claim.expected_key]
        for artifact in claim.artifacts:
            text = (ROOT / artifact).read_text(encoding="utf-8")
            for match in re.finditer(claim.pattern, text, flags=re.IGNORECASE | re.MULTILINE):
                raw = match.group("v") if "v" in match.groupdict() and match.group("v") else match.group(0)
                got = normalize(claim.kind, raw)
                verdict = "match" if got == want else "mismatch"
                rows.append({
                    "check_id": claim.check_id,
                    "family": claim.family,
                    "claim": claim.claim,
                    "artifact_path": artifact,
                    "artifact_line": str(text.count("\n", 0, match.start()) + 1),
                    "artifact_match": " ".join(match.group(0).split()),
                    "observed": got or raw.strip(),
                    "expected": want,
                    "verdict": verdict,
                    "documented_verdict": claim.documented_verdict,
                    "source": claim.source,
                    "source_kind": claim.source_kind,
                    "detail": claim.detail,
                })
    rows.sort(key=lambda row: (row["check_id"], row["artifact_path"], int(row["artifact_line"])))
    return rows


def write_csv(rows: list[dict[str, str]], path: Path) -> None:
    fields = list(rows[0]) if rows else []
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="fail when a verdict differs from the documented verdict")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    rows = collect()
    write_csv(rows, args.out)
    matches = sum(row["verdict"] == "match" for row in rows)
    mismatches = [row for row in rows if row["verdict"] != "match"]
    print(f"{len(rows)} occurrences, {matches} match, {len(mismatches)} mismatch -> {args.out}")
    for row in mismatches:
        print(f"  {row['check_id']}: {row['artifact_path']}:{row['artifact_line']} "
              f"shows {row['observed']}, source says {row['expected']}")

    if not args.check:
        return 0
    missing = sorted({claim.check_id for claim in CLAIMS} - {row["check_id"] for row in rows})
    unexpected = [row for row in rows if row["verdict"] != row["documented_verdict"]]
    if missing:
        print(f"FAIL claims with no artifact occurrence: {', '.join(missing)}")
    for row in unexpected:
        print(f"FAIL {row['check_id']} at {row['artifact_path']}:{row['artifact_line']}: "
              f"{row['verdict']} (documented {row['documented_verdict']})")
    return 1 if missing or unexpected else 0


if __name__ == "__main__":
    raise SystemExit(main())
