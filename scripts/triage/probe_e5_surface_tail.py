#!/usr/bin/env python3
"""The 0x00e7 record's 148-byte tail: structure census (W15, 2026-11-22).

The class-table note (``docs/evidence/2026-11-22-e5-class-table.md``)
left the tail "not interpreted".  This probe measures its fields
corpus-wide over every parsed class-``0x00e7`` record:

- ``ST-01``: the tail-length census (148 on the plain family; the
  142/150/152 residue);
- ``ST-02``: the header law — ``u16@+2 == n_v - 1`` and ``u16@+6 ==
  n_u - 1`` (the span counts, mirrored with the head's lane order);
- ``ST-03``: the size fields — ``f64@+16`` against the v knot span and
  ``f64@+32`` against the u knot span (exact-equality rate and
  inside-span rate);
- ``ST-04``: the constant fields — ``+8``/``+24`` zero, ``+40``/``+56``
  one, ``+48`` zero;
- ``ST-05``: the reserved region ``+64..147`` zero rate and the
  active-tail residue;
- ``ST-06``: the face-parameterization reading — the record's own knot
  span against the pole-polyline arc length (``arc_u/span_u`` and
  ``arc_v/span_v`` in a 1 % band): the stored knots are the face's
  own (arc-length-style) parameterization, so the tail's sizes are the
  extents in a different (original-surface) parameterization and do not
  clip the geometry the decoder already evaluates.

Writes ``docs/evidence/data/e5-surface-tail-claims.csv``.  Read-only;
streams one file at a time.

Reproduce::

    .venv/bin/python -B -I scripts/triage/probe_e5_surface_tail.py
"""

from __future__ import annotations

import argparse
import csv
import gc
import mmap
import math
import struct
import sys
import collections
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT_CLAIMS = ROOT / "docs" / "evidence" / "data" / "e5-surface-tail-claims.csv"

sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import grid, surface  # noqa: E402

CLAIM_FIELDS = ["claim", "scope", "observations", "passes", "rate", "label", "detail"]
E7 = 0x00E7
BAND = 0.01


def near(a: float, b: float, tol: float = 1e-9) -> bool:
    return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def polyline_length(poles, axis: int) -> float:
    """Mean pole-polyline length along ``axis`` (0 = u index, 1 = v index)."""
    nu = len(poles)
    nv = len(poles[0])
    if axis == 0:
        lengths = [
            math.dist(poles[r][j], poles[r + 1][j])
            for r in range(nu - 1)
            for j in range(nv)
        ]
        return sum(lengths) / nv if nv else 0.0
    lengths = [
        math.dist(poles[r][j], poles[r][j + 1])
        for r in range(nu)
        for j in range(nv - 1)
    ]
    return sum(lengths) / nu if nu else 0.0


