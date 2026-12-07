#!/usr/bin/env python3
"""Product-side spec-tree vocabulary: instance, constraint, transform families.

Read-only byte analysis over the **dev split only** of the corpus manifest
(``split == "dev"`` and ``kind == "product"``; the held-out split is filtered
out before any path is built and is never opened).  It continues dyn-14
(``docs/evidence/2026-12-06-spec-tree-forensics.md`` §6): a ``.CATProduct``
carries the same length-framed names as a ``.CATPart``, and the framed
vocabulary includes assembly instance tokens (``_InstanceName``,
``_PartNumber``), assembly constraints (``Coincidence.N``, ``Offset``,
``Fix.N``, ``Contact`` ...) and placement names (``matrix``, ``_Position``).

For every dev product the probe measures:

- **name families** -- every framed name classified into instance,
  constraint (by canonical CATIA type), transform or other;
- **instance resolution** -- the instance names DECLARED by the structure
  pool (the value after ``_InstanceName``) joined against the instance walk
  of ``catpart.fixtures_assembly.read_product_structure`` (the committed
  structure-pool pairing law: identity triple, description block, bare pair,
  name table).  Every declared name is either resolved or classified
  unresolved (constraint-filtered / token value / not-enumerated); walk-only
  instances are reported too, so nothing is dropped silently;
- **constraint context** -- the +/-256 byte window around every constraint
  name: neighbouring framed names and the candidate id tokens in it (the
  dyn-14 refined ``e8 <u16> 01`` / ``e9 <u16> 04 01`` forms and the
  ``[A-P]{20}`` nibble-encoded object ids);
- **id resolution** -- whether a constraint's id tokens are also owned by an
  instance record (nearest framed name), i.e. whether a constraint references
  the instances it relates;
- **offset values** -- plausible little-endian f64 payloads next to
  ``Offset``/``décalage`` constraints, tested for equality against the
  pairwise distances of the product's placed instances (the W9 walk
  transforms).

Outputs (``docs/evidence/data/``): ``spec-tree-product-summary.csv``,
``spec-tree-product-instances.csv``, ``spec-tree-product-constraint-contexts.csv``,
``spec-tree-product-id-resolution.csv``, ``spec-tree-product-offset-values.csv``.
Every number in the evidence note is a row there, a sum of rows, or
arithmetic on rows.

Run::

    .venv/bin/python -I scripts/triage/spec_tree_product_vocab.py
    .venv/bin/python -I scripts/triage/spec_tree_product_vocab.py --limit 20
    .venv/bin/python -I scripts/triage/spec_tree_product_vocab.py --anchor <sha16>

One corpus file is read at a time (the dispatcher wraps the run in a 4 GB
memory scope); binaries are never written or committed.  Deterministic:
manifest order, no randomness.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import itertools
import math
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "manifests", "corpus-manifest.csv")
DATA_DIR = os.path.join(ROOT, "docs", "evidence", "data")

sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "scripts", "triage"))

import catpart.fixtures_assembly as fa  # noqa: E402
import spec_tree_forensics as st  # noqa: E402

#: +/- byte window around a constraint name for the context and id census.
CONTEXT_RADIUS = 256
#: Bytes of raw context written per side in the contexts CSV (the id census
#: uses the full +/-CONTEXT_RADIUS window).
CONTEXT_HEX = 32
#: The nibble-encoded object ids: 20 chars of [A-P] (A=0 .. P=15).
AP_TOKEN_RE = re.compile(rb"[A-P]{20}")

#: Canonical CATIA assembly-constraint prefixes -> family, longest first.
#: The vocabulary is the phase-6 spec §2.3 constraint-separation list; the
#: family is the canonical type the prefix names.
CONSTRAINT_TYPES = (
    ("cx_surface contact", "contact"),
    ("surface contact", "contact"),
    ("contact surfacique", "contact"),
    ("cx_coincidence", "coincidence"),
    ("coïncidence", "coincidence"),
    ("coincidence", "coincidence"),
    ("contact linéique", "contact"),
    ("line contact", "contact"),
    ("contact ponctuel", "contact"),
    ("point contact", "contact"),
    ("parallelism", "parallelism"),
    ("parallélisme", "parallelism"),
    ("perpendicularity", "perpendicularity"),
    ("perpendicularité", "perpendicularity"),
    ("décalage", "offset"),
    ("offset", "offset"),
    ("fixe", "fix"),
    ("fix", "fix"),
    ("angle", "angle"),
)

#: Pool tokens that name an instance record (not a constraint).
INSTANCE_TOKENS = frozenset({
    "_InstanceName",
    "_PartNumber",
    "_Component",
    "_RefProduct",
    "_DescriptionInst",
    "_Reference",
})

TRANSFORM_RE = re.compile(r"(?i)matrix|^_position$|^pos_|transform")


# --------------------------------------------------------------------------
# manifest


def select_dev_products(rows):
    """Keep only dev-split product rows.

    The held-out split is rejected here, before any path is built, so a
    held-out file can never be opened by this probe.
    """
    return [row for row in rows if row["split"] == "dev" and row["kind"] == "product"]


def load_products(corpus_root):
    """The dev product rows of the manifest, with their local paths."""
    out = []
    with open(MANIFEST, newline="") as fh:
        for row in select_dev_products(csv.DictReader(fh)):
            out.append({
                "sha16": row["sha256"][:16],
                "sha256": row["sha256"],
                "repo": row["repo"],
                "path": row["path"],
                "basename": os.path.basename(row["path"]),
                "size": int(row["size_bytes"]),
                "detected_version": row["detected_version"],
                "local": os.path.join(corpus_root, row["local_path"]),
            })
    return out


# --------------------------------------------------------------------------
# name families


def constraint_type(name):
    """The canonical constraint type of ``name``, or ``""``.

    The stem before the first dot is lower-cased and matched against the
    phase-6 constraint vocabulary by prefix (longest prefix first).  This is
    the same rule as ``fixtures_assembly.is_constraint_name``, with the type
    kept instead of collapsed to a boolean.
    """
    base = name.split(".")[0].strip().lower()
    for token, family in CONSTRAINT_TYPES:
        if base == token or base.startswith(token):
            return family
    if base.startswith("cx_") and "contact" in base:
        return "contact"
    return ""


def name_family(name):
    """``constraint:<type>`` / ``instance-token`` / ``transform`` / attribute / other."""
    family = constraint_type(name)
    if family:
        return "constraint:" + family
    if name in INSTANCE_TOKENS:
        return "instance-token"
    if TRANSFORM_RE.search(name):
        return "transform"
    if name.startswith("_"):
        return "attribute"
    if name in fa.CLASS_TOKENS:
        return "class"
    if name[:1].isupper() and re.match(r"^[A-Za-z][A-Za-z0-9]*$", name):
        return "class"
    return "other"


# --------------------------------------------------------------------------
# id tokens


def extract_ids(data, lo=0, hi=None):
    """Candidate id tokens in ``data[lo:hi]``: ``(kind, id, absolute_offset)``.

    Three measured forms: the dyn-14 refined ``e8 <u16le> 01`` and
    ``e9 <u16le> 04 01`` tokens, and the 20-nibble ``[A-P]`` object id
    (A=0 .. P=15) that immediately precedes many product record names.
    """
    if hi is None:
        hi = len(data)
    window = data[lo:hi]
    out = []
    for match in st.ID_E8_RE.finditer(window):
        value = int.from_bytes(match.group(1), "little")
        out.append(("e8", f"0x{value:04x}", lo + match.start()))
    for match in st.ID_E9_RE.finditer(window):
        value = int.from_bytes(match.group(1), "little")
        out.append(("e9", f"0x{value:04x}", lo + match.start()))
    for match in AP_TOKEN_RE.finditer(window):
        out.append(("ap", match.group().decode("ascii"), lo + match.start()))
    return out


def nearest_name(names, offset, radius=CONTEXT_RADIUS):
    """The framed name nearest ``offset`` within ``radius`` bytes, or ``None``.

    ``names`` is the ordered ``[(start, end, text), ...]`` list of one file.
    """
    if not names:
        return None
    starts = [item[0] for item in names]
    index = bisect.bisect_left(starts, offset)
    best = None
    for candidate in (index - 1, index, index + 1):
        if not 0 <= candidate < len(names):
            continue
        start, length, text = names[candidate]
        end = start + length - 1
        if start <= offset < end:
            gap = 0
        elif offset < start:
            gap = start - offset
        else:
            gap = offset - end
        if gap <= radius and (best is None or gap < best[0]):
            best = (gap, text)
    return best[1] if best else None


def id_owners(data, names):
    """``(kind, id) -> (occurrences, {owner framed name})`` over the whole file.

    The owner of one token occurrence is the nearest framed name within
    ``CONTEXT_RADIUS`` bytes; an id shared by several records therefore has
    several owners, while a single occurrence has one and is only *near*
    the other names of its window.
    """
    owners = collections.defaultdict(set)
    occurrences = collections.Counter()
    for kind, value, offset in extract_ids(data):
        occurrences[(kind, value)] += 1
        owner = nearest_name(names, offset)
        if owner is not None:
            owners[(kind, value)].add(owner)
    return {
        key: (occurrences[key], owners[key])
        for key in occurrences
    }


# --------------------------------------------------------------------------
# numeric payloads and placement distances


def pairwise_distances(transforms):
    """Distinct positive distances between the translation triples.

    ``transforms`` are the 7-tuples ``[tx, ty, tz, qw, qx, qy, qz]`` of the
    placed instances (the instance walk).  Identity-only assemblies yield an
    empty list: there is no distance signal to test an offset against.
    """
    points = [tuple(t[:3]) for t in transforms if t]
    distances = []
    for a, b in itertools.combinations(points, 2):
        distance = math.dist(a, b)
        if distance > 1e-9 and distance not in distances:
            distances.append(distance)
    return distances


def match_distance(value, distances, rel_tol=1e-6):
    """``(distance, relative_error)`` of the closest match, or ``None``."""
    best = None
    magnitude = abs(value)
    for distance in distances:
        error = abs(magnitude - distance) / max(distance, 1e-12)
        if error <= rel_tol and (best is None or error < best[1]):
            best = (distance, error)
    return best


def plausible_f64(value, floor=1e-9, ceil=1e7):
    return math.isfinite(value) and floor < abs(value) < ceil


def scan_f64(data, lo, hi):
    """Every byte offset in ``[lo, hi)`` whose 8 bytes decode as a plausible f64."""
    for position in range(lo, max(lo, hi - 8)):
        value = struct.unpack_from("<d", data, position)[0]
        if plausible_f64(value):
            yield position, value


# --------------------------------------------------------------------------
# per-product scan


def _instance_walk(data):
    """The committed instance walk, or ``(None, error text)``."""
    try:
        return fa.read_product_structure(data), ""
    except Exception as exc:  # noqa: BLE001 - a corpus file may be malformed
        return None, f"{type(exc).__name__}:{exc}"[:120]


def _declared_instance_names(data):
    """Instance names declared by the structure pool (value after ``_InstanceName``)."""
    pool = fa.scan_structure_pool(data)
    if pool is None:
        return []
    texts = pool[2]
    return [
        texts[i + 1]
        for i, text in enumerate(texts)
        if text == "_InstanceName" and i + 1 < len(texts)
    ]


def classify_declared(name, walk_names):
    """Resolution verdict for one declared instance name."""
    if name in walk_names:
        return "resolved"
    if constraint_type(name):
        return "unresolved:constraint-name"
    if not name or name.startswith("_") or name in fa.CLASS_TOKENS:
        return "unresolved:token-value"
    if name.isdigit():
        return "unresolved:token-value"
    return "unresolved:not-enumerated"


def scan_product(data, row):
    """All measurements of one dev product (bounded, no context retained)."""
    sha16 = row["sha16"]
    names = [
        (offset, length, run.decode("ascii", "replace"))
        for offset, length, run in st.framed_names(data)
    ]
    doc, error = _instance_walk(data)
    walk = doc["instances"] if doc else []
    walk_names = {inst["instance_name"] for inst in walk}
    walk_by_name = {inst["instance_name"]: inst for inst in walk}
    pool_form = doc["pool_form"] if doc else "error"

    declared = _declared_instance_names(data)
    instance_rows = []
    for name in declared:
        verdict = classify_declared(name, walk_names)
        inst = walk_by_name.get(name, {})
        instance_rows.append({
            "sha16": sha16,
            "path": row["path"],
            "instance_name": name,
            "declared_source": "_InstanceName",
            "in_walk": "yes" if name in walk_names else "no",
            "pairing_rule": inst.get("pairing_rule", ""),
            "placement_status": inst.get("placement_status", ""),
            "classification": verdict,
        })
    declared_set = set(declared)
    for inst in walk:
        if inst["instance_name"] in declared_set:
            continue
        instance_rows.append({
            "sha16": sha16,
            "path": row["path"],
            "instance_name": inst["instance_name"],
            "declared_source": "walk-only",
            "in_walk": "yes",
            "pairing_rule": inst.get("pairing_rule", ""),
            "placement_status": inst.get("placement_status", ""),
            "classification": "walk-only:" + (inst.get("pairing_rule") or pool_form),
        })

    constraint_counts = collections.Counter()
    constraint_rows = []
    id_rows = collections.defaultdict(
        lambda: {"constraints": [], "owners": set(), "occurrences": 0}
    )
    owners = id_owners(data, names)
    for index, (offset, length, name) in enumerate(names):
        family = constraint_type(name)
        if not family:
            continue
        constraint_counts[family] += 1
        end = offset + length - 1
        lo = max(0, offset - CONTEXT_RADIUS)
        hi = min(len(data), end + CONTEXT_RADIUS)
        prev_name = names[index - 1][2] if index else ""
        next_name = names[index + 1][2] if index + 1 < len(names) else ""
        ids = extract_ids(data, lo, hi)
        for kind, value, _position in ids:
            entry = id_rows[(kind, value)]
            entry["constraints"].append(name)
            occurrences, owned = owners.get((kind, value), (0, set()))
            entry["occurrences"] = max(entry["occurrences"], occurrences)
            entry["owners"].update(owned)
        constraint_rows.append({
            "sha16": sha16,
            "path": row["path"],
            "constraint_name": name,
            "constraint_type": family,
            "name_offset": offset,
            "prev_framed_name": prev_name,
            "next_framed_name": next_name,
            "adjacent_instance": "yes"
            if prev_name in walk_names or next_name in walk_names
            else "no",
            "context_before_hex": data[max(0, offset - CONTEXT_HEX):offset].hex(" "),
            "context_after_hex": data[end:end + CONTEXT_HEX].hex(" "),
            "e8_ids": ",".join(
                sorted({v for k, v, _p in ids if k == "e8"})
            ),
            "e9_ids": ",".join(
                sorted({v for k, v, _p in ids if k == "e9"})
            ),
            "ap_ids": ",".join(
                sorted({v for k, v, _p in ids if k == "ap"})
            ),
            "id_occurrences": len(ids),
        })

    id_resolution_rows = []
    for (kind, value), entry in sorted(id_rows.items()):
        owner_names = sorted(entry["owners"])
        instance_owners = [name for name in owner_names if name in walk_names]
        constraint_owners = [name for name in owner_names if constraint_type(name)]
        id_resolution_rows.append({
            "sha16": sha16,
            "id_kind": kind,
            "id_value": value,
            "n_occurrences": entry["occurrences"],
            "constraint_names": ";".join(sorted(set(entry["constraints"]))),
            "n_constraints": len(set(entry["constraints"])),
            "owner_names": ";".join(owner_names)[:200],
            "n_owners": len(owner_names),
            "instance_owners": ";".join(instance_owners)[:200],
            "constraint_owners": ";".join(constraint_owners)[:200],
            "owner_families": ";".join(
                sorted({name_family(name) for name in owner_names})
            )[:200],
            "resolves_to_instance": "yes" if instance_owners else "no",
            "shared_instance_constraint": "yes"
            if instance_owners and constraint_owners
            else "no",
            "resolves_to_constraint": "yes" if constraint_owners else "no",
        })

    transforms = [
        inst["transform"]
        for inst in walk
        if inst.get("placement_status") == "placed" and inst.get("transform")
    ]
    distances = pairwise_distances(transforms)
    offset_rows = []
    offset_e6_values = 0
    offset_distance_matches = 0
    for offset, length, name in names:
        if name.split(".")[0].strip().lower() not in ("offset", "décalage"):
            continue
        end = offset + length - 1
        lo = max(0, offset - CONTEXT_RADIUS)
        hi = min(len(data), end + CONTEXT_RADIUS)
        site = st.find_value(data, end, window=CONTEXT_RADIUS)
        e6_value = site[2] if site else None
        if e6_value is not None:
            offset_e6_values += 1
        best = None
        for position, value in scan_f64(data, lo, hi):
            match = match_distance(value, distances)
            if match and (best is None or match[1] < best[3]):
                best = (value, match[0], position, match[1])
        e6_match = match_distance(e6_value, distances) if e6_value is not None else None
        if e6_match or best:
            offset_distance_matches += 1
        if not distances:
            verdict = "no-distance-signal"
        elif e6_match:
            verdict = "e6-matches-distance"
        elif best:
            verdict = "f64-matches-distance"
        else:
            verdict = "no-match"
        offset_rows.append({
            "sha16": sha16,
            "path": row["path"],
            "offset_name": name,
            "name_offset": offset,
            "n_placement_distances": len(distances),
            "e6_value": "" if e6_value is None else f"{e6_value:.12g}",
            "e6_matches_distance": ""
            if e6_match is None
            else f"{e6_match[0]:.12g}",
            "e6_rel_error": "" if e6_match is None else f"{e6_match[1]:.3e}",
            "best_f64": "" if best is None else f"{best[0]:.12g}",
            "best_distance": "" if best is None else f"{best[1]:.12g}",
            "best_rel_error": "" if best is None else f"{best[3]:.3e}",
            "best_offset": "" if best is None else best[2],
            "verdict": verdict,
        })

    unresolved = collections.Counter(
        r["classification"].split(":", 1)[1]
        for r in instance_rows
        if r["classification"].startswith("unresolved")
    )
    summary = {
        "sha16": sha16,
        "path": row["path"],
        "repo": row["repo"],
        "detected_version": row["detected_version"],
        "size": len(data),
        "pool_form": pool_form,
        "walk_error": error,
        "walk_total": len(walk),
        "placed": sum(1 for i in walk if i.get("placement_status") == "placed"),
        "identity": sum(1 for i in walk if i.get("placement_status") == "identity"),
        "undecodable": sum(
            1 for i in walk if i.get("placement_status") == "undecodable"
        ),
        "declared_instance_names": len(declared),
        "resolved_instance_names": sum(
            1 for r in instance_rows
            if r["declared_source"] == "_InstanceName" and r["in_walk"] == "yes"
        ),
        "unresolved_instance_names": sum(
            1 for r in instance_rows
            if r["classification"].startswith("unresolved")
        ),
        "unresolved_classes": ";".join(
            f"{key}:{value}" for key, value in sorted(unresolved.items())
        ),
        "instance_resolution": (
            "no-declared-names"
            if not declared
            else "all-resolved"
            if not unresolved
            else f"unresolved:{sum(unresolved.values())}"
        ),
        "walk_only_instances": sum(
            1 for r in instance_rows if r["declared_source"] == "walk-only"
        ),
        "constraint_total": sum(constraint_counts.values()),
        "constraint_counts": ";".join(
            f"{key}:{value}" for key, value in sorted(constraint_counts.items())
        ),
        "transform_names": sum(
            1 for _o, _l, name in names if name_family(name) == "transform"
        ),
        "position_records": len(fa.parse_position_matrix_records(data)),
        "offset_occurrences": len(offset_rows),
        "offset_e6_values": offset_e6_values,
        "offset_distance_matches": offset_distance_matches,
        "id_tokens_near_constraints": sum(
            row["id_occurrences"] for row in constraint_rows
        ),
        "ids_resolving_to_instance": sum(
            1 for row in id_resolution_rows if row["resolves_to_instance"] == "yes"
        ),
        "ids_shared_instance_constraint": sum(
            1
            for row in id_resolution_rows
            if row["shared_instance_constraint"] == "yes"
        ),
        "ids_resolving_to_constraint": sum(
            1 for row in id_resolution_rows
            if row["resolves_to_constraint"] == "yes"
        ),
    }
    return summary, instance_rows, constraint_rows, id_resolution_rows, offset_rows


# --------------------------------------------------------------------------
# csv output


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
    products = load_products(args.corpus_root)
    if args.anchor:
        products = [p for p in products if p["sha16"] == args.anchor]
        if not products:
            print(f"anchor {args.anchor} not in the dev product manifest", file=sys.stderr)
            return 1
    if args.limit:
        products = products[: args.limit]

    summaries = []
    instance_rows = []
    constraint_rows = []
    id_rows = []
    offset_rows = []
    missing = 0
    for number, product in enumerate(products, 1):
        if not os.path.exists(product["local"]):
            missing += 1
            continue
        with open(product["local"], "rb") as fh:
            data = fh.read()
        result = scan_product(data, product)
        summaries.append(result[0])
        instance_rows.extend(result[1])
        constraint_rows.extend(result[2])
        id_rows.extend(result[3])
        offset_rows.extend(result[4])
        if number % 50 == 0:
            print(f"  scanned {number}/{len(products)} products", file=sys.stderr)

    os.makedirs(args.out_dir, exist_ok=True)
    prefix = os.path.join(args.out_dir, "spec-tree-product-")
    csv_write(prefix + "summary.csv", summaries)
    csv_write(prefix + "instances.csv", instance_rows)
    csv_write(prefix + "constraint-contexts.csv", constraint_rows)
    csv_write(prefix + "id-resolution.csv", id_rows)
    csv_write(prefix + "offset-values.csv", offset_rows)

    total_constraints = sum(row["constraint_total"] for row in summaries)
    total_unresolved = sum(row["unresolved_instance_names"] for row in summaries)
    total_declared = sum(row["declared_instance_names"] for row in summaries)
    total_resolved = sum(row["resolved_instance_names"] for row in summaries)
    print(f"products scanned: {len(summaries)} (missing {missing})")
    print(f"declared instance names: {total_declared}  resolved: {total_resolved}  "
          f"unresolved: {total_unresolved}")
    print(f"constraint occurrences: {total_constraints}")
    print(f"id-resolution rows: {len(id_rows)}  "
          f"ids resolving to an instance: "
          f"{sum(1 for row in id_rows if row['resolves_to_instance'] == 'yes')}  "
          f"shared instance+constraint: "
          f"{sum(1 for row in id_rows if row['shared_instance_constraint'] == 'yes')}")
    print(f"offset occurrences: {len(offset_rows)}  "
          f"distance matches: "
          f"{sum(1 for row in offset_rows if row['verdict'] in ('e6-matches-distance', 'f64-matches-distance'))}")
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
    ap.add_argument("--anchor", default=None, help="sha16 of one dev product")
    args = ap.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
