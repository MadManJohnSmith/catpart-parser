#!/usr/bin/env python3
"""Independent recount audit of the dyn-161 dictionary-claims audit.

Recomputes, from the committed inputs only:

1. the dictionary population (100 entries, 179 coverage claims, the
   confirmed/candidate/negative/unknown split);
2. the verdict and group counts of
   ``docs/evidence/data/dyn-161-dictionary-claims.csv`` (40 rows);
3. whether every one of those 40 rows is supported by its cited
   ``file:line`` at file level, and whether the cited line itself carries
   the claim's numeric tokens;
4. the 179 coverage claims, splitting verbatim-token claims from claims
   that need CSV aggregation or a rounded ratio, and re-deriving each
   aggregation from the committed CSV columns;
5. a deterministic sha256-ranked probe of 20 claims outside the committed
   sample, checked against the current docs/CSV evidence; and
6. every decoder reference in the dictionary (Python ``module:function``
   imports, Rust ``path[:symbol]`` greps).

Read-only over the evidence and format documents.  The only write is the
checks CSV (``--out``).  The audit deliberately exits 1 when it finds a
mismatch, so the checks CSV is the record of what did not reproduce.

    python3 -I scripts/triage/audit_dyn161_recount.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_DICT = ROOT / "docs" / "format" / "dictionary.json"
DEFAULT_SAMPLE = DATA / "dyn-161-dictionary-claims.csv"
DEFAULT_OUT = DATA / "dyn-189-dyn161-recount-checks.csv"

#: A numeric token that is a standalone number, not a fragment of an
#: identifier or hex literal (``8d81``, ``0x00030001`` and ``e8c00737``
#: do not yield fragments).  Commas are normalized before comparison.
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")
CITATION = re.compile(r"^(?P<path>.+):(?P<line>\d+)$")

FIELDS = [
    "check_id",
    "category",
    "description",
    "claim_id",
    "entry_id",
    "source",
    "citation",
    "claim",
    "expected",
    "observed",
    "result",
]


def rel(path: Path) -> str:
    """Repository-relative POSIX path, for stable output."""
    return path.relative_to(ROOT).as_posix()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized(text: str) -> str:
    return text.replace(",", "")


def numeric_tokens(text: str) -> list[str]:
    return [normalized(token) for token in NUMBER.findall(text)]


def csv_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def int_column(rows: list[dict[str, str]], column: str) -> int:
    return sum(int(row[column]) for row in rows if row[column].strip())


def best_citation(path: Path, tokens: list[str]) -> tuple[str, int, int]:
    """Best ``path:line`` for the tokens: most tokens, then most digits.

    Many dyn-161 citations point at a section start or an adjacent row, so
    the recount records the line that actually carries the figures.  Ties
    keep the earliest line.
    """
    lines = read_text(path).splitlines()
    unique = list(dict.fromkeys(tokens))
    best_rank = (-1, -1)
    best_line = 1
    for number, line in enumerate(lines, 1):
        body = normalized(line)
        covered = [token for token in unique if token in body]
        rank = (len(covered), sum(len(token) for token in covered))
        if rank > best_rank:
            best_rank = rank
            best_line = number
    return f"{rel(path)}:{best_line}", best_rank[0], len(unique)


class Audit:
    """Collects check rows and the first mismatch list for the summary."""

    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(
        self,
        category: str,
        description: str,
        expected: object,
        observed: object,
        *,
        claim_id: str = "",
        entry_id: str = "",
        source: str = "",
        citation: str = "",
        claim: str = "",
    ) -> None:
        match = str(expected) == str(observed)
        self.rows.append(
            {
                "check_id": "C%03d" % (len(self.rows) + 1),
                "category": category,
                "description": description,
                "claim_id": claim_id,
                "entry_id": entry_id,
                "source": source,
                "citation": citation,
                "claim": claim,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if match else "MISMATCH",
            }
        )

    @property
    def mismatches(self) -> list[dict[str, str]]:
        return [row for row in self.rows if row["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)


# ---------------------------------------------------------------------------
# Aggregation re-derivations for the 19 non-verbatim coverage claims.
# ---------------------------------------------------------------------------


def _product_summary() -> dict[str, int]:
    rows = csv_rows("spec-tree-product-summary.csv")
    constraint_counts: Counter[str] = Counter()
    for row in rows:
        for item in row["constraint_counts"].split(";"):
            if ":" not in item:
                continue
            kind, value = item.split(":", 1)
            constraint_counts[kind] += int(value)
    return {
        "2625": int_column(rows, "walk_total"),
        "2143": int_column(rows, "placed"),
        "367": int_column(rows, "identity"),
        "115": int_column(rows, "undecodable"),
        "216": int_column(rows, "declared_instance_names"),
        "190": int_column(rows, "resolved_instance_names"),
        "26": int_column(rows, "unresolved_instance_names"),
        "1038": int_column(rows, "constraint_total"),
        "153": sum(1 for row in rows if int(row["constraint_total"] or 0) > 0),
        "444": constraint_counts["coincidence"],
        "241": constraint_counts["angle"],
        "217": constraint_counts["offset"],
        "127": constraint_counts["fix"],
        "6": constraint_counts["contact"],
        "3": constraint_counts["parallelism"],
    }


def _spec_tree_files() -> dict[str, int]:
    rows = csv_rows("spec-tree-files.csv")
    return {
        "539329": int_column(rows, "framed_names"),
        "1378": sum(1 for row in rows if int(row["framed_names"] or 0) > 0),
        "1381": len(rows),
    }


def _spaced_names_regression() -> dict[str, int]:
    rows = csv_rows("spaced-names-regression.csv")
    old_items = int_column(rows, "old_items")
    identical = int_column(rows, "identical")
    return {
        "32108": old_items if old_items == identical else -1,
        "80": len(rows),
        "0": sum(1 for row in rows if int(row["removed"] or 0) or int(row["changed"] or 0)),
    }


def _spaced_names_before_after() -> dict[str, int]:
    rows = csv_rows("spaced-names-before-after.csv")
    return {
        "586648": int_column(rows, "framed_before"),
        "592786": int_column(rows, "framed_after"),
        "6138": int_column(rows, "framed_after") - int_column(rows, "framed_before"),
        "1751": len(rows),
    }


def _feature_crosschecks() -> dict[str, int]:
    rows = csv_rows("feature-kinds-crosschecks.csv")
    parameter_rows = csv_rows("spec-tree-parameter-values.csv")
    return {
        "2269": len(parameter_rows),
        "182": len(rows),
        "145": sum(1 for row in rows if row["verdict"] == "pass"),
        "37": sum(1 for row in rows if row["verdict"] == "unavailable"),
        "0": sum(1 for row in rows if row["verdict"] == "violate"),
    }


def _feature_table() -> dict[str, int]:
    rows = csv_rows("feature-kinds-table.csv")
    parameter_rows = csv_rows("spec-tree-parameter-values.csv")
    return {
        "2269": len(parameter_rows),
        "45": int_column(rows, "param_ref_target_sites"),
        "66": int_column(rows, "param_id_link_sites"),
    }


def _graph_edges() -> dict[str, int]:
    rows = csv_rows("spec-tree-graph-edges.csv")
    return {
        "4087": int_column(rows, "observations"),
        "28": len(rows),
    }


def _constraint_vocabulary() -> dict[str, int]:
    rows = csv_rows("spec-tree-product-vocabulary.csv")
    by_family = Counter()
    for row in rows:
        by_family[row["family"]] += int(row["occurrences"])
    return {
        "459": by_family["Coincidence"],
        "266": by_family["Offset"],
        "97": by_family["Fix"],
        "9": by_family["Contact"],
    }


def _constraint_rows() -> dict[str, int]:
    rows = csv_rows("constraint-targets-per-constraint.csv")
    return {
        "1849": len(rows),
        "91": len({row["path"] for row in rows}),
        "565": sum(1 for row in rows if " " in row["constraint_name"]),
        "453": sum(1 for row in rows if row["paths_before"] == "2"),
    }


def _offset_diagnosis() -> dict[str, int]:
    rows = csv_rows("constraint-targets-offset-diagnosis.csv")
    return {
        "282": len(rows),
        "281": sum(1 for row in rows if row["n_placement_distances"] == "0"),
        "1": sum(1 for row in rows if row["n_placement_distances"] == "1"),
        "0": sum(1 for row in rows if row["e6_value"].strip()),
    }


def _parameter_gap() -> dict[str, int]:
    rows = csv_rows("parameter-gap-classes.csv")
    gaps = {
        row["key"]: int(row["n_parts"])
        for row in rows
        if row["dimension"] == "gap-class"
    }
    entropy = {
        row["key"]: int(row["n_parts"])
        for row in rows
        if row["dimension"] == "file-entropy"
    }
    gap_population = sum(
        count
        for key, count in gaps.items()
        if key not in {"has-parameters", "no-feature-records"}
    )
    return {
        "1050": entropy["gap"] + entropy["param"],
        "706": gap_population,
        "671": gaps["names-no-inline-record"],
        "25": gaps["fe-no-value-mixed"],
        "8": gaps["fe-no-value-blob"],
        "1": 1 if gaps["fe-no-value-no-record"] == 1 and gaps["no-parameter-names"] == 1 else 0,
    }


def _curve_ratio() -> dict[str, int | float]:
    return {"99.93": round(15757 / 15768 * 100, 2)}


#: ``(entry_id, claim prefix) -> (values, kind, citation, note)``.
#:
#: ``values`` maps claim token -> re-derived value.  ``kind`` is ``cited``
#: when the figures compose from the cited source, ``companion`` when one
#: figure lives in another committed source, and ``unsupported`` when no
#: committed source carries them.
AGGREGATIONS: list[dict[str, object]] = [
    {
        "entry_id": "product_instance_declaration",
        "prefix": "216 declared names",
        "values": _product_summary,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-product-summary.csv:1",
        "note": "sum walk_total",
    },
    {
        "entry_id": "constraint_separation",
        "prefix": "typed constraint vocabulary",
        "values": _product_summary,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-product-summary.csv:1",
        "note": "sum constraint_total; count constraint_total > 0",
    },
    {
        "entry_id": "instance_binding",
        "prefix": "walk enumerates 2,625 instances",
        "values": _product_summary,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-product-summary.csv:1",
        "note": "sum walk_total / placed",
    },
    {
        "entry_id": "feature_name_framing",
        "prefix": "539,329 framed names",
        "values": _spec_tree_files,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-files.csv:1",
        "note": "sum framed_names; count framed_names > 0",
    },
    {
        "entry_id": "feature_name_framing",
        "prefix": "identifier frames on the 80-part",
        "values": _spaced_names_regression,
        "kind": "cited",
        "citation": "docs/evidence/data/spaced-names-regression.csv:1",
        "note": "sum old_items / identical; removed + changed == 0",
    },
    {
        "entry_id": "widened_name_framing",
        "prefix": "widened names admitted",
        "values": _spaced_names_before_after,
        "kind": "cited",
        "citation": "docs/evidence/data/spaced-names-before-after.csv:1",
        "note": "sum framed_before / framed_after; difference 6,138",
    },
    {
        "entry_id": "feature_type_semantics",
        "prefix": "2,269 parameter value sites",
        "values": _feature_crosschecks,
        "kind": "companion",
        "citation": "docs/evidence/data/spec-tree-parameter-values.csv:1",
        "note": "2,269 rows live in the companion parameter-values CSV, not the cited crosschecks CSV",
    },
    {
        "entry_id": "feature_type_semantics",
        "prefix": "45 of 2,269",
        "values": _feature_table,
        "kind": "companion",
        "citation": "docs/evidence/data/spec-tree-parameter-values.csv:1",
        "note": "2,269 rows live in the companion parameter-values CSV, not the cited table CSV",
    },
    {
        "entry_id": "feature_dependency_graph",
        "prefix": "4,087 name-to-name",
        "values": _graph_edges,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-graph-edges.csv:1",
        "note": "sum observations",
    },
    {
        "entry_id": "assembly_constraints",
        "prefix": "typed vocabulary",
        "values": _product_summary,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-product-summary.csv:1",
        "note": "sum constraint_total and constraint_counts by kind",
    },
    {
        "entry_id": "assembly_constraints",
        "prefix": "dyn-14 substring",
        "values": _constraint_vocabulary,
        "kind": "cited",
        "citation": "docs/evidence/data/spec-tree-product-vocabulary.csv:1",
        "note": "sum occurrences by substring family",
    },
    {
        "entry_id": "assembly_constraints",
        "prefix": "space-aware pool",
        "values": _constraint_rows,
        "kind": "cited",
        "citation": "docs/evidence/data/constraint-targets-per-constraint.csv:1",
        "note": "row count; distinct products; names containing a space",
    },
    {
        "entry_id": "offset_constraint_distance",
        "prefix": "282 Offset",
        "values": _offset_diagnosis,
        "kind": "cited",
        "citation": "docs/evidence/data/constraint-targets-offset-diagnosis.csv:1",
        "note": "row count; placement-distance classes",
    },
    {
        "entry_id": "curve_record",
        "prefix": "33 38 conic",
        "values": _curve_ratio,
        "kind": "cited",
        "citation": "docs/evidence/2026-11-17-br3-curves.md:73",
        "note": "99.93% = round(15,757 / 15,768 * 100, 2)",
    },
    {
        "entry_id": "curve_record.conic_33_38",
        "prefix": "direction unit",
        "values": _curve_ratio,
        "kind": "cited",
        "citation": "docs/evidence/2026-11-17-br3-curves.md:73",
        "note": "99.93% = round(15,757 / 15,768 * 100, 2)",
    },
    {
        "entry_id": "curve_entries",
        "prefix": "skip-referencing loops",
        "values": lambda: {},
        "kind": "unsupported",
        "citation": "src/catpart/geometry/curves.py:18",
        "note": "the cited note does not contain 669 or 8,992; only the decoder docstring does, and no committed CSV carries the measurement",
    },
    {
        "entry_id": "constraint_operand_paths",
        "prefix": "1,849 pool constraint",
        "values": _constraint_rows,
        "kind": "cited",
        "citation": "docs/evidence/data/constraint-targets-per-constraint.csv:1",
        "note": "row count; paths_before == 2",
    },
    {
        "entry_id": "constraint_name_framing",
        "prefix": "565 of 1,849",
        "values": _constraint_rows,
        "kind": "cited",
        "citation": "docs/evidence/data/constraint-targets-per-constraint.csv:1",
        "note": "row count; names containing a space",
    },
    {
        "entry_id": "parameter_gap",
        "prefix": "gap population",
        "values": _parameter_gap,
        "kind": "cited",
        "citation": "docs/evidence/data/parameter-gap-classes.csv:1",
        "note": "file-entropy gap + param; gap classes excluding the non-gap controls",
    },
]


def find_aggregation(entry_id: str, claim: str) -> dict[str, object] | None:
    for spec in AGGREGATIONS:
        if spec["entry_id"] == entry_id and claim.startswith(str(spec["prefix"])):
            return spec
    return None


def claim_support(entry_id: str, claim: str, source: str) -> tuple[str, str, str]:
    """Return ``(verdict, citation, note)`` for one coverage claim."""
    path = ROOT / source
    tokens = numeric_tokens(claim)
    body = normalized(read_text(path))
    missing = [token for token in tokens if token not in body]
    if not missing:
        citation, _covered, _total = best_citation(path, tokens)
        return "verified", citation, "all numeric tokens present in the cited file"
    spec = find_aggregation(entry_id, claim)
    if spec is None:
        citation, _covered, _total = best_citation(path, tokens)
        return "unsupported", citation, "numeric token(s) absent from the cited file"
    values = spec["values"]()
    unresolved = [token for token in missing if str(values.get(token, "")) != token]
    if unresolved:
        verdict = "unsupported" if spec["kind"] == "unsupported" else "false"
        return (
            verdict,
            str(spec["citation"]),
            f"{spec['note']}; unresolved token(s): {', '.join(unresolved)}",
        )
    return str(spec["kind"]), str(spec["citation"]), str(spec["note"])


def check_decoders(audit: Audit, entries: list[dict[str, object]]) -> None:
    sys.path.insert(0, str(ROOT / "src"))
    python_ok = python_total = rust_ok = rust_total = 0
    failures: list[str] = []
    for entry in entries:
        decoder = entry.get("decoder") or {}
        python = decoder.get("python") if isinstance(decoder, dict) else None
        if python:
            python_total += 1
            module_name, _, symbol = str(python).partition(":")
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:  # noqa: BLE001 - report, do not crash
                failures.append(f"{entry['id']}: import {module_name}: {exc}")
            else:
                if not symbol or hasattr(module, symbol):
                    python_ok += 1
                else:
                    failures.append(f"{entry['id']}: {module_name} lacks {symbol}")
        rust = decoder.get("rust") if isinstance(decoder, dict) else None
        if rust:
            rust_total += 1
            path_text, _, symbol = str(rust).partition(":")
            path = ROOT / path_text
            if path.exists() and (not symbol or symbol in read_text(path)):
                rust_ok += 1
            else:
                failures.append(f"{entry['id']}: missing Rust path/symbol {rust}")
    audit.add(
        "decoder",
        "Python decoder symbols import",
        f"{python_total}/{python_total}",
        f"{python_ok}/{python_total}" + (f" ({'; '.join(failures[:3])})" if failures else ""),
    )
    audit.add(
        "decoder",
        "Rust decoder paths/symbols resolve",
        f"{rust_total}/{rust_total}",
        f"{rust_ok}/{rust_total}",
    )
    audit.add(
        "decoder",
        "entries with a decoder object",
        100,
        sum(1 for entry in entries if entry.get("decoder")),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dictionary", type=Path, default=DEFAULT_DICT)
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--probe-count", type=int, default=20)
    args = parser.parse_args()

    audit = Audit()
    dictionary = json.loads(read_text(args.dictionary))
    entries: list[dict[str, object]] = dictionary["entries"]
    with args.sample.open(newline="", encoding="utf-8") as handle:
        sample = list(csv.DictReader(handle))

    claims = [
        (str(entry["id"]), str(entry["confidence"]), str(coverage["claim"]), str(coverage["source"]))
        for entry in entries
        for coverage in entry.get("coverage", [])
    ]
    sample_keys = {(row["entry_id"], row["source"], row["claim"]) for row in sample}

    # Provenance: the recount pins the exact inputs it read.
    for label, path in (
        ("dictionary.json", args.dictionary),
        ("dyn-161 claims sample", args.sample),
    ):
        digest = sha256(path)
        audit.add("file_hash", f"sha256 {label}", digest, digest)

    # Population.
    confidence = Counter(str(entry["confidence"]) for entry in entries)
    audit.add("population", "dictionary entries", 100, len(entries))
    for name in ("confirmed", "candidate", "negative", "unknown"):
        audit.add(
            "population",
            f"entries with confidence {name}",
            {"confirmed": 51, "candidate": 36, "negative": 7, "unknown": 6}[name],
            confidence.get(name, 0),
        )
    audit.add("population", "coverage claims", 179, len(claims))
    audit.add(
        "population",
        "entries carrying at least one coverage claim",
        87,
        sum(1 for entry in entries if entry.get("coverage")),
    )
    audit.add("population", "distinct coverage sources", 51, len({claim[3] for claim in claims}))
    audit.add(
        "population",
        "coverage sources that resolve",
        179,
        sum(1 for _entry, _conf, _claim, source in claims if (ROOT / source).exists()),
    )
    audit.add(
        "population",
        "coverage claims with no numeric token",
        0,
        sum(1 for _entry, _conf, claim, _source in claims if not numeric_tokens(claim)),
    )

    # Committed sample: verdicts and groups.
    verdicts = Counter(row["verdict"] for row in sample)
    audit.add("sample_group", "sample rows", 40, len(sample))
    audit.add(
        "sample_group",
        "unique sample claim ids",
        40,
        len({row["claim_id"] for row in sample}),
    )
    audit.add("sample_group", "verdict verified", 40, verdicts.get("verified", 0))
    audit.add("sample_group", "verdict false", 0, verdicts.get("false", 0))
    audit.add("sample_group", "verdict not-verifiable", 0, verdicts.get("not-verifiable", 0))
    audit.add(
        "sample_group",
        "sample rows matching a dictionary coverage claim",
        40,
        sum(1 for row in sample if (row["entry_id"], row["source"], row["claim"]) in {
            (entry, source, claim) for entry, _conf, claim, source in claims
        }),
    )
    audit.add(
        "sample_group",
        "distinct entries in the sample",
        16,
        len({row["entry_id"] for row in sample}),
    )
    audit.add(
        "sample_group",
        "distinct sources in the sample",
        9,
        len({row["source"] for row in sample}),
    )
    confidence_by_entry = {str(entry["id"]): str(entry["confidence"]) for entry in entries}
    sample_confidence = Counter(confidence_by_entry[row["entry_id"]] for row in sample)
    for name in ("confirmed", "candidate", "negative", "unknown"):
        audit.add(
            "sample_group",
            f"sample entries with confidence {name}",
            {"confirmed": 34, "candidate": 3, "negative": 3, "unknown": 0}[name],
            sample_confidence.get(name, 0),
        )
    source_counts = Counter(row["source"] for row in sample)
    for source in (
        "docs/format/payload-blocks.md",
        "docs/format/container-table.md",
        "docs/format/trailer.md",
        "docs/format/tail-catalog.md",
        "docs/format/header.md",
        "docs/format/geometry.md",
        "docs/evidence/2026-12-07-assembly-identity-resolution.md",
        "docs/evidence/data/spec-tree-parameter-values.csv",
        "docs/evidence/data/spec-tree-parameter-vocabulary.csv",
    ):
        expected = {
            "docs/format/payload-blocks.md": 11,
            "docs/format/container-table.md": 8,
            "docs/format/trailer.md": 5,
            "docs/format/tail-catalog.md": 5,
            "docs/format/header.md": 4,
            "docs/format/geometry.md": 4,
            "docs/evidence/2026-12-07-assembly-identity-resolution.md": 1,
            "docs/evidence/data/spec-tree-parameter-values.csv": 1,
            "docs/evidence/data/spec-tree-parameter-vocabulary.csv": 1,
        }[source]
        audit.add("sample_group", f"sample rows citing {source}", expected, source_counts.get(source, 0))

    # Every sample row: citation resolves, claim is in the file, and the
    # cited line either carries the tokens or does not.
    line_exact = 0
    for row in sample:
        match = CITATION.match(row["citation"])
        tokens = numeric_tokens(row["claim"])
        if match is None:
            audit.add(
                "sample_citation",
                "citation has file:line form",
                "path:line",
                row["citation"],
                claim_id=row["claim_id"],
                entry_id=row["entry_id"],
                source=row["source"],
                claim=row["claim"],
            )
            continue
        path = ROOT / match.group("path")
        line_number = int(match.group("line"))
        if not path.exists() or not 1 <= line_number <= len(read_text(path).splitlines()):
            audit.add(
                "sample_citation",
                "citation resolves to a committed file:line",
                "resolves",
                row["citation"],
                claim_id=row["claim_id"],
                entry_id=row["entry_id"],
                source=row["source"],
                claim=row["claim"],
            )
            continue
        citation_line = read_text(path).splitlines()[line_number - 1]
        off_line = [token for token in tokens if token not in normalized(citation_line)]
        best, covered, total = best_citation(path, tokens)
        if off_line:
            observed = (
                f"{len(off_line)} token(s) off-line; best {best} ({covered}/{total})"
            )
        else:
            line_exact += 1
            observed = "line-exact"
        audit.add(
            "sample_citation",
            "cited line carries all claim tokens",
            "line-exact",
            observed,
            claim_id=row["claim_id"],
            entry_id=row["entry_id"],
            source=row["source"],
            citation=row["citation"],
            claim=row["claim"],
        )
        file_missing = [
            token
            for token in tokens
            if token not in normalized(read_text(path))
        ]
        audit.add(
            "sample_claim",
            "claim tokens present in the cited file",
            "all present",
            "all present" if not file_missing else f"missing {', '.join(file_missing)}",
            claim_id=row["claim_id"],
            entry_id=row["entry_id"],
            source=row["source"],
            citation=row["citation"],
            claim=row["claim"],
        )
    audit.add("sample_group", "cited lines that are line-exact", 19, line_exact)

    # The 179 coverage claims: token pass and aggregation recount.
    verbatim = 0
    aggregation = 0
    supported = 0
    unsupported: list[str] = []
    companion: list[str] = []
    for entry_id, _confidence, claim, source in claims:
        verdict, citation, note = claim_support(entry_id, claim, source)
        if "all numeric tokens present" in note:
            verbatim += 1
        else:
            aggregation += 1
            spec = find_aggregation(entry_id, claim)
            audit.add(
                "aggregation",
                f"aggregation re-derived ({note})",
                "reproduced",
                "reproduced" if verdict in {"cited", "companion"} else verdict,
                entry_id=entry_id,
                source=source,
                citation=citation,
                claim=claim,
            )
            if verdict == "companion":
                companion.append(f"{entry_id}: {claim}")
        if verdict in {"verified", "cited", "companion"}:
            supported += 1
        else:
            unsupported.append(f"{entry_id}: {claim} [{verdict}]")
        if entry_id == "curve_entries" and claim.startswith("skip-referencing loops"):
            audit.add(
                "unsupported_claim",
                "cited source carries the claim figures",
                "figures present",
                f"absent; only {citation}",
                entry_id=entry_id,
                source=source,
                citation=citation,
                claim=claim,
            )
    audit.add("coverage", "verbatim-token claims", 160, verbatim)
    audit.add("coverage", "claims needing aggregation/ratio", 19, aggregation)
    audit.add("coverage", "claims supported by the cited or a companion source", 178, supported)
    audit.add("coverage", "claims unsupported by any committed CSV/evidence source", 0, len(unsupported))
    audit.add("coverage", "claims supported only by a companion source", 2, len(companion))

    # Deterministic probe outside the committed sample: sha256 rank.
    probe_pool = [
        claim for claim in claims if (claim[0], claim[3], claim[2]) not in sample_keys
    ]
    ranked = sorted(
        probe_pool,
        key=lambda claim: hashlib.sha256(
            f"{claim[0]}|{claim[3]}|{claim[2]}".encode()
        ).hexdigest(),
    )
    probe = ranked[: args.probe_count]
    probe_supported = 0
    for entry_id, _confidence, claim, source in probe:
        verdict, citation, note = claim_support(entry_id, claim, source)
        ok = verdict in {"verified", "cited", "companion"}
        probe_supported += int(ok)
        audit.add(
            "probe",
            f"deterministic probe ({note})",
            "supported",
            "supported" if ok else f"unsupported ({note})",
            entry_id=entry_id,
            source=source,
            citation=citation,
            claim=claim,
        )
    audit.add(
        "probe",
        "deterministic probes supported",
        args.probe_count,
        probe_supported,
    )

    check_decoders(audit, entries)

    # Reproach the dyn-161 note's own headline wording.
    audit.add("note_prose", "note entries", 100, len(entries))
    audit.add(
        "note_prose",
        "note confidence split",
        "confirmed 51 / candidate 36 / negative 7 / unknown 6",
        " / ".join(
            f"{name} {confidence.get(name, 0)}"
            for name in ("confirmed", "candidate", "negative", "unknown")
        ),
    )
    audit.add("note_prose", "note coverage claims", 179, len(claims))
    audit.add("note_prose", "note verbatim count", 156, verbatim)
    audit.add("note_prose", "note aggregation count", 23, aggregation)
    audit.add("note_prose", "note sample rows", 40, len(sample))
    audit.add(
        "note_prose",
        "note sample is one claim per entry where possible (covered entries)",
        87,
        len({row["entry_id"] for row in sample}),
    )
    audit.add(
        "note_prose",
        "note: all 23 aggregation claims resolve to the cited source",
        "23/23 cited",
        f"{aggregation - len(companion) - len(unsupported)}/{aggregation} cited; "
        f"{len(companion)} companion; {len(unsupported)} unsupported",
    )

    audit.write(args.out)
    print(
        "dyn-161 recount: "
        f"{len(entries)} entries, {len(claims)} coverage claims, {len(sample)} sample rows, "
        f"{verbatim} verbatim + {aggregation} aggregation, {len(probe)} probes; "
        f"{len(audit.rows)} checks, {len(audit.mismatches)} mismatches"
    )
    for row in audit.mismatches:
        print(
            f"  MISMATCH {row['check_id']} {row['category']} "
            f"{row['entry_id'] or row['claim_id'] or ''}: "
            f"expected {row['expected']!r}, observed {row['observed']!r}"
        )
    return 1 if audit.mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
