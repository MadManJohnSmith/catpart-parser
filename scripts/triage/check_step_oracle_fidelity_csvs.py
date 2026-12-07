#!/usr/bin/env python3
"""Mechanical CSV/prose check for ``step_oracle_fidelity.py`` output (cp-10b).

The fidelity matcher writes two CSVs per run (``--out-csv`` and
``--unmatched-csv``) and a note's prose then quotes figures from them.
This checker enforces, without trusting the note author:

1. **Composability** -- both CSVs parse under ``csv.reader`` at the exact
   header of ``step_oracle_fidelity.py`` (``OUT_HEADER`` /
   ``UNMATCHED_HEADER``, imported here, never duplicated), every row has
   the header's field count, and no field carries stray whitespace.
2. **Exact integer arithmetic** -- per STEP row
   ``matched_strict_tight <= matched_strict_1to1 <= matched_halfcyl_equiv``,
   ``matched_halfcyl_equiv <= n_oracle_faces``, solid-completion counts
   within the paired solids, and every percentage re-derived from its
   numerator/denominator (``pct_faces_strict == 100 * matched_strict_1to1 /
   n_oracle_faces``, etc.).
3. **Issue #83 verdict** -- each row's ``issue83_step_*`` column is
   ``int(pct > 50.0)`` (exactly ``50.0%`` does NOT pass) and the TOTAL
   row's verdict is ``count(pct > 50.0) >= 5`` over the STEP rows.
4. **Global totals** -- every summable TOTAL column equals the sum of the
   STEP rows, and the TOTAL percentages are re-derived from the totals
   (not averaged).
5. **Unmatched causes** -- each unmatched row carries one of the six
   reason codes, and per STEP the number of unmatched rows equals
   ``n_oracle_faces - matched_halfcyl_equiv`` (every oracle face is either
   credited or explained).
6. **Note prose (``--note``)** -- every percentage cited in the note and
   every integer (``>= 10``) cited on a line about STEP/faces/solids/
   matches must round to a value present in the CSVs. Dates, issue
   numbers (``#83``), degrees (``180°``), exponents (``1e-6``) and small
   enumerators are skipped by the documented pattern below.

``--selftest`` builds a valid 9-STEP fixture from
``step_oracle_fidelity``'s own row formatters, then corrupts it on purpose
(width shift, inconsistent unmatched sum, a wrong #83 verdict at exactly
``50.0%`` and at ``4/9``, an orphan note figure) and requires each
corruption to be caught.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import step_oracle_fidelity as sof  # noqa: E402

OUT_HEADER = sof.OUT_HEADER
UNMATCHED_HEADER = sof.UNMATCHED_HEADER

UNMATCHED_REASONS = (
    "missing_solid_export",
    "unsupported_surface_type",
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)

INT_COLUMNS = (
    "n_oracle_solids", "n_exported_solids", "n_solids_paired",
    "n_solids_complete_strict", "n_solids_complete_equiv", "n_oracle_faces",
    "n_exported_faces", "matched_strict_tight", "matched_strict_1to1",
    "matched_halfcyl_equiv", "issue83_step_strict", "issue83_step_halfcyl",
)
PCT_COLUMNS = (
    "pct_faces_strict", "pct_faces_halfcyl",
    "pct_solids_complete_strict", "pct_solids_complete_equiv",
)
OPT_FLOAT_COLUMNS = ("oracle_volume", "exported_volume", "volume_rel_error")
NUMERIC_COLUMNS = INT_COLUMNS + PCT_COLUMNS + OPT_FLOAT_COLUMNS
SUM_INT_COLUMNS = (
    "n_oracle_solids", "n_exported_solids", "n_solids_paired",
    "n_solids_complete_strict", "n_solids_complete_equiv", "n_oracle_faces",
    "n_exported_faces", "matched_strict_tight", "matched_strict_1to1",
    "matched_halfcyl_equiv",
)
ISSUE83_THRESHOLD = 50.0
ISSUE83_NEED = 5

# --- note prose scanning ---------------------------------------------------
# A claim is a number (optionally a percentage) with word/dot boundaries on
# both sides. The look-behind kills ``#83`` (issue id), ``TR-1700`` and the
# ``-6`` of ``1e-6``; the look-ahead kills ``180°`` and ``1e6``.
_CLAIM_RE = re.compile(r"(?<![\w.\-#])(\d+(?:\.\d+)?)(%?)(?![\w.°])")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_COUNT_KEYWORDS = (
    "step", "cara", "face", "solid", "sólido", "solido", "par", "pair",
    "fila", "row", "emparej", "matched", "unmatched", "sin pareja",
)


# ---------------------------------------------------------------------------
# CSV loading
# ---------------------------------------------------------------------------

def _load_csv(path: Path, header: list[str]) -> tuple[list[list[str]], list[str]]:
    failures: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:  # pragma: no cover - selftest writes real files
        return [], [f"{path.name}: cannot read ({exc})"]
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return [], [f"{path.name}: empty"]
    if rows[0] != header:
        missing = [c for c in header if c not in rows[0]]
        extra = [c for c in rows[0] if c not in header]
        failures.append(
            f"{path.name}: header differs from step_oracle_fidelity "
            f"(missing={missing}, extra={extra})")
    width = len(header)
    for i, row in enumerate(rows):
        if len(row) != width:
            failures.append(
                f"{path.name}: row {i} has {len(row)} fields, expected {width}")
        for field in row:
            if field != field.strip():
                failures.append(
                    f"{path.name}: row {i} field has stray whitespace")
                break
    return rows, failures


def _parse_row(path: Path, row: list[str], idx: dict[str, int],
               failures: list[str], lineno: int) -> dict | None:
    rec: dict = {"step_file": row[idx["step_file"]]}
    ok = True
    for col in INT_COLUMNS:
        raw = row[idx[col]]
        try:
            rec[col] = int(raw)
        except ValueError:
            failures.append(
                f"{path.name}: row {lineno} column {col}={raw!r} is not an integer")
            ok = False
    for col in PCT_COLUMNS:
        raw = row[idx[col]]
        try:
            rec[col] = float(raw)
        except ValueError:
            failures.append(
                f"{path.name}: row {lineno} column {col}={raw!r} is not a number")
            ok = False
    for col in OPT_FLOAT_COLUMNS:
        raw = row[idx[col]]
        if raw == "":
            rec[col] = None
            continue
        try:
            rec[col] = float(raw)
        except ValueError:
            failures.append(
                f"{path.name}: row {lineno} column {col}={raw!r} is not a number")
            ok = False
    return rec if ok else None


def load_fidelity(path: Path) -> tuple[list[dict], dict | None, list[str]]:
    """Parse a fidelity CSV into STEP records plus the TOTAL record."""
    rows, failures = _load_csv(path, OUT_HEADER)
    if not rows or rows[0] != OUT_HEADER:
        return [], None, failures
    idx = {name: i for i, name in enumerate(OUT_HEADER)}
    body = rows[1:]
    if not body:
        return [], None, failures + [f"{path.name}: no data rows"]
    total_row, step_rows = body[-1], body[:-1]
    if total_row[idx["step_file"]] != "TOTAL":
        failures.append(f"{path.name}: last row is not the TOTAL row")
    if any(r[idx["step_file"]] == "TOTAL" for r in step_rows):
        failures.append(f"{path.name}: TOTAL row appears before the end")
    steps: list[dict] = []
    seen: set[str] = set()
    for lineno, row in enumerate(step_rows, start=2):
        rec = _parse_row(path, row, idx, failures, lineno)
        if rec is None:
            continue
        if rec["step_file"] in seen:
            failures.append(
                f"{path.name}: duplicate STEP row {rec['step_file']!r}")
        seen.add(rec["step_file"])
        steps.append(rec)
    total = _parse_row(path, total_row, idx, failures, len(body) + 1)
    return steps, total, failures


# ---------------------------------------------------------------------------
# Fidelity arithmetic
# ---------------------------------------------------------------------------

def _close(a: float, b: float) -> bool:
    # CSV floats are written with .9g, hence the relative tolerance.
    return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)


def _check_pct(where: str, col: str, num: int, den: int, rec: dict,
               failures: list[str]) -> None:
    expected = 100.0 * num / den if den else 0.0
    if not _close(rec[col], expected):
        failures.append(
            f"{where}: {col}={rec[col]:g} != 100*{num}/{den}={expected:.6f}")


def _check_step_row(path: Path, r: dict, failures: list[str]) -> None:
    where = f"{path.name}: {r['step_file']}"
    if not r["step_file"]:
        failures.append(f"{where}: empty step_file")
    if r["matched_strict_tight"] > r["matched_strict_1to1"]:
        failures.append(f"{where}: matched_strict_tight > matched_strict_1to1")
    if r["matched_strict_1to1"] > r["matched_halfcyl_equiv"]:
        failures.append(f"{where}: matched_strict_1to1 > matched_halfcyl_equiv")
    for col in ("matched_strict_1to1", "matched_halfcyl_equiv"):
        if r[col] > r["n_oracle_faces"]:
            failures.append(f"{where}: {col} > n_oracle_faces")
    if r["n_solids_paired"] > min(r["n_oracle_solids"],
                                 r["n_exported_solids"]):
        failures.append(f"{where}: n_solids_paired > min(oracle, exported)")
    for col in ("n_solids_complete_strict", "n_solids_complete_equiv"):
        if r[col] > r["n_solids_paired"]:
            failures.append(f"{where}: {col} > n_solids_paired")
    if r["n_solids_complete_strict"] > r["n_solids_complete_equiv"]:
        failures.append(
            f"{where}: n_solids_complete_strict > n_solids_complete_equiv")
    _check_pct(where, "pct_faces_strict", r["matched_strict_1to1"],
               r["n_oracle_faces"], r, failures)
    _check_pct(where, "pct_faces_halfcyl", r["matched_halfcyl_equiv"],
               r["n_oracle_faces"], r, failures)
    _check_pct(where, "pct_solids_complete_strict",
               r["n_solids_complete_strict"], r["n_oracle_solids"], r, failures)
    _check_pct(where, "pct_solids_complete_equiv",
               r["n_solids_complete_equiv"], r["n_oracle_solids"], r, failures)
    for col, pct in (("issue83_step_strict", "pct_faces_strict"),
                     ("issue83_step_halfcyl", "pct_faces_halfcyl")):
        if r[col] not in (0, 1):
            failures.append(f"{where}: {col} must be 0 or 1, got {r[col]}")
        expected = int(r[pct] > ISSUE83_THRESHOLD)
        if r[col] != expected:
            failures.append(
                f"{where}: {col}={r[col]} but int({pct}={r[pct]:g} > "
                f"{ISSUE83_THRESHOLD})={expected}")


def _check_total_row(path: Path, steps: list[dict], tot: dict,
                     failures: list[str]) -> None:
    where = f"{path.name}: TOTAL"
    for col in SUM_INT_COLUMNS:
        expected = sum(r[col] for r in steps)
        if tot[col] != expected:
            failures.append(f"{where}: {col}={tot[col]} != sum(STEP)={expected}")
    _check_pct(where, "pct_faces_strict", tot["matched_strict_1to1"],
               tot["n_oracle_faces"], tot, failures)
    _check_pct(where, "pct_faces_halfcyl", tot["matched_halfcyl_equiv"],
               tot["n_oracle_faces"], tot, failures)
    _check_pct(where, "pct_solids_complete_strict",
               tot["n_solids_complete_strict"], tot["n_oracle_solids"],
               tot, failures)
    _check_pct(where, "pct_solids_complete_equiv",
               tot["n_solids_complete_equiv"], tot["n_oracle_solids"],
               tot, failures)
    for col, pct in (("issue83_step_strict", "pct_faces_strict"),
                     ("issue83_step_halfcyl", "pct_faces_halfcyl")):
        pcts = [r[pct] for r in steps]
        passing = sum(1 for p in pcts if p > ISSUE83_THRESHOLD)
        verdict = int(sof.issue_83_verdict(pcts, ISSUE83_THRESHOLD,
                                          ISSUE83_NEED))
        if tot[col] != verdict:
            failures.append(
                f"{where}: {col}={tot[col]} but {passing}/{len(pcts)} STEP "
                f"> {ISSUE83_THRESHOLD} -> verdict {verdict} "
                f"(need {ISSUE83_NEED}; exactly {ISSUE83_THRESHOLD} does not count)")


def check_fidelity_csv(path: Path) -> list[str]:
    steps, total, failures = load_fidelity(path)
    for r in steps:
        _check_step_row(path, r, failures)
    if total is not None:
        _check_total_row(path, steps, total, failures)
    return failures


# ---------------------------------------------------------------------------
# Unmatched CSV
# ---------------------------------------------------------------------------

def load_unmatched(path: Path) -> tuple[list[dict], list[str]]:
    rows, failures = _load_csv(path, UNMATCHED_HEADER)
    if not rows or rows[0] != UNMATCHED_HEADER:
        return [], failures
    idx = {name: i for i, name in enumerate(UNMATCHED_HEADER)}
    out: list[dict] = []
    for lineno, row in enumerate(rows[1:], start=2):
        if len(row) != len(UNMATCHED_HEADER):
            continue
        rec = {
            "step_file": row[idx["step_file"]],
            "solid_eid": row[idx["solid_eid"]],
            "face_index": row[idx["face_index"]],
            "entity": row[idx["entity"]],
            "unmatched_reason": row[idx["unmatched_reason"]],
        }
        if not rec["step_file"]:
            failures.append(f"{path.name}: row {lineno} empty step_file")
        if rec["unmatched_reason"] not in UNMATCHED_REASONS:
            failures.append(
                f"{path.name}: row {lineno} unknown unmatched_reason "
                f"{rec['unmatched_reason']!r}")
        try:
            int(rec["face_index"])
        except ValueError:
            failures.append(
                f"{path.name}: row {lineno} face_index={rec['face_index']!r} "
                "is not an integer")
        if rec["solid_eid"]:
            try:
                int(rec["solid_eid"])
            except ValueError:
                failures.append(
                    f"{path.name}: row {lineno} solid_eid={rec['solid_eid']!r} "
                    "is not an integer")
        if not rec["entity"]:
            failures.append(f"{path.name}: row {lineno} empty entity")
        out.append(rec)
    return out, failures


def check_unmatched_csv(path: Path, fidelity_steps: list[dict] | None = None,
                        fidelity_total: dict | None = None) -> list[str]:
    rows, failures = load_unmatched(path)
    if fidelity_steps is None:
        return failures
    counts = Counter(r["step_file"] for r in rows)
    by_step = {r["step_file"]: r for r in fidelity_steps}
    for step, rec in by_step.items():
        expected = rec["n_oracle_faces"] - rec["matched_halfcyl_equiv"]
        got = counts.get(step, 0)
        if got != expected:
            failures.append(
                f"{path.name}: {step} has {got} unmatched rows but "
                f"n_oracle_faces - matched_halfcyl_equiv = "
                f"{rec['n_oracle_faces']} - {rec['matched_halfcyl_equiv']} "
                f"= {expected}")
    for step in counts:
        if step not in by_step:
            failures.append(
                f"{path.name}: unmatched rows for unknown STEP {step!r}")
    if fidelity_total is not None:
        expected = (fidelity_total["n_oracle_faces"]
                    - fidelity_total["matched_halfcyl_equiv"])
        if len(rows) != expected:
            failures.append(
                f"{path.name}: {len(rows)} unmatched rows but TOTAL "
                f"n_oracle_faces - matched_halfcyl_equiv = {expected}")
    return failures


# ---------------------------------------------------------------------------
# Note prose vs CSV
# ---------------------------------------------------------------------------

def _normalize_note(text: str) -> str:
    text = _ISO_DATE_RE.sub(" ", text)
    # thousands separators first (20,669 -> 20669), then decimal commas in
    # percentages (76,1% -> 76.1%).
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<=\d),(?=\d+%)", ".", text)
    return text


def _supported_values(steps: list[dict], total: dict | None,
                      unmatched: list[dict]) -> tuple[set[float], set[float]]:
    counts: set[float] = set()
    pcts: set[float] = set()
    for rec in steps + ([total] if total is not None else []):
        for col in NUMERIC_COLUMNS:
            value = rec.get(col)
            if value is None:
                continue
            if col in PCT_COLUMNS:
                pcts.add(float(value))
            else:
                counts.add(float(value))
    reason_counts = Counter(r["unmatched_reason"] for r in unmatched)
    step_counts = Counter(r["step_file"] for r in unmatched)
    counts.update(float(n) for n in reason_counts.values())
    counts.update(float(n) for n in step_counts.values())
    counts.add(float(len(unmatched)))
    return counts, pcts


def check_note(path: Path, steps: list[dict], total: dict | None,
               unmatched: list[dict]) -> list[str]:
    failures: list[str] = []
    counts, pcts = _supported_values(steps, total, unmatched)
    for lineno, line in enumerate(_normalize_note(
            path.read_text(encoding="utf-8")).splitlines(), start=1):
        has_keyword = any(k in line.lower() for k in _COUNT_KEYWORDS)
        for m in _CLAIM_RE.finditer(line):
            token, pct = m.group(1), m.group(2) == "%"
            decimals = len(token.split(".")[1]) if "." in token else 0
            value = float(token)
            if pct:
                tol = 0.5 * 10 ** (-decimals) + 1e-9
                if not any(abs(v - value) <= tol for v in pcts):
                    failures.append(
                        f"{path.name}:{lineno}: unsupported percentage "
                        f"{token}% (no CSV percentage rounds to it)")
            elif decimals == 0 and value >= 10 and has_keyword:
                if value not in counts:
                    failures.append(
                        f"{path.name}:{lineno}: unsupported count {token} "
                        "(no CSV count equals it)")
    return failures


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------

def _fixture(passing: int, pct: float) -> tuple[list, list[list]]:
    """Nine STEP results, ``passing`` of them at ``pct`` faces, rest at 0."""
    results = []
    unmatched: list[list] = []
    for i in range(9):
        strict = int(round(pct * 10 / 100)) if i < passing else 0
        r = sof.StepResult(
            step_file=f"STEP-{i}", frame="w9_scale_1", join_scale="1",
            n_oracle_solids=2, n_exported_solids=2, n_solids_paired=2,
            n_solids_complete_strict=1, n_solids_complete_equiv=1,
            n_oracle_faces=10, n_exported_faces=12,
            matched_strict_tight=strict, matched_strict_1to1=strict,
            matched_halfcyl_equiv=strict)
        results.append(r)
        for fi in range(10 - strict):
            unmatched.append([f"STEP-{i}", "Prod", 1, fi, "PLANE",
                              "angle_mismatch", "synthetic"])
    return results, unmatched


def _write_fixture(directory: Path, name: str, results: list,
                   unmatched: list[list]) -> tuple[Path, Path]:
    out = directory / f"{name}-fidelity.csv"
    unm = directory / f"{name}-unmatched.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(sof.OUT_HEADER)
        for r in results:
            w.writerow(sof.result_row(r))
        w.writerow(sof.total_row(results))
    with unm.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(sof.UNMATCHED_HEADER)
        w.writerows(unmatched)
    return out, unm


def _rewrite(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)


def _read(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))


def run_selftest() -> list[str]:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)

        # --- positive fixture: 5/9 STEP at 60% > 50% -> Issue #83 passes ---
        results, unmatched = _fixture(passing=5, pct=60.0)
        out, unm = _write_fixture(tmpdir, "valid", results, unmatched)
        steps, total, errs = load_fidelity(out)
        failures += [f"selftest valid: {e}" for e in errs]
        failures += [f"selftest valid: {e}"
                     for e in check_fidelity_csv(out)]
        failures += [f"selftest valid: {e}"
                     for e in check_unmatched_csv(unm, steps, total)]
        note = tmpdir / "valid-note.md"
        note.write_text("60.0% de caras emparejadas en 5 STEP.\n",
                        encoding="utf-8")
        failures += [f"selftest valid note: {e}"
                     for e in check_note(note, steps, total,
                                         load_unmatched(unm)[0])]

        # --- width shift: one row gains a field ---
        rows = _read(out)
        rows[1] = rows[1] + ["extra"]
        bad_width = tmpdir / "bad-width.csv"
        _rewrite(bad_width, rows)
        if not check_fidelity_csv(bad_width):
            failures.append(
                "selftest: width-shifted row was not caught")

        # --- unmatched sum inconsistent: drop one unmatched row ---
        rows = _read(unm)
        bad_unm = tmpdir / "bad-unmatched.csv"
        _rewrite(bad_unm, rows[:-1])
        if not check_unmatched_csv(bad_unm, steps, total):
            failures.append(
                "selftest: inconsistent unmatched sum was not caught")

        # --- #83 boundary: exactly 50.0% on 5 STEP must NOT pass ---
        results50, unmatched50 = _fixture(passing=5, pct=50.0)
        out50, unm50 = _write_fixture(tmpdir, "boundary50", results50,
                                     unmatched50)
        steps50, total50, errs50 = load_fidelity(out50)
        failures += [f"selftest 50%: {e}" for e in errs50]
        failures += [f"selftest 50%: {e}" for e in check_fidelity_csv(out50)]
        if total50 is None or total50["issue83_step_strict"] != 0:
            failures.append(
                "selftest: five STEP at exactly 50.0% must not pass #83")
        rows = _read(out50)
        idx = OUT_HEADER.index("issue83_step_strict")
        rows[-1][idx] = "1"  # lie: claim #83 passes at exactly 50.0%
        bad50 = tmpdir / "bad-boundary50.csv"
        _rewrite(bad50, rows)
        if not check_fidelity_csv(bad50):
            failures.append(
                "selftest: wrong #83 verdict at exactly 50.0% was not caught")

        # --- #83 boundary: 4/9 must NOT pass ---
        results4, unmatched4 = _fixture(passing=4, pct=90.0)
        out4, unm4 = _write_fixture(tmpdir, "boundary4", results4,
                                   unmatched4)
        steps4, total4, errs4 = load_fidelity(out4)
        failures += [f"selftest 4/9: {e}" for e in errs4]
        if total4 is None or total4["issue83_step_strict"] != 0:
            failures.append("selftest: 4/9 STEP > 50% must not pass #83")
        rows = _read(out4)
        rows[-1][idx] = "1"  # lie: claim #83 passes with only 4/9
        bad4 = tmpdir / "bad-boundary4.csv"
        _rewrite(bad4, rows)
        if not check_fidelity_csv(bad4):
            failures.append("selftest: wrong #83 verdict at 4/9 was not caught")

        # --- orphan figure in the note ---
        orphan = tmpdir / "orphan-note.md"
        orphan.write_text("99.9% de caras emparejadas.\n", encoding="utf-8")
        if not check_note(orphan, steps, total, load_unmatched(unm)[0]):
            failures.append("selftest: orphan note percentage was not caught")
    return failures


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="check_step_oracle_fidelity_csvs",
        description="Mechanical CSV/prose check for step_oracle_fidelity.py "
                    "output.")
    ap.add_argument("--fidelity-csv", type=Path,
                    help="the --out-csv written by step_oracle_fidelity.py")
    ap.add_argument("--unmatched-csv", type=Path,
                    help="the --unmatched-csv written by step_oracle_fidelity.py")
    ap.add_argument("--note", type=Path,
                    help="markdown note whose cited figures must trace to the CSVs")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        failures = run_selftest()
        if failures:
            for f in failures:
                print(f"selftest FAIL: {f}")
            return 1
        print("selftest ok: valid fixture, width shift, unmatched sum, "
              "#83 at 50.0% and 4/9, orphan note figure")
        return 0

    if args.fidelity_csv is None:
        ap.error("--fidelity-csv is required (or use --selftest)")

    steps, total, failures = load_fidelity(args.fidelity_csv)
    for r in steps:
        _check_step_row(args.fidelity_csv, r, failures)
    if total is not None:
        _check_total_row(args.fidelity_csv, steps, total, failures)

    unmatched: list[dict] = []
    if args.unmatched_csv is not None:
        unmatched, unmatched_failures = load_unmatched(args.unmatched_csv)
        failures += unmatched_failures
        failures += check_unmatched_csv(args.unmatched_csv, steps, total)
    if args.note is not None:
        if args.fidelity_csv is None:
            ap.error("--note needs --fidelity-csv")
        failures += check_note(args.note, steps, total, unmatched)

    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return 1
    print(f"ok: {args.fidelity_csv.name} arithmetic consistent"
          + (f", {args.unmatched_csv.name} causes reconcile"
             if args.unmatched_csv else "")
          + (f", {args.note.name} figures backed by CSV" if args.note else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
