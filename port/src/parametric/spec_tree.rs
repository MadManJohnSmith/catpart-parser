//! Typed decoder for the CATIA specification tree's parametric records.
//!
//! The decoder implements exactly the measured laws of
//! `docs/evidence/2026-12-06-spec-tree-forensics.md` (dyn-14) and nothing
//! beyond them — the same laws as the Python reference twin
//! (`src/catpart/parametric/spec_tree.py`, dyn-19), restated here:
//!
//! - **framing (confirmed, F-01)**: a name is a maximal run of
//!   `[A-Za-z0-9_.-]` whose immediately preceding byte is `len(run) + 1`
//!   (4..40). Feature names and parameter names obey the same law;
//! - **parameter marker (confirmed, F-02)**: a parameter-name item carries
//!   `fe` two bytes before the name;
//! - **value (confirmed within the candidate family, V-01)**: the first
//!   `e6` tag after the name, before the next framed name and inside a
//!   32-byte window, whose 8-byte payload is a finite little-endian float64
//!   in the model envelope `1e-9 < |v| < 1e7`;
//! - **record skeleton (candidate, V-02)**: the bytes between the name and
//!   the `e6` tag are a candidate record layout (the dominant family is
//!   `80 <u16> <enum> 00 e8 <u8> 07 01`); it is reported only through the
//!   `tag`/`confidence` labels, never as a decoded field;
//! - **negatives**: no unit is emitted (V-06) and no parent/child link is
//!   emitted (L-02) -- the id tokens group attributes into semantic
//!   families, they are not instance pointers (note 5.5).
//!
//! The decoder never panics: malformed, truncated or random input simply
//! yields fewer (or no) items. Ordering is deterministic (by offset, the
//! byte order of the framed names).
//!
//! The JSON document [`SpecTree::to_document`] emits is the committed
//! schema `src/catpart/schema/spec-tree-v1.json` (schema v1); the Rust types
//! below are its serde mirror (field declaration order = the Python dict
//! construction order, the port's convention).

use serde::{Deserialize, Serialize};

/// The name charset of the framing law (identifiers only: feature types,
/// parameter names, attribute names, class names). The length bound is
/// 4..40, so a length byte is never itself a name character.
pub const NAME_CHARS: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-";

/// The shortest accepted name (the length byte counts the name plus one).
pub const MIN_LEN: usize = 4;

/// The longest accepted name.
pub const MAX_LEN: usize = 40;

/// The reference regex's per-match run cap (`[chars]{2,64}`): a longer run
/// is matched in chunks, and a resumed chunk never satisfies the
/// preceding-length-byte law (its predecessor is a name byte).
const NAME_RUN_MAX: usize = 64;

/// The measured feature-type vocabulary (dyn-14 and the w4 feature-tree
/// measurement). The same list ships in `catpart.geometry.display`; it is
/// duplicated here so the parametric package stays independent of the
/// geometry decoders (the Python twin's own comment).
pub const FEATURE_TYPES: &[&str] = &[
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
];

/// The only measured value tag and its plausibility envelope.
pub const VALUE_TAG: u8 = 0xE6;
/// The value tag as the schema's two-hex-digit text (`tag` field).
pub const VALUE_TAG_HEX: &str = "e6";
/// The value search window, in bytes after the name.
pub const VALUE_WINDOW: usize = 32;
/// The model envelope floor (`1e-9 < |v|`).
pub const VALUE_FLOOR: f64 = 1e-9;
/// The model envelope ceiling (`|v| < 1e7`).
pub const VALUE_CEIL: f64 = 1e7;

/// The `fe` byte that marks a parameter-name item (F-02).
pub const PARAM_MARKER: u8 = 0xFE;

/// Version of the JSON document [`SpecTree::to_document`] emits (the
/// committed schema is `src/catpart/schema/spec-tree-v1.json`).
pub const SCHEMA_VERSION: u32 = 1;

/// The item kinds (schema v1 enum: `feature`, `parameter`, `unknown`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ItemKind {
    /// A name matching the measured feature vocabulary.
    Feature,
    /// An `fe`-marked name with a decoded `e6` little-endian float64.
    Parameter,
    /// Every other framed name (attribute and class names included).
    Unknown,
}

impl ItemKind {
    /// The schema text of the kind.
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Feature => "feature",
            Self::Parameter => "parameter",
            Self::Unknown => "unknown",
        }
    }
}

