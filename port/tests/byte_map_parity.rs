//! Invariants and Python-parity hook for the semantic byte map (dyn-71).
//!
//! The Rust twin of `catpart.byte_map.map_document_bytes` must hold the
//! accounting laws for *any* input — empty, one byte, a truncated header,
//! garbage, a seeded random buffer, a synthetic part/product/store doc —
//! and stay deterministic:
//!
//! ```text
//! spans[0].start == 0
//! spans[-1].end == len(data)
//! spans[i].end == spans[i + 1].start
//! sum(span.end - span.start) == len(data)
//! ```
//!
//! [`dump_documents_for_parity`] is the Python<->Rust bridge the
//! corpus-free `tests/test_byte_map_rust_parity.py` drives: when
//! `BYTE_MAP_PARITY_DIR` names a directory, every `.bin` file in it is
//! mapped and the Rust `to_dict()` document is written next to it as
//! `.json`. The test is inert without the variable, so a bare
//! `cargo test` never writes files.
//!
//! The fixtures are assembled from the documented layouts in this file
//! (no corpus, no binary artifacts); the Python reference builds its own
//! equivalents from `tests/fixtures_gen.py` and
//! `catpart.fixtures_assembly`.

use std::ffi::OsStr;

use port::byte_map::{
    ByteSpan, CONFIDENCE_CANDIDATE, CONFIDENCE_CONFIRMED, CONFIDENCE_UNKNOWN, DICT_CONTAINER,
    DICT_HEADER, DICT_NESTED_STORE, DICT_STORAGE, DICT_TRANSFORM, DocumentByteMap, LAYER_ASSEMBLY,
    LAYER_CONTAINER_TABLE, LAYER_GEOMETRY, LAYER_HEADER, LAYER_SPEC_TREE, LAYER_STORAGE,
    LAYER_TRAILER, LAYER_UNMAPPED, map_document_bytes,
};
use port::containers::{ANCHOR, F5_CONST};

// ---------------------------------------------------------------------------
// invariants

fn assert_exact(map: &DocumentByteMap, data: &[u8]) {
    assert_eq!(map.size, data.len());
    assert!(map.is_exact(), "partition is not exact");
    if data.is_empty() {
        assert!(map.is_empty());
        assert_eq!(map.covered(), 0);
        assert_eq!(map.summary().covered_bytes, 0);
        assert_eq!(map.summary().coverage, 0.0);
        return;
    }
    assert!(!map.is_empty());
    let first = map.spans.first().expect("a span");
    assert_eq!(first.start, 0);
    let last = map.spans.last().expect("a span");
    assert_eq!(last.end, data.len());
    let mut position = 0usize;
    for span in &map.spans {
        assert_eq!(span.start, position);
        assert!(span.end > span.start);
        position = span.end;
    }
    assert_eq!(position, data.len());
    assert_eq!(map.covered(), data.len());
    assert_eq!(
        map.spans
            .iter()
            .map(|span| span.end - span.start)
            .sum::<usize>(),
        data.len()
    );

    let summary = map.summary();
    assert_eq!(summary.size, data.len());
    assert_eq!(summary.spans, map.len());
    assert_eq!(summary.covered_bytes, data.len());
    assert_eq!(summary.mapped_bytes + summary.unmapped_bytes, data.len());
    assert_eq!(
        summary.by_layer.values().sum::<usize>(),
        data.len(),
        "the layer totals cover every byte"
    );
    assert_eq!(summary.by_kind.values().sum::<usize>(), data.len());
    assert_eq!(summary.by_confidence.values().sum::<usize>(), data.len());
    assert!((0.0..=1.0).contains(&summary.coverage));
    assert_eq!(summary.mapped_bytes, data.len() - summary.unmapped_bytes);
}

fn assert_children_within(map: &DocumentByteMap) {
    let mut seen = 0usize;
    for span in &map.spans {
        for child in &span.children {
            seen += 1;
            assert!(
                span.start <= child.start && child.start < child.end && child.end <= span.end,
                "child {}..{} escapes parent {}..{}",
                child.start,
                child.end,
                span.start,
                span.end
            );
        }
    }
    assert!(seen > 0, "the fixture must carry nested children");
}

// ---------------------------------------------------------------------------
// fixtures (documented layouts only)

fn framed(name: &str) -> Vec<u8> {
    let raw = name.as_bytes();
    let mut out = vec![raw.len() as u8 + 1];
    out.extend_from_slice(raw);
    out
}

