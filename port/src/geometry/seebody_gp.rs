//! Compact ``CATSeeBodyCont`` CAT3DFaceGP decoder (W26, 2026-11-24) —
//! the port of the Python reference module
//! ``catpart.geometry.seebody_gp`` (``src/catpart/geometry/seebody_gp.py``),
//! per spec §2.1 of ``docs/specs/phase5-viewer-spec.md``.
//!
//! The official ``empty-mesh`` parts carry a compact face-GP stream
//! inside ``CATSeeBodyCont`` / ``CATBRepModeContainer`` regions: a
//! declared vertex region whose 2-bit LCP table writes only the
//! coordinates that changed since the previous vertex, followed
//! immediately by ``0x51`` face-GP (and ``0x50`` counter-table)
//! records over that node's own element space.  The nested-store route
//! finds no 01 06 pool in these parts, so the regular composite,
//! facet, surface, grid and CATSurfacicRep routes all stay empty; this
//! module decodes the compact stream directly and sits in the export
//! fallback chain after face-gp and before the display carriers.
//!
//! Format law and fail-closed gates mirror the twin verbatim (see its
//! docstring and ``docs/evidence/2026-11-24-seebody-compact-face-gp.md``):
//! the ``04 04 fd ff`` node's ``ff ff 02 00`` token declares
//! ``n_floats`` (``n_verts = n_floats // 3``), the ``a5 d4 68 53``
//! header carries ``ceil(n_verts / 4)`` LCP-table bytes
//! (``SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}``), the ``u32le write_count``
//! must equal ``sum(SHAPES[v])`` (walk-exact), and the written
//! ``f32le`` values reconstruct each element through the running
//! (x, y, z).  A record that does not close byte-exact, a reference
//! outside the node's element space, or a member that tips an
//! undirected edge past two uses is refused whole; the scan returns
//! ``None`` unless the merged soup is non-empty and manifold.
//!
//! Record variants (W28, measured on the 143 closure refusals of
//! ``docs/evidence/2026-11-29-facegp-extra-variant.md``): ``0x50``
//! records whose ``extra`` slot (u16le at +13) is ``0xffff`` carry
//! their kind bytes at +55 — format A (split loop tables) or format B
//! (``ff`` escape, u16le counts, one up-front strips' table); a
//! ``0x51``-flagged 0x50-shaped header (no ``02 00 33 32`` tag,
//! ``extra == 0``, kind ``00 03`` at +55) is format A-51 (8B normal
//! block, then format A's body); a fixed 8-byte ``b0 04 04 ff <4B>``
//! block may replace the ``[0x20|0x30]`` color header before a bare
//! ``0x51`` record (boundary variant, no color claimed).  Every other
//! ``extra > 256`` value stays refused, and every gate still applies
//! to every record, old and new.
//!
//! Numeric contract (spec §2.2): coordinates are f32 widened to f64
//! once at read (every gate compares the widening, so Python and Rust
//! decide identically); the triangle records carry the native BGR
//! color bytes read back as RGB.
#![allow(clippy::suboptimal_flops)]

use super::mesh::{self, EdgeGuard};

/// The route's source label (the twin's ``seebody_gp.SOURCE``).
pub const SOURCE: &str = "seebody-compact-face-gp";

/// LCP slot shape -> written coordinate count: 0 = full write,
/// 1 = keep (no words), 2 = z only, 3 = y/z.
const SHAPES: [usize; 4] = [3, 0, 1, 2];
const NODE_MAGIC: &[u8; 4] = b"\x04\x04\xfd\xff";
const CGR_TOKEN: &[u8; 4] = b"\xff\xff\x02\x00";
const LCP_SIG: &[u8; 4] = b"\xa5\xd4\x68\x53";
const TAG_51: &[u8; 4] = b"\x02\x00\x33\x32";
const COL_MID: &[u8; 4] = b"\x04\x04\xff\xff";
/// The ``b0`` boundary block's 3-byte mid (the twin's ``b0 04 04 ff``
/// color-header/boundary variant before a bare ``0x51`` record).
const B0_MID: &[u8; 3] = b"\x04\x04\xff";
/// CATIA V5's default PartBody solid color (the twin's default).
pub const DEFAULT_COLOR: [u8; 3] = [210, 210, 255];
/// Walk-exact node bound (anti-OOM): the declared vertex count must stay
/// inside a part-scale envelope before the LCP table's slot list is built.
const MAX_VERTS: usize = 3_000_000;

/// One part's compact see-body decode — the twin's
/// :class:`catpart.geometry.seebody_gp.SeeBodyScan` dataclass.
#[derive(Debug, Clone, PartialEq)]
pub struct SeeBodyScan {
    /// The written points of every accepted node, node order.
    pub vertices: Vec<(f64, f64, f64)>,
    /// The accepted triangles (per-node offsets applied).
    pub triangles: Vec<(u32, u32, u32)>,
    /// The native CATIA RGB per triangle (same order as ``triangles``).
    pub tri_colors: Vec<[u8; 3]>,
    /// Walk-exact compact nodes.
    pub nodes: usize,
    /// Nodes using the two-sample, candidate full-XYZ array framing.
    pub full_write_nodes: usize,
    /// Every candidate record over the nodes' territories.
    pub records_total: usize,
    /// Records closing byte-exact at their extent.
    pub records_exact_close: usize,
    /// Records emitted behind the incremental edge guard.
    pub records_accepted: usize,
    /// Collapsed member triangles skipped by the strip/fan law.
    pub degenerate_filtered: usize,
}

fn nice(v: f64) -> bool {
    v.is_finite() && v.abs() < 1e9
}

fn read_p1g(data: &[u8], p: usize) -> Option<(usize, usize)> {
    if p >= data.len() {
        return None;
    }
    if data[p] == 0xFF {
        if p + 5 > data.len() {
            return None;
        }
        let val = u32::from_le_bytes(data[p + 1..p + 5].try_into().ok()?) as usize;
        Some((val, p + 5))
    } else {
        Some((data[p] as usize, p + 1))
    }
}

fn find_bytes(data: &[u8], needle: &[u8], lo: usize, hi: usize) -> Option<usize> {
    let end = hi.min(data.len());
    if lo >= end || needle.len() > end - lo {
        return None;
    }
    data[lo..end]
        .windows(needle.len())
        .position(|w| w == needle)
        .map(|off| lo + off)
}

fn find_all_bytes(data: &[u8], needle: &[u8], lo: usize, hi: usize) -> Vec<usize> {
    let end = hi.min(data.len());
    let mut out = Vec::new();
    let mut pos = lo;
    while let Some(hit) = find_bytes(data, needle, pos, end) {
        out.push(hit);
        pos = hit + 1;
    }
    out
}

