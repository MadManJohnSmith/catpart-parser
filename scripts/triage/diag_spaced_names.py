#!/usr/bin/env python3
"""Spaced names: the character classes the spec-tree framing law cannot see.

Read-only byte analysis over the **dev split only** of the corpus manifest
(``split == "dev"``; the held-out split is filtered out before any path is
built and is never opened).  It measures the widened name law of
``catpart.parametric.scan_spec_tree`` (F-03, dyn-42) against the identifier
law (F-01, dyn-14):

- **classes**: every length-anchored candidate run (`L = strlen + 1`, 4..40)
  that carries a byte outside the identifier charset ``[A-Za-z0-9_.-]`` is
  classified by the new bytes it uses -- space, parentheses, UTF-8 high
  bytes, and their combinations -- and partitioned by the verdict of the
  widened law: admitted (with the name-table context ``next``/``prev``/``fe``
  that admitted it), no context, overlap with an identifier frame,
  identifier continuation, not a printable UTF-8 name, or too short an
  identifier core;
- **before/after**: for every dev file, the framed names and the typed
  items (features, parameters, constraints, unknowns) of the identifier law
  (the baseline decoder from ``--baseline-ref``) against the widened law;
- **regression**: on a seeded sample of 80 dev parts, the baseline items
  must all survive unchanged in the widened output -- only additions are
  allowed (``removed`` and ``changed`` must be 0);
- **control**: a seeded pseudo-random 4 KiB window per file measures the
  chance rate of both laws on uniform bytes (the false-positive control of
  the widened charset).

A constraint is counted exactly as ``catpart.describe`` counts it: a
product item whose name has the ``.N`` shape and a constraint prefix
(``catpart.fixtures_assembly.is_constraint_name``); parts carry none.

Chunked run (one corpus file at a time; each chunk is a fresh process under
a 4 GB address-space limit, so the run fits a shared machine)::

    for offset in $(seq 0 40 1740); do
      ( ulimit -Sv 4000000
        .venv/bin/python -I scripts/triage/diag_spaced_names.py \
          --scratch /tmp/spaced-names --offset "$offset" --limit 40 \
          --baseline-ref fca26e0 )
    done
    .venv/bin/python -I scripts/triage/diag_spaced_names.py \
      --scratch /tmp/spaced-names --assemble

Outputs (``docs/evidence/data/``): ``spaced-names-classes.csv`` (long format:
one row per class x metric), ``spaced-names-before-after.csv`` (one row per
dev file) and ``spaced-names-regression.csv`` (one row per sampled part).
Every number in the evidence note is a row there.  Deterministic: manifest
order, seeded sample and control, no wall-clock input.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import json
import os
import random
import subprocess
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")
BASELINE_PATH = "src/catpart/parametric/spec_tree.py"

sys.path.insert(0, os.path.join(ROOT, "src"))

from catpart.fixtures_assembly import DOT_SHAPE, is_constraint_name  # noqa: E402
from catpart.parametric import scan_spec_tree  # noqa: E402
from catpart.parametric.spec_tree import (  # noqa: E402
    _chain_neighbour,
    _name_text,
    framed_names,
    MAX_LEN,
    MIN_LEN,
    NAME_CHARS,
    NAME_RE_EXTENDED,
)

#: The new-byte classes of the widened charset, in report order.
CLASSES = (
    "space",
    "paren",
    "non-ascii",
    "space+paren",
    "space+non-ascii",
    "paren+non-ascii",
    "space+paren+non-ascii",
)
#: Per-class metrics: the candidate partition and the admission contexts.
CLASS_METRICS = (
    "items",
    "admitted",
    "chain_next",
    "chain_prev",
    "chain_fe",
    "no_context",
    "overlap",
    "continuation",
    "not_name",
    "short_core",
    "example",
)
#: Control metrics (uniform pseudo-random byte windows).
CONTROL_METRICS = ("windows", "bytes", "old_frames", "widened_frames")

#: The seeded regression sample: 80 dev parts.
REGRESSION_SEED = 20261207
REGRESSION_SAMPLE = 80
#: The seeded precision sample: 60 dev parts, every admitted name reviewed.
PRECISION_SEED = 20261208
PRECISION_SAMPLE = 60
#: The seeded control window per dev file.
CONTROL_WINDOW = 4096
CONTROL_SEED = 20261207

#: The per-class metrics of a sample row (the 60-part precision view).
SAMPLE_METRICS = (
    "parts",
    "admitted",
    "chain_next",
    "chain_prev",
    "chain_fe",
    "distinct",
    "periodic_flagged",
)

BEFORE_AFTER_FIELDS = [
    "sha16",
    "path",
    "kind",
    "size",
    "framed_before",
    "framed_after",
    "features_before",
    "features_after",
    "parameters_before",
    "parameters_after",
    "constraints_before",
    "constraints_after",
    "unknown_before",
    "unknown_after",
    "widened_admitted",
]
REGRESSION_FIELDS = [
    "sha16",
    "path",
    "old_items",
    "new_items",
    "added",
    "removed",
    "changed",
    "identical",
    "status",
]
CLASSES_FIELDS = ["row_kind", "class", "metric", "value", "text"]


# --------------------------------------------------------------------------
# manifest


def load_dev_rows(corpus_root):
    """All dev-split rows in manifest order (held-out rows are never opened)."""
    rows = []
    with open(MANIFEST, newline="") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev":
                continue
            rows.append(
                {
                    "sha16": row["sha256"][:16],
                    "path": row["path"],
                    "kind": row["kind"],
                    "size": int(row["size_bytes"]),
                    "local": os.path.join(corpus_root, row["local_path"]),
                }
            )
    return rows


# --------------------------------------------------------------------------
# baseline decoder (the identifier law before the widening)


def load_baseline(ref):
    """Import the spec-tree decoder as committed at ``ref`` (a git revision)."""
    source = subprocess.check_output(
        ["git", "show", f"{ref}:{BASELINE_PATH}"], cwd=ROOT, text=True
    )
    module = types.ModuleType(f"baseline_spec_tree_{ref}")
    sys.modules[module.__name__] = module
    exec(compile(source, f"{ref}:{BASELINE_PATH}", "exec"), module.__dict__)
    return module


# --------------------------------------------------------------------------
# item census


def item_counts(items, kind):
    """(features, parameters, constraints, unknowns) of one item list."""
    features = parameters = unknown = 0
    constraints = 0
    for item in items:
        if item.kind == "feature":
            features += 1
        elif item.kind == "parameter":
            parameters += 1
        else:
            unknown += 1
        if (
            kind == "product"
            and DOT_SHAPE.match(item.name)
            and is_constraint_name(item.name)
        ):
            constraints += 1
    return features, parameters, constraints, unknown


def item_key(item):
    return (item.name, item.kind, item.tag, item.value, item.offset, item.confidence)


# ---------------------------------------------------------------------------
# candidate classes and their verdicts


def class_of(run):
    """The new-byte class of a run (it carries at least one new byte)."""
    parts = []
    if b" " in run:
        parts.append("space")
    if b"(" in run or b")" in run:
        parts.append("paren")
    if any(byte >= 0x80 for byte in run):
        parts.append("non-ascii")
    return "+".join(parts)


def empty_classes():
    return {name: dict.fromkeys(CLASS_METRICS, 0) for name in CLASSES}


def periodic(text: str, k: int = 3, limit: int = 4) -> bool:
    """Whether a short substring repeats many times (a review flag, not a verdict)."""
    counts = collections.Counter(
        text[index : index + k] for index in range(len(text) - k + 1)
    )
    return bool(counts) and max(counts.values()) >= limit


def classify(data, old_names, counters, examples):
    """Partition every widened candidate of one buffer into its class bucket.

    The partition order is fixed: overlap with an identifier frame, not a
    printable UTF-8 name, too short an identifier core, identifier
    continuation, then the name-table context (next/prev/fe) or no context.
    The admitted count is exactly ``extended_names``' count (the same
    predicates, documented order only).  Returns the admitted
    ``(context, text)`` list of the buffer.
    """
    spans = [(offset, offset + length - 1) for offset, length, _ in old_names]
    starts = [span[0] for span in spans]
    admitted = []
    for match in NAME_RE_EXTENDED.finditer(data):
        start, end = match.span()
        anchor = start - 1
        if anchor < 0:
            continue
        length = data[anchor]
        if not MIN_LEN <= length <= MAX_LEN or anchor + length > end:
            continue
        run = data[start : anchor + length]
        stripped = run.translate(None, NAME_CHARS)
        if not stripped:
            continue
        row = counters[class_of(run)]
        row["items"] += 1
        index = bisect.bisect_right(starts, start) - 1
        if index >= 0 and spans[index][1] > start:
            row["overlap"] += 1
            continue
        if index + 1 < len(spans) and spans[index + 1][0] < start + len(run):
            row["overlap"] += 1
            continue
        text = _name_text(run)
        if text is None:
            row["not_name"] += 1
            continue
        if len(run) - len(stripped) < 4:
            row["short_core"] += 1
            continue
        if anchor + length < len(data) and data[anchor + length] in NAME_CHARS:
            row["continuation"] += 1
            continue
        context = _chain_neighbour(data, start, length, 0, len(data))
        if context is None:
            row["no_context"] += 1
            continue
        row["admitted"] += 1
        row[f"chain_{context}"] += 1
        examples[class_of(run)][text] += 1
        admitted.append((context, text))
    return admitted


# --------------------------------------------------------------------------
# control: uniform pseudo-random byte windows


def lcg_bytes(seed, size):
    """Deterministic pseudo-random bytes (the fixture generator's LCG)."""
    state = seed
    out = bytearray()
    for _ in range(size):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        out.append((state >> 16) & 0xFF)
    return bytes(out)


def control_window(sha16):
    """One seeded 4 KiB uniform window for a file: (old frames, widened frames)."""
    data = lcg_bytes(int(sha16, 16) ^ CONTROL_SEED, CONTROL_WINDOW)
    old = list(framed_names(data))
    widened = 0
    spans = [(offset, offset + length - 1) for offset, length, _ in old]
    starts = [span[0] for span in spans]
    for match in NAME_RE_EXTENDED.finditer(data):
        start, end = match.span()
        anchor = start - 1
        if anchor < 0:
            continue
        length = data[anchor]
        if not MIN_LEN <= length <= MAX_LEN or anchor + length > end:
            continue
        run = data[start : anchor + length]
        stripped = run.translate(None, NAME_CHARS)
        if not stripped or len(run) - len(stripped) < 4:
            continue
        index = bisect.bisect_right(starts, start) - 1
        if index >= 0 and spans[index][1] > start:
            continue
        if index + 1 < len(spans) and spans[index + 1][0] < start + len(run):
            continue
        if anchor + length < len(data) and data[anchor + length] in NAME_CHARS:
            continue
        if _name_text(run) is None:
            continue
        if _chain_neighbour(data, start, length, 0, len(data)) is None:
            continue
        widened += 1
    return len(old), widened


# --------------------------------------------------------------------------
# one file


def scan_file(row, baseline):
    """The per-file measurement row (plus the regression counters)."""
    with open(row["local"], "rb") as handle:
        data = handle.read()
    old = list(framed_names(data))
    if baseline is not None:
        before_items = list(baseline.scan_spec_tree(data).items)
    else:
        before_items = None
    after = scan_spec_tree(data)
    after_items = list(after.items)
    old_offsets = {frame[0] for frame in old}
    extended_offsets = {
        item.offset for item in after_items if item.offset not in old_offsets
    }
    kept = [item for item in after_items if item.offset not in extended_offsets]
    if before_items is None:
        before_items = kept
    before = item_counts(before_items, row["kind"])
    after_counts = item_counts(after_items, row["kind"])
    identical = changed = 0
    removed = len(before_items) - len(kept)
    for old_item, new_item in zip(before_items, kept):
        if item_key(old_item) == item_key(new_item):
            identical += 1
        else:
            changed += 1
    filed_row = {
        "sha16": row["sha16"],
        "path": row["path"],
        "kind": row["kind"],
        "size": row["size"],
        "framed_before": len(before_items),
        "framed_after": len(after_items),
        "features_before": before[0],
        "features_after": after_counts[0],
        "parameters_before": before[1],
        "parameters_after": after_counts[1],
        "constraints_before": before[2],
        "constraints_after": after_counts[2],
        "unknown_before": before[3],
        "unknown_after": after_counts[3],
        "widened_admitted": len(extended_offsets),
        "old_items": len(before_items),
        "new_items": len(after_items),
        "added": len(after_items) - len(before_items),
        "removed": removed,
        "changed": changed,
        "identical": identical,
    }
    return filed_row, data, old


# --------------------------------------------------------------------------
# scan mode (one chunk)


def chunk_scan(args):
    rows = load_dev_rows(args.corpus_root)
    chunk = rows[args.offset : args.offset + args.limit]
    if not chunk:
        raise SystemExit(f"no dev rows at offset {args.offset}")
    parts = [row for row in rows if row["kind"] == "part"]
    precision_shas = {
        row["sha16"]
        for row in random.Random(PRECISION_SEED).sample(
            parts, min(PRECISION_SAMPLE, len(parts))
        )
    }
    baseline = load_baseline(args.baseline_ref)
    counters = empty_classes()
    examples = {name: collections.Counter() for name in CLASSES}
    control = dict.fromkeys(CONTROL_METRICS, 0)
    precision = dict.fromkeys(SAMPLE_METRICS, 0)
    precision_names = collections.Counter()
    files = []
    for row in chunk:
        filed, data, old = scan_file(row, baseline)
        files.append(filed)
        admitted = classify(data, old, counters, examples)
        if row["sha16"] in precision_shas:
            precision["parts"] += 1
            for context, text in admitted:
                precision["admitted"] += 1
                precision[f"chain_{context}"] += 1
                precision_names[text] += 1
                if periodic(text):
                    precision["periodic_flagged"] += 1
        old_frames, widened_frames = control_window(row["sha16"])
        control["windows"] += 1
        control["bytes"] += CONTROL_WINDOW
        control["old_frames"] += old_frames
        control["widened_frames"] += widened_frames
        del data
    precision["distinct"] = len(precision_names)
    document = {
        "offset": args.offset,
        "limit": len(chunk),
        "baseline_ref": args.baseline_ref,
        "files": files,
        "classes": counters,
        "examples": {name: dict(counter) for name, counter in examples.items()},
        "control": control,
        "precision": precision,
        "precision_names": dict(precision_names),
    }
    os.makedirs(args.scratch, exist_ok=True)
    path = os.path.join(args.scratch, f"chunk-{args.offset:05d}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(document, handle, sort_keys=True, indent=1)
    print(f"wrote {path} ({len(chunk)} files)")


# --------------------------------------------------------------------------
# assemble mode


def write_csv(path, fields, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})
    print(f"wrote {path} ({len(rows)} rows)")


def chunk_documents(scratch):
    paths = sorted(
        name
        for name in os.listdir(scratch)
        if name.startswith("chunk-") and name.endswith(".json")
    )
    if not paths:
        raise SystemExit(f"no chunk files in {scratch}")
    documents = []
    for name in paths:
        with open(os.path.join(scratch, name), encoding="utf-8") as handle:
            documents.append(json.load(handle))
    documents.sort(key=lambda document: document["offset"])
    return documents


def assemble(args):
    rows = load_dev_rows(args.corpus_root)
    documents = chunk_documents(args.scratch)
    expected = 0
    files = []
    for document in documents:
        if document["offset"] != expected:
            raise SystemExit(
                f"chunk gap: expected offset {expected}, got {document['offset']}"
            )
        expected += document["limit"]
        files.extend(document["files"])
    if [row["sha16"] for row in files] != [row["sha16"] for row in rows]:
        raise SystemExit("chunks do not cover the dev manifest exactly once, in order")
    classes = empty_classes()
    examples = {name: collections.Counter() for name in CLASSES}
    control = dict.fromkeys(CONTROL_METRICS, 0)
    precision = dict.fromkeys(SAMPLE_METRICS, 0)
    precision_names = collections.Counter()
    for document in documents:
        for name in CLASSES:
            for metric, value in document["classes"][name].items():
                classes[name][metric] += value
            examples[name].update(document["examples"].get(name, {}))
        for metric in CONTROL_METRICS:
            control[metric] += document["control"][metric]
        for metric in (
            "parts",
            "admitted",
            "chain_next",
            "chain_prev",
            "chain_fe",
            "periodic_flagged",
        ):
            precision[metric] += document["precision"][metric]
        precision_names.update(document["precision_names"])
    precision["distinct"] = len(precision_names)
    class_rows = []
    for name in CLASSES:
        row = {"row_kind": "class", "class": name}
        for metric in (
            "items",
            "admitted",
            "chain_next",
            "chain_prev",
            "chain_fe",
            "no_context",
            "overlap",
            "continuation",
            "not_name",
            "short_core",
        ):
            class_rows.append({**row, "metric": metric, "value": classes[name][metric]})
        if examples[name]:
            text, count = max(
                examples[name].items(), key=lambda entry: (entry[1], entry[0])
            )
            class_rows.append(
                {**row, "metric": "example", "value": count, "text": text}
            )
    for metric in CONTROL_METRICS:
        class_rows.append(
            {
                "row_kind": "control",
                "class": "lcg-window",
                "metric": metric,
                "value": control[metric],
            }
        )
    for metric in SAMPLE_METRICS:
        class_rows.append(
            {
                "row_kind": "sample",
                "class": "60-parts",
                "metric": metric,
                "value": precision[metric],
            }
        )
    for text in sorted(precision_names):
        class_rows.append(
            {
                "row_kind": "sample",
                "class": "60-parts",
                "metric": "name",
                "value": precision_names[text],
                "text": text,
            }
        )
    write_csv(
        os.path.join(args.out_dir, "spaced-names-classes.csv"),
        CLASSES_FIELDS,
        class_rows,
    )
    write_csv(
        os.path.join(args.out_dir, "spaced-names-before-after.csv"),
        BEFORE_AFTER_FIELDS,
        files,
    )
    parts = [row for row in rows if row["kind"] == "part"]
    sample = random.Random(REGRESSION_SEED).sample(
        parts, min(REGRESSION_SAMPLE, len(parts))
    )
    by_sha = {row["sha16"]: row for row in files}
    regression = []
    for part in sorted(sample, key=lambda row: row["sha16"]):
        filed = by_sha[part["sha16"]]
        status = (
            "identical-additions"
            if filed["removed"] == 0
            and filed["changed"] == 0
            and filed["identical"] == filed["old_items"]
            and filed["added"] == filed["new_items"] - filed["old_items"]
            else "FAIL"
        )
        regression.append(
            {
                "sha16": part["sha16"],
                "path": part["path"],
                "old_items": filed["old_items"],
                "new_items": filed["new_items"],
                "added": filed["added"],
                "removed": filed["removed"],
                "changed": filed["changed"],
                "identical": filed["identical"],
                "status": status,
            }
        )
    write_csv(
        os.path.join(args.out_dir, "spaced-names-regression.csv"),
        REGRESSION_FIELDS,
        regression,
    )
    failures = sum(1 for row in regression if row["status"] != "identical-additions")
    if failures:
        raise SystemExit(f"regression: {failures} sampled parts failed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--corpus-root",
        default=os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"),
    )
    parser.add_argument(
        "--scratch",
        default="/tmp/spaced-names",
        help="chunk directory (written by scan mode, read by --assemble)",
    )
    parser.add_argument("--out-dir", default=DATA_DIR)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument(
        "--baseline-ref",
        default=None,
        help="git revision of the pre-widening decoder (the regression's before)",
    )
    parser.add_argument(
        "--assemble",
        action="store_true",
        help="merge the chunk files into the committed CSVs",
    )
    args = parser.parse_args(argv)
    if args.assemble:
        assemble(args)
    else:
        if not args.baseline_ref:
            parser.error("scan mode needs --baseline-ref (the pre-widening revision)")
        chunk_scan(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