fn container_record(name: &str, parent_name: &str, guid: [u8; 16]) -> Vec<u8> {
    let names = format!("{name}\x00{parent_name}\x00");
    let area = names.len().div_ceil(8) * 8;
    let mut record = Vec::new();
    record.extend_from_slice(&1u32.to_le_bytes()); // f1
    record.extend_from_slice(&11u32.to_le_bytes()); // f2
    record.extend_from_slice(&0x0003_0001u32.to_le_bytes()); // f3
    record.extend_from_slice(&1u32.to_le_bytes()); // index
    record.extend_from_slice(&F5_CONST.to_le_bytes()); // f5
    record.extend_from_slice(&2u32.to_le_bytes()); // f6
    record.extend_from_slice(&0u32.to_le_bytes()); // f7
    record.extend_from_slice(&0u32.to_le_bytes()); // f8
    record.extend_from_slice(&ANCHOR.to_le_bytes()); // f9
    record.extend_from_slice(&((area / 8 + 1) as u32).to_le_bytes()); // f10
    record.extend_from_slice(names.as_bytes());
    record.extend(std::iter::repeat_n(0u8, area - names.len()));
    record.extend_from_slice(&[0x03, 0x00, 0xf7, 0x00, 0x03, 0x00, 0x00, 0x00]);
    record.extend_from_slice(&guid);
    record
}

fn registration_block() -> Vec<u8> {
    let mut block = vec![0x4E];
    block.extend_from_slice(&17u32.to_le_bytes());
    block.extend_from_slice(b"DASSAULT-SYSTEMES");
    block.extend_from_slice(&5u32.to_le_bytes());
    block.extend_from_slice(b"CATIA");
    block.extend_from_slice(&6u32.to_le_bytes());
    block.extend_from_slice(b"041803");
    block
}

fn trailer(dword12: u32, registration_offset: usize) -> Vec<u8> {
    let mut out = Vec::new();
    for dword in [1u32, registration_offset as u32, 0xE7, 0xE7, 0, 0, dword12] {
        out.extend_from_slice(&dword.to_be_bytes());
    }
    out.extend_from_slice(b"CB__END\x00");
    out
}

/// A part-shaped document: 32-byte header, a 224-byte pad, container
/// records, the caller's payload, the writer registration block and the
/// trailer. Law H1 holds (`dword8 + dword12 == size`, trailer G ==
/// dword12).
fn part_fixture(payload: &[u8], records: &[(&str, &str)]) -> Vec<u8> {
    let mut data = vec![0u8; 32];
    data[..8].copy_from_slice(b"V5_CFV2\x00");
    data[8..12].copy_from_slice(&256u32.to_be_bytes());
    data[16..24].fill(0xff);
    data.extend(std::iter::repeat_n(0u8, 224));
    for (index, (name, parent)) in records.iter().enumerate() {
        let mut guid = [0u8; 16];
        guid[15] = index as u8 + 1;
        data.extend(container_record(name, parent, guid));
    }
    data.extend_from_slice(payload);
    let registration_offset = data.len();
    data.extend(registration_block());
    let dword12 = (data.len() + 36 - 256) as u32;
    data[12..16].copy_from_slice(&dword12.to_be_bytes());
    data.extend_from_slice(&trailer(dword12, registration_offset));
    data
}

fn part_document() -> Vec<u8> {
    part_fixture(
        &b"\x12\x34\x56\x78".repeat(8),
        &[
            ("CATPrtCont", "CATProdCont"),
            ("CATFeatCont", "CATPrtCont"),
            ("CGMGeom", "CATContainer"),
        ],
    )
}

fn product_document() -> Vec<u8> {
    part_fixture(
        &b"\x89\xab\xcd\xef".repeat(8),
        &[
            ("CATProdCont", "CATContainer"),
            ("CATMechProdCont", "CATContainer"),
        ],
    )
}

fn spec_tree_payload(value: f64) -> Vec<u8> {
    let mut payload = vec![0xFE];
    payload.extend(framed("Length"));
    payload.extend(value_record(value));
    payload
}

fn value_record(value: f64) -> Vec<u8> {
    let mut out = vec![0xE6];
    out.extend_from_slice(&value.to_le_bytes());
    out
}

fn spec_tree_document() -> Vec<u8> {
    part_fixture(&spec_tree_payload(12.5), &[("CATPrtCont", "CATProdCont")])
}

fn transform_record(tx: f64, ty: f64, tz: f64) -> Vec<u8> {
    let mut record = Vec::with_capacity(129);
    record.extend_from_slice(&[0xb5, 0x13, 0x27, 0x79]);
    record.extend_from_slice(&7u32.to_le_bytes());
    record.push(0x80);
    for value in [
        tx, ty, tz, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
    ] {
        record.extend_from_slice(&value.to_le_bytes());
    }
    assert_eq!(record.len(), 129);
    record
}

