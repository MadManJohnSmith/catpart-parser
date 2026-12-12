#!/usr/bin/env python3
"""Independent recount of the dyn-180 (dyn-133 doc scoreboards) artifacts.

dyn-180 audited the three documents changed by dyn-133 -- ``README.md``,
``README.es.md`` and ``docs/exact-step-progress.md`` -- and emitted
``docs/evidence/2026-12-12-dyn-180-dyn133-recount.md`` plus
``docs/evidence/data/dyn-180-dyn133-recount-checks.csv`` (105 occurrences,
103 match, 2 mismatch). This script re-audits those artifacts as emitted:

* the artifacts and the dyn-180 checks CSV are read from the dyn-180 branch
  (``origin/fleet/dyn-180-dyn133-recount`` by default, or the merge commit
  once PR #258 lands). Nothing is written to them;
* every dyn-180 row is checked against the artifact line it names, its
  observed value is re-parsed, and its expected value is re-derived here
  from the committed sources (dyn-125 CSVs, the pinned 9a461f fitness
  report, wave-6 CSVs, dyn-129 census/reference-plane CSVs, dyn-81 CSV and
  the Phase 7 note);
* the headline scoreboards are scanned again with this script's own
  patterns, and their occurrence counts are compared with the dyn-180 CSV;
* the two mismatches are required to be the stale ``132`` ceiling count,
  and the current ``main`` correction to ``101`` (commit 152cdcb) is
  checked against ``splits.dev.l2.fail`` of the pinned run.

No corpus payload is read (the held-out split is only read as a count in
the committed fitness report), and held-out v2 is never touched.

Exit code is 1 when any audit check fails.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN180_REF = "origin/fleet/dyn-180-dyn133-recount"
DYN180_CSV = "docs/evidence/data/dyn-180-dyn133-recount-checks.csv"
ARTIFACTS = ("README.md", "README.es.md", "docs/exact-step-progress.md")
REPORT = ROOT / "fitness" / "reports" / "20261212T020324Z-9a461f.json"
OUT = DATA / "dyn-202-dyn180-recount-checks.csv"
FIELDS = ("check_id", "scope", "artifact", "artifact_line", "observed",
          "expected", "verdict", "dyn180_verdict", "audit_verdict", "source",
          "detail")


def git_show(ref: str, path: str) -> str:
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    return result.stdout


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def derive_expected() -> dict[str, str]:
    """Re-derive every expected value from the committed sources."""
    exp: dict[str, str] = {}

    summary = {row["row"]: row for row in read_csv(DATA / "dyn-125-dev-summary.csv")}
    all_dev = summary["all_dev_parts"]
    parts = read_csv(DATA / "dyn-125-dev-parts.csv")
    exact = [row for row in parts if row["status"] == "exact_ok"]
    exp["dyn125_exact_pair"] = f'{int(all_dev["exact_ok"])}/{int(all_dev["denominator"])}'
    exp["dyn125_pct"] = f'{float(all_dev["pct"]):.2f}'
    exp["dyn125_wave5"] = str(int(all_dev["wave5_exact_ok"]))
    exp["dyn125_wave5_pct"] = f'{float(all_dev["wave5_pct"]):.2f}'
    exp["dyn125_max_tol"] = f'{max(float(row["volume_tol_rel"]) for row in exact):.6f}'
    exp["dyn125_n_rel"] = str(sum(float(row["rel_volume_err"]) > 1e-4 for row in exact))
    exp["dyn125_n_tol"] = str(sum(float(row["volume_tol_rel"]) > 0.1 for row in exact))

    dyn81 = read_csv(DATA / "dyn81-record-set-exact-summary.csv")
    candidates = [row for row in dyn81 if row["cohort_role"] == "dyn76-record-sets"]
    controls = [row for row in dyn81 if "control" in row["cohort_role"]]
    exp["dyn81_candidates"] = (
        f'{sum(int(row["exact_ok"]) for row in candidates)}/'
        f'{sum(int(row["rows"]) for row in candidates)}'
    )
    exp["dyn81_controls"] = str(sum(int(row["exact_ok"]) for row in controls))
    exp["dyn81_faces"] = str(sum(int(row["face_count"]) for row in dyn81))
    exp["dyn81_rows"] = str(sum(int(row["rows"]) for row in dyn81))

    wave6 = {(row["section"], row["key"]): int(row["wave6_count"])
             for row in read_csv(DATA / "issue83-wave6-summary.csv")}
    steps = wave6[("verdict", "steps_evaluated")]
    strict = wave6[("verdict", "steps_over_50_strict")]
    halfcyl = wave6[("verdict", "steps_over_50_halfcyl")]
    matched = wave6[("faces", "matched_halfcyl")]
    oracle = wave6[("faces", "oracle_total")]
    per_step = read_csv(DATA / "issue83-wave6-per-step.csv")
    if strict or halfcyl:
        raise SystemExit(f"wave-6 summary no longer reports 0/{steps}: {strict}, {halfcyl}")
    if len(per_step) != steps or sum(int(row["faces_matched_halfcyl"]) for row in per_step) != matched:
        raise SystemExit("wave-6 per-step CSV does not reconcile with the summary")
    exp["wave6_zero"] = f"{strict}/{steps}"
    exp["wave6_halfcyl_pair"] = f"{matched}/{oracle}"
    exp["wave6_halfcyl_pct"] = f"{matched / oracle * 100:.2f}"

    report = read_json(REPORT)
    l2 = report["splits"]["dev"]["l2"]
    held = report["splits"]["held-out"]["l2"]
    exp["l2_pass_pair"] = f'{l2["pass"]}/{l2["parts"]}'
    exp["l2_pct"] = f'{l2["pass"] / l2["parts"] * 100:.2f}'
    exp["l2_heldout"] = f'{held["pass"]}/{held["parts"]}'
    exp["l2_all_row"] = f'{l2["parts"]}/{l2["pass"]}'
    exp["l2_all_row_fail"] = str(l2["fail"])
    exp["l2_fail"] = str(l2["fail"])
    exp["dyn129_fail"] = str(l2["fail"])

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
    if len(reference_failures) != len(reference):
        raise SystemExit("dyn-129 census does not list every reference-plane-only part as an L2 failure")
    if len(negatives) != len(reference) + len(stub_failures):
        raise SystemExit("dyn-129 negatives do not reconcile (44 + 4)")
    exp["dyn129_refplane"] = str(len(reference))
    exp["dyn129_stubs"] = str(len(stub_failures))
    exp["dyn129_negatives"] = str(len(negatives))
    exp["dyn129_ceiling_pair"] = f'{l2["parts"] - len(negatives)}/{l2["parts"]}'
    exp["dyn129_ceiling_pct"] = f'{(l2["parts"] - len(negatives)) / l2["parts"] * 100:.2f}'

    phase7 = (ROOT / "docs" / "evidence" / "2026-11-18-phase7-close.md").read_text(encoding="utf-8")
    match = re.search(r"exact mode: (\d+)/([\d,]+)", phase7)
    if match is None:
        raise SystemExit("Phase 7 note no longer states the exact-mode figure")
    exp["phase7_exact"] = f"{match.group(1)}/{match.group(2).replace(',', '')}"
    match = re.search(r"\*\*(\d+)/(\d+)\*\* closed shells", phase7)
    if match is None:
        raise SystemExit("Phase 7 note no longer states the closed-shell figure")
    exp["phase7_closed"] = f"{match.group(1)}/{match.group(2)}"
    return exp


# How each dyn-180 check_id's artifact_match is reduced to a comparable value.
KINDS = {
    "dyn125_exact_pair": "pair", "dyn125_pct": "pct", "dyn125_wave5": "int",
    "dyn125_wave5_pct": "pct", "dyn125_max_tol": "float6", "dyn125_n_rel": "int",
    "dyn125_n_tol": "int", "dyn81_candidates": "pair", "dyn81_controls": "int",
    "dyn81_faces": "int", "dyn81_rows": "int", "wave6_zero": "pair",
    "wave6_halfcyl_pair": "pair", "wave6_halfcyl_pct": "pct",
    "l2_pass_pair": "pair", "l2_pct": "pct", "l2_heldout": "pair",
    "l2_all_row": "pair", "l2_all_row_fail": "int", "dyn129_fail": "int",
    "dyn129_refplane": "int", "dyn129_stubs": "int", "dyn129_negatives": "int",
    "dyn129_ceiling_pair": "pair", "dyn129_ceiling_pct": "pct",
    "phase7_exact": "pair", "phase7_closed": "pair",
}

# artifact_match strings whose meaningful integer is the last number, not
# the first ("wave 5 was 502", the "All" table row ending in 101).
INT_TAKES_LAST = {"dyn125_wave5", "l2_all_row_fail"}

# Headline scoreboards, rescanned with this script's own patterns. Each entry
# is (scan_id, pattern, dyn-180 check_id, expected value).
SCANS = (
    ("exact_scoreboard", r"530\s*(?:exact(?:as)?\s*(?:of|de)\s*|/\s*)1,381",
     "dyn125_exact_pair", "530/1381"),
    ("l2_scoreboard", r"1,280/1,381", "l2_pass_pair", "1280/1381"),
    ("wave6_steps", r"(?P<v>0/9)", "wave6_zero", "0/9"),
    ("wave6_faces", r"14[,.]098/442[,.]668", "wave6_halfcyl_pair", "14098/442668"),
    ("ceiling", r"1,333/1,381", "dyn129_ceiling_pair", "1333/1381"),
)


def normalize(kind: str, text: str, last: bool = False) -> str | None:
    if kind == "pair":
        numbers = re.findall(r"\d[\d,.]*", text)
        if len(numbers) != 2:
            return None
        return "/".join(number.replace(",", "").replace(".", "") for number in numbers)
    if kind == "pct":
        match = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        return None if match is None else f"{float(match.group(1)):.2f}"
    if kind == "int":
        numbers = re.findall(r"\d+", text)
        if not numbers:
            return None
        return str(int(numbers[-1] if last else numbers[0]))
    if kind == "float6":
        match = re.search(r"\d+\.\d+", text)
        return None if match is None else f"{float(match.group(0)):.6f}"
    raise ValueError(f"unknown kind {kind}")


def flat(text: str) -> str:
    return " ".join(text.split())


def line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def audit_rows(artifact_text: dict[str, str], dyn180_rows: list[dict[str, str]],
               expected: dict[str, str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for source_row in dyn180_rows:
        check_id = source_row["check_id"]
        path = source_row["artifact_path"]
        claimed_line = int(source_row["artifact_line"])
        text = artifact_text[path]
        snippet = re.compile(r"\s+".join(re.escape(word) for word in flat(source_row["artifact_match"]).split()))
        starts = [line_at(text, match.start()) for match in snippet.finditer(text)]
        located = claimed_line in starts
        observed = normalize(KINDS[check_id], source_row["artifact_match"],
                             last=check_id in INT_TAKES_LAST)
        want = expected[check_id]
        verdict = "match" if observed == want else "mismatch"
        agrees = verdict == source_row["verdict"]
        detail = ""
        if not located:
            detail = f"artifact_match not found starting at the named line (starts: {starts})" if starts \
                else "artifact_match not found in the artifact"
        elif not agrees:
            detail = f"recount verdict {verdict} disagrees with dyn-180 {source_row['verdict']}"
        rows.append({
            "check_id": check_id,
            "scope": "dyn180-row",
            "artifact": f"{path}:{claimed_line}",
            "artifact_line": str(claimed_line),
            "observed": observed or source_row["artifact_match"],
            "expected": want,
            "verdict": verdict,
            "dyn180_verdict": source_row["verdict"],
            "audit_verdict": "ok" if located and agrees else "fail",
            "source": source_row["source"],
            "detail": detail,
        })
    return rows


def audit_scans(artifact_text: dict[str, str], dyn180_rows: list[dict[str, str]],
                expected: dict[str, str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for scan_id, pattern, check_id, want in SCANS:
        csv_count = sum(row["check_id"] == check_id for row in dyn180_rows)
        found = 0
        for path in ARTIFACTS:
            text = artifact_text[path]
            for match in re.finditer(pattern, text, flags=re.MULTILINE):
                found += 1
                got = normalize(KINDS[check_id], match.group(0))
                rows.append({
                    "check_id": f"scan:{scan_id}",
                    "scope": "independent-scan",
                    "artifact": f"{path}:{line_at(text, match.start())}",
                    "artifact_line": str(line_at(text, match.start())),
                    "observed": got or flat(match.group(0)),
                    "expected": want,
                    "verdict": "match" if got == want else "mismatch",
                    "dyn180_verdict": "",
                    "audit_verdict": "ok" if got == want else "fail",
                    "source": f"dyn-180 CSV rows for {check_id}",
                    "detail": "",
                })
        rows.append({
            "check_id": f"scan:{scan_id}",
            "scope": "scan-count",
            "artifact": "3 artifacts",
            "artifact_line": "",
            "observed": str(found),
            "expected": str(csv_count),
            "verdict": "match" if found == csv_count else "mismatch",
            "dyn180_verdict": "",
            "audit_verdict": "ok" if found == csv_count else "fail",
            "source": f"dyn-180 CSV rows for {check_id}",
            "detail": f"expected value {expected[check_id]}; scan found {found}, CSV has {csv_count}",
        })
    return rows


def audit_main_correction(expected: dict[str, str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    patterns = {
        "README.md": r"(?P<v>\d+)\s+failing Dev parts",
        "README.es.md": r"(?P<v>\d+)\s+piezas Dev que fallan",
    }
    for path, pattern in patterns.items():
        text = (ROOT / path).read_text(encoding="utf-8")
        matches = list(re.finditer(pattern, text))
        if len(matches) != 1:
            rows.append({
                "check_id": "main:failing-parts", "scope": "main-correction",
                "artifact": path, "artifact_line": "",
                "observed": f"{len(matches)} occurrences", "expected": "1",
                "verdict": "mismatch", "dyn180_verdict": "", "audit_verdict": "fail",
                "source": "9a461f splits.dev.l2.fail",
                "detail": "the corrected paragraph should appear exactly once",
            })
            continue
        match = matches[0]
        observed = match.group("v")
        rows.append({
            "check_id": "main:failing-parts", "scope": "main-correction",
            "artifact": f"{path}:{line_at(text, match.start())}",
            "artifact_line": str(line_at(text, match.start())),
            "observed": observed, "expected": expected["l2_fail"],
            "verdict": "match" if observed == expected["l2_fail"] else "mismatch",
            "dyn180_verdict": "",
            "audit_verdict": "ok" if observed == expected["l2_fail"] else "fail",
            "source": "9a461f splits.dev.l2.fail (152cdcb corrected 132 -> 101)",
            "detail": "",
        })
    return rows


def write_csv(rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default=DYN180_REF,
                        help="git ref holding the dyn-180 artifacts as emitted")
    parser.add_argument("--check", action="store_true",
                        help="fail when the recount disagrees with dyn-180")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    expected = derive_expected()
    artifact_text = {path: git_show(args.ref, path) for path in ARTIFACTS}
    dyn180_rows = list(csv.DictReader(io.StringIO(git_show(args.ref, DYN180_CSV))))

    rows = (audit_rows(artifact_text, dyn180_rows, expected)
            + audit_scans(artifact_text, dyn180_rows, expected)
            + audit_main_correction(expected))
    write_csv(rows, args.out)

    row_checks = [row for row in rows if row["scope"] == "dyn180-row"]
    matches = sum(row["verdict"] == "match" for row in row_checks)
    mismatches = [row for row in row_checks if row["verdict"] != "match"]
    print(f"dyn-180 rows: {len(row_checks)} occurrences, {matches} match, "
          f"{len(mismatches)} mismatch -> {args.out}")
    for row in mismatches:
        print(f"  {row['check_id']}: {row['artifact']} shows {row['observed']}, "
              f"source says {row['expected']}")
    print(f"total checks: {len(rows)}, failed: {sum(row['audit_verdict'] != 'ok' for row in rows)}")

    if not args.check:
        return 0
    failures = [row for row in rows if row["audit_verdict"] != "ok"]
    if (len(row_checks), matches, len(mismatches)) != (105, 103, 2):
        print(f"FAIL expected 105 rows = 103 match + 2 mismatch, got "
              f"{len(row_checks)} = {matches} + {len(mismatches)}")
        failures.append({"check_id": "totals"})
    expected_mismatch = {("dyn129_fail", "README.md:195"), ("dyn129_fail", "README.es.md:204")}
    if {(row["check_id"], row["artifact"]) for row in mismatches} != expected_mismatch:
        print("FAIL the two mismatches are not the stale 132 ceiling count")
        failures.append({"check_id": "mismatch-identity"})
    for row in failures:
        print(f"FAIL {row['check_id']}: {row.get('artifact', '')} "
              f"{row.get('observed', '')} != {row.get('expected', '')} "
              f"{row.get('detail', '')}".rstrip())
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
