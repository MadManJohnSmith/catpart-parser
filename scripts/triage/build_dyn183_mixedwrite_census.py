#!/usr/bin/env python3
"""dyn-183: mixed-write absorption-residue census over the dyn-129 L2 frame.

dyn-168 proved on PalmDown5motors2 that the store-level absorption
precondition of ``composite._decode_mixedwrite``
(``src/catpart/geometry/composite.py:4611-4639``) can be unsatisfiable
by construction: rep 0 carries 64,539 distinct pool vertices against
64,538 declared elements, so at least one vertex must be missing no
matter which law decodes the region (pigeonhole).  The bounded-defect
waiver designed there clears a rep's missing set only when it is
*exactly* the forced surplus::

    len(missing) == len(distinct pool vertices) - rep element count
    and len(decoded pts) == rep element count

This census measures, for every part of the dyn-129 L2-failure frame
(101 parts: 72 ``empty-mesh`` + 19 ``missing-geometry-store`` + 10
``empty-geometry-store``), whether that forced pattern is what kills
the store.  Read-only, no ``src/`` change: the probe replicates the
shipped precondition per rep with the shipped entry points
(``store.locate_store`` / ``pool.scan_pool_groups`` /
``composite._scan_token_nodes`` / ``composite._rep_node_positions`` /
``composite._decode_node_mixedwrite``) outside the shipped code, and
runs the shipped ``composite.decode_composite_store`` to record where
the shipped ladder actually dies.  The one declared shortcut is
inside the small-pool tolerance filter: ``_tol_match`` is evaluated
with an early exit at ``NOISE_REL`` instead of a full scan (the
boolean outcome -- kept iff best match is ``None`` or ``> NOISE_REL``
-- is identical).

Per-rep classification (missing after the shipped tolerance filter):

- ``absorbed``: missing == 0.
- ``patron-forzado``: missing > 0, ``missing == distinct - elem`` and
  ``len(pts) == elem`` (the dyn-168 waiver condition, strict).
- ``forzado-sin-pts-eq``: ``missing == distinct - elem`` but
  ``len(pts) != elem`` (loose equality only; the strict waiver would
  not clear it).
- ``otro-residuo``: missing > 0 without the forced equality.
- ``no-decoded-rep``: the group's rep node is missing/unpaired or no
  mixed-write law decodes it.

Per-part verdict (over the probed composite span; spans are probed in
shipped locator order and the walk stops at the first span whose
shipped composite decode exports or dies at the absorption
precondition):

- ``sin-store``: no store located by any locator family.
- ``no-alcanza-composite``: a store located but no composite-space
  span reaches the mixed-write probe (clean/no-pool route, or every
  paired rep undecodable -- the detail names which).
- ``patron-forzado``: every rep absorbed or strict-forced, at least
  one strict-forced (the waiver would clear the precondition).
- ``patron-forzado-parcial``: at least one strict-forced rep but some
  rep is otro-residuo / forzado-sin-pts-eq / no-decoded (the waiver
  alone would not clear the store).
- ``otro-residuo``: missing > 0 without the forced equality and no
  strict-forced rep.
- ``absorbed``: every rep decodes and absorbs but the shipped decode
  still does not export (downstream of the precondition).
- ``composite-exported``: the shipped composite decode exports; the
  L2 failure is downstream of this store.

Deterministic: frame is the dyn-129 rows with ``l2_status == fail``
sorted by sha256, shards are ``index % shards``, no timestamp or
float reaches the CSVs.  Run from the repository root::

    # one shard (VM, foreground)
    .venv/bin/python scripts/triage/build_dyn183_mixedwrite_census.py \
        --corpus-root "$HOME/dev/catpart-corpus" --shard 0 --shards 8 \
        --out-dir .runtime/vm-run

    # merge the shards into the committed CSVs
    .venv/bin/python scripts/triage/build_dyn183_mixedwrite_census.py \
        --merge .runtime/vm-run --out-dir docs/evidence/data

    # CI-safe structural check of the committed CSVs (no corpus)
    .venv/bin/python scripts/triage/build_dyn183_mixedwrite_census.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import glob
import mmap
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import composite, pool, store  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402

CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT_DIR = ROOT / "docs/evidence/data"

PARTS_NAME = "dyn-183-mixedwrite-parts.csv"
REPS_NAME = "dyn-183-mixedwrite-reps.csv"
SUMMARY_NAME = "dyn-183-mixedwrite-summary.csv"

ABSORPTION_PHRASE = "does not establish pool absorption"

REP_ABSORBED = "absorbed"
REP_FORCED = "patron-forzado"
REP_FORCED_LOOSE = "forzado-sin-pts-eq"
REP_OTHER = "otro-residuo"
REP_UNDECODED = "no-decoded-rep"

V_NO_STORE = "sin-store"
V_NO_COMPOSITE = "no-alcanza-composite"
V_FORCED = "patron-forzado"
V_FORCED_PARTIAL = "patron-forzado-parcial"
V_OTHER = "otro-residuo"
V_ABSORBED = "absorbed"
V_EXPORTED = "composite-exported"

PARTS_COLUMNS = (
    "sha256",
    "frame_rank",
    "split",
    "path",
    "kind",
    "dyn129_failed_check",
    "dyn129_error_class",
    "disposition",
    "size_bytes",
    "spans_located",
    "composite_spans",
    "noncomposite_token_node_spans",
    "noncomposite_pool_token_spans",
    "pool_scan_errors",
    "probed_span",
    "span_container",
    "span_block_start",
    "body_bytes",
    "pool_groups",
    "token_nodes",
    "nodes_decoded",
    "reps_total",
    "reps_absorbed",
    "reps_forced",
    "reps_forced_loose",
    "reps_otro",
    "reps_no_decoded",
    "total_missing",
    "total_surplus_forced",
    "shipped_composite_outcome",
    "verdict",
    "detail",
)

REPS_COLUMNS = (
    "sha256",
    "path",
    "span_index",
    "rep",
    "group_offset",
    "node_pos",
    "law",
    "elem",
    "pts",
    "pts_distinct",
    "pool_walk",
    "distinct",
    "missing_exact",
    "missing",
    "surplus_distinct_minus_elem",
    "rep_class",
)

SUMMARY_COLUMNS = ("metric", "value")


def _short(text: str, limit: int = 400) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + "..."


def load_frame() -> list[dict[str, str]]:
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["l2_status"] == "fail"]
    rows.sort(key=lambda r: r["sha256"])
    return rows


def load_manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return {r["sha256"]: r for r in csv.DictReader(handle)}


def _tol_missing(missing, pts):
    """Shipped small-pool tolerance filter with an early exit.

    Kept iff no written point matches within NOISE_REL per coordinate
    (the shipped ``_tol_match(...) is None or best > NOISE_REL``);
    the early exit only skips points after the outcome is decided.
    """
    kept = []
    for v in missing:
        scale = max(1.0, abs(v[0]), abs(v[1]), abs(v[2]))
        absorbed = False
        for p in pts:
            if (
                max(
                    abs(p[0] - v[0]) / scale,
                    abs(p[1] - v[1]) / scale,
                    abs(p[2] - v[2]) / scale,
                )
                <= composite.NOISE_REL
            ):
                absorbed = True
                break
        if not absorbed:
            kept.append(v)
    return kept


def _rep_probe(data, span, groups):
    """Replicate the _decode_mixedwrite precondition (composite.py:4611-4628).

    Returns (rep_rows, nodes_decoded).  Rep rows carry the counters the
    waiver arithmetic needs; ``missing`` is post-tolerance, exactly as
    the shipped gate computes it.
    """
    nodes = composite._scan_token_nodes(data, span.body_lo, span.body_hi)
    rep_nodes = composite._rep_node_positions(nodes, groups)
    pool_by_node = {}
    for k, node in enumerate(rep_nodes):
        if node is not None and node not in pool_by_node:
            pool_by_node[node] = k
    decoded = {}
    for npos, payload, c1, _c2 in nodes:
        counts_end = composite._token_counts_end(payload)
        if counts_end is None:
            continue
        k = pool_by_node.get(npos)
        node_poolv = list(groups[k].vertices) if k is not None else []
        law, _elements, pts, _end, _wc, _failure = composite._decode_node_mixedwrite(
            payload, c1, counts_end, node_poolv
        )
        if law is not None:
            decoded[npos] = {"law": law, "elem": c1, "pts": pts}
    rows = []
    for k, group in enumerate(groups):
        node = rep_nodes[k]
        rep = decoded.get(node) if node is not None else None
        distinct = set(group.vertices)
        base = {
            "rep": k,
            "group_offset": group.offset,
            "node_pos": node if node is not None else "",
            "pool_walk": len(group.vertices),
            "distinct": len(distinct),
        }
        if rep is None:
            rows.append(
                {
                    **base,
                    "law": "",
                    "elem": "",
                    "pts": "",
                    "pts_distinct": "",
                    "missing_exact": "",
                    "missing": "",
                    "surplus_distinct_minus_elem": "",
                    "rep_class": REP_UNDECODED,
                }
            )
            continue
        pts = rep["pts"]
        missing_exact = distinct - set(pts)
        missing = missing_exact
        if missing and len(distinct) <= 10_000:
            missing = set(_tol_missing(sorted(missing_exact), pts))
        surplus = len(distinct) - rep["elem"]
        if not missing:
            rep_class = REP_ABSORBED
        elif len(missing) == surplus and len(pts) == rep["elem"]:
            rep_class = REP_FORCED
        elif len(missing) == surplus:
            rep_class = REP_FORCED_LOOSE
        else:
            rep_class = REP_OTHER
        rows.append(
            {
                **base,
                "law": rep["law"],
                "elem": rep["elem"],
                "pts": len(pts),
                "pts_distinct": len(set(pts)),
                "missing_exact": len(missing_exact),
                "missing": len(missing),
                "surplus_distinct_minus_elem": surplus,
                "rep_class": rep_class,
            }
        )
    return rows, len(decoded), len(nodes)


def _shipped_outcome(data, span, groups, kinds):
    """Run the shipped composite decode; name where the ladder dies."""
    try:
        composite.decode_composite_store(data, span, groups, kinds)
    except ExportError as exc:
        if ABSORPTION_PHRASE in exc.detail:
            return "died-at-absorption"
        return f"error:{exc.error_class}"
    except Exception as exc:  # noqa: BLE001 - probe boundary
        return f"crash:{type(exc).__name__}"
    return "exported"


def _locate_spans(data):
    """Located spans in shipped locator order (superset walk).

    Families advance only when the previous family located nothing
    (the shipped rule); unlike the shipped path the census keeps
    probing after a locate error so a later family can still locate
    (declared superset; the shipped first-error is unchanged for the
    spans it reaches first).
    """
    size = len(data)
    d8_outer = int.from_bytes(data[8:12], "big") if size >= 12 else 0
    blocks = store.valid_blocks(data)
    families = (
        (None, [b for b, nm in blocks if nm == "CATStdCont"]),
        (
            store.CONTAINER_XDOCLINK,
            [b for b, nm in blocks if nm == "CATXDocLinkCont"],
        ),
        (
            store.CONTAINER_SEEBODY,
            [b for b, nm in blocks if nm == "CATSeeBodyCont"],
        ),
        (
            store.CONTAINER_OTHER,
            [
                (b, nm)
                for b, nm in blocks
                if nm not in store.NAMED_PROBE_CONTAINERS
            ],
        ),
    )
    spans = []
    errors = []
    for container, cands in families:
        if spans:
            break
        for cand in cands:
            blk = cand[0] if isinstance(cand, tuple) else cand
            name = ""
            if container is None:
                name = "CATStdCont"
            elif isinstance(cand, tuple):
                name = cand[1]
            try:
                if container is None:
                    span = store.locate_store(data, blk, blocks, d8_outer)
                else:
                    span = store.locate_store(
                        data, blk, blocks, d8_outer, container=container
                    )
            except ExportError as exc:
                errors.append(f"{name or container}:{exc.error_class}")
                continue
            except Exception as exc:  # noqa: BLE001 - probe boundary
                errors.append(f"{name or container}:crash-{type(exc).__name__}")
                continue
            if span is not None:
                spans.append((span, name or container))
    return spans, errors, len(blocks)


def probe_part(meta: dict, local: Path) -> tuple[dict, list[dict]]:
    with local.open("rb") as fh:
        data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            size = len(data)
            spans, loc_errors, n_blocks = _locate_spans(data)
            part = {
                "sha256": meta["sha256"],
                "split": meta.get("split", ""),
                "path": meta["path"],
                "kind": meta.get("kind", ""),
                "dyn129_failed_check": meta.get("failed_check", ""),
                "dyn129_error_class": meta.get("error_class", ""),
                "disposition": meta.get("disposition", ""),
                "size_bytes": size,
                "spans_located": len(spans),
                "composite_spans": 0,
                "noncomposite_token_node_spans": 0,
                "noncomposite_pool_token_spans": 0,
                "pool_scan_errors": 0,
                "probed_span": "",
                "span_container": "",
                "span_block_start": "",
                "body_bytes": "",
                "pool_groups": "",
                "token_nodes": "",
                "nodes_decoded": "",
                "reps_total": "",
                "reps_absorbed": "",
                "reps_forced": "",
                "reps_forced_loose": "",
                "reps_otro": "",
                "reps_no_decoded": "",
                "total_missing": "",
                "total_surplus_forced": "",
                "shipped_composite_outcome": "",
                "verdict": V_NO_STORE,
                "detail": "",
            }
            rep_rows: list[dict] = []
            if not spans:
                part["detail"] = _short(
                    f"blocks={n_blocks}; locate_errors={';'.join(loc_errors)[:200]}"
                )
                return part, rep_rows

            probed = None  # (span_index, span, groups, kinds, rep_rows, outcome)
            n_composite = 0
            n_tok = 0
            n_pool_tok = 0
            n_pool_err = 0
            for span_index, (span, _name) in enumerate(spans):
                try:
                    groups, kinds = pool.scan_pool_groups(
                        data, span.body_lo, span.body_hi
                    )
                except Exception:  # noqa: BLE001 - probe boundary
                    n_pool_err += 1
                    continue
                if not pool.has_composite_space(kinds):
                    # Coverage guard: a non-composite span can still
                    # reach decode_composite_store through the stage-13
                    # unrouted second chance.  Count spans carrying
                    # token nodes (and pool groups) so the census can
                    # state whether that corner exists in this frame.
                    if composite._scan_token_nodes(
                        data, span.body_lo, span.body_hi
                    ):
                        n_tok += 1
                        if groups:
                            n_pool_tok += 1
                    continue
                n_composite += 1
                rows, n_decoded, n_nodes = _rep_probe(data, span, groups)
                for row in rows:
                    rep_rows.append(
                        {
                            "sha256": meta["sha256"],
                            "path": meta["path"],
                            "span_index": span_index,
                            **row,
                        }
                    )
                outcome = _shipped_outcome(data, span, groups, kinds)
                probed = (span_index, span, groups, rows, outcome, n_decoded, n_nodes)
                if outcome in ("exported", "died-at-absorption"):
                    break
            part["composite_spans"] = n_composite
            part["noncomposite_token_node_spans"] = n_tok
            part["noncomposite_pool_token_spans"] = n_pool_tok
            part["pool_scan_errors"] = n_pool_err
            if probed is None:
                part["verdict"] = V_NO_COMPOSITE
                part["detail"] = _short(
                    f"blocks={n_blocks}; located spans={len(spans)}; none "
                    "composite-space (clean/no-pool route never reaches "
                    "decode_composite_store)"
                )
                return part, rep_rows

            span_index, span, groups, rows, outcome, n_decoded, n_nodes = probed
            classes = [r["rep_class"] for r in rows]
            n_forced = classes.count(REP_FORCED)
            n_loose = classes.count(REP_FORCED_LOOSE)
            n_other = classes.count(REP_OTHER)
            n_undecoded = classes.count(REP_UNDECODED)
            n_absorbed = classes.count(REP_ABSORBED)
            part.update(
                {
                    "probed_span": span_index,
                    "span_container": span.container,
                    "span_block_start": span.block_start,
                    "body_bytes": span.body_hi - span.body_lo,
                    "pool_groups": len(groups),
                    "token_nodes": n_nodes,
                    "nodes_decoded": n_decoded,
                    "reps_total": len(rows),
                    "reps_absorbed": n_absorbed,
                    "reps_forced": n_forced,
                    "reps_forced_loose": n_loose,
                    "reps_otro": n_other,
                    "reps_no_decoded": n_undecoded,
                    "total_missing": sum(
                        int(r["missing"]) for r in rows if r["missing"] != ""
                    ),
                    "total_surplus_forced": sum(
                        int(r["surplus_distinct_minus_elem"])
                        for r in rows
                        if r["rep_class"] == REP_FORCED
                    ),
                    "shipped_composite_outcome": outcome,
                }
            )
            if outcome == "exported":
                part["verdict"] = V_EXPORTED
            elif n_decoded == 0 or n_undecoded == len(rows):
                part["verdict"] = V_NO_COMPOSITE
                part["detail"] = "no paired rep node decodes under the mixed-write laws"
            elif n_forced and not (n_other or n_loose or n_undecoded):
                part["verdict"] = V_FORCED
            elif n_forced:
                part["verdict"] = V_FORCED_PARTIAL
            elif n_other or n_loose:
                part["verdict"] = V_OTHER
            elif not n_absorbed and n_undecoded:
                part["verdict"] = V_NO_COMPOSITE
                part["detail"] = "some reps have no decoded node"
            else:
                part["verdict"] = V_ABSORBED
            if part["detail"] == "":
                part["detail"] = _short(
                    f"span@{span.block_start}; outcome={outcome}; "
                    f"reps absorbed={n_absorbed} forced={n_forced} "
                    f"loose={n_loose} otro={n_other} no-decoded={n_undecoded}"
                )
            return part, rep_rows
        finally:
            data.close()


def _zero_counts() -> dict:
    return {
        "reps_absorbed": 0,
        "reps_forced": 0,
        "reps_forced_loose": 0,
        "reps_otro": 0,
        "reps_no_decoded": 0,
        "total_missing": 0,
        "total_surplus_forced": 0,
    }


def run_shard(frame, manifest, corpus_root: Path, shard: int, shards: int):
    parts, reps = [], []
    for rank, row in enumerate(frame):
        if rank % shards != shard:
            continue
        meta = dict(manifest[row["sha256"]])
        meta.update(
            {
                "path": row["path"],
                "failed_check": row["failed_check"],
                "error_class": row["error_class"],
                "disposition": row["disposition"],
                "kind": row["kind"],
            }
        )
        local = corpus_root / meta["local_path"]
        part, part_reps = probe_part(meta, local)
        part["frame_rank"] = rank
        parts.append(part)
        reps.extend(part_reps)
        print(f"[{rank}] {part['verdict']} {row['path']}", flush=True)
    return parts, reps


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=columns, lineterminator="\n", extrasaction="ignore"
        )
        writer.writeheader()
        writer.writerows(rows)


def merge_shards(shard_dir: Path, out_dir: Path) -> None:
    parts, reps = [], []
    for path in sorted(glob.glob(str(shard_dir / "dyn183-parts-*.csv"))):
        with Path(path).open(newline="", encoding="utf-8") as handle:
            parts.extend(csv.DictReader(handle))
    for path in sorted(glob.glob(str(shard_dir / "dyn183-reps-*.csv"))):
        with Path(path).open(newline="", encoding="utf-8") as handle:
            reps.extend(csv.DictReader(handle))
    parts.sort(key=lambda r: (int(r["frame_rank"]), r["sha256"]))
    reps.sort(
        key=lambda r: (
            r["sha256"],
            int(r["span_index"]),
            int(r["rep"]),
        )
    )
    # The reps of parts whose probed span is not the census span are
    # filtered to the probed span so part aggregates recount exactly.
    probed = {
        (p["sha256"], int(p["probed_span"]))
        for p in parts
        if p["probed_span"] != ""
    }
    reps = [
        r
        for r in reps
        if (r["sha256"], int(r["span_index"])) in probed
    ]
    write_csv(out_dir / PARTS_NAME, PARTS_COLUMNS, parts)
    write_csv(out_dir / REPS_NAME, REPS_COLUMNS, reps)
    write_csv(out_dir / SUMMARY_NAME, SUMMARY_COLUMNS, summarize(parts, reps))


def summarize(parts, reps) -> list[dict]:
    verdicts = collections.Counter(p["verdict"] for p in parts)
    by_check = collections.Counter(
        (p["dyn129_failed_check"] or p["dyn129_error_class"], p["verdict"])
        for p in parts
    )
    outcomes = collections.Counter(p["shipped_composite_outcome"] for p in parts)
    rows = [
        ("frame_parts", len(parts)),
        ("rep_rows", len(reps)),
        ("parts_with_reps", sum(1 for p in parts if p["reps_total"] != "")),
    ]
    for verdict in sorted(verdicts):
        rows.append((f"verdict:{verdict}", verdicts[verdict]))
    for (check, verdict), count in sorted(by_check.items()):
        rows.append((f"by_dyn129:{check}:{verdict}", count))
    for outcome, count in sorted(outcomes.items()):
        rows.append((f"shipped_outcome:{outcome or 'not-run'}", count))
    forced_parts = [p for p in parts if p["verdict"] == V_FORCED]
    rows.append(("forced_parts_died_at_absorption", sum(
        1 for p in forced_parts
        if p["shipped_composite_outcome"] == "died-at-absorption")))
    rows.append(("forced_reps_total", sum(
        int(p["reps_forced"]) for p in parts if p["reps_forced"] != "")))
    rows.append(("forced_surplus_total", sum(
        int(p["total_surplus_forced"]) for p in parts
        if p["total_surplus_forced"] != "")))
    rows.append(("noncomposite_token_node_spans_total", sum(
        int(p["noncomposite_token_node_spans"]) for p in parts)))
    rows.append(("noncomposite_pool_token_spans_total", sum(
        int(p["noncomposite_pool_token_spans"]) for p in parts)))
    rows.append(("pool_scan_errors_total", sum(
        int(p["pool_scan_errors"]) for p in parts)))
    rows.append(("spans_located_total", sum(
        int(p["spans_located"]) for p in parts)))
    rows.append(("palmdown_verdict", next(
        (p["verdict"] for p in parts if "PalmDown5motors2" in p["path"]), "absent")))
    return [{"metric": k, "value": v} for k, v in rows]


def check() -> int:
    frame = load_frame()
    assert len(frame) == 101, len(frame)
    comp = collections.Counter(
        r["failed_check"] or r["error_class"] for r in frame
    )
    assert comp == {
        "empty-mesh": 72,
        "missing-geometry-store": 19,
        "empty-geometry-store": 10,
    }, comp
    def load(name, columns):
        path = OUT_DIR / name
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            assert tuple(reader.fieldnames) == columns, (name, reader.fieldnames)
            return list(reader)

    parts = load(PARTS_NAME, PARTS_COLUMNS)
    reps = load(REPS_NAME, REPS_COLUMNS)
    load(SUMMARY_NAME, SUMMARY_COLUMNS)
    assert {p["sha256"] for p in parts} == {r["sha256"] for r in frame}
    assert len(parts) == 101
    frame_rank = {r["sha256"]: i for i, r in enumerate(frame)}
    for part in parts:
        assert int(part["frame_rank"]) == frame_rank[part["sha256"]]
    by_sha = collections.defaultdict(list)
    for rep in reps:
        by_sha[(rep["sha256"], int(rep["span_index"]))].append(rep)
    for part in parts:
        if part["probed_span"] == "":
            assert part["sha256"] not in by_sha or all(
                k[0] != part["sha256"] for k in by_sha
            ), part["sha256"]
            continue
        rows = by_sha[(part["sha256"], int(part["probed_span"]))]
        assert len(rows) == int(part["reps_total"]), part["sha256"]
        counts = collections.Counter(r["rep_class"] for r in rows)
        assert counts[REP_ABSORBED] == int(part["reps_absorbed"])
        assert counts[REP_FORCED] == int(part["reps_forced"])
        assert counts[REP_FORCED_LOOSE] == int(part["reps_forced_loose"])
        assert counts[REP_OTHER] == int(part["reps_otro"])
        assert counts[REP_UNDECODED] == int(part["reps_no_decoded"])
        total_missing = sum(
            int(r["missing"]) for r in rows if r["missing"] != ""
        )
        assert total_missing == int(part["total_missing"])
        for rep in rows:
            if rep["rep_class"] == REP_FORCED:
                assert int(rep["missing"]) == int(
                    rep["surplus_distinct_minus_elem"])
                assert int(rep["pts"]) == int(rep["elem"])
            if rep["missing"] not in ("", "0"):
                assert rep["rep_class"] in (
                    REP_FORCED, REP_FORCED_LOOSE, REP_OTHER)
    summary = {}
    for row in load(SUMMARY_NAME, SUMMARY_COLUMNS):
        try:
            summary[row["metric"]] = int(row["value"])
        except ValueError:
            summary[row["metric"]] = row["value"]
    assert summary["frame_parts"] == 101
    assert summary["rep_rows"] == len(reps)
    verdicts = collections.Counter(p["verdict"] for p in parts)
    for verdict, count in verdicts.items():
        assert summary[f"verdict:{verdict}"] == count
    assert sum(
        v for k, v in summary.items() if k.startswith("verdict:")
    ) == 101
    print("dyn-183 CSV check OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, default=None)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--merge", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.merge is not None:
        merge_shards(args.merge, args.out_dir)
        print(f"merged shards from {args.merge} into {args.out_dir}")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required outside --merge/--check")
    frame = load_frame()
    manifest = load_manifest()
    parts, reps = run_shard(
        frame, manifest, args.corpus_root, args.shard, args.shards
    )
    write_csv(
        args.out_dir / f"dyn183-parts-{args.shard}.csv", PARTS_COLUMNS, parts
    )
    write_csv(
        args.out_dir / f"dyn183-reps-{args.shard}.csv", REPS_COLUMNS, reps
    )
    print(f"shard {args.shard}/{args.shards}: {len(parts)} parts, {len(reps)} reps")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