fn position_record() -> Vec<u8> {
    let mut record = Vec::new();
    record.extend_from_slice(&[0xe8, 0xf4, 0x07, 0x37]);
    record.extend_from_slice(&[0x8d, 0x81]);
    for value in [
        1.0f64, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0, 2.0, 3.0,
    ] {
        record.push(0xE6);
        record.extend_from_slice(&value.to_le_bytes());
    }
    record
}

fn pool_item(text: &str) -> Vec<u8> {
    let mut item = vec![text.len() as u8 + 1];
    item.extend_from_slice(text.as_bytes());
    item
}

fn pool_record() -> Vec<u8> {
    let mut payload = Vec::new();
    for token in ["_InstanceName", "_Position", "3DIC"] {
        payload.extend(pool_item(token));
    }
    let length = 6 + payload.len() as u32;
    let mut record = vec![0xfe, 0x7c, 0x02];
    record.extend_from_slice(&length.to_le_bytes());
    record.extend(payload);
    record
}

fn assembly_document() -> Vec<u8> {
    let mut payload = pool_record();
    payload.extend(transform_record(1.0, 2.0, 3.0));
    payload.extend(transform_record(4.0, 5.0, 6.0));
    payload.extend(position_record());
    part_fixture(
        &payload,
        &[
            ("CATProdCont", "CATContainer"),
            ("CATMechProdCont", "CATContainer"),
        ],
    )
}

fn catalog_tail() -> Vec<u8> {
    let mut tail = Vec::new();
    tail.extend_from_slice(b"CATIA_V5 CB0001\x00");
    for dword in [1u32, 0, 0xE7, 0xE7, 0, 0, 52] {
        tail.extend_from_slice(&dword.to_be_bytes());
    }
    tail.extend_from_slice(b"CB__END\x00");
    tail
}

fn store_region() -> Vec<u8> {
    let body = vec![0x11u8; 40];
    let tail = catalog_tail();
    let mut region = Vec::new();
    region.extend_from_slice(b"\x34\x12CATStorageProperty");
    region.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
    region.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
    region.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATStdCont\x9f");
    region.extend_from_slice(b"\x00\x00\x60");
    region.extend_from_slice(b"V5_CFV2\x00");
    region.extend_from_slice(&((32 + body.len()) as u32).to_be_bytes());
    region.extend_from_slice(&(tail.len() as u32).to_be_bytes());
    region.extend_from_slice(&[0xff; 8]);
    region.extend_from_slice(&[0x00; 8]);
    region.extend_from_slice(&body);
    region.extend_from_slice(&tail);
    region
}

fn store_document() -> Vec<u8> {
    part_fixture(
        &store_region(),
        &[
            ("CATPrtCont", "CATProdCont"),
            ("CATStdCont", "CATContainer"),
        ],
    )
}

fn truncations(data: &[u8], count: usize) -> Vec<Vec<u8>> {
    let mut cases = Vec::new();
    if data.len() <= 96 {
        for cut in 0..=data.len() {
            cases.push(data[..cut].to_vec());
        }
        return cases;
    }
    let mut state = 0x5EED_0071u64;
    for _ in 0..count {
        state = state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        let cut = ((state >> 33) as usize) % (data.len() + 1);
        cases.push(data[..cut].to_vec());
    }
    cases
}

// ---------------------------------------------------------------------------
// invariant tests

#[test]
fn exact_partition_on_edge_inputs() {
    let mut random_state = 7u64;
    let mut random_byte = || {
        random_state = random_state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        (random_state >> 33) as u8
    };
    let random: Vec<u8> = (0..4096).map(|_| random_byte()).collect();
    let inputs: Vec<(&str, Vec<u8>)> = vec![
        ("empty", Vec::new()),
        ("one-byte", vec![0x01]),
        ("31-zeros", vec![0u8; 31]),
        ("32-zeros", vec![0u8; 32]),
        ("500-zeros", vec![0u8; 500]),
        ("garbage", (0..=255u8).cycle().take(768).collect()),
        ("random", random),
        ("part", part_document()),
        ("product", product_document()),
        ("spec-tree", spec_tree_document()),
        ("assembly", assembly_document()),
        ("store", store_document()),
    ];
    for (name, data) in &inputs {
        let map = map_document_bytes(data);
        assert_exact(&map, data);
        assert_eq!(map.spans, map_document_bytes(data).spans, "{name}");
    }
}

#[test]
fn every_truncation_stays_exact() {
    for data in [part_document(), assembly_document(), store_document()] {
        for cut in truncations(&data, 64) {
            assert_exact(&map_document_bytes(&cut), &cut);
        }
    }
}