fn cross_zero(a: (f64, f64, f64), b: (f64, f64, f64), c: (f64, f64, f64)) -> bool {
    let ab = (b.0 - a.0, b.1 - a.1, b.2 - a.2);
    let ac = (c.0 - a.0, c.1 - a.1, c.2 - a.2);
    let cx = ab.1 * ac.2 - ab.2 * ac.1;
    let cy = ab.2 * ac.0 - ab.0 * ac.2;
    let cz = ab.0 * ac.1 - ab.1 * ac.0;
    cx == 0.0 && cy == 0.0 && cz == 0.0
}

/// One loop's triangles under the strip/fan semantics — twin:
/// ``composite._loop_triangles`` (repeated coordinates always skipped;
/// strips also skip the exactly-zero cross product, fans do not).
/// Returns the emitted triangles and the skipped degenerate count.
fn loop_triangles(
    is_fan: bool,
    idxs: &[u32],
    pts: &[(f64, f64, f64)],
) -> (Vec<(u32, u32, u32)>, usize) {
    let mut out = Vec::new();
    let mut degenerate = 0usize;
    if idxs.len() < 3 {
        return (out, degenerate);
    }
    if is_fan {
        let a = pts[idxs[0] as usize];
        for t in 1..idxs.len() - 1 {
            let b = pts[idxs[t] as usize];
            let c = pts[idxs[t + 1] as usize];
            if a != b && b != c && a != c {
                out.push((idxs[0], idxs[t], idxs[t + 1]));
            } else {
                degenerate += 1;
            }
        }
    } else {
        for t in 0..idxs.len() - 2 {
            // Classify the window in loop order, exactly as the Python
            // reference does: the exact-zero cross product is not
            // permutation invariant in floating point, so the odd-window
            // winding flip must apply to the EMITTED triple only, after
            // the degeneracy predicate (AUD-01).
            let a = pts[idxs[t] as usize];
            let b = pts[idxs[t + 1] as usize];
            let c = pts[idxs[t + 2] as usize];
            if a != b && b != c && a != c && !cross_zero(a, b, c) {
                let tri = if t % 2 == 1 {
                    (idxs[t + 2], idxs[t + 1], idxs[t])
                } else {
                    (idxs[t], idxs[t + 1], idxs[t + 2])
                };
                out.push(tri);
            } else {
                degenerate += 1;
            }
        }
    }
    (out, degenerate)
}

struct CgrNode {
    pos: usize,
    n_verts: usize,
    fend: usize,
    elems: Vec<Option<(f64, f64, f64)>>,
    full_write: bool,
}

/// The record body encoding — the twin's ``fmt`` event element:
/// ``Upfront`` is the W26 law (all loop counts up front), ``Split`` is
/// formats A / A-51 (the strips' counts + their values, then the fans'
/// counts + their values), ``Escape`` is format B (the ``ff`` escape:
/// u16le counts, one up-front strips' table).
#[derive(Clone, Copy, PartialEq, Eq)]
enum BodyFmt {
    Upfront,
    Split,
    Escape,
}

/// One candidate record — the twin's event tuple ``(rstart, flag,
/// kind_off, rgb, fmt)``.
type Event = (usize, u8, usize, Option<[u8; 3]>, BodyFmt);

/// The count-first token form (dyn-30, candidate) — the twin of
/// ``CGR_COUNT_FIRST_TOKEN``: ``ff ff 00 ff`` + u32le float count, the
/// only exact-walk node form of 9/25 see-body-empty parts.
const CGR_COUNT_FIRST_TOKEN: &[u8; 4] = b"\xff\xff\x00\xff";

fn find_cgr_nodes(data: &[u8]) -> Vec<CgrNode> {
    let mut nodes = Vec::new();
    let n = data.len();
    let mut pos = 0usize;
    while let Some(npos) = find_bytes(data, NODE_MAGIC, pos, n) {
        if let Some(node) = node_at(data, npos, n) {
            nodes.push(node);
        }
        pos = npos + 4;
    }
    nodes
}

/// One ``04 04 fd ff`` node under the declared vertex-region law (the
/// twin of :fn:`_node_at`): the shipped token form first, then the
/// count-first form; one node per magic, the shipped priority kept.
fn node_at(data: &[u8], npos: usize, n: usize) -> Option<CgrNode> {
    let limit = (npos + 64).min(n);
    if let Some(node) = find_bytes(data, CGR_TOKEN, npos + 4, limit)
        .and_then(|tok| read_p1g(data, tok + 4))
        .and_then(|(n_floats, after)| {
            walk_vertex_region(data, npos, n_floats, after)
                .or_else(|| walk_full_write_vertex_region(data, npos, n_floats, after))
        })
    {
        return Some(node);
    }
    let tok = find_bytes(data, CGR_COUNT_FIRST_TOKEN, npos + 4, limit)?;
    let count_bytes: [u8; 4] = data.get(tok + 4..tok + 8)?.try_into().ok()?;
    let n_floats = u32::from_le_bytes(count_bytes) as usize;
    let after = tok + 8;
    walk_vertex_region(data, npos, n_floats, after)
        .or_else(|| walk_full_write_vertex_region(data, npos, n_floats, after))
}

/// The walk-exact gate of one declared vertex region (see :fn:`node_at`).
#[allow(unused_assignments)] // the running (x, y, z) carry the LCP slots
fn walk_vertex_region(
    data: &[u8],
    npos: usize,
    n_floats: usize,
    count_end: usize,
) -> Option<CgrNode> {
    let n = data.len();
    if n_floats == 0 || !n_floats.is_multiple_of(3) || n_floats / 3 > MAX_VERTS {
        return None;
    }
    let n_verts = n_floats / 3;
    let sig = find_bytes(data, LCP_SIG, count_end, (count_end + 32).min(n))?;
    let tab_start = sig + 5;
    let tab_len = n_verts.div_ceil(4);
    let wc_pos = tab_start + tab_len;
    if wc_pos + 4 > n {
        return None;
    }
    let wc = u32::from_le_bytes(data[wc_pos..wc_pos + 4].try_into().unwrap()) as usize;
    let mut slots = Vec::with_capacity(n_verts);
    'slot_fill: for &b in &data[tab_start..tab_start + tab_len] {
        for shift in [0, 2, 4, 6] {
            if slots.len() == n_verts {
                break 'slot_fill;
            }
            slots.push(((b >> shift) & 3) as usize);
        }
    }
    let ewc: usize = slots.iter().map(|&v| SHAPES[v]).sum();
    if wc != ewc || wc_pos + 4 + 4 * wc > n {
        return None;
    }
    let mut fp = wc_pos + 4;
    let (mut x, mut y, mut z) = (0.0f64, 0.0f64, 0.0f64);
    let mut elems = Vec::with_capacity(n_verts);
    for v in slots {
        match SHAPES[v] {
            0 => {
                elems.push(None);
                continue;
            }
            3 => {
                x = f32::from_le_bytes(data[fp..fp + 4].try_into().unwrap()) as f64;
                y = f32::from_le_bytes(data[fp + 4..fp + 8].try_into().unwrap()) as f64;
                z = f32::from_le_bytes(data[fp + 8..fp + 12].try_into().unwrap()) as f64;
                fp += 12;
            }
            2 => {
                y = f32::from_le_bytes(data[fp..fp + 4].try_into().unwrap()) as f64;
                z = f32::from_le_bytes(data[fp + 4..fp + 8].try_into().unwrap()) as f64;
                fp += 8;
            }
            _ => {
                z = f32::from_le_bytes(data[fp..fp + 4].try_into().unwrap()) as f64;
                fp += 4;
            }
        }
        if !nice(x) || !nice(y) || !nice(z) {
            return None;
        }
        elems.push(Some((x, y, z)));
    }
    Some(CgrNode {
        pos: npos,
        n_verts,
        fend: fp,
        elems,
        full_write: false,
    })
}

