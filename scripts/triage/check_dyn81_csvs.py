#!/usr/bin/env python3
"""Validate the dyn-81 record-set exact STEP evidence CSVs.

Checks the detail and summary contracts:

* header order and one detail row per dyn-77 record-set component (the
  expected counts and ids are READ from ``dyn77-record-set-summary.csv``
  and ``dyn77-record-set-components.csv``, never hard-coded);
* source hashes against the dyn-77 summary (candidates) and the dyn-77
  pre-registered cohort (controls), with no held-out source;
* the registered metric: ``exact_ok`` is exactly
  ``rule1_ok AND rule2_ok AND rule3_ok`` with no refusal, and the row
  label agrees with it;
* row arithmetic: ``volume_minus_mesh == volume - mesh``,
  ``rel_volume_err == |volume-mesh|/mesh``, and rule-3 bounds on every
  exact row;
* the summary CSV is recomputed field by field from the detail rows;
* the dyn-77 TR-1700 fidelity table still has its 180 unchanged rows
  (the default path is untouched by this opt-in probe);
* no CATIA binary or emitted STEP file is tracked.

Read-only; exits 1 on the first inconsistency.
"""

from __future__ import annotations

import csv
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CSV_NAME = "dyn81-record-set-exact.csv"
SUMMARY_NAME = "dyn81-record-set-exact-summary.csv"

HEADER = [
    "cohort_role",
    "catpart_stem",
    "component_id",
    "source_sha256",
    "source_scope",
    "status",
    "exact_ok",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "occt_status",
    "solid_count",
    "face_count",
    "surface_counts",
    "provenance_counts",
    "volume_tol_rel",
    "refusal",
    "volume_mm3",
    "mesh_volume_mm3",
    "volume_minus_mesh_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "emit_ms",
    "validate_ms",
]

SUMMARY_HEADER = [
    "cohort_role",
    "catpart_stem",
    "rows",
    "exact_ok",
    "emitter_refused",
    "validation_failed",
    "error",
    "rule1_ok_rows",
    "rule2_ok_rows",
    "rule3_ok_rows",
    "rule1_fail_rows",
    "rule2_fail_rows",
    "rule3_fail_rows",
    "refusal_rows",
    "solid_count",
    "face_count",
    "surface_counts",
    "provenance_counts",
]

SOURCE_SCOPES = {"dev", "tr1700-oracle"}
STATUS_VALUES = {"exact_ok", "emitter_refused", "validation_failed", "error"}
CONTROL_ROLES = ("previously-exact-control", "refused-control")
MAX_VERTEX_DIST_MM = 1e-3


class CheckError(Exception):
    pass


def _require(condition, message: str) -> None:
    if not condition:
        raise CheckError(message)