/// The dyn-14 confidence vocabulary (schema v1 enum): `confirmed` = a
/// byte-measured law at >= 0.98 or a hard invariant; `candidate` = measured
/// below the bar or a plausible decode.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Confidence {
    /// A byte-measured law at >= 0.98 or a hard invariant.
    Confirmed,
    /// Measured below the bar, or a plausible decode.
    Candidate,
}

impl Confidence {
    /// The schema text of the confidence label.
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Confirmed => "confirmed",
            Self::Candidate => "candidate",
        }
    }
}

/// The dyn-14 name family: what a framed run is, before parameter-ness is
/// decided by the value site that follows it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NameFamily {
    /// A measured feature-type name (instance suffix allowed).
    Feature,
    /// An attribute name (leading underscore).
    Attribute,
    /// A class name (capitalized alphanumeric identifier).
    Class,
    /// Any other framed name.
    Other,
}

/// One framed name and what the measured laws say about it.
///
/// `tag` is the value tag that carried `value` (`"e6"`) or `None`; `value`
/// is the decoded little-endian float64 for a parameter item and `None`
/// otherwise (the name is always kept). `confidence` is the dyn-14 label
/// for the item's strongest claim.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SpecTreeItem {
    /// The framed name (ASCII by the charset law).
    pub name: String,
    /// The item kind.
    pub kind: ItemKind,
    /// The value tag that carried `value` (`"e6"`), else `None`.
    pub tag: Option<String>,
    /// The little-endian float64 of a parameter item, else `None`.
    pub value: Option<f64>,
    /// Offset of the first name byte (the length byte is at `offset - 1`).
    pub offset: usize,
    /// The dyn-14 confidence label.
    pub confidence: Confidence,
}

/// The ordered spec-tree items of one part (byte order, by offset).
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct SpecTree {
    /// The framed names, in byte order.
    pub items: Vec<SpecTreeItem>,
}

impl SpecTree {
    /// The number of items.
    pub fn len(&self) -> usize {
        self.items.len()
    }

    /// Whether the scan established no item at all.
    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }

    /// The items in byte order (the reference's `__iter__`).
    pub fn iter(&self) -> std::slice::Iter<'_, SpecTreeItem> {
        self.items.iter()
    }

    /// The decoded parameter items (the `(name, value)` sites).
    pub fn parameters(&self) -> impl Iterator<Item = &SpecTreeItem> + '_ {
        self.items
            .iter()
            .filter(|item| item.kind == ItemKind::Parameter)
    }

    /// The schema-v1 document (`{"schema_version": 1, "items": [...]}`).
    pub fn to_document(&self) -> SpecTreeDocument {
        SpecTreeDocument {
            schema_version: SCHEMA_VERSION,
            items: self.items.clone(),
        }
    }
}

impl<'a> IntoIterator for &'a SpecTree {
    type Item = &'a SpecTreeItem;
    type IntoIter = std::slice::Iter<'a, SpecTreeItem>;

    fn into_iter(self) -> Self::IntoIter {
        self.items.iter()
    }
}

/// The schema-v1 JSON document of one scan
/// (`src/catpart/schema/spec-tree-v1.json`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SpecTreeDocument {
    /// Schema version (always [`SCHEMA_VERSION`]).
    pub schema_version: u32,
    /// The framed names, in byte order.
    pub items: Vec<SpecTreeItem>,
}

/// Whether `byte` belongs to the framing charset `[A-Za-z0-9_.-]`.
#[inline]
pub fn is_name_byte(byte: u8) -> bool {
    NAME_CHARS.contains(&byte)
}

/// Iterator over the framed names of a buffer: `(offset, length_byte,
/// name_bytes)`, `offset` being the first name byte.
///
/// The law is the dyn-14 one: a length byte `L` (4..40) followed by exactly
/// `L - 1` name-charset bytes, the run being maximal in the charset. The
/// reference regex caps a match at 64 bytes and resumes after it; the
/// iterator mirrors that chunking exactly (a resumed chunk's predecessor is
/// a name byte, so it never satisfies the law).
#[derive(Debug, Clone)]
pub struct FramedNames<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> FramedNames<'a> {
    /// A scan of the whole buffer (the reference's default `lo`/`hi`).
    pub fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }
}