#[test]
fn summary_counts_account_for_every_byte() {
    for (name, data) in [
        ("empty", Vec::new()),
        ("short", vec![0u8; 31]),
        ("garbage", vec![0u8; 500]),
        ("part", part_document()),
        ("store", store_document()),
    ] {
        let map = map_document_bytes(&data);
        let summary = map.summary();
        assert_eq!(summary.covered_bytes, data.len(), "{name}");
        assert_eq!(summary.by_layer.values().sum::<usize>(), data.len());
        assert_eq!(summary.by_kind.values().sum::<usize>(), data.len());
        assert_eq!(summary.by_confidence.values().sum::<usize>(), data.len());
        assert_eq!(
            summary.by_layer.get(LAYER_UNMAPPED).copied().unwrap_or(0),
            summary.unmapped_bytes
        );
    }
}

#[test]
fn header_is_confirmed_on_the_magic_and_candidate_otherwise() {
    let data = part_document();
    let map = map_document_bytes(&data);
    let first = &map.spans[0];
    assert_eq!((first.start, first.end), (0, 32));
    assert_eq!(first.semantic_layer, LAYER_HEADER);
    assert_eq!(first.kind, "outer_header");
    assert_eq!(first.dictionary_id, Some(DICT_HEADER));
    assert_eq!(first.confidence, CONFIDENCE_CONFIRMED);

    let mut bad = data.clone();
    bad[0] = b'X';
    let bad_map = map_document_bytes(&bad);
    assert_eq!(bad_map.spans[0].confidence, CONFIDENCE_CANDIDATE);
}

#[test]
fn container_records_are_labelled_and_nested() {
    let data = part_document();
    let map = map_document_bytes(&data);
    let records: Vec<&ByteSpan> = map
        .spans
        .iter()
        .filter(|span| span.kind == "container_record")
        .collect();
    assert_eq!(records.len(), 3);
    assert_eq!(records[0].label.as_deref(), Some("CATPrtCont"));
    assert_eq!(records[1].label.as_deref(), Some("CATFeatCont"));
    assert_eq!(records[2].label.as_deref(), Some("CGMGeom"));
    for record in &records {
        assert_eq!(record.semantic_layer, LAYER_CONTAINER_TABLE);
        assert_eq!(record.dictionary_id, Some(DICT_CONTAINER));
        assert_eq!(record.confidence, CONFIDENCE_CONFIRMED);
        assert_eq!(record.children.len(), 1);
        assert_eq!(record.children[0].kind, "container_names");
    }
    assert_children_within(&map);
}

#[test]
fn trailer_is_the_last_span_and_registration_is_inside_it() {
    let map = map_document_bytes(&part_document());
    let last = map.spans.last().expect("a trailer span");
    assert_eq!(last.semantic_layer, LAYER_TRAILER);
    assert_eq!(last.kind, "trailer");
    let registration = map
        .spans
        .iter()
        .find(|span| span.kind == "registration_block")
        .expect("a registration block");
    assert_eq!(registration.label.as_deref(), Some("DASSAULT-SYSTEMES"));
    assert!(registration.end < last.end);
}

#[test]
fn spec_tree_names_and_parameter_values_are_mapped() {
    let data = spec_tree_document();
    let map = map_document_bytes(&data);
    let names: Vec<&ByteSpan> = map
        .spans
        .iter()
        .filter(|span| span.kind == "spec_name")
        .collect();
    let values: Vec<&ByteSpan> = map
        .spans
        .iter()
        .filter(|span| span.kind == "parameter_value")
        .collect();
    assert!(!names.is_empty());
    assert!(!values.is_empty());
    assert!(names.iter().any(|span| span.length() == 7)); // 1 length + "Length"
    assert!(values.iter().any(|span| span.length() == 9)); // e6 + f64
    assert!(
        names
            .iter()
            .all(|span| span.semantic_layer == LAYER_SPEC_TREE)
    );
}

#[test]
fn assembly_records_and_pool_items_are_mapped() {
    let map = map_document_bytes(&assembly_document());
    let assembly: Vec<&ByteSpan> = map
        .spans
        .iter()
        .filter(|span| span.semantic_layer == LAYER_ASSEMBLY)
        .collect();
    assert!(assembly.iter().any(|span| span.kind == "transform_129b"));
    let pool = assembly
        .iter()
        .copied()
        .find(|span| span.kind == "structure_pool")
        .expect("the framed structure pool");
    assert_eq!(pool.dictionary_id, Some("product_pool"));
    assert_eq!(pool.children.len(), 3);
    assert!(pool.children.iter().all(|child| child.kind == "pool_item"));
    let transforms: Vec<&ByteSpan> = assembly
        .iter()
        .copied()
        .filter(|span| span.kind == "transform_129b")
        .collect();
    assert_eq!(transforms.len(), 1, "contiguous transforms merge");
    assert_eq!(transforms[0].length(), 258);
    assert_eq!(transforms[0].dictionary_id, Some(DICT_TRANSFORM));
    assert_children_within(&map);
}