/// Candidate direct full-XYZ framing measured on two see-body gap parts.
/// Marker ``0x01`` follows the normal LCP signature and is followed by
/// exactly the declared xyz f32 words. The record and merged manifold
/// gates remain unchanged; this is tried only after the LCP walk declines.
fn walk_full_write_vertex_region(
    data: &[u8],
    npos: usize,
    n_floats: usize,
    count_end: usize,
) -> Option<CgrNode> {
    if n_floats == 0 || !n_floats.is_multiple_of(3) || n_floats / 3 > MAX_VERTS {
        return None;
    }
    let n_verts = n_floats / 3;
    let sig = find_bytes(data, LCP_SIG, count_end, count_end.saturating_add(32))?;
    if data.get(sig + 4) != Some(&0x01) {
        return None;
    }
    let fp = sig.checked_add(5)?;
    let byte_count = n_floats.checked_mul(4)?;
    let end = fp.checked_add(byte_count)?;
    let bytes = data.get(fp..end)?;
    let mut elems = Vec::with_capacity(n_verts);
    let (chunks, remainder) = bytes.as_chunks::<12>();
    if !remainder.is_empty() {
        return None;
    }
    for chunk in chunks {
        let x = f32::from_le_bytes(chunk[0..4].try_into().ok()?) as f64;
        let y = f32::from_le_bytes(chunk[4..8].try_into().ok()?) as f64;
        let z = f32::from_le_bytes(chunk[8..12].try_into().ok()?) as f64;
        if !nice(x) || !nice(y) || !nice(z) {
            return None;
        }
        elems.push(Some((x, y, z)));
    }
    Some(CgrNode {
        pos: npos,
        n_verts,
        fend: end,
        elems,
        full_write: true,
    })
}

/// Resolve one element reference (twin of the Python ``_KeepResolver``):
/// ``resolved[r]`` is the rank slot `r` maps to - its own written rank, or
/// the preceding written element's rank for a keep slot. A keep run
/// reaching the first slot maps to the LCP initial state (the origin,
/// P1i), appended lazily so a node whose records never use it keeps its
/// exact point list.
fn resolve_ref(
    r: usize,
    n_verts: usize,
    resolved: &[Option<u32>],
    origin_rank: &mut Option<u32>,
    points: &mut Vec<(f64, f64, f64)>,
) -> Option<u32> {
    if r >= n_verts {
        return None;
    }
    if let Some(rank) = resolved[r] {
        return Some(rank);
    }
    if origin_rank.is_none() {
        *origin_rank = Some(points.len() as u32);
        points.push((0.0, 0.0, 0.0));
    }
    *origin_rank
}

