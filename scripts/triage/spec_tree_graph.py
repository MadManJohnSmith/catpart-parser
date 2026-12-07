#!/usr/bin/env python3
"""Spec-tree graph: definition/reference roles and feature dependency (dyn-20).

Read-only byte analysis over the **dev split** of the corpus manifest
(``split == "dev"`` only; the held-out split is never opened).  It pushes the
dyn-14 negative (``2026-12-06-spec-tree-forensics.md`` §5.5) with two better
models of the CATIA parametric record stream:

- **pointer model**: the record form ``80 <u16 object> <u16 attr>`` (and the
  class suffix ``e8 <u16 class> 01``).  The first ``80 <object> <attr>``
  occurrence that starts exactly at a framed name's end is the *definition*
  of that object id; every later occurrence is a *reference*.  References
  are attributed to the nearest preceding framed name within a bounded
  window, which yields a directed name graph (referrer -> defined object);
- **name-index model**: the token ``32 <u32le>`` whose value is smaller than
  the file's framed-name count is a reference to the file-wide name
  dictionary (validated by the attribute sequences it yields).  Feature
  instance names (``Pad.1``, ``Sketch.2`` ...) are counted as targets.

Per file the script measures the graph (parent uniqueness, acyclicity,
before-child order), compares the derived order with the numeric instance
suffixes (``Pad.1``, ``Pad.2`` ...), and classifies the file layout
(dictionary vs interleaved names) because the two layouts expose different
record structure.  Adjacent revisions of the same file (the git history
harvest, ``manifests/revision-manifest.csv``) are the free experiment: when
a feature is added the diff must show its name, its id and its parent's
reference to it.

Every aggregate is written to ``docs/evidence/data/spec-tree-graph-*.csv``.
The pass is deterministic (manifest order, no randomness) and streams one
corpus file at a time; the dispatcher wraps it in a 4 GB memory scope.

Run::

    .venv/bin/python -I scripts/triage/spec_tree_graph.py
    .venv/bin/python -I scripts/triage/spec_tree_graph.py --limit 20
    .venv/bin/python -I scripts/triage/spec_tree_graph.py --anchor <sha16>

Binaries are never written or committed.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
REVISION_MANIFEST = os.path.join(ROOT, "manifests", "revision-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

#: The measured feature-type vocabulary (docs/evidence/2026-11-22-feature-tree.md).
FEATURE_TYPES = (
    "Axis",
    "Boundary",
    "Chamfer",
    "Circle",
    "Curve",
    "EdgeFillet",
    "Hole",
    "Line",
    "Mirror",
    "Offset",
    "Pad",
    "Pattern",
    "Plane",
    "Point",
    "Pocket",
    "Rib",
    "Sketch",
)
_FEATURE_FULL_RE = re.compile(
    r"^(?:" + "|".join(FEATURE_TYPES) + r")(?:\.\d+|\d+)?$"
)
#: A numbered instance: ``Pad.1`` (the writer's usual form) or ``Pad1`` (the
#: old form measured by the framing anchors).  Bare ``Pad`` has no number.
_FEATURE_INSTANCE_RE = re.compile(
    r"^(" + "|".join(FEATURE_TYPES) + r")(?:\.(\d+)|(\d+))$"
)

#: The name charset of the framing law and its pinned length bound.
NAME_CHARS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
NAME_RE = re.compile(b"[" + NAME_CHARS + b"]{2,64}")
MIN_LEN = 4
MAX_LEN = 40

#: Pointer token ``80 <u16 object> <u16 attr>`` and the class suffix
#: ``e8 <u16 class> 01`` / ``e9 <u16 class> 04 01`` that close a typed record.
POINTER_RE = re.compile(rb"\x80(..)(..)", re.S)
CLASS_RE = re.compile(rb"\xe8(..)\x01", re.S)
CLASS_E9_RE = re.compile(rb"\xe9(..)\x04\x01", re.S)
NAME_INDEX_RE = re.compile(rb"\x32(....)", re.S)

#: A pointer attribute is a real record attribute only when the suffix
#: repeats: a random ``80 <u16>`` inside float payload has a one-off suffix.
MIN_ATTR_COUNT = 5
#: A reference belongs to the nearest preceding name only within this gap.
OWNER_WINDOW = 64
#: A definition must start exactly at the name's end (gap 0).
DEF_GAP = 0
#: Layout classes by the fraction of names adjacent to the next name.
TABLE_LAYOUT = 0.50
INTERLEAVED_LAYOUT = 0.20


# --------------------------------------------------------------------------
# manifest


def load_manifest(corpus_root):
    """Dev-split rows only, keyed by manifest path.

    The held-out split is filtered out before any path is built, so no
    held-out file can be opened by this script.
    """
    out = {}
    with open(MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev":
                continue
            out[row["path"]] = {
                "sha256": row["sha256"],
                "sha16": row["sha256"][:16],
                "kind": row["kind"],
                "repo": row["repo"],
                "path": row["path"],
                "basename": os.path.basename(row["path"]),
                "size": int(row["size_bytes"]),
                "local": os.path.join(corpus_root, row["local_path"]),
            }
    return out


# --------------------------------------------------------------------------
# framing


def framed_names(data, lo=0, hi=None):
    """Yield ``(offset, length_byte, name_text)`` for every framed name.

    The measured law: a length byte ``L`` (4..40) immediately followed by
    exactly ``L - 1`` name-charset bytes, and the run is maximal in the name
    charset.  ``offset`` is the first name byte (the length byte is at
    ``offset - 1``).
    """
    if hi is None:
        hi = len(data)
    for match in NAME_RE.finditer(data, lo, hi):
        run = match.group()
        start = match.start()
        length = len(run) + 1
        if not MIN_LEN <= length <= MAX_LEN:
            continue
        if start < 1 or data[start - 1] != length:
            continue
        yield start, length, run.decode("ascii", "replace")


def name_end(offset, length):
    """The offset just past a framed name (its length byte is at -1)."""
    return offset + length - 1


def adjacency_fraction(names):
    """Fraction of names immediately followed by another framed name."""
    if len(names) < 2:
        return 0.0
    adjacent = 0
    for index in range(len(names) - 1):
        offset, length, _text = names[index]
        if names[index + 1][0] - name_end(offset, length) <= 2:
            adjacent += 1
    return adjacent / (len(names) - 1)


def layout_class(fraction):
    """``table`` / ``interleaved`` / ``mixed`` from the adjacency fraction."""
    if fraction >= TABLE_LAYOUT:
        return "table"
    if fraction <= INTERLEAVED_LAYOUT:
        return "interleaved"
    return "mixed"


# --------------------------------------------------------------------------
# tokens


def pointer_occurrences(data):
    """Every ``80 <u16 object> <u16 attr>`` occurrence as a list.

    Returns ``(offset, object_id, attr)`` in byte order.  ``80`` alone is
    far too common inside float payload, so callers keep only occurrences
    whose ``attr`` repeats (``frequent_attrs``).
    """
    return [
        (match.start(), int.from_bytes(match.group(1), "little"),
         int.from_bytes(match.group(2), "little"))
        for match in POINTER_RE.finditer(data)
    ]


def frequent_attrs(pointers, min_count=MIN_ATTR_COUNT):
    """The attrs that repeat after a pointer: a measured per-file vocabulary."""
    counts = collections.Counter(attr for _offset, _oid, attr in pointers)
    return {attr for attr, count in counts.items() if count >= min_count}


def name_index_refs(data, name_count):
    """``32 <u32le>`` references into the file-wide name dictionary."""
    return [
        (match.start(), int.from_bytes(match.group(1), "little"))
        for match in NAME_INDEX_RE.finditer(data)
        if int.from_bytes(match.group(1), "little") < name_count
    ]


def class_records(data):
    """``e8 <u16 class> 01`` and ``e9 <u16 class> 04 01`` class tokens."""
    tokens = [
        (match.start(), int.from_bytes(match.group(1), "little"))
        for match in CLASS_RE.finditer(data)
    ]
    tokens.extend(
        (match.start(), int.from_bytes(match.group(1), "little"))
        for match in CLASS_E9_RE.finditer(data)
    )
    return sorted(tokens)


def index_lift(index_names, names, top=3):
    """Top name-index targets with their lift over a uniform-index null.

    Under a uniform random index the expected hits of a name with
    dictionary frequency ``f`` is ``refs * f / name_count``; a real
    dictionary reference concentrates far above that.  Returns
    ``(summary, top_count, top_lift)``.
    """
    if not index_names:
        return "", 0, 0.0
    counts = collections.Counter(index_names)
    dictionary = collections.Counter(text for _o, _l, text in names)
    name, observed = counts.most_common(1)[0]
    expected = len(index_names) * dictionary[name] / len(names)
    lift = observed / expected if expected else 0.0
    parts = [f"{text}:{count}" for text, count in counts.most_common(top)]
    return ";".join(parts), observed, lift


# --------------------------------------------------------------------------
# definition / reference roles


def resolve_roles(occurrences, names, attrs):
    """Split pointer occurrences into definitions and references.

    A *definition* is the first occurrence of an object id that starts
    exactly at a framed name's end and carries a repeated attribute (a
    one-off suffix is float payload, not a record).  Every later occurrence
    of a defined id is a *reference*.  Returns ``(defs, refs)`` with
    ``defs[id] = (name, offset)`` and ``refs = [(offset, id, attr)]``.
    """
    ends = {name_end(offset, length): text for offset, length, text in names}
    defs = {}
    refs = []
    for offset, object_id, attr in occurrences:
        if attr not in attrs:
            continue
        defined = defs.get(object_id)
        if defined is None:
            owner = ends.get(offset)
            if owner is not None:
                defs[object_id] = (owner, offset)
            continue
        if offset > defined[1]:
            refs.append((offset, object_id, attr))
    return defs, refs


def name_ends(names):
    """The sorted name-end offsets (for owner attribution)."""
    return [name_end(offset, length) for offset, length, _text in names]


def owner_index(offset, ends, window=OWNER_WINDOW):
    """Index of the nearest preceding name end within ``window``, or -1."""
    index = bisect.bisect_right(ends, offset) - 1
    if index < 0 or offset - ends[index] > window:
        return -1
    return index


def build_edges(refs, defs, names, window=OWNER_WINDOW):
    """Directed edges ``referrer -> defined object`` with their attr."""
    ends = name_ends(names)
    edges = []
    for offset, object_id, attr in refs:
        target = defs.get(object_id)
        if target is None:
            continue
        index = owner_index(offset, ends, window)
        if index < 0:
            continue
        referrer = names[index][2]
        if referrer == target[0]:
            continue
        edges.append((referrer, target[0], attr))
    return edges


# --------------------------------------------------------------------------
# graph metrics


def feature_type(name):
    """The feature type of a name (``Pad.1`` -> ``Pad``) or ``None``."""
    match = _FEATURE_INSTANCE_RE.match(name)
    if match:
        return match.group(1)
    if name in FEATURE_TYPES:
        return name
    return None


def instance_nodes(names):
    """Feature instance names (with a numeric suffix) in first-seen order."""
    seen = []
    known = set()
    for _offset, _length, text in names:
        if _FEATURE_INSTANCE_RE.match(text) and text not in known:
            known.add(text)
            seen.append(text)
    return seen


def graph_metrics(edges, nodes):
    """Parent uniqueness, acyclicity and edge count over the node set.

    ``nodes`` are the feature instance names; edges between them form the
    dependency graph.  A node with two distinct referrers violates the
    one-parent promise; a cycle violates the acyclic promise.
    """
    node_set = set(nodes)
    parents = collections.defaultdict(set)
    children = collections.defaultdict(set)
    feature_edges = 0
    for referrer, target, _attr in edges:
        if referrer in node_set and target in node_set:
            parents[target].add(referrer)
            children[referrer].add(target)
            feature_edges += 1
    multi_parent = sum(1 for item in parents.values() if len(item) > 1)
    one_parent = sum(1 for item in parents.values() if len(item) == 1)
    covered = len(parents)
    # iterative DFS three-colour cycle test
    colour = {}
    cyclic = False
    for root in sorted(node_set):
        if colour.get(root, 0):
            continue
        stack = [(root, iter(sorted(children.get(root, ()))))]
        colour[root] = 1
        while stack:
            node, iterator = stack[-1]
            advanced = False
            for child in iterator:
                state = colour.get(child, 0)
                if state == 1:
                    cyclic = True
                elif state == 0:
                    colour[child] = 1
                    stack.append((child, iter(sorted(children.get(child, ())))))
                    advanced = True
                    break
            if not advanced:
                colour[node] = 2
                stack.pop()
    return {
        "feature_edges": feature_edges,
        "nodes_with_parent": covered,
        "nodes_one_parent": one_parent,
        "nodes_multi_parent": multi_parent,
        "cyclic": cyclic,
    }


def suffix_order(names, order=None):
    """Per-type numeric suffix sequences in the given name order.

    ``order`` is a sequence of feature instance names; the default is
    first-seen byte order (the dyn-14 instance-ordering test).  Returns
    ``{type: [n, ...]}`` for types with at least two numbered instances.
    """
    if order is None:
        order = [text for _o, _l, text in names]
    by_type = collections.defaultdict(list)
    for text in order:
        match = _FEATURE_INSTANCE_RE.match(text)
        if match is None:
            continue
        number = int(match.group(2) or match.group(3))
        if number not in by_type[match.group(1)]:
            by_type[match.group(1)].append(number)
    return {typ: nums for typ, nums in by_type.items() if len(nums) >= 2}


def definition_order(names, defs):
    """Feature instance names ordered by their definition offset.

    Only instances that own a definition id can be ordered by the graph;
    the list is the derived feature order (parents are defined before
    their children by construction of the role split).
    """
    first_seen = {}
    for offset, _length, text in names:
        first_seen.setdefault(text, offset)
    ordered = []
    for object_id, (name, offset) in defs.items():
        if _FEATURE_INSTANCE_RE.match(name):
            ordered.append((offset, name))
    ordered.sort()
    return [name for _offset, name in ordered]


def order_match(sequences):
    """``(comparable, matching)`` type sequences in strictly increasing order."""
    comparable = len(sequences)
    matching = sum(
        1 for nums in sequences.values() if all(a < b for a, b in zip(nums, nums[1:]))
    )
    return comparable, matching


def acceptance(graph, node_count, comparable, matching, min_instances=3):
    """The dyn-20 acceptance test of one file, taken literally.

    Pass = at least ``min_instances`` feature instances, an acyclic graph,
    **exactly one parent for every instance**, and every comparable suffix
    sequence in numeric order.  A file without a comparable sequence fails
    the order half honestly instead of passing vacuously.
    """
    if node_count < min_instances:
        return False
    if graph["cyclic"] or graph["nodes_multi_parent"]:
        return False
    if graph["nodes_one_parent"] != node_count:
        return False
    if comparable == 0 or matching != comparable:
        return False
    return True


# --------------------------------------------------------------------------
# per-file scan


def scan_part(data, row):
    """One part's measurements: layout, roles, graph, name-index refs.

    Returns a compact dict: the per-file row plus the small edge list and
    the class-token ids.  The full token lists are aggregated here and
    dropped so the corpus pass stays flat in memory regardless of size.
    """
    names = list(framed_names(data))
    pointers = pointer_occurrences(data)
    attrs = frequent_attrs(pointers)
    defs, refs = resolve_roles(pointers, names, attrs)
    edges = build_edges(refs, defs, names)
    nodes = instance_nodes(names)
    graph = graph_metrics(edges, nodes)
    sequences = suffix_order(names)
    comparable, matching = order_match(sequences)
    derived = definition_order(names, defs)
    graph_sequences = suffix_order(names, derived)
    graph_comparable, graph_matching = order_match(graph_sequences)
    refs32 = name_index_refs(data, len(names))
    index_names = [names[index][2] for _offset, index in refs32]
    feature_hits = sum(1 for text in index_names if _FEATURE_INSTANCE_RE.match(text))
    dotted_hits = sum(1 for text in index_names if "." in text and _FEATURE_INSTANCE_RE.match(text))
    index_top, _index_top_count, index_lift_value = index_lift(index_names, names)
    classes = class_records(data)
    feature_def_names = sum(
        1 for name, _offset in defs.values() if _FEATURE_FULL_RE.match(name)
    )
    referenced_ids = {object_id for _o, object_id, _a in refs}
    feature_ref_names = len(
        {target[0] for object_id, target in defs.items()
         if object_id in referenced_ids and _FEATURE_FULL_RE.match(target[0])}
    )
    adjacency = adjacency_fraction(names)
    return {
        "row": row,
        "framed_names": len(names),
        "layout": layout_class(adjacency),
        "adjacency": adjacency,
        "pointer_occurrences": len(pointers),
        "pointer_attrs": len(attrs),
        "pointer_ids": len(defs),
        "pointer_refs": len(refs),
        "pointer_kept": sum(1 for _o, _i, attr in pointers if attr in attrs),
        "edges": edges,
        "feature_instances": len(nodes),
        "graph": graph,
        "comparable": comparable,
        "matching": matching,
        "derived_count": len(derived),
        "graph_comparable": graph_comparable,
        "graph_matching": graph_matching,
        "refs32_count": len(refs32),
        "index_top": index_top,
        "index_lift": index_lift_value,
        "feature_hits": feature_hits,
        "dotted_hits": dotted_hits,
        "feature_def_names": feature_def_names,
        "feature_ref_names": feature_ref_names,
        "class_count": len(classes),
        "class_ids": {object_id for _offset, object_id in classes},
        "def_ids": set(defs),
        "ref_ids": {object_id for _o, object_id, _a in refs},
    }


# --------------------------------------------------------------------------
# revision pairs


def load_revisions():
    """Pair-ready revision rows grouped by ``(repo, path)``, oldest first."""
    groups = collections.defaultdict(list)
    with open(REVISION_MANIFEST, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev" or row["pair_ready"] != "yes":
                continue
            groups[(row["repo"], row["path"])].append(row)
    for items in groups.values():
        items.sort(key=lambda item: item["commit_date"])
    return groups


def revision_rows(groups, corpus_root, limit=0):
    """Adjacent revision pairs where a framed feature name was added/removed."""
    rows = []
    for (repo, path), items in sorted(groups.items()):
        if not path.upper().endswith(".CATPART"):
            continue
        for index in range(len(items) - 1):
            row_a, row_b = items[index], items[index + 1]
            path_a = os.path.join(corpus_root, row_a["local_path"])
            path_b = os.path.join(corpus_root, row_b["local_path"])
            if not (os.path.exists(path_a) and os.path.exists(path_b)):
                continue
            with open(path_a, "rb") as fh:
                data_a = fh.read()
            with open(path_b, "rb") as fh:
                data_b = fh.read()
            names_a = list(framed_names(data_a))
            names_b = list(framed_names(data_b))
            set_a = {text for _o, _l, text in names_a}
            set_b = {text for _o, _l, text in names_b}
            added = [text for _o, _l, text in names_b if text not in set_a]
            removed = [text for _o, _l, text in names_a if text not in set_b]
            added_features = [text for text in added if _FEATURE_FULL_RE.match(text)]
            removed_features = [text for text in removed if _FEATURE_FULL_RE.match(text)]
            if not added_features and not removed_features:
                continue
            pointers_a = pointer_occurrences(data_a)
            pointers_b = pointer_occurrences(data_b)
            attrs_a = frequent_attrs(pointers_a)
            attrs_b = frequent_attrs(pointers_b)
            defs_a, _refs_a = resolve_roles(pointers_a, names_a, attrs_a)
            defs_b, refs_b = resolve_roles(pointers_b, names_b, attrs_b)
            ids_a = set(defs_a)
            ids_b = set(defs_b)
            new_ids = sorted(ids_b - ids_a)
            gone_ids = sorted(ids_a - ids_b)
            # Does an added feature name own a new definition, and is that
            # definition referenced elsewhere (its parent's pointer)?
            feature_defs = {
                object_id: name
                for object_id, (name, _offset) in defs_b.items()
                if name in added_features
            }
            referenced = {
                object_id: sum(1 for _o, oid, _a in refs_b if oid == object_id)
                for object_id in feature_defs
            }
            rows.append(
                {
                    "repo": repo,
                    "path": path,
                    "sha_a": row_a["blob_sha256"][:16],
                    "sha_b": row_b["blob_sha256"][:16],
                    "date_a": row_a["commit_date"],
                    "date_b": row_b["commit_date"],
                    "size_a": row_a["size_bytes"],
                    "size_b": row_b["size_bytes"],
                    "added_names": len(added),
                    "removed_names": len(removed),
                    "added_features": ";".join(added_features[:12]),
                    "removed_features": ";".join(removed_features[:12]),
                    "new_pointer_ids": len(new_ids),
                    "gone_pointer_ids": len(gone_ids),
                    "added_feature_defs": ";".join(
                        f"{name}=0x{object_id:04x}"
                        for object_id, name in sorted(feature_defs.items())[:8]
                    ),
                    "added_feature_refs": ";".join(
                        f"{feature_defs[object_id]}:{count}"
                        for object_id, count in sorted(referenced.items())[:8]
                    ),
                }
            )
            if limit and len(rows) >= limit:
                return rows
    return rows


# --------------------------------------------------------------------------
# CSV


def csv_write(path, rows, fieldnames=None):
    if not rows:
        return
    if fieldnames is None:
        fieldnames = []
        for row in rows:
            for key in row:
                if key not in fieldnames:
                    fieldnames.append(key)
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, restval="")
        writer.writeheader()
        writer.writerows(rows)


# --------------------------------------------------------------------------
# main


def run(args):
    corpus_root = args.corpus_root
    manifest = load_manifest(corpus_root)
    rows = sorted(manifest.values(), key=lambda item: item["path"])
    if args.anchor:
        rows = [item for item in rows if item["sha16"] == args.anchor]
        if not rows:
            print(f"anchor {args.anchor} not in the dev manifest", file=sys.stderr)
            return 1
    if args.limit:
        rows = rows[: args.limit]
    parts = [item for item in rows if item["kind"] == "part"]
    missing = 0
    scanned = 0
    file_rows = []
    edge_groups = collections.Counter()
    edge_files = collections.defaultdict(set)
    token_rows = collections.Counter()
    token_ids = collections.defaultdict(set)
    layouts = collections.Counter()
    for row in parts:
        if not os.path.exists(row["local"]):
            missing += 1
            continue
        with open(row["local"], "rb") as fh:
            data = fh.read()
        scan = scan_part(data, row)
        del data
        scanned += 1
        graph = scan["graph"]
        passed = acceptance(
            graph,
            scan["feature_instances"],
            scan["graph_comparable"],
            scan["graph_matching"],
        )
        layouts[scan["layout"]] += 1
        file_rows.append(
            {
                "sha16": row["sha16"],
                "path": row["path"],
                "repo": row["repo"],
                "size": row["size"],
                "framed_names": scan["framed_names"],
                "layout": scan["layout"],
                "adjacency": f"{scan['adjacency']:.4f}",
                "pointer_occurrences": scan["pointer_occurrences"],
                "pointer_attrs": scan["pointer_attrs"],
                "pointer_ids": scan["pointer_ids"],
                "pointer_refs": scan["pointer_refs"],
                "edges": len(scan["edges"]),
                "feature_instances": scan["feature_instances"],
                "feature_edges": graph["feature_edges"],
                "nodes_with_parent": graph["nodes_with_parent"],
                "nodes_one_parent": graph["nodes_one_parent"],
                "nodes_multi_parent": graph["nodes_multi_parent"],
                "cyclic": "yes" if graph["cyclic"] else "no",
                "suffix_comparable": scan["comparable"],
                "suffix_matching": scan["matching"],
                "derived_order_names": scan["derived_count"],
                "derived_comparable": scan["graph_comparable"],
                "derived_matching": scan["graph_matching"],
                "name_index_refs": scan["refs32_count"],
                "name_index_feature_hits": scan["feature_hits"],
                "name_index_dotted_hits": scan["dotted_hits"],
                "feature_def_names": scan["feature_def_names"],
                "feature_ref_names": scan["feature_ref_names"],
                "name_index_top": scan["index_top"],
                "name_index_top_lift": f"{scan['index_lift']:.2f}",
                "class_tokens": scan["class_count"],
                "acceptance": "pass" if passed else "fail",
            }
        )
        for referrer, target, _attr in scan["edges"]:
            referrer_type = feature_type(referrer) or "attr"
            target_type = feature_type(target) or "attr"
            key = (referrer_type, target_type)
            edge_groups[key] += 1
            edge_files[key].add(row["sha16"])
        token_rows["pointer"] += scan["pointer_occurrences"]
        token_rows["pointer_attr_kept"] += scan["pointer_kept"]
        token_rows["pointer_defs"] += scan["pointer_ids"]
        token_rows["pointer_refs"] += scan["pointer_refs"]
        token_rows["name_index"] += scan["refs32_count"]
        token_rows["name_index_feature"] += scan["feature_hits"]
        token_rows["class"] += scan["class_count"]
        token_ids["pointer"].update(scan["def_ids"])
        token_ids["pointer_ref"].update(scan["ref_ids"])
        token_ids["class"].update(scan["class_ids"])
        del scan
    edge_rows = [
        {
            "referrer_type": key[0],
            "target_type": key[1],
            "observations": count,
            "files": len(edge_files[key]),
            "verdict": "candidate" if key[0] != "attr" else "attribute-only",
        }
        for key, count in sorted(edge_groups.items(), key=lambda item: (-item[1], item[0]))
    ]
    token_summary = [
        {"family": "80-pointer", "form": "80 <u16 object> <u16 attr>",
         "occurrences": token_rows["pointer"],
         "distinct": len(token_ids["pointer"]),
         "files": scanned, "mapped_names": "",
         "feature_hits": "", "verdict": "candidate"},
        {"family": "80-pointer", "form": "definition (first at a name end)",
         "occurrences": token_rows["pointer_defs"],
         "distinct": len(token_ids["pointer"]),
         "files": scanned, "mapped_names": "",
         "feature_hits": "", "verdict": "confirmed (role split)"},
        {"family": "80-pointer", "form": "reference (later occurrence)",
         "occurrences": token_rows["pointer_refs"],
         "distinct": len(token_ids["pointer_ref"]),
         "files": scanned, "mapped_names": "",
         "feature_hits": "", "verdict": "confirmed (role split)"},
        {"family": "32-name-index", "form": "32 <u32le index> into framed names",
         "occurrences": token_rows["name_index"],
         "distinct": "", "files": scanned, "mapped_names": token_rows["name_index"],
         "feature_hits": token_rows["name_index_feature"],
         "verdict": "confirmed (attribute vocabulary) / negative (feature targets)"},
        {"family": "e8-class", "form": "e8 <u16 class> 01",
         "occurrences": token_rows["class"],
         "distinct": len(token_ids["class"]),
         "files": scanned, "mapped_names": "",
         "feature_hits": "", "verdict": "candidate (class namespace)"},
    ]
    if args.anchor or args.limit:
        # One-file probes and short runs stay cheap: the revision pass is
        # the full 721-pair walk, only meaningful on the complete run.
        rev_rows = []
    else:
        rev_rows = revision_rows(
            load_revisions(), corpus_root, limit=args.revision_limit
        )
    os.makedirs(args.out_dir, exist_ok=True)
    csv_write(os.path.join(args.out_dir, "spec-tree-graph-files.csv"), file_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-graph-edges.csv"), edge_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-graph-revisions.csv"), rev_rows)
    csv_write(os.path.join(args.out_dir, "spec-tree-graph-tokens.csv"), token_summary)
    passed = sum(1 for row in file_rows if row["acceptance"] == "pass")
    eligible = sum(1 for row in file_rows if row["feature_instances"] >= 3)
    print(f"parts scanned: {scanned} (missing {missing})")
    print(f"layouts: {dict(layouts)}")
    print(f"acceptance: {passed}/{eligible} eligible parts (>= 3 feature instances)")
    print(f"revision pairs with an added/removed feature: {len(rev_rows)}")
    print(f"edges: {len(edge_rows)} type pairs")
    print(f"data: {args.out_dir}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--corpus-root",
        default=os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"),
    )
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--revision-limit", type=int, default=0)
    ap.add_argument("--anchor", default=None, help="sha16 of one dev file")
    args = ap.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