#[test]
fn storage_block_and_geometry_children_are_mapped() {
    let map = map_document_bytes(&store_document());
    let block = map
        .spans
        .iter()
        .find(|span| span.semantic_layer == LAYER_STORAGE)
        .expect("the CATStdCont storage block");
    assert_eq!(block.dictionary_id, Some(DICT_STORAGE));
    assert_eq!(block.confidence, CONFIDENCE_CONFIRMED);
    assert!(
        block
            .children
            .iter()
            .any(|child| child.semantic_layer == LAYER_GEOMETRY
                && child.kind == "store_header"
                && child.dictionary_id == Some(DICT_NESTED_STORE))
    );
    assert!(
        block
            .children
            .iter()
            .any(|child| child.kind == "store_body")
    );
    assert!(
        block
            .children
            .iter()
            .any(|child| child.kind == "store_catalog_tail")
    );
    assert_children_within(&map);
}

#[test]
fn garbage_stays_explicitly_unmapped() {
    let map = map_document_bytes(&[0u8; 500]);
    assert_eq!(map.spans[0].semantic_layer, LAYER_HEADER);
    assert_eq!(map.spans[0].kind, "outer_header");
    assert_eq!(map.spans[0].confidence, CONFIDENCE_CANDIDATE);
    let unmapped: Vec<&ByteSpan> = map
        .spans
        .iter()
        .filter(|span| span.semantic_layer == LAYER_UNMAPPED)
        .collect();
    assert_eq!(unmapped.len(), 1);
    assert_eq!(unmapped[0].kind, "unmapped_gap");
    assert_eq!(unmapped[0].confidence, CONFIDENCE_UNKNOWN);
    assert_eq!(unmapped[0].start, 32);
    assert_eq!(unmapped[0].end, 500);
}

#[test]
fn byte_map_document_matches_the_python_shape() {
    let map = map_document_bytes(&part_document());
    let document = map.to_dict();
    assert_eq!(document["size"], map.size);
    assert_eq!(document["spans"].as_array().map(Vec::len), Some(map.len()));
    assert_eq!(document["summary"]["covered_bytes"], map.size);
    let span = &document["spans"][0];
    assert_eq!(span["length"], 32);
    for field in [
        "start",
        "end",
        "length",
        "semantic_layer",
        "kind",
        "dictionary_id",
        "confidence",
        "label",
        "children",
    ] {
        assert!(span.get(field).is_some(), "missing {field}");
    }
    assert_eq!(serde_json::to_value(&map.spans).unwrap(), document["spans"]);
}

#[test]
fn seeded_random_buffers_never_panic() {
    let mut state = 20261207u64;
    let mut next = |bound: u64| {
        state = state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        (state >> 33) % bound
    };
    for _ in 0..200 {
        let size = next(512) as usize;
        let data: Vec<u8> = (0..size).map(|_| next(256) as u8).collect();
        assert_exact(&map_document_bytes(&data), &data);
    }
}

// ---------------------------------------------------------------------------
// Python parity bridge

/// Write the Rust `to_dict()` document for every `*.bin` in
/// `BYTE_MAP_PARITY_DIR` as the sibling `*.json`.
///
/// Inert without the variable (`cargo test` alone writes nothing). The
/// Python test `tests/test_byte_map_rust_parity.py` sets the variable,
/// runs this test by name, and compares every document with
/// `catpart.byte_map.map_document_bytes(data).to_dict()`.
#[test]
fn dump_documents_for_parity() {
    let Ok(directory) = std::env::var("BYTE_MAP_PARITY_DIR") else {
        return;
    };
    let entries = std::fs::read_dir(&directory).expect("BYTE_MAP_PARITY_DIR is readable");
    for entry in entries {
        let path = entry.expect("a readable directory entry").path();
        if path.extension().and_then(OsStr::to_str) != Some("bin") {
            continue;
        }
        let data = std::fs::read(&path).expect("a readable .bin fixture");
        let document = map_document_bytes(&data).to_dict();
        let encoded = serde_json::to_vec(&document).expect("the byte map serializes");
        std::fs::write(path.with_extension("json"), encoded).expect("the .json fixture writes");
    }
}