impl<'a> Iterator for FramedNames<'a> {
    type Item = (usize, usize, &'a [u8]);

    fn next(&mut self) -> Option<Self::Item> {
        while self.pos < self.data.len() {
            if !is_name_byte(self.data[self.pos]) {
                self.pos += 1;
                continue;
            }
            let start = self.pos;
            let mut run_end = start;
            while run_end < self.data.len() && is_name_byte(self.data[run_end]) {
                run_end += 1;
            }
            let chunk = (run_end - start).min(NAME_RUN_MAX);
            self.pos = start + chunk;
            if chunk < 2 {
                continue;
            }
            let length = chunk + 1;
            if !(MIN_LEN..=MAX_LEN).contains(&length) {
                continue;
            }
            if start < 1 || usize::from(self.data[start - 1]) != length {
                continue;
            }
            return Some((start, length, &self.data[start..start + chunk]));
        }
        None
    }
}

/// The framed names of `data` (see [`FramedNames`]).
pub fn framed_names(data: &[u8]) -> FramedNames<'_> {
    FramedNames::new(data)
}

/// The measured feature type of `run`, or `None` (an instance suffix is
/// allowed: `Sketch`, `Sketch.1`, `Pad12`).
pub fn feature_type(run: &[u8]) -> Option<&'static str> {
    let text = std::str::from_utf8(run).ok()?;
    for &feature in FEATURE_TYPES {
        let Some(rest) = text.strip_prefix(feature) else {
            continue;
        };
        if rest.is_empty() {
            return Some(feature);
        }
        let digits = rest.strip_prefix('.').unwrap_or(rest);
        if !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit()) {
            return Some(feature);
        }
    }
    None
}

/// The dyn-14 name family of `run` (see [`NameFamily`]).
///
/// Parameter-ness is not a property of the text alone (it is the value site
/// that follows), so it is decided by [`scan_spec_tree`].
pub fn name_family(run: &[u8]) -> NameFamily {
    if feature_type(run).is_some() {
        return NameFamily::Feature;
    }
    if run.first() == Some(&b'_') {
        return NameFamily::Attribute;
    }
    let text = std::str::from_utf8(run).unwrap_or("");
    let mut bytes = text.bytes();
    if let Some(first) = bytes.next()
        && first.is_ascii_uppercase()
        && bytes.all(|byte| byte.is_ascii_alphanumeric())
    {
        return NameFamily::Class;
    }
    NameFamily::Other
}

/// Whether `value` is inside the measured model envelope
/// (`1e-9 < |v| < 1e7`, finite).
pub fn plausible(value: f64) -> bool {
    value.is_finite() && VALUE_FLOOR < value.abs() && value.abs() < VALUE_CEIL
}

/// The first plausible `e6 <f64le>` value in `[start, limit)`.
///
/// The search is bounded by the 32-byte window and never crosses `limit`
/// (the next framed name): a value belongs to the nearest preceding name
/// only when no other name intervenes. Returns `(tag_offset, value)` or
/// `None`. The float64 is little-endian only: the big-endian control is the
/// measured plausibility separator.
///
/// Like the reference's slice, the 8-byte payload may extend past `limit`
/// (it is bounded by the buffer, not by the window): only the tag's offset
/// is inside the window.
pub fn find_value(data: &[u8], start: usize, limit: Option<usize>) -> Option<(usize, f64)> {
    let mut end = data.len().min(start.saturating_add(VALUE_WINDOW));
    if let Some(limit) = limit {
        end = end.min(limit);
    }
    if start >= end {
        return None;
    }
    let mut pos = start;
    while pos < end {
        let rel = data[pos..end].iter().position(|&byte| byte == VALUE_TAG)?;
        let tag_offset = pos + rel;
        if tag_offset + 9 <= data.len() {
            let mut payload = [0u8; 8];
            payload.copy_from_slice(&data[tag_offset + 1..tag_offset + 9]);
            let value = f64::from_le_bytes(payload);
            if plausible(value) {
                return Some((tag_offset, value));
            }
        }
        pos = tag_offset + 1;
    }
    None
}

