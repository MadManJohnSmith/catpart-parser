//! The parametric decode core: the CATIA specification tree's typed
//! records (dyn-25).
//!
//! Authority: `docs/format/parametric-records.md` and
//! `docs/evidence/2026-12-06-spec-tree-forensics.md` (dyn-14).
//! Reference implementation: `src/catpart/parametric/spec_tree.py`.

pub mod spec_tree;

pub use spec_tree::{
    Confidence, FEATURE_TYPES, FramedNames, ItemKind, MAX_LEN, MIN_LEN, NAME_CHARS, NameFamily,
    SCHEMA_VERSION, SpecTree, SpecTreeDocument, SpecTreeItem, VALUE_CEIL, VALUE_FLOOR, VALUE_TAG,
    VALUE_TAG_HEX, VALUE_WINDOW, feature_type, find_value, framed_names, name_family, plausible,
    scan_spec_tree,
};
