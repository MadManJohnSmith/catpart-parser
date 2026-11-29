#!/usr/bin/env python3
"""Probe: L2 ``empty-mesh`` parts whose only B-rep faces are unbounded reference planes.

Question (2026-11-29, point 4 census): of the L2-failing parts, which carry no
surface that a decoder could mesh without inventing extent?  A CATIA part always
holds the three default reference planes (XY/YZ/ZX).  In the E5 ``0D 03`` stream
they are ordinary class-``0x00`` faces on class-``0xc8`` plane carriers, but
their loops are bounded by parameters at the writer's infinity sentinel
(±1e7 on newer writers, ±1e6 on older ones).  A part whose every face is of that
kind, and which carries no other face carrier, has nothing to mesh: the honest
L2 outcome is ``empty-mesh``.

The E5 grammar is taken as a hypothesis from the public cadmpeg CATIA V5
specification (``docs/formats/catia.md`` §9, CC-BY-4.0 — attribute to the
cadmpeg project) and measured here byte by byte:

- record: ``e5 0d <flag> <cls> <sub> <u16le size> 00 00 <u32le id> <payload>``
  (the committed ``catpart.geometry.grid`` record walk);
- reference token dialect: ``b>=0x80`` -> ``b-0x80``; ``08 lo``; ``10 hi``
  (-> ``hi<<8``); ``18 lo hi`` (u16le); ``38 b0 b1 b2`` (u24le); ``30 lo hi``
  (-> ``u16le<<8``);
- every topology record opens with ``0x80 + n`` followed by ``n`` reference
  tokens (measured: the spec's ``0x81 + nloops`` / ``0x81 + 2e`` leads are this
  law with the surface reference counted);
- face ``0x00``: ``<0x80+n> <surface_ref> <loop_ref>{n-1} <F:i16le>``;
- loop ``0x09``: ``<0x80+n> (<pcurve_ref> <edge_use_ref>){e} [<surface_ref>]``
  — newer writers append the surface reference (``n = 2e+1``), older ones do
  not (``n = 2e``);
- edge-use ``0xff``: ``85 <support> <v0> <v1> <p0> <p1> <alloc>``;
- parameter bound ``0x0e``: ``<0x80+n> <ref>{n}`` then a value count — one byte
  ``0x80+k`` (newer writers) or a ``u32le k`` (older writers) — then
  ``k x (f64le value, u32le)``.

A face is *unbounded* when every parameter value its loops reference is at
or beyond ``INFINITY`` in magnitude; *bounded* when every one is finite and
below it.  Two independent face-carrier checks close the claim: no A/B-family
frame of the face (``0x5f``) or loop (``0x62``) classes anywhere in the file
(the committed ``probe_bulk_stream`` frame walk), and no stride-8
``(30|b0) 04 04 ff`` face-bound run of three or more rows.

Read-only over the corpus; ``src/`` and the exporter are untouched.  Run::

  .venv/bin/python -I scripts/triage/probe_reference_plane_only.py \
      --report fitness/reports/20261125T161156Z-c85026.json

Writes ``docs/evidence/data/reference-plane-only-parts.csv`` (one row per
measured part) and ``docs/evidence/data/reference-plane-only-claims.csv``.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from catpart.geometry import grid  # noqa: E402

import probe_bulk_stream as bulk  # noqa: E402

INFINITY = 1e6
FACE, LOOP, EDGE_USE, PARAM = 0x00, 0x09, 0xFF, 0x0E
FBB_RUN = re.compile(rb"(?:[\x30\xb0]\x04\x04\xff....){3,}", re.S)
OUT_PARTS = ROOT / "docs" / "evidence" / "data" / "reference-plane-only-parts.csv"
OUT_CLAIMS = ROOT / "docs" / "evidence" / "data" / "reference-plane-only-claims.csv"


def ref_token(b: bytes, p: int):
    """One E5 reference token at ``p`` -> ``(value, next)``, or ``None``."""
    if p >= len(b):
        return None
    x = b[p]
    if x >= 0x80:
        return x - 0x80, p + 1
    if x == 0x08 and p + 1 < len(b):
        return b[p + 1], p + 2
    if x == 0x10 and p + 1 < len(b):
        return b[p + 1] << 8, p + 2
    if x == 0x18 and p + 2 < len(b):
        return b[p + 1] | b[p + 2] << 8, p + 3
    if x == 0x38 and p + 3 < len(b):
        return b[p + 1] | b[p + 2] << 8 | b[p + 3] << 16, p + 4
    if x == 0x30 and p + 2 < len(b):
        return (b[p + 1] | b[p + 2] << 8) << 8, p + 3
    return None


def refs(b: bytes, p: int, n: int):
    """``n`` reference tokens from ``p`` -> ``(values, next)``; ``(None, p)`` on a bad token."""
    out = []
    for _ in range(n):
        t = ref_token(b, p)
        if t is None:
            return None, p
        out.append(t[0])
        p = t[1]
    return out, p


def e5_by_id(data, spans=None) -> dict[int, tuple[int, bytes]]:
    """``{record_id: (class, payload)}`` over the committed admitted-run walk.

    ``spans`` defaults to the file's ``CATPrtCont`` regions (``grid.regions``,
    the same bounds the exporter's E5 route reads); tests pass explicit spans.
    """
    out = {}
    spans = grid.regions(data) if spans is None else spans
    walked = [(payload, end) for lo, hi in spans for _run, payload, end, _cls in grid._records(data, lo, hi)]
    for payload, end in walked:
        start = payload - 13
        cls = data[start + 3]
        rid = struct.unpack_from("<I", data, start + 9)[0]
        out[rid] = (cls, bytes(data[payload:end]))
    return out


def param_values(rec: tuple[int, bytes]) -> list[float] | None:
    cls, pl = rec
    if cls != PARAM or not pl or pl[0] < 0x80:
        return None
    _, p = refs(pl, 1, pl[0] - 0x80)
    if _ is None or p >= len(pl):
        return None
    if pl[p] >= 0x80:
        k, p = pl[p] - 0x80, p + 1
    else:
        if p + 4 > len(pl):
            return None
        k, p = struct.unpack_from("<I", pl, p)[0], p + 4
    if p + 12 * k - 4 > len(pl):
        return None
    return [struct.unpack_from("<d", pl, p + 12 * i)[0] for i in range(k)]


def classify_face(byid, payload: bytes) -> str:
    """``bounded`` | ``unbounded`` | ``mixed`` | ``unresolved`` for one class-0x00 face."""
    if not payload or payload[0] < 0x81:
        return "unresolved"
    face_refs, _ = refs(payload, 1, payload[0] - 0x80)
    if not face_refs or len(face_refs) < 2:
        return "unresolved"
    finite = infinite = 0
    for loop_id in face_refs[1:]:
        loop = byid.get(loop_id)
        if not loop or loop[0] != LOOP or not loop[1] or loop[1][0] < 0x82:
            return "unresolved"
        loop_refs, _ = refs(loop[1], 1, loop[1][0] - 0x80)
        if loop_refs is None:
            return "unresolved"
        pairs = loop_refs[: len(loop_refs) - len(loop_refs) % 2]
        for eu_id in pairs[1::2]:
            eu = byid.get(eu_id)
            if not eu or eu[0] != EDGE_USE:
                return "unresolved"
            er, _ = refs(eu[1], 1, 5)
            if er is None:
                return "unresolved"
            for pid in er[3:5]:
                rec = byid.get(pid)
                vals = param_values(rec) if rec else None
                if not vals:
                    return "unresolved"
                for v in vals:
                    if abs(v) >= INFINITY:
                        infinite += 1
                    else:
                        finite += 1
    if finite and infinite:
        return "mixed"
    return "unbounded" if infinite else "bounded"


def measure(data, spans=None) -> dict:
    byid = e5_by_id(data, spans)
    faces = collections.Counter(
        classify_face(byid, pl) for cls, pl in byid.values() if cls == FACE and pl and pl[0] >= 0x81
    )
    ab = collections.Counter()
    for c in bulk.clusters(data, 0, len(data)):
        records, _ = bulk.walk(data, c.start, c.end)
        ab.update(r.cls for r in records)
    fbb = max((len(m.group(0)) // 8 for m in FBB_RUN.finditer(data)), default=0)
    n_faces = sum(faces.values())
    only_unbounded = n_faces > 0 and faces["unbounded"] == n_faces
    verdict = (
        "reference-plane-only"
        if only_unbounded and not ab.get(0x5F) and not ab.get(0x62) and fbb < 3
        else "other"
    )
    return {
        "e5_records": len(byid),
        "faces": n_faces,
        "faces_bounded": faces["bounded"],
        "faces_unbounded": faces["unbounded"],
        "faces_mixed": faces["mixed"],
        "faces_unresolved": faces["unresolved"],
        "ab_face_frames": ab.get(0x5F, 0),
        "ab_loop_frames": ab.get(0x62, 0),
        "fbb_longest_run": fbb,
        "verdict": verdict,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    report = json.load(open(ROOT / args.report))
    l2 = {f["sha256"]: (f.get("l2") or {}) for f in report["files"]}
    rows = []
    missing = mismatched = 0
    with open(ROOT / "manifests" / "corpus-manifest.csv", newline="") as fh:
        manifest = [r for r in csv.DictReader(fh) if r["kind"] == "part"]
    for r in manifest:
        path = ROOT / r["local_path"]
        if not path.is_file():
            missing += 1
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != r["sha256"]:
            mismatched += 1
            continue
        s = l2.get(r["sha256"], {})
        row = {
            "sha256": r["sha256"],
            "split": r["split"],
            "path": r["path"],
            "l2_status": s.get("status"),
            "l2_class": s.get("failed_check") or s.get("error_class") or "",
        }
        row.update(measure(data))
        rows.append(row)
    fails = [x for x in rows if x["l2_status"] == "fail"]
    passes = [x for x in rows if x["l2_status"] == "pass"]
    neg_fail = [x for x in fails if x["verdict"] == "reference-plane-only"]
    neg_pass = [x for x in passes if x["verdict"] == "reference-plane-only"]
    claims = [
        ("RP-01", "kind=part rows measured (sha-verified)", len(rows), len(rows), "", "fact",
         f"manifest kind=part {len(manifest)}; missing locally {missing}; sha mismatch {mismatched}"),
        ("RP-02", "L2-fail rows whose only B-rep faces are unbounded reference planes", len(fails), len(neg_fail),
         f"{len(neg_fail) / len(fails):.4f}" if fails else "", "fact",
         "every E5 face's loop parameters at |v|>=1e6; no A/B 0x5f/0x62 frame; no FBB run>=3; "
         + "dev " + str(sum(x["split"] == "dev" for x in neg_fail))
         + " held-out " + str(sum(x["split"] == "held-out" for x in neg_fail))),
        ("RP-03", "L2-pass rows with the same verdict (control)", len(passes), len(neg_pass),
         f"{len(neg_pass) / len(passes):.4f}" if passes else "", "fact",
         "a passing part never has only unbounded faces"),
        ("RP-04", "L2-fail rows with >=1 bounded E5 face (meshable in principle)", len(fails),
         sum(1 for x in fails if x["faces_bounded"] or x["faces_mixed"]), "", "fact",
         "the point-4 target population"),
        ("RP-05", "faces left unresolved by the traversal (all measured rows)", sum(x["faces"] for x in rows),
         sum(x["faces_unresolved"] for x in rows), "", "fact", "0 means every face reached its parameter records"),
    ]
    for c in claims:
        print(" | ".join(str(v) for v in c))
    if not args.no_write:
        with open(OUT_PARTS, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), quoting=csv.QUOTE_MINIMAL)
            w.writeheader()
            w.writerows(sorted(rows, key=lambda x: x["sha256"]))
        with open(OUT_CLAIMS, "w", newline="") as fh:
            w = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
            w.writerow(["claim", "statement", "observations", "passes", "rate", "label", "detail"])
            w.writerows(claims)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
