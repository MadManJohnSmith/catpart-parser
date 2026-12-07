#!/usr/bin/env python3
"""Validate the CATIA V5 format dictionary (docs/format/dictionary.json).

The dictionary is the consolidated, machine-readable map of the
.CATPart/.CATProduct byte format. This checker enforces, statically over
the committed files:

1. the JSON validates against ``docs/format/dictionary.schema.json``
   (a small, stdlib-only JSON-Schema subset: type / enum / const /
   pattern / minLength / minItems / required / properties /
   additionalProperties / items / $ref / oneOf);
2. every ``id`` is unique;
3. every ``parent`` resolves to an existing entry id (or is null);
4. every ``evidence`` path exists in the repository;
5. every ``decoder`` symbol is importable (Python ``module:function``)
   or greppable (Rust ``path`` or ``path:symbol``);
6. every coverage claim that states a number cites a source file that
   exists, and every coverage source resolves.

It checks structure only: it never judges whether a claim is *true*,
which is the evidence notes' job. Exit 1 on any violation.

Stdlib-only, read-only, deterministic; run with ``python3 -I``.

    python3 -I scripts/triage/check_format_dictionary.py
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
from pathlib import Path

DICTIONARY = Path("docs/format/dictionary.json")
SCHEMA = Path("docs/format/dictionary.schema.json")

_TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_type(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    expected = _TYPE_MAP.get(name)
    if expected is None:
        return True  # an unknown type keyword is not enforced
    return isinstance(value, expected)


def validate_schema(value, schema: dict, root_schema: dict, path: str) -> list[str]:
    """Validate ``value`` against a JSON-Schema subset; return violations."""
    violations: list[str] = []

    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/"):
            return [f"{path}: unsupported $ref {ref!r}"]
        target = root_schema
        for part in ref[2:].split("/"):
            target = target[part]
        return validate_schema(value, target, root_schema, path)

    if "oneOf" in schema:
        matches = [
            option
            for option in schema["oneOf"]
            if not validate_schema(value, option, root_schema, path)
        ]
        if len(matches) != 1:
            violations.append(
                f"{path}: value matches {len(matches)} of the oneOf branches (expected 1)"
            )
        return violations

    if "const" in schema and value != schema["const"]:
        violations.append(f"{path}: {value!r} != const {schema['const']!r}")

    if "enum" in schema and value not in schema["enum"]:
        violations.append(f"{path}: {value!r} not in enum {schema['enum']}")

    type_names = _as_list(schema.get("type"))
    if type_names and not any(_is_type(value, name) for name in type_names):
        violations.append(f"{path}: {value!r} is not of type {type_names}")
        return violations

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            violations.append(f"{path}: string shorter than minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            violations.append(f"{path}: {value!r} does not match {schema['pattern']!r}")

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            violations.append(f"{path}: array shorter than minItems {schema['minItems']}")
        item_schema = schema.get("items")
        if item_schema is not None:
            for index, item in enumerate(value):
                violations.extend(
                    validate_schema(item, item_schema, root_schema, f"{path}[{index}]")
                )

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                violations.append(f"{path}: missing required property {key!r}")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                violations.extend(
                    validate_schema(item, properties[key], root_schema, f"{path}.{key}")
                )
            elif schema.get("additionalProperties") is False:
                violations.append(f"{path}: unexpected property {key!r}")
            elif isinstance(schema.get("additionalProperties"), dict):
                violations.extend(
                    validate_schema(
                        item, schema["additionalProperties"], root_schema, f"{path}.{key}"
                    )
                )
    return violations


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def check_decoder(decoder, root: Path, entry_id: str) -> list[str]:
    """Check a decoder object's Python symbol imports and Rust path greps."""
    violations: list[str] = []
    if decoder is None:
        return violations
    python = decoder.get("python")
    if python:
        module_name, _, symbol = python.partition(":")
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001 - report, do not crash
            violations.append(f"{entry_id}: cannot import {module_name!r}: {exc}")
        else:
            if symbol and not hasattr(module, symbol):
                violations.append(
                    f"{entry_id}: {module_name!r} has no symbol {symbol!r}"
                )
    rust = decoder.get("rust")
    if rust:
        path_text, _, symbol = rust.partition(":")
        rust_path = root / path_text
        if not rust_path.is_file():
            violations.append(f"{entry_id}: rust twin {path_text!r} does not exist")
        elif symbol:
            text = rust_path.read_text(encoding="utf-8", errors="replace")
            if symbol not in text:
                violations.append(
                    f"{entry_id}: rust twin {path_text!r} does not contain {symbol!r}"
                )
    return violations


def check_dictionary(root: Path) -> list[str]:
    """Run every dictionary check under ``root``; return violations."""
    violations: list[str] = []
    dictionary_path = root / DICTIONARY
    schema_path = root / SCHEMA
    if not dictionary_path.is_file():
        return [f"{DICTIONARY} does not exist"]
    if not schema_path.is_file():
        return [f"{SCHEMA} does not exist"]

    data = json.loads(dictionary_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    violations.extend(validate_schema(data, schema, schema, "dictionary"))

    entries = data.get("entries", [])
    ids: set[str] = set()
    for entry in entries:
        entry_id = entry.get("id", "<missing id>")
        if entry_id in ids:
            violations.append(f"duplicate id {entry_id!r}")
        ids.add(entry_id)

    for entry in entries:
        entry_id = entry.get("id", "<missing id>")
        parent = entry.get("parent")
        if parent is not None and parent not in ids:
            violations.append(f"{entry_id}: parent {parent!r} does not resolve")

        for evidence in entry.get("evidence", []):
            if not (root / evidence).is_file():
                violations.append(f"{entry_id}: evidence {evidence!r} does not exist")

        for claim in entry.get("coverage", []):
            source = claim.get("source", "")
            text = claim.get("claim", "")
            if not source:
                violations.append(f"{entry_id}: coverage claim has no source: {text!r}")
            elif not (root / source).is_file():
                violations.append(
                    f"{entry_id}: coverage source {source!r} does not exist"
                )
            elif re.search(r"\d", text) and not source:
                violations.append(
                    f"{entry_id}: numeric coverage claim cites no source: {text!r}"
                )

        violations.extend(check_decoder(entry.get("decoder"), root, entry_id))

    return violations


def summarize(root: Path) -> str:
    data = json.loads((root / DICTIONARY).read_text(encoding="utf-8"))
    entries = data["entries"]
    from collections import Counter

    layers = Counter(entry["semantic_layer"] for entry in entries)
    confidence = Counter(entry["confidence"] for entry in entries)
    gaps = sum(1 for entry in entries if entry["confidence"] in ("negative", "unknown"))
    layer_text = ", ".join(f"{name} {count}" for name, count in sorted(layers.items()))
    conf_text = ", ".join(f"{name} {count}" for name, count in sorted(confidence.items()))
    return (
        f"entries {len(entries)} | layers: {layer_text} | confidence: {conf_text} | gaps {gaps}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=repo_root(),
        help="repository root (default: the checkout this script lives in)",
    )
    args = parser.parse_args(argv)
    violations = check_dictionary(args.root)
    if violations:
        print("violations:")
        for violation in violations:
            print(f"  - {violation}")
        return 1
    print(f"ok: {summarize(args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