/// Decode one part's specification tree into ordered typed items.
///
/// Every framed name yields one item:
///
/// - `feature` (`confirmed`): a name matching the measured feature
///   vocabulary (`Sketch`, `Pad1`, `Sketch.1` ...);
/// - `parameter` (`candidate`): an `fe`-marked name followed by a plausible
///   `e6` little-endian float64 before the next name; the value and tag are
///   carried on the item;
/// - `unknown` (`candidate`): every other framed name, kept with a `None`
///   value -- attribute and class names included.
///
/// Never panics: on malformed input the scan returns the items it could
/// establish (possibly none).
pub fn scan_spec_tree(data: &[u8]) -> SpecTree {
    let names: Vec<(usize, usize, &[u8])> = framed_names(data).collect();
    let mut items = Vec::with_capacity(names.len());
    for (index, &(offset, _length, run)) in names.iter().enumerate() {
        let next_offset = names.get(index + 1).map_or(data.len(), |next| next.0);
        let name = String::from_utf8_lossy(run).into_owned();
        match name_family(run) {
            NameFamily::Feature => items.push(SpecTreeItem {
                name,
                kind: ItemKind::Feature,
                tag: None,
                value: None,
                offset,
                confidence: Confidence::Confirmed,
            }),
            NameFamily::Attribute => items.push(SpecTreeItem {
                name,
                kind: ItemKind::Unknown,
                tag: None,
                value: None,
                offset,
                confidence: Confidence::Candidate,
            }),
            NameFamily::Class | NameFamily::Other => {
                // A parameter-name item: the fe-tagged identifier the writer
                // frames before a value record (the dyn-14 condition,
                // verbatim).
                let site = if offset >= 2
                    && data[offset - 2] == PARAM_MARKER
                    && run.len() >= 4
                    && run[0].is_ascii_alphabetic()
                {
                    find_value(data, offset + run.len(), Some(next_offset))
                } else {
                    None
                };
                match site {
                    Some((_tag_offset, value)) => items.push(SpecTreeItem {
                        name,
                        kind: ItemKind::Parameter,
                        tag: Some(VALUE_TAG_HEX.to_string()),
                        value: Some(value),
                        offset,
                        confidence: Confidence::Candidate,
                    }),
                    None => items.push(SpecTreeItem {
                        name,
                        kind: ItemKind::Unknown,
                        tag: None,
                        value: None,
                        offset,
                        confidence: Confidence::Candidate,
                    }),
                }
            }
        }
    }
    SpecTree { items }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The dominant measured prefix (dyn-14 V-02):
    /// `80 <u16> <enum> 00 e8 <u8> 07 01` (`80000000e8c00701`).
    const SKELETON: [u8; 8] = [0x80, 0x00, 0x00, 0x00, 0xe8, 0xc0, 0x07, 0x01];

    fn framed(name: &str) -> Vec<u8> {
        let raw = name.as_bytes();
        let mut out = vec![raw.len() as u8 + 1];
        out.extend_from_slice(raw);
        out
    }

    fn value_record(value: f64, prefix: &[u8]) -> Vec<u8> {
        let mut out = prefix.to_vec();
        out.push(VALUE_TAG);
        out.extend_from_slice(&value.to_le_bytes());
        out
    }

    fn parameter(name: &str, value: f64, prefix: &[u8]) -> Vec<u8> {
        let mut out = vec![PARAM_MARKER];
        out.extend_from_slice(&framed(name));
        out.extend_from_slice(&value_record(value, prefix));
        out
    }

    #[test]
    fn feature_item_is_confirmed() {
        let tree = scan_spec_tree(b"\x00\x07Sketch");
        assert_eq!(tree.len(), 1);
        let item = &tree.items[0];
        assert_eq!(item.name, "Sketch");
        assert_eq!(item.kind, ItemKind::Feature);
        assert!(item.value.is_none() && item.tag.is_none());
        assert_eq!(item.offset, 2);
        assert_eq!(item.confidence, Confidence::Confirmed);
    }

    #[test]
    fn feature_instance_suffix() {
        let tree = scan_spec_tree(b"\x09Sketch.1");
        let seen: Vec<_> = tree
            .iter()
            .map(|item| (item.name.as_str(), item.kind))
            .collect();
        assert_eq!(seen, vec![("Sketch.1", ItemKind::Feature)]);
    }

    #[test]
    fn unknown_name_keeps_name_with_null_value() {
        let tree = scan_spec_tree(b"\x09Geometry");
        let item = &tree.items[0];
        assert_eq!(item.name, "Geometry");
        assert_eq!(item.kind, ItemKind::Unknown);
        assert!(item.value.is_none());
        assert_eq!(item.confidence, Confidence::Candidate);
    }

    #[test]
    fn attribute_name_is_unknown() {
        let tree = scan_spec_tree(&framed("_RepresentedBy"));
        let item = &tree.items[0];
        assert_eq!(item.kind, ItemKind::Unknown);
        assert_eq!(item.name, "_RepresentedBy");
    }

    #[test]
    fn parameter_value_decoded_little_endian() {
        let tree = scan_spec_tree(&parameter("EdgeFillet_Radius", 2.5, &SKELETON));
        let item = &tree.items[0];
        assert_eq!(item.name, "EdgeFillet_Radius");
        assert_eq!(item.kind, ItemKind::Parameter);
        assert_eq!(item.tag.as_deref(), Some("e6"));
        assert_eq!(item.value, Some(2.5));
        assert_eq!(item.offset, 2);
        assert_eq!(item.confidence, Confidence::Candidate);
    }

    #[test]
    fn parameter_kept_for_each_skeleton_family() {
        for prefix in [
            SKELETON.to_vec(),
            vec![0x81, 0xe9, 0x01, 0x00, 0x02, 0x00, 0x04, 0x01],
        ] {
            let tree = scan_spec_tree(&parameter("Hole_Depth", 7.0, &prefix));
            assert_eq!(tree.items[0].kind, ItemKind::Parameter);
            assert_eq!(tree.items[0].value, Some(7.0));
        }
    }

    #[test]
    fn implausible_value_keeps_name() {
        for value in [0.0, 1e30, -1e-12] {
            let tree = scan_spec_tree(&parameter("Hole_Depth", value, &SKELETON));
            let item = &tree.items[0];
            assert_eq!(item.kind, ItemKind::Unknown);
            assert_eq!(item.name, "Hole_Depth");
            assert!(item.value.is_none());
        }
    }

    #[test]
    fn big_endian_reading_is_rejected() {
        // 2.5 big-endian reads as a denormal little-endian: outside the envelope.
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.extend_from_slice(&SKELETON);
        data.push(VALUE_TAG);
        data.extend_from_slice(&2.5f64.to_be_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn value_must_precede_next_name() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.extend_from_slice(&framed("Geometry"));
        data.push(VALUE_TAG);
        data.extend_from_slice(&3.0f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].name, "Hole_Depth");
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn value_window_is_bounded() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.extend_from_slice(&[0u8; VALUE_WINDOW]);
        data.push(VALUE_TAG);
        data.extend_from_slice(&3.0f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn only_fe_marked_names_are_parameters() {
        let mut data = framed("Hole_Depth");
        data.extend_from_slice(&value_record(3.0, &SKELETON));
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn second_e6_tag_wins_when_the_first_is_implausible() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.push(VALUE_TAG);
        data.extend_from_slice(&0.0f64.to_le_bytes());
        data.push(VALUE_TAG);
        data.extend_from_slice(&3.0f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Parameter);
        assert_eq!(tree.items[0].value, Some(3.0));
    }

    #[test]
    fn truncated_value_payload_keeps_name() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.push(VALUE_TAG);
        data.extend_from_slice(&[0x01, 0x02, 0x03]);
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn id_tokens_and_dictionary_references_do_not_frame() {
        // `80 <u16> <u16>`, `e8 <u16> 01`, `e9 <u16> 04 01` and `32 <u32>`
        // tokens interspersed with names: only the names are items.
        let mut data = Vec::new();
        data.extend_from_slice(&framed("Sketch"));
        data.extend_from_slice(&[0x80, 0x34, 0x30, 0x00, 0x00, 0xe8, 0xe0, 0x07, 0x01]);
        data.extend_from_slice(&[0x32, 0x05, 0x00, 0x00, 0x00]);
        data.extend_from_slice(&framed("Pad.1"));
        data.extend_from_slice(&[0x81, 0xe9, 0x01, 0x00, 0x02, 0x00, 0x04, 0x01]);
        data.extend_from_slice(&[0x32, 0x63, 0x00, 0x00, 0x00]);
        let names: Vec<_> = framed_names(&data)
            .map(|(_offset, _length, run)| run)
            .collect();
        assert_eq!(names, vec![&b"Sketch"[..], b"Pad.1"]);
    }

    #[test]
    fn dictionary_and_interleaved_layouts_frame_the_same() {
        let dictionary = b"\x07Sketch\x06Pad.1\x09Sketch.1";
        let names: Vec<_> = framed_names(dictionary).map(|n| n.2).collect();
        assert_eq!(names, vec![&b"Sketch"[..], b"Pad.1", b"Sketch.1"]);

        let mut interleaved = b"\x07Sketch".to_vec();
        interleaved.extend_from_slice(&[0u8; 40]);
        interleaved.extend_from_slice(b"\x06Pad.1");
        let names: Vec<_> = framed_names(&interleaved).map(|n| n.2).collect();
        assert_eq!(names, vec![&b"Sketch"[..], b"Pad.1"]);
    }

    #[test]
    fn long_run_is_matched_in_chunks_and_never_framed() {
        // 70 name bytes with a promise of 71: the chunked regex behavior
        // yields no framed name (the cap rejects the first chunk, the
        // resumed chunk has a name byte before it).
        let mut data = vec![71u8];
        data.extend_from_slice(&[b'A'; 70]);
        assert_eq!(framed_names(&data).count(), 0);
    }

    #[test]
    fn run_at_buffer_start_is_rejected() {
        // No room for the length byte before the run.
        assert_eq!(framed_names(b"Sketch").count(), 0);
    }

    #[test]
    fn empty_and_garbage_inputs_yield_no_items() {
        assert!(scan_spec_tree(b"").is_empty());
        let garbage: Vec<u8> = (0..=255u8).collect();
        let tree = scan_spec_tree(&garbage);
        // Whatever gets framed must be well-ordered and in bounds.
        let mut last = None;
        for item in &tree {
            assert!(item.offset < garbage.len());
            if let Some(previous) = last {
                assert!(previous < item.offset);
            }
            last = Some(item.offset);
        }
    }

    #[test]
    fn truncated_input_never_panics() {
        let mut fixture = b"\x00\x07Sketch".to_vec();
        fixture.extend_from_slice(&parameter("EdgeFillet_Radius", 2.5, &SKELETON));
        fixture.extend_from_slice(b"\x09Geometry");
        fixture.extend_from_slice(&parameter("Hole_Diameter", 5.0, &SKELETON));
        for cut in 0..=fixture.len() {
            let tree = scan_spec_tree(&fixture[..cut]);
            for item in &tree {
                assert!(item.offset < cut.max(1));
            }
        }
    }

    #[test]
    fn seeded_random_buffers_never_panic() {
        // The Python twin's `random.Random(20261206)` sweep, mirrored with
        // a fixed linear congruential generator (200 buffers, 0..512 bytes).
        let mut state = 20261206u64;
        let mut next = |bound: u64| {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (state >> 33) % bound
        };
        for _ in 0..200 {
            let size = next(512) as usize;
            let data: Vec<u8> = (0..size).map(|_| next(256) as u8).collect();
            let tree = scan_spec_tree(&data);
            let offsets: Vec<usize> = tree.items.iter().map(|item| item.offset).collect();
            let mut sorted = offsets.clone();
            sorted.sort_unstable();
            assert_eq!(offsets, sorted);
            for offset in offsets {
                assert!(offset < size);
            }
        }
    }

    #[test]
    fn document_matches_schema_v1_shape() {
        let mut fixture = b"\x00\x07Sketch".to_vec();
        fixture.extend_from_slice(&parameter("EdgeFillet_Radius", 2.5, &SKELETON));
        fixture.extend_from_slice(b"\x09Geometry");
        fixture.extend_from_slice(&parameter("Hole_Diameter", 5.0, &SKELETON));
        let document = scan_spec_tree(&fixture).to_document();
        assert_eq!(document.schema_version, SCHEMA_VERSION);
        let kinds: std::collections::BTreeSet<_> =
            document.items.iter().map(|item| item.kind).collect();
        assert_eq!(
            kinds,
            [ItemKind::Feature, ItemKind::Parameter, ItemKind::Unknown]
                .into_iter()
                .collect()
        );
        let json = serde_json::to_value(&document).unwrap();
        let first = &json["items"][0];
        for field in ["name", "kind", "tag", "value", "offset", "confidence"] {
            assert!(first.get(field).is_some(), "missing schema field {field}");
        }
        assert_eq!(json["schema_version"], 1);
        // The schema's kind enum, verbatim.
        for item in json["items"].as_array().unwrap() {
            let kind = item["kind"].as_str().unwrap();
            assert!(["feature", "parameter", "unknown"].contains(&kind));
        }
    }
}