def sha_valid_files():
    out = []
    for row in csv.DictReader(MANIFEST.open(newline="")):
        path = ROOT / row["local_path"]
        if not path.is_file():
            continue
        digest = __import__("hashlib").sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() == row["sha256"]:
            out.append((row["sha256"], row["local_path"]))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    census = collections.Counter()
    files = sha_valid_files()
    if args.limit:
        files = files[: args.limit]

    for index, (sha, rel) in enumerate(files):
        path = ROOT / rel
        with path.open("rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            for payload, end, cls in grid.e5_records(data):
                if cls != E7:
                    continue
                head = surface.parse_e5_surface(data, payload, end)
                if head is None:
                    continue
                census["records"] += 1
                tail = bytes(data[head.grid + head.net_bytes : end])
                census[f"tail_{len(tail)}"] += 1
                if len(tail) < 64:
                    continue
                f64 = [struct.unpack_from("<d", tail, 8 * i)[0] for i in range(len(tail) // 8)]
                u16 = [struct.unpack_from("<H", tail, 2 * i)[0] for i in range(len(tail) // 2)]
                marker = "rational" if head.rational else "plain"
                census[f"marker_{marker}"] += 1
                # ST-02: the span-count header.
                if len(u16) >= 8:
                    census[f"hdr_v_{marker}"] += 1
                    census[f"hdr_v_hits_{marker}"] += u16[1] == head.n_v - 1
                    census[f"hdr_u_hits_{marker}"] += u16[3] == head.n_u - 1
                # ST-03: the size fields against the knot spans.
                if len(f64) >= 5:
                    span_u = head.knots_u[-1] - head.knots_u[0]
                    span_v = head.knots_v[-1] - head.knots_v[0]
                    size_v = f64[2]
                    size_u = f64[4]
                    if span_v > 1e-12:
                        census[f"size_v_span_{marker}"] += 1
                        census[f"size_v_eq_{marker}"] += near(size_v, span_v)
                        census[f"size_v_inside_{marker}"] += head.knots_v[0] - 1e-12 <= size_v <= head.knots_v[-1] + 1e-12
                    if span_u > 1e-12:
                        census[f"size_u_span_{marker}"] += 1
                        census[f"size_u_eq_{marker}"] += near(size_u, span_u)
                        census[f"size_u_inside_{marker}"] += head.knots_u[0] - 1e-12 <= size_u <= head.knots_u[-1] + 1e-12
                # ST-04: the constant fields.
                if len(f64) >= 8:
                    census[f"off_v_zero_{marker}"] += f64[1] == 0.0
                    census[f"off_u_zero_{marker}"] += f64[3] == 0.0
                    census[f"c40_one_{marker}"] += f64[5] == 1.0
                    census[f"c48_zero_{marker}"] += f64[6] == 0.0
                    census[f"c56_one_{marker}"] += f64[7] == 1.0
                # ST-05: the reserved region.
                census[f"reserved_zero_{marker}"] += all(x == 0.0 for x in f64[8:])
                # ST-06: the face-parameterization reading.
                poles, _weights = surface.e5_pole_data(data, head)
                span_u = head.knots_u[-1] - head.knots_u[0]
                span_v = head.knots_v[-1] - head.knots_v[0]
                if span_u > 1e-12:
                    arc_u = polyline_length(poles, 0)
                    census["arc_u_span"] += 1
                    census["arc_u_in_band"] += abs(arc_u / span_u - 1.0) <= BAND
                if span_v > 1e-12:
                    arc_v = polyline_length(poles, 1)
                    census["arc_v_span"] += 1
                    census["arc_v_in_band"] += abs(arc_v / span_v - 1.0) <= BAND
            data.close()
        if index % 100 == 0:
            print(f"{index}/{len(files)} files", flush=True)
        gc.collect()

    rows = []
    def add(claim, obs, passes, label, detail):
        rows.append([claim, "corpus", obs, passes, (passes / obs) if obs else None,
                     label, detail])

    total = census["records"]
    for length in (148, 142, 150, 152):
        add(f"ST-01.tail_{length}", total, census[f"tail_{length}"], "law",
            f"records whose tail is exactly {length} bytes")
    for marker in ("plain", "rational"):
        n = census[f"marker_{marker}"]
        if not n:
            continue
        add(f"ST-02.spans_v.{marker}", n, census[f"hdr_v_hits_{marker}"], "law",
            "u16@+2 == n_v - 1 (the v span count, v-first like the head)")
        add(f"ST-02.spans_u.{marker}", n, census[f"hdr_u_hits_{marker}"], "law",
            "u16@+6 == n_u - 1 (the u span count)")
        if census[f"size_v_span_{marker}"]:
            add(f"ST-03.size_v_eq.{marker}", census[f"size_v_span_{marker}"],
                census[f"size_v_eq_{marker}"], "law",
                "f64@+16 equals the v knot span exactly")
            add(f"ST-03.size_v_inside.{marker}", census[f"size_v_span_{marker}"],
                census[f"size_v_inside_{marker}"], "candidate",
                "f64@+16 sits inside the v knot span")
        if census[f"size_u_span_{marker}"]:
            add(f"ST-03.size_u_eq.{marker}", census[f"size_u_span_{marker}"],
                census[f"size_u_eq_{marker}"], "law",
                "f64@+32 equals the u knot span exactly")
            add(f"ST-03.size_u_inside.{marker}", census[f"size_u_span_{marker}"],
                census[f"size_u_inside_{marker}"], "candidate",
                "f64@+32 sits inside the u knot span")
        add(f"ST-04.constants.{marker}", n, census[f"off_v_zero_{marker}"], "law",
            "f64@+8 == 0.0 (the size pair's shared offset slot)")
        add(f"ST-04.constants_u.{marker}", n, census[f"off_u_zero_{marker}"], "law",
            "f64@+24 == 0.0")
        add(f"ST-04.c40.{marker}", n, census[f"c40_one_{marker}"], "law", "f64@+40 == 1.0")
        add(f"ST-04.c48.{marker}", n, census[f"c48_zero_{marker}"], "law", "f64@+48 == 0.0")
        add(f"ST-04.c56.{marker}", n, census[f"c56_one_{marker}"], "law", "f64@+56 == 1.0")
        add(f"ST-05.reserved.{marker}", n, census[f"reserved_zero_{marker}"], "law",
            "the +64..147 region is all zeros")
    add("ST-06.arc_u", census["arc_u_span"], census["arc_u_in_band"], "law",
        "the u knot span matches the u pole-polyline length in a 1% band "
        "(the stored knots are the face's own parameterization)")
    add("ST-06.arc_v", census["arc_v_span"], census["arc_v_in_band"], "law",
        "the v knot span matches the v pole-polyline length in a 1% band")

    with OUT_CLAIMS.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(CLAIM_FIELDS)
        writer.writerows(rows)
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