/// Decode a part's compact see-body nodes, fail-closed — the twin's
/// :func:`catpart.geometry.seebody_gp.scan_part`.
pub fn scan_part(data: &[u8]) -> Option<SeeBodyScan> {
    let nodes = find_cgr_nodes(data);
    if nodes.is_empty() {
        return None;
    }
    let mut all_pts: Vec<(f64, f64, f64)> = Vec::new();
    let mut all_tris: Vec<(u32, u32, u32)> = Vec::new();
    let mut all_cols: Vec<[u8; 3]> = Vec::new();
    let (mut tot_recs, mut tot_exact, mut tot_acc, mut tot_degenerate) =
        (0usize, 0usize, 0usize, 0usize);

    for (ni, node) in nodes.iter().enumerate() {
        let hi = if ni + 1 < nodes.len() {
            nodes[ni + 1].pos
        } else {
            data.len()
        };
        let fend = node.fend;
        let width: usize = if node.n_verts <= 255 { 1 } else { 2 };

        // Collect (record_start, flag, kind_offset, optional RGB, body fmt).
        let mut events: Vec<Event> = Vec::new();
        for o in find_all_bytes(data, TAG_51, fend, hi) {
            if o >= fend + 5
                && data[o - 5] == 0x51
                && o + 49 <= hi
                && data[o + 44] == 0x00
                && data[o + 45] == 0x03
            {
                let has_col = o >= fend + 13
                    && (data[o - 13] == 0x20 || data[o - 13] == 0x30)
                    && &data[o - 12..o - 8] == COL_MID;
                let has_b0 =
                    o >= fend + 13 && data[o - 13] == 0xB0 && &data[o - 12..o - 9] == B0_MID;
                let rstart = if has_col || has_b0 { o - 13 } else { o - 5 };
                let rgb = if has_col {
                    Some([data[o - 6], data[o - 7], data[o - 8]])
                } else {
                    None
                };
                events.push((rstart, 0x51, o + 44, rgb, BodyFmt::Upfront));
            }
        }
        let mut terms: Vec<usize> = Vec::new();
        for mid in find_all_bytes(data, COL_MID, fend + 1, hi) {
            let o = mid - 1;
            if o + 9 <= hi && (data[o] == 0x20 || data[o] == 0x30) {
                if data[o + 8] == 0x00 {
                    terms.push(o);
                } else if data[o + 8] == 0x50 && o + 15 <= hi {
                    let extra = u16::from_le_bytes([data[o + 13], data[o + 14]]) as usize;
                    if extra <= 256 {
                        let kind_off = o + 55 + extra;
                        if kind_off + 7 <= hi
                            && data[kind_off] == 0x00
                            && data[kind_off + 1] == 0x00
                        {
                            events.push((
                                o,
                                0x50,
                                kind_off,
                                Some([data[o + 7], data[o + 6], data[o + 5]]),
                                BodyFmt::Upfront,
                            ));
                        }
                    } else if extra == 0xFFFF
                        && o + 62 <= hi
                        && data[o + 55] == 0x00
                        && data[o + 56] == 0x00
                    {
                        // the "no extra" variant (2026-11-29): the kind
                        // bytes sit at +55; format B's ``ff`` escape
                        // widens the counts to u16le, format A keeps the
                        // u8 counts with the split loop tables
                        let rgb = Some([data[o + 7], data[o + 6], data[o + 5]]);
                        if data[o + 57] == 0xFF {
                            if o + 66 <= hi {
                                events.push((o, 0x50, o + 55, rgb, BodyFmt::Escape));
                            }
                        } else {
                            events.push((o, 0x50, o + 55, rgb, BodyFmt::Split));
                        }
                    }
                } else if data[o + 8] == 0x51
                    && o + 60 <= hi
                    && data[o + 13..o + 17] != *TAG_51
                    && data[o + 13] == 0x00
                    && data[o + 14] == 0x00
                    && data[o + 55] == 0x00
                    && data[o + 56] == 0x03
                {
                    // format A-51: the 0x50 header shape with the 0x51
                    // event flag, kind ``00 03`` at +55, the 8B normal
                    // block at +60..67, then format A's split tables
                    events.push((
                        o,
                        0x51,
                        o + 55,
                        Some([data[o + 7], data[o + 6], data[o + 5]]),
                        BodyFmt::Split,
                    ));
                }
            }
        }
        events.sort_by_key(|e| e.0);

        let mut points: Vec<(f64, f64, f64)> = Vec::new();
        // `resolved[i]` is the written-point rank slot `i` resolves to:
        // its own rank when written, the preceding written element's rank
        // for a keep slot (the LCP keep-slot convention), `None` before
        // the first write. One pass, so a long keep run costs O(1) per
        // reference instead of a walk back (AUD-06).
        let mut resolved: Vec<Option<u32>> = vec![None; node.n_verts];
        let mut last_written: Option<u32> = None;
        for (i, opt_pt) in node.elems.iter().enumerate() {
            if let Some(pt) = opt_pt {
                last_written = Some(points.len() as u32);
                points.push(*pt);
            }
            resolved[i] = last_written;
        }
        // The LCP initial state is the origin (P1i): a keep run reaching
        // the first slot resolves to it, appended lazily (twin of the
        // Python ``origin_rank``).
        let mut origin_rank: Option<u32> = None;
        let read_ref = |p: usize| -> (usize, usize) {
            if width == 1 {
                (data[p] as usize, p + 1)
            } else {
                (u16::from_be_bytes([data[p], data[p + 1]]) as usize, p + 2)
            }
        };

        let mut guard = EdgeGuard::default();
        let mut node_tris: Vec<(u32, u32, u32)> = Vec::new();
        let mut node_cols: Vec<[u8; 3]> = Vec::new();
        let mut last_rgb = DEFAULT_COLOR;
        tot_recs += events.len();

        for (idx, &(rstart, flag, kind_off, rgb, fmt)) in events.iter().enumerate() {
            if let Some(color) = rgb {
                last_rgb = color;
            }
            let mut rend = if idx + 1 < events.len() {
                events[idx + 1].0
            } else {
                hi
            };
            for &tm in &terms {
                if tm > rstart && tm < rend {
                    rend = tm;
                    break;
                }
            }
            let (n_tris, n_strips, n_fans, mut p) = match fmt {
                // format B: u16le counts nt at +58, ns at +62 (nf at +64
                // is header-only — the body's one table is ns counts)
                BodyFmt::Escape => (
                    u16::from_le_bytes([data[kind_off + 3], data[kind_off + 4]]) as usize,
                    u16::from_le_bytes([data[kind_off + 7], data[kind_off + 8]]) as usize,
                    0usize,
                    kind_off + 11,
                ),
                _ => (
                    data[kind_off + 2] as usize,
                    data[kind_off + 3] as usize,
                    data[kind_off + 4] as usize,
                    kind_off + 5 + if flag == 0x51 { 8 } else { 2 },
                ),
            };
            let mut rec_tris: Vec<(u32, u32, u32)> = Vec::new();
            let mut rec_degenerate = 0usize;
            let mut ok = true;

            for _ in 0..n_tris {
                if p + 3 * width > rend {
                    ok = false;
                    break;
                }
                let (a, p1) = read_ref(p);
                let (b, p2) = read_ref(p1);
                let (c, p3) = read_ref(p2);
                p = p3;
                match (
                    resolve_ref(a, node.n_verts, &resolved, &mut origin_rank, &mut points),
                    resolve_ref(b, node.n_verts, &resolved, &mut origin_rank, &mut points),
                    resolve_ref(c, node.n_verts, &resolved, &mut origin_rank, &mut points),
                ) {
                    (Some(ra), Some(rb), Some(rc)) => {
                        if ra != rb && rb != rc && ra != rc {
                            rec_tris.push((ra, rb, rc));
                        } else {
                            rec_degenerate += 1;
                        }
                    }
                    _ => {
                        ok = false;
                        break;
                    }
                }
            }
            if ok && (n_strips > 0 || n_fans > 0) {
                match fmt {
                    BodyFmt::Escape => {
                        if p + n_strips * width > rend {
                            ok = false;
                        } else {
                            let mut cnts = Vec::with_capacity(n_strips);
                            for _ in 0..n_strips {
                                let (c, np) = read_ref(p);
                                p = np;
                                cnts.push(c);
                            }
                            for c in cnts {
                                if c < 3 || p + c * width > rend {
                                    ok = false;
                                    break;
                                }
                                let mut rloop = Vec::with_capacity(c);
                                for _ in 0..c {
                                    let (r, np) = read_ref(p);
                                    p = np;
                                    match resolve_ref(
                                        r,
                                        node.n_verts,
                                        &resolved,
                                        &mut origin_rank,
                                        &mut points,
                                    ) {
                                        Some(rr) => rloop.push(rr),
                                        None => {
                                            ok = false;
                                            break;
                                        }
                                    }
                                }
                                if !ok {
                                    break;
                                }
                                // format B's one table: strips
                                let (tris, degenerate) = loop_triangles(false, &rloop, &points);
                                rec_tris.extend(tris);
                                rec_degenerate += degenerate;
                            }
                        }
                    }
                    BodyFmt::Split => {
                        // formats A / A-51: the strips' counts + their
                        // values, then the fans' counts + their values
                        for phase in 0..2 {
                            if !ok {
                                break;
                            }
                            let count_n = if phase == 0 { n_strips } else { n_fans };
                            let mut cnts = Vec::with_capacity(count_n);
                            for _ in 0..count_n {
                                if p + width > rend {
                                    ok = false;
                                    break;
                                }
                                let (c, np) = read_ref(p);
                                p = np;
                                cnts.push(c);
                            }
                            if !ok {
                                break;
                            }
                            for c in cnts {
                                if c < 3 || p + c * width > rend {
                                    ok = false;
                                    break;
                                }
                                let mut rloop = Vec::with_capacity(c);
                                for _ in 0..c {
                                    let (r, np) = read_ref(p);
                                    p = np;
                                    match resolve_ref(
                                        r,
                                        node.n_verts,
                                        &resolved,
                                        &mut origin_rank,
                                        &mut points,
                                    ) {
                                        Some(rr) => rloop.push(rr),
                                        None => {
                                            ok = false;
                                            break;
                                        }
                                    }
                                }
                                if !ok {
                                    break;
                                }
                                let (tris, degenerate) =
                                    loop_triangles(phase == 1, &rloop, &points);
                                rec_tris.extend(tris);
                                rec_degenerate += degenerate;
                            }
                        }
                    }
                    BodyFmt::Upfront => {
                        if p + (n_strips + n_fans) * width > rend {
                            ok = false;
                        } else {
                            let mut cnts = Vec::with_capacity(n_strips + n_fans);
                            for _ in 0..(n_strips + n_fans) {
                                let (c, np) = read_ref(p);
                                p = np;
                                cnts.push(c);
                            }
                            for (si, c) in cnts.into_iter().enumerate() {
                                if c < 3 || p + c * width > rend {
                                    ok = false;
                                    break;
                                }
                                let mut rloop = Vec::with_capacity(c);
                                for _ in 0..c {
                                    let (r, np) = read_ref(p);
                                    p = np;
                                    match resolve_ref(
                                        r,
                                        node.n_verts,
                                        &resolved,
                                        &mut origin_rank,
                                        &mut points,
                                    ) {
                                        Some(rr) => rloop.push(rr),
                                        None => {
                                            ok = false;
                                            break;
                                        }
                                    }
                                }
                                if !ok {
                                    break;
                                }
                                let (tris, degenerate) =
                                    loop_triangles(si >= n_strips, &rloop, &points);
                                rec_tris.extend(tris);
                                rec_degenerate += degenerate;
                            }
                        }
                    }
                }
            }
            let exact = ok && (p == rend || p + 1 == rend);
            if exact {
                tot_exact += 1;
            }
            if exact && !rec_tris.is_empty() && guard.admit(&rec_tris) {
                node_cols.extend(std::iter::repeat_n(last_rgb, rec_tris.len()));
                node_tris.extend(rec_tris);
                tot_degenerate += rec_degenerate;
                tot_acc += 1;
            }
        }
        if !node_tris.is_empty() {
            let base = all_pts.len() as u32;
            all_pts.extend(points);
            all_tris.extend(
                node_tris
                    .into_iter()
                    .map(|(a, b, c)| (a + base, b + base, c + base)),
            );
            all_cols.extend(node_cols);
        }
    }

    if all_tris.is_empty() || !mesh::mesh_stats(&all_tris).manifold {
        return None;
    }
    Some(SeeBodyScan {
        vertices: all_pts,
        triangles: all_tris,
        tri_colors: all_cols,
        nodes: nodes.len(),
        full_write_nodes: nodes.iter().filter(|node| node.full_write).count(),
        records_total: tot_recs,
        records_exact_close: tot_exact,
        records_accepted: tot_acc,
        degenerate_filtered: tot_degenerate,
    })
}