def _read(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = list(reader.fieldnames or ())
        rows = list(reader)
    for line, row in enumerate(rows, start=2):
        _require(None not in row, f"{path.name}:{line}: excess CSV cells")
        _require(
            all(value is not None for value in row.values()),
            f"{path.name}:{line}: missing CSV cells",
        )
    return header, rows


def _number(row: dict, key: str) -> float | None:
    text = row[key]
    if text == "":
        return None
    try:
        value = float(text)
    except ValueError as exc:
        raise CheckError(f"{row['catpart_stem']} {row['component_id']}: {key}={text!r}") from exc
    _require(math.isfinite(value), f"{key} is not finite")
    return value


def _counts(text: str) -> dict[str, int]:
    result: dict[str, int] = {}
    if text == "":
        return result
    for item in text.split(";"):
        key, sep, value = item.partition("=")
        _require(bool(sep and key), f"count item {item!r}")
        count = int(value)
        _require(count > 0, f"count {key}={count}")
        result[key] = count
    return result


def _format_counts(values: dict[str, int]) -> str:
    return ";".join(f"{key}={int(count)}" for key, count in sorted(values.items()))


def _dyn77_anchors() -> tuple[dict[str, dict], dict[str, str]]:
    """Per-part dyn-77 summary rows and pre-registered control hashes."""
    parts: dict[str, dict] = {}
    _, summary = _read(DATA / "dyn77-record-set-summary.csv")
    for row in summary:
        parts[row["catpart_stem"]] = row
    role_sha: dict[str, str] = {}
    _, cohort = _read(DATA / "dyn77-cohort-preregistered.csv")
    for row in cohort:
        if row["cohort_role"] != "dyn76-record-sets":
            role_sha[row["cohort_role"]] = row["source_id"].removeprefix("sha256:")
    return parts, role_sha


def _dyn77_component_ids() -> dict[str, set[int]]:
    ids: dict[str, set[int]] = {}
    _, components = _read(DATA / "dyn77-record-set-components.csv")
    for row in components:
        ids.setdefault(row["catpart_stem"], set()).add(int(row["component_id"]))
    return ids


def _check_detail(rows: list[dict], header: list[str]) -> None:
    _require(header == HEADER, "dyn81 detail header order")

    parts, role_sha = _dyn77_anchors()
    component_ids = _dyn77_component_ids()
    _require(set(parts) == set(component_ids), "dyn-77 summary/component part sets")

    expected_candidates = sum(int(row["components_exported"]) for row in parts.values())
    _require(
        expected_candidates == sum(len(ids) for ids in component_ids.values()),
        "dyn-77 summary count does not match its component rows",
    )

    by_part: dict[str, list[dict]] = {}
    roles: dict[str, list[dict]] = {}
    for row in rows:
        if row["cohort_role"] == "dyn76-record-sets":
            by_part.setdefault(row["catpart_stem"], []).append(row)
        roles.setdefault(row["cohort_role"], []).append(row)

        _require(row["source_scope"] in SOURCE_SCOPES, f"source scope {row['source_scope']!r}")
        _require(
            "heldout" not in row["source_scope"].lower(),
            "held-out source in a dev-only probe",
        )
        _require(len(row["source_sha256"]) == 64, f"{row['catpart_stem']}: source sha256")
        _require(row["source_sha256"].isalnum(), "source sha256 is not hex")

        status = row["status"]
        _require(status in STATUS_VALUES, f"status {status!r}")
        _require(row["exact_ok"] in ("0", "1"), f"exact_ok {row['exact_ok']!r}")
        gates = (row["rule1_ok"], row["rule2_ok"], row["rule3_ok"])
        _require(all(gate in ("", "0", "1") for gate in gates), "rule gate values")
        conjunction = all(gate == "1" for gate in gates)
        _require(
            int(row["exact_ok"]) == int(conjunction and not row["refusal"]),
            f"{row['catpart_stem']} {row['component_id']}: exact_ok is not the gate conjunction",
        )
        _require(
            (row["exact_ok"] == "1") == (status == "exact_ok"),
            f"{row['catpart_stem']} {row['component_id']}: exact_ok vs status",
        )
        if status == "exact_ok":
            _require(conjunction and row["refusal"] == "", "exact row is not clean")
        else:
            _require(not conjunction, f"{status} row has every gate passing")
            if status in ("emitter_refused", "validation_failed", "error"):
                _require(row["refusal"] != "", f"{status} row without a refusal")
        _require(row["occt_status"] != "", "occt_status must be explicit")

        solids = int(row["solid_count"])
        _require(solids >= 0, "solid_count")
        faces = int(row["face_count"])
        _require(faces >= 0, "face_count")
        surface = _counts(row["surface_counts"])
        provenance = _counts(row["provenance_counts"])
        if faces:
            _require(sum(surface.values()) == faces, "surface counts do not sum to face_count")
            _require(
                sum(provenance.values()) == faces,
                "provenance counts do not sum to face_count",
            )
        else:
            _require(not surface and not provenance, "counts without faces")

        volume = _number(row, "volume_mm3")
        mesh = _number(row, "mesh_volume_mm3")
        delta = _number(row, "volume_minus_mesh_mm3")
        rel_err = _number(row, "rel_volume_err")
        max_dist = _number(row, "max_vertex_dist_mm")
        tolerance = _number(row, "volume_tol_rel")

        if volume is not None and mesh is not None:
            _require(delta is not None, "delta missing with volume and mesh")
            _require(
                abs(delta - (volume - mesh)) <= 1e-6 * max(1.0, abs(delta)),
                "volume_minus_mesh is not volume - mesh",
            )
            _require(mesh != 0.0, "mesh volume zero")
            expected_rel = abs(volume - mesh) / abs(mesh)
            _require(rel_err is not None, "rel_volume_err missing")
            _require(
                abs(rel_err - expected_rel) <= 1e-9 * max(1.0, expected_rel),
                "rel_volume_err is not |volume-mesh|/mesh",
            )
        else:
            _require(delta is None and rel_err is None, "volume fields without data")

        if row["exact_ok"] == "1":
            _require(solids >= 1, "exact row without a solid")
            _require(volume is not None and volume > 0.0, "exact row volume")
            _require(mesh is not None and mesh > 0.0, "exact row mesh volume")
            _require(tolerance is not None and tolerance > 0.0, "exact row tolerance")
            _require(rel_err is not None and rel_err <= tolerance + 1e-12, "rule 3 volume")
            _require(
                max_dist is not None and max_dist <= MAX_VERTEX_DIST_MM,
                "rule 3 vertex distance",
            )

    _require(set(by_part) == set(parts), f"candidate parts: {sorted(by_part)}")
    for stem, summary in parts.items():
        part_rows = by_part[stem]
        expected = int(summary["components_exported"])
        _require(
            len(part_rows) == expected,
            f"{stem}: {len(part_rows)} rows != dyn-77 components_exported {expected}",
        )
        _require(
            {int(row["component_id"]) for row in part_rows} == component_ids[stem],
            f"{stem}: component ids are not the dyn-77 component ids",
        )
        _require(
            {row["source_sha256"] for row in part_rows} == {summary["catpart_sha256"]},
            f"{stem}: source sha256 is not the dyn-77 part",
        )
        _require(
            {row["source_scope"] for row in part_rows} == {"tr1700-oracle"},
            f"{stem}: record sets must come from the TR-1700 oracle",
        )

    _require(
        len(roles.get("dyn76-record-sets", [])) == expected_candidates,
        "candidate role count",
    )
    for role in CONTROL_ROLES:
        _require(len(roles.get(role, [])) == 1, f"{role}: exactly one row")
        _require(
            [row["source_sha256"] for row in roles[role]] == [role_sha[role]],
            f"{role}: source sha256 is not the dyn-77 pre-registration",
        )
        _require(
            [row["source_scope"] for row in roles[role]] == ["dev"],
            f"{role}: control is not from the dev corpus",
        )
    _require(
        set(roles) == {"dyn76-record-sets", *CONTROL_ROLES},
        f"unexpected cohort roles {sorted(set(roles))}",
    )


def _expected_summary(rows: list[dict]) -> list[dict]:
    buckets: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        buckets.setdefault((row["cohort_role"], row["catpart_stem"]), []).append(row)
    summary: list[dict] = []
    for (role, stem), group in sorted(buckets.items()):
        surface: dict[str, int] = {}
        provenance: dict[str, int] = {}
        for row in group:
            for key, count in _counts(row["surface_counts"]).items():
                surface[key] = surface.get(key, 0) + count
            for key, count in _counts(row["provenance_counts"]).items():
                provenance[key] = provenance.get(key, 0) + count
        statuses = [row["status"] for row in group]
        summary.append(
            {
                "cohort_role": role,
                "catpart_stem": stem,
                "rows": str(len(group)),
                "exact_ok": str(sum(int(row["exact_ok"]) for row in group)),
                "emitter_refused": str(statuses.count("emitter_refused")),
                "validation_failed": str(statuses.count("validation_failed")),
                "error": str(statuses.count("error")),
                "rule1_ok_rows": str(sum(row["rule1_ok"] == "1" for row in group)),
                "rule2_ok_rows": str(sum(row["rule2_ok"] == "1" for row in group)),
                "rule3_ok_rows": str(sum(row["rule3_ok"] == "1" for row in group)),
                "rule1_fail_rows": str(sum(row["rule1_ok"] == "0" for row in group)),
                "rule2_fail_rows": str(sum(row["rule2_ok"] == "0" for row in group)),
                "rule3_fail_rows": str(sum(row["rule3_ok"] == "0" for row in group)),
                "refusal_rows": str(sum(bool(row["refusal"]) for row in group)),
                "solid_count": str(sum(int(row["solid_count"]) for row in group)),
                "face_count": str(sum(int(row["face_count"]) for row in group)),
                "surface_counts": _format_counts(surface),
                "provenance_counts": _format_counts(provenance),
            }
        )
    return summary


def _check_summary(rows: list[dict], summary: list[dict], header: list[str]) -> None:
    _require(header == SUMMARY_HEADER, "dyn81 summary header order")
    expected = {(row["cohort_role"], row["catpart_stem"]): row for row in _expected_summary(rows)}
    actual = {(row["cohort_role"], row["catpart_stem"]): row for row in summary}
    _require(set(actual) == set(expected), "summary rows are not the detail buckets")
    _require(len(actual) == len(summary), "duplicate summary bucket")
    for key, want in expected.items():
        got = actual[key]
        for field in SUMMARY_HEADER:
            _require(
                got[field] == want[field],
                f"summary {key} {field}: {got[field]!r} != recomputed {want[field]!r}",
            )


def _check_default_path_unchanged() -> None:
    """The dyn-77 fidelity table stays 180 rows with no changed metric."""
    _, rows = _read(DATA / "dyn77-tr1700-fidelity-before-after.csv")
    _require(len(rows) == 180, f"dyn-77 fidelity rows: {len(rows)} != 180")
    _require(
        {row["changed"] for row in rows} == {"0"},
        "dyn-77 fidelity table changed -- the default path is not untouched",
    )


def _check_no_binaries() -> None:
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    leaked = [
        path
        for path in tracked
        if path.lower().endswith((".catpart", ".catproduct", ".stp", ".step"))
    ]
    _require(not leaked, f"CATIA binary / STEP file tracked: {leaked[:3]}")


def _check(rows: list[dict], header: list[str], summary: list[dict], summary_header: list[str]) -> None:
    _check_detail(rows, header)
    _check_summary(rows, summary, summary_header)
    _check_default_path_unchanged()
    _check_no_binaries()


def _load() -> tuple[list[str], list[dict], list[str], list[dict]]:
    header, rows = _read(DATA / CSV_NAME)
    summary_header, summary = _read(DATA / SUMMARY_NAME)
    return header, rows, summary_header, summary


def selftest() -> int:
    header, rows, summary_header, summary = _load()
    _check(rows, header, summary, summary_header)
    tampers = (
        ("delta", "volume_minus_mesh_mm3", "999.0"),
        ("exact", "exact_ok", None),
        ("rule", "rule3_ok", None),
        ("scope", "source_scope", "heldout-v1"),
    )
    for label, field, value in tampers:
        tampered = [dict(row) for row in rows]
        target = next(row for row in tampered if row["status"] == "exact_ok")
        if field == "exact_ok":
            target[field] = "0" if target[field] == "1" else "1"
        elif field == "rule3_ok":
            target[field] = "0" if target[field] == "1" else "1"
        else:
            target[field] = value
        try:
            _check(tampered, header, summary, summary_header)
        except CheckError:
            continue
        print(f"selftest: FAIL -- {label} tamper not detected")
        return 1
    tampered_summary = [dict(row) for row in summary]
    tampered_summary[0]["exact_ok"] = str(int(tampered_summary[0]["exact_ok"]) + 1)
    try:
        _check(rows, header, tampered_summary, summary_header)
    except CheckError:
        pass
    else:
        print("selftest: FAIL -- summary tamper not detected")
        return 1
    with tempfile.TemporaryDirectory(prefix="dyn81-csv-selftest-") as directory:
        malformed = Path(directory) / "excess.csv"
        malformed.write_text("a,b\n1,2,extra\n", encoding="utf-8")
        try:
            _read(malformed)
        except CheckError:
            pass
        else:
            print("selftest: FAIL -- excess CSV cell not detected")
            return 1
    print(
        "selftest ok: delta, exact, rule, scope, summary and CSV-width "
        "tampers are detected"
    )
    return 0


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    try:
        header, rows, summary_header, summary = _load()
        _check(rows, header, summary, summary_header)
    except CheckError as exc:
        print(f"dyn81 CSV: FAIL -- {exc}", file=sys.stderr)
        return 1
    print("dyn81 CSV: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