/// The summary warning's prose — twin:
/// :func:`catpart.geometry.seebody_gp.warning_detail`.
pub fn warning_detail(scan: &SeeBodyScan) -> String {
    let mut detail = format!(
        "{} compact see-body node(s), {}/{} face record(s) accepted \
         ({} byte-exact closures), {} vertices, {} triangles: the \
         declared vertex region's exact coordinate gate (2-bit LCP or \
         candidate direct full-XYZ framing), the \
         per-record byte-exact closure gate and the incremental edge \
         guard (docs/evidence/2026-11-24-seebody-compact-face-gp.md)",
        scan.nodes,
        scan.records_accepted,
        scan.records_total,
        scan.records_exact_close,
        scan.vertices.len(),
        scan.triangles.len(),
    );
    if scan.full_write_nodes > 0 {
        detail.push_str(&format!(
            "; {} candidate direct full-XYZ node(s)",
            scan.full_write_nodes
        ));
    }
    if scan.degenerate_filtered > 0 {
        detail.push_str(&format!(
            "; {} collapsed (zero-area or repeated-coordinate) member \
             triangle(s) skipped by the strip/fan law",
            scan.degenerate_filtered
        ));
    }
    detail
}

#[cfg(test)]
mod tests {
    use super::*;

    const TETRA: [(f64, f64, f64); 4] = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (0.0, 0.0, 10.0),
    ];
    const TETRA_TRIS: [(u32, u32, u32); 4] = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)];

    fn lcp_node(points: &[(f64, f64, f64)], slots: &[usize]) -> Vec<u8> {
        assert_eq!(points.len(), slots.len());
        let mut floats: Vec<f32> = Vec::new();
        for (pt, &slot) in points.iter().zip(slots) {
            match SHAPES[slot] {
                3 => floats.extend([pt.0 as f32, pt.1 as f32, pt.2 as f32]),
                2 => floats.extend([pt.1 as f32, pt.2 as f32]),
                1 => floats.push(pt.2 as f32),
                _ => {}
            }
        }
        let n_verts = points.len();
        let mut out = Vec::new();
        out.extend_from_slice(NODE_MAGIC);
        out.extend_from_slice(CGR_TOKEN);
        if 3 * n_verts <= 255 {
            out.push((3 * n_verts) as u8);
        } else {
            out.push(0xFF);
            out.extend_from_slice(&(3 * n_verts as u32).to_le_bytes());
        }
        out.extend_from_slice(&[0x11; 5]);
        out.extend_from_slice(LCP_SIG);
        out.push(0);
        let mut table = vec![0u8; n_verts.div_ceil(4)];
        for (i, &slot) in slots.iter().enumerate() {
            table[i / 4] |= (slot as u8) << (2 * (i % 4));
        }
        out.extend_from_slice(&table);
        out.extend_from_slice(&(floats.len() as u32).to_le_bytes());
        for value in floats {
            out.extend_from_slice(&value.to_le_bytes());
        }
        out
    }

    fn full_write_node(points: &[(f64, f64, f64)], marker: u8) -> Vec<u8> {
        let n_floats = 3 * points.len();
        let mut out = Vec::new();
        out.extend_from_slice(NODE_MAGIC);
        out.extend_from_slice(CGR_TOKEN);
        if n_floats <= 255 {
            out.push(n_floats as u8);
        } else {
            out.push(0xFF);
            out.extend_from_slice(&(n_floats as u32).to_le_bytes());
        }
        out.extend_from_slice(&[0x11; 5]);
        out.extend_from_slice(LCP_SIG);
        out.push(marker);
        for point in points {
            for value in [point.0, point.1, point.2] {
                out.extend_from_slice(&(value as f32).to_le_bytes());
            }
        }
        out
    }

    fn face_record(tris: &[(u32, u32, u32)], n_verts: usize, color: Option<[u8; 3]>) -> Vec<u8> {
        let width = if n_verts <= 255 { 1 } else { 2 };
        let mut out = Vec::new();
        if let Some([r, g, b]) = color {
            out.extend_from_slice(&[0x30, 0x04, 0x04, 0xff, 0xff, b, g, r]);
        }
        out.push(0x51);
        out.extend_from_slice(&1u32.to_le_bytes());
        out.extend_from_slice(TAG_51);
        out.extend_from_slice(&[0x22; 40]);
        out.extend_from_slice(&3u16.to_be_bytes());
        out.extend_from_slice(&[tris.len() as u8, 0, 0]);
        out.extend_from_slice(&[0x33; 8]);
        for tri in tris {
            for &v in &[tri.0, tri.1, tri.2] {
                if width == 1 {
                    out.push(v as u8);
                } else {
                    out.extend_from_slice(&(v as u16).to_be_bytes());
                }
            }
        }
        out.push(0);
        out
    }

    fn compact_part(color: Option<[u8; 3]>, tris: &[(u32, u32, u32)], tail: &[u8]) -> Vec<u8> {
        let mut out = lcp_node(&TETRA, &[0, 0, 0, 0]);
        out.extend(face_record(tris, TETRA.len(), color));
        out.extend_from_slice(tail);
        out
    }

    #[test]
    fn count_first_token_node_decodes() {
        let mut node = Vec::new();
        node.extend_from_slice(NODE_MAGIC);
        node.extend_from_slice(CGR_COUNT_FIRST_TOKEN);
        node.extend_from_slice(&(3 * TETRA.len() as u32).to_le_bytes());
        node.extend_from_slice(&[0x11; 5]);
        node.extend_from_slice(LCP_SIG);
        node.push(0);
        node.push(0x00); // the 2-bit table: four full writes
        node.extend_from_slice(&12u32.to_le_bytes());
        for pt in TETRA {
            for v in [pt.0 as f32, pt.1 as f32, pt.2 as f32] {
                node.extend_from_slice(&v.to_le_bytes());
            }
        }
        let nodes = find_cgr_nodes(&node);
        assert_eq!(nodes.len(), 1);
        assert_eq!(nodes[0].n_verts, TETRA.len());
        assert_eq!(
            nodes[0]
                .elems
                .iter()
                .map(|e| e.unwrap())
                .collect::<Vec<_>>(),
            TETRA.to_vec()
        );
        // a wrong float count fails closed
        let mut corrupt = node.clone();
        let at = 4 + 4;
        corrupt[at..at + 4].copy_from_slice(&13u32.to_le_bytes());
        assert!(find_cgr_nodes(&corrupt).is_empty());
    }

    #[test]
    fn candidate_full_xyz_node_requires_exact_face_records() {
        let mut data = full_write_node(&TETRA, 1);
        data.extend(face_record(&TETRA_TRIS, TETRA.len(), None));
        let scan = scan_part(&data).unwrap();
        assert_eq!(scan.full_write_nodes, 1);
        assert_eq!(scan.records_exact_close, 1);
        assert_eq!(scan.records_accepted, 1);
        assert_eq!(scan.triangles, TETRA_TRIS);
        assert!(mesh::mesh_stats(&scan.triangles).closed);

        let mut wrong_marker = full_write_node(&TETRA, 2);
        wrong_marker.extend(face_record(&TETRA_TRIS, TETRA.len(), None));
        assert!(scan_part(&wrong_marker).is_none());

        let mut bad_tail = full_write_node(&TETRA, 1);
        let record = face_record(&TETRA_TRIS, TETRA.len(), None);
        bad_tail.extend_from_slice(&record[..record.len() - 4]);
        assert!(scan_part(&bad_tail).is_none());
    }

    #[test]
    fn the_strip_predicate_classifies_the_window_in_loop_order() {
        // AUD-01 repro (twin-fuzz seed 20261207 case 128): the exact-zero
        // cross product is not permutation invariant, so an odd window is
        // classified in loop order and only the EMITTED triple is flipped.
        let points = [
            (0.0, 0.0, 0.0),
            (10.0, 946073408.0, 1.2384653406927304e-38),
            (0.0, 0.0, 0.0),
            (5.980786687289178e-39, 0.0, 0.0),
            (0.0, 5.980786687289178e-39, 5.980786687289178e-39),
            (5.980786687289178e-39, 0.0, 5.934868939210182e-39),
        ];
        let (triangles, degenerate) = loop_triangles(false, &[0, 1, 2, 3], &points);
        assert_eq!(degenerate, 2); // the Python reference's count
        assert!(triangles.is_empty());
    }

    #[test]
    fn the_strip_flip_applies_to_the_emitted_triangle() {
        let points = [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (1.0, 1.0, 0.0),
        ];
        let (triangles, degenerate) = loop_triangles(false, &[0, 1, 2, 3], &points);
        assert_eq!(degenerate, 0);
        assert_eq!(triangles, vec![(0, 1, 2), (3, 2, 1)]);
    }

    #[test]
    fn a_leading_keep_resolves_to_the_origin() {
        // dyn-37: slot 0 is a keep (shape 0), so the LCP state is the
        // initial origin; a record referencing it exports the origin.
        let mut part = lcp_node(&TETRA, &[1, 0, 0, 0]);
        part.extend(face_record(&TETRA_TRIS, TETRA.len(), None));
        let scan = scan_part(&part).unwrap();
        assert_eq!(scan.vertices.len(), TETRA.len()); // 3 written + the origin
        assert!(scan.vertices.contains(&(0.0, 0.0, 0.0)));
        assert_eq!(scan.triangles.len(), TETRA_TRIS.len());
        assert_eq!(scan.records_accepted, 1);
        assert!(mesh::mesh_stats(&scan.triangles).closed);
    }

    #[test]
    fn the_origin_is_not_added_when_no_record_uses_it() {
        let mut part = lcp_node(&TETRA, &[1, 0, 0, 0]);
        part.extend(face_record(&[(1, 2, 3)], TETRA.len(), None));
        let scan = scan_part(&part).unwrap();
        assert_eq!(scan.vertices.len(), TETRA.len() - 1);
        assert!(!scan.vertices.contains(&(0.0, 0.0, 0.0)));
    }

    #[test]
    fn tetra_walks_exact_and_is_manifold() {
        let scan = scan_part(&compact_part(None, &TETRA_TRIS, &[])).unwrap();
        assert_eq!(scan.vertices.len(), 4);
        assert_eq!(scan.triangles.len(), 4);
        assert_eq!(scan.records_total, 1);
        assert_eq!(scan.records_exact_close, 1);
        assert_eq!(scan.records_accepted, 1);
        assert!(mesh::mesh_stats(&scan.triangles).manifold);
    }

    #[test]
    fn color_header_is_bgr_to_rgb() {
        let scan = scan_part(&compact_part(Some([0x30, 0x20, 0x10]), &TETRA_TRIS, &[])).unwrap();
        assert_eq!(scan.tri_colors, vec![[0x30, 0x20, 0x10]; 4]);
    }

    #[test]
    fn default_color_is_catia_lavender_gray() {
        let scan = scan_part(&compact_part(None, &TETRA_TRIS, &[])).unwrap();
        assert_eq!(scan.tri_colors, vec![DEFAULT_COLOR; 4]);
    }

    #[test]
    fn a_wrong_write_count_declines_the_node() {
        let mut data = compact_part(None, &TETRA_TRIS, &[]);
        let at = find_bytes(&data, LCP_SIG, 0, data.len()).unwrap() + 5 + 1;
        assert_eq!(u32::from_le_bytes(data[at..at + 4].try_into().unwrap()), 12);
        data[at..at + 4].copy_from_slice(&13u32.to_le_bytes());
        assert!(scan_part(&data).is_none());
    }

    #[test]
    fn an_over_using_edge_refuses_the_record() {
        let tris = [(0, 1, 2), (0, 1, 3), (0, 1, 3)];
        assert!(scan_part(&compact_part(None, &tris, &[])).is_none());
    }

    #[test]
    fn a_record_that_does_not_close_is_not_emitted() {
        assert!(scan_part(&compact_part(None, &TETRA_TRIS, &[0, 0])).is_none());
    }

    #[test]
    fn corpus_samples_if_available() {
        let root = concat!(env!("CARGO_MANIFEST_DIR"), "/../corpus/");
        let cases = [
            (
                "zhoujason457-stack/CAA_PrjSrc/CAAElecHarnessItf.edu/CNext/resources/graphic/Ehi_BundleSegment1_2.CATPart",
                5,
                2919,
            ),
            (
                "zhoujason457-stack/CAA_PrjSrc/CAAElecHarnessItf.edu/CNext/resources/graphic/Ehi_Equipment.CATPart",
                55,
                1008,
            ),
            (
                "zhoujason457-stack/CAA_PrjSrc/CAAElecDeviceItf.edu/CNext/resources/graphic/PN-0812000-1707.CATPart",
                84,
                718,
            ),
        ];
        for (rel, records, triangles) in cases {
            let data = match std::fs::read(format!("{root}{rel}")) {
                Ok(data) => data,
                Err(_) => continue,
            };
            let scan = scan_part(&data).expect(rel);
            assert_eq!(scan.records_total, records, "{rel}");
            assert_eq!(scan.records_exact_close, records, "{rel}");
            assert_eq!(scan.triangles.len(), triangles, "{rel}");
        }
    }

    // --- the W28 record variants (2026-11-29-facegp-extra-variant.md) ----

    const SIX: [(f64, f64, f64); 6] = [
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (0.0, 10.0, 0.0),
        (0.0, 0.0, 10.0),
        (10.0, 10.0, 0.0),
        (5.0, 5.0, 10.0),
    ];

    fn header(flag: u8) -> Vec<u8> {
        let mut out = vec![0x30, 0x04, 0x04, 0xff, 0xff, 0x10, 0x20, 0x30];
        out.push(flag);
        out
    }

    fn refs(values: &[usize], width: usize) -> Vec<u8> {
        let mut out = Vec::new();
        for &v in values {
            if width == 1 {
                out.push(v as u8);
            } else {
                out.extend_from_slice(&(v as u16).to_be_bytes());
            }
        }
        out
    }

    fn a_record(
        strips: &[&[usize]],
        fans: &[&[usize]],
        tris: &[(usize, usize, usize)],
        width: usize,
        extra: u16,
    ) -> Vec<u8> {
        let mut out = header(0x50);
        out.extend_from_slice(&2u32.to_le_bytes());
        out.extend_from_slice(&extra.to_le_bytes());
        out.extend_from_slice(&[0x22; 40]);
        out.extend_from_slice(&[0x00, 0x00]); // kind at +55
        out.push(tris.len() as u8);
        out.push(strips.len() as u8);
        out.push(fans.len() as u8);
        out.extend_from_slice(&[0x77, 0x77]); // the 2B flag slot
        out.extend(refs(
            &tris
                .iter()
                .flat_map(|t| [t.0, t.1, t.2])
                .collect::<Vec<_>>(),
            width,
        ));
        if !strips.is_empty() {
            out.extend(refs(
                &strips.iter().map(|s| s.len()).collect::<Vec<_>>(),
                width,
            ));
            out.extend(refs(
                &strips
                    .iter()
                    .flat_map(|s| s.iter().copied())
                    .collect::<Vec<_>>(),
                width,
            ));
        }
        if !fans.is_empty() {
            out.extend(refs(
                &fans.iter().map(|f| f.len()).collect::<Vec<_>>(),
                width,
            ));
            out.extend(refs(
                &fans
                    .iter()
                    .flat_map(|f| f.iter().copied())
                    .collect::<Vec<_>>(),
                width,
            ));
        }
        out.push(0);
        out
    }

    fn a51_record(
        strips: &[&[usize]],
        fans: &[&[usize]],
        tris: &[(usize, usize, usize)],
    ) -> Vec<u8> {
        let mut out = header(0x51);
        out.extend_from_slice(&3u32.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes()); // extra slot 0
        out.extend_from_slice(&[0x22; 40]);
        out.extend_from_slice(&[0x00, 0x03]); // kind 3 at +55
        out.push(tris.len() as u8);
        out.push(strips.len() as u8);
        out.push(fans.len() as u8);
        out.extend_from_slice(&[0x44; 8]); // the 8B normal block
        out.extend(refs(
            &tris
                .iter()
                .flat_map(|t| [t.0, t.1, t.2])
                .collect::<Vec<_>>(),
            1,
        ));
        if !strips.is_empty() {
            out.extend(strips.iter().map(|s| s.len() as u8));
            out.extend(refs(
                &strips
                    .iter()
                    .flat_map(|s| s.iter().copied())
                    .collect::<Vec<_>>(),
                1,
            ));
        }
        if !fans.is_empty() {
            out.extend(fans.iter().map(|f| f.len() as u8));
            out.extend(refs(
                &fans
                    .iter()
                    .flat_map(|f| f.iter().copied())
                    .collect::<Vec<_>>(),
                1,
            ));
        }
        out.push(0);
        out
    }

    fn b_record(
        tris: &[(usize, usize, usize)],
        strips: &[&[usize]],
        width: usize,
        extra: u16,
    ) -> Vec<u8> {
        let mut out = header(0x50);
        out.extend_from_slice(&4u32.to_le_bytes());
        out.extend_from_slice(&extra.to_le_bytes());
        out.extend_from_slice(&[0x22; 40]);
        out.extend_from_slice(&[0x00, 0x00]); // kind at +55
        out.push(0xFF); // the escape byte at +57
        out.extend_from_slice(&(tris.len() as u16).to_le_bytes()); // nt at +58
        out.extend_from_slice(&[0x77, 0x77]); // the 2B flag at +60
        out.extend_from_slice(&(strips.len() as u16).to_le_bytes()); // ns at +62
        out.extend_from_slice(&1u16.to_le_bytes()); // nf at +64 (header-only)
        out.extend(refs(
            &tris
                .iter()
                .flat_map(|t| [t.0, t.1, t.2])
                .collect::<Vec<_>>(),
            width,
        ));
        if !strips.is_empty() {
            out.extend(refs(
                &strips.iter().map(|s| s.len()).collect::<Vec<_>>(),
                width,
            ));
            out.extend(refs(
                &strips
                    .iter()
                    .flat_map(|s| s.iter().copied())
                    .collect::<Vec<_>>(),
                width,
            ));
        }
        out.push(0);
        out
    }

    fn bare51_record(tris: &[(usize, usize, usize)], rec_id: u32) -> Vec<u8> {
        let mut out = Vec::new();
        out.push(0x51);
        out.extend_from_slice(&rec_id.to_le_bytes());
        out.extend_from_slice(TAG_51);
        out.extend_from_slice(&[0x22; 40]);
        out.extend_from_slice(&3u16.to_be_bytes());
        out.push(tris.len() as u8);
        out.push(0);
        out.push(0);
        out.extend_from_slice(&[0x33; 8]);
        for tri in tris {
            for &v in &[tri.0, tri.1, tri.2] {
                out.push(v as u8);
            }
        }
        out.push(0);
        out
    }

    #[test]
    fn format_a_extra_ffff_walks_the_split_tables() {
        let node = lcp_node(&SIX, &[0; 6]);
        let rec = a_record(&[&[0, 1, 2, 3], &[3, 4, 5]], &[&[5, 0, 3]], &[], 1, 0xFFFF);
        let scan = scan_part(&[node, rec].concat()).unwrap();
        assert_eq!(scan.records_total, 1);
        assert_eq!(scan.records_exact_close, 1);
        assert_eq!(scan.records_accepted, 1);
        assert_eq!(scan.triangles.len(), 4);
        assert_eq!(scan.tri_colors, vec![[0x30, 0x20, 0x10]; 4]);
        assert!(mesh::mesh_stats(&scan.triangles).manifold);
    }

    #[test]
    fn format_a_records_refuse_when_a_ref_leaves_the_element_space() {
        let node = lcp_node(&SIX, &[0; 6]);
        let rec = a_record(&[&[0, 1, 2, 9]], &[], &[], 1, 0xFFFF);
        assert!(scan_part(&[node, rec].concat()).is_none());
    }

    #[test]
    fn extra_values_between_257_and_fffe_stay_refused() {
        let node = lcp_node(&SIX, &[0; 6]);
        let rec = a_record(&[&[0, 1, 2, 3]], &[&[5, 0, 3]], &[], 1, 0x1234);
        assert!(scan_part(&[node, rec].concat()).is_none());
    }

    #[test]
    fn format_a51_walks_the_8b_block_then_the_split_tables() {
        let node = lcp_node(&SIX, &[0; 6]);
        let rec = a51_record(&[&[0, 1, 2, 3], &[3, 4, 5]], &[&[5, 0, 3]], &[]);
        let scan = scan_part(&[node, rec].concat()).unwrap();
        assert_eq!(scan.records_total, 1);
        assert_eq!(scan.records_exact_close, 1);
        assert_eq!(scan.records_accepted, 1);
        assert_eq!(scan.triangles.len(), 4);
        assert_eq!(scan.tri_colors, vec![[0x30, 0x20, 0x10]; 4]);
    }

    #[test]
    fn a_51_flagged_header_without_kind_0003_stays_refused() {
        let node = lcp_node(&SIX, &[0; 6]);
        let mut data = [
            node.clone(),
            a51_record(&[&[0, 1, 2, 3]], &[&[5, 0, 3]], &[]),
        ]
        .concat();
        let at = node.len() + 55;
        assert_eq!(&data[at..at + 2], &[0x00, 0x03]);
        data[at] = 0x00;
        data[at + 1] = 0x00;
        assert!(scan_part(&data).is_none());
    }

    #[test]
    fn format_b_escape_walks_the_wide_counts() {
        let node = lcp_node(&SIX, &[0; 6]);
        let rec = b_record(&[(5, 0, 3)], &[&[0, 1, 2, 3]], 1, 0xFFFF);
        let scan = scan_part(&[node, rec].concat()).unwrap();
        assert_eq!(scan.records_total, 1);
        assert_eq!(scan.records_exact_close, 1);
        assert_eq!(scan.records_accepted, 1);
        assert_eq!(scan.triangles.len(), 3);
        assert!(mesh::mesh_stats(&scan.triangles).manifold);
    }

    #[test]
    fn format_b_over_wide_refs_reads_u16be() {
        let mut points = SIX.to_vec();
        points.extend((0..294).map(|i| (1.0 + i as f64, 2.0 + i as f64, 3.0 + i as f64)));
        let mut slots = vec![0usize; 6];
        slots.extend(vec![1usize; 294]);
        let node = lcp_node(&points, &slots);
        let rec = b_record(&[(0, 2, 4)], &[&[0, 1, 2, 3]], 2, 0xFFFF);
        let scan = scan_part(&[node, rec].concat()).unwrap();
        assert_eq!(scan.records_exact_close, 1);
        assert_eq!(scan.records_accepted, 1);
        assert_eq!(scan.triangles.len(), 3);
    }

    #[test]
    fn the_b0_block_is_a_boundary_before_a_bare_51_record() {
        let node = lcp_node(&TETRA, &[0; 4]);
        let rec1 = face_record(
            &[(0, 1, 2), (0, 1, 3)],
            TETRA.len(),
            Some([0x30, 0x20, 0x10]),
        );
        let mut rec2 = b"\xb0\x04\x04\xff".to_vec();
        rec2.extend_from_slice(&[0xd9, 0x00, 0xff, 0xff]);
        rec2.extend(bare51_record(&[(1, 2, 3), (0, 2, 3)], 6));
        let scan = scan_part(&[node, rec1, rec2].concat()).unwrap();
        assert_eq!(scan.records_total, 2);
        assert_eq!(scan.records_exact_close, 2);
        assert_eq!(scan.records_accepted, 2);
        assert_eq!(scan.triangles.len(), 4);
        assert!(mesh::mesh_stats(&scan.triangles).closed);
        // the b0 block claims no color: rec2 keeps rec1's RGB
        assert_eq!(scan.tri_colors, vec![[0x30, 0x20, 0x10]; 4]);
    }

    #[test]
    fn a_node_final_b0_block_still_refuses_the_record() {
        let node = lcp_node(&TETRA, &[0; 4]);
        let rec = face_record(&[(0, 1, 2), (0, 1, 3)], TETRA.len(), None);
        let mut data = node;
        data.extend(rec);
        data.extend_from_slice(&[0xb0, 0x04, 0x04, 0xff, 0xbd, 0xff, 0x80, 0x00, 0x00]);
        assert!(scan_part(&data).is_none());
    }
}
