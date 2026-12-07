# CATIA V5 format dictionary

Generated from [`dictionary.json`](dictionary.json) by `scripts/triage/render_format_dictionary.py` — do not edit by hand.

One entry per known structure or field of the `.CATPart`/`.CATProduct` byte format, grouped by semantic layer. Every entry traces to a committed evidence note, format document or decoder; `confirmed` means the evidence notes call it established, `candidate` is measured below the bar, `negative`/`unknown` are the known gaps.

## Coverage by layer

Entry counts per layer and confidence. The decoded share is `confirmed / entries` for that layer: an entry-count measure of how much of the layer's known meaning is confirmed, not a byte-coverage measure.

| Layer | Entries | confirmed | candidate | inference | negative | unknown | Decoded share |
|---|---|---|---|---|---|---|---|
| container | 10 | 9 | 1 | 0 | 0 | 0 | 9/10 |
| metadata | 6 | 5 | 0 | 0 | 1 | 0 | 5/6 |
| assembly-structure | 10 | 6 | 4 | 0 | 0 | 0 | 6/10 |
| feature-history/spec-tree | 3 | 2 | 0 | 0 | 1 | 0 | 2/3 |
| parameters | 3 | 0 | 1 | 0 | 2 | 0 | 0/3 |
| exact-geometry | 14 | 5 | 9 | 0 | 0 | 0 | 5/14 |
| tessellation | 16 | 8 | 8 | 0 | 0 | 0 | 8/16 |
| display/attributes | 4 | 3 | 0 | 0 | 1 | 0 | 3/4 |
| unknown | 5 | 0 | 0 | 0 | 0 | 5 | 0/5 |
| **total** | **71** | **38** | **23** | **0** | **5** | **5** | **38/71** |

## Gaps

- **catcgrcont** (negative, display/attributes) — The graphical-representation container. It is declared in every part but carries no bulk payload (max 31,982 B, median ~265 B), so it is not where the tessellation lives. A documented negative that prevents wasted decoding effort.
- **constraints** (negative, parameters) — Geometric constraints inside sketches (coincidence, distance, angle) are not decoded at all. This blocks parametric editing and diffing at the design-intent level.
- **facet_open_families** (unknown, unknown) — Facet families whose primitive reading is still open: 0x44 (649 records), the 5-byte 0x4b/0x4e variant, and the no-normal 0x41. Their byte laws hold but what they mean geometrically is unproven.
- **osmx_header** (unknown, unknown) — OSMX stream headers. The payload region rule treats an OSMX match as a region boundary, but whether every match is a real stream header is unproven.
- **parameters** (negative, parameters) — Feature parameter values (pad length, fillet radius, hole diameter, sketch dimensions) are not decoded. Only parameter *type* names (Volume/Density/Area/Mass) frame as a mass-properties block, not as editable parameters.
- **spec_tree_structure** (negative, feature-history/spec-tree) — The specification tree's real structure (parent/child feature relationships, sketches inside pads, ordering) is not decoded. Only the flat framed names are readable; an AI cannot reconstruct the feature graph from the bytes today.
- **tail_open_fields** (unknown, unknown) — Open fields of the tail catalog: the count high byte, the file-dependent header bytes, the 0x55 tag generation and the entry-0 quantum driver. They are recorded so a future decode does not re-discover them.
- **u32le_subformat** (unknown, unknown) — The u32le attribute-string sub-format. It is dominant at corpus scale but its own grammar is unproven, so an AI reading stream strings cannot fully trust the length field.
- **unit_system** (negative, metadata) — The model unit system (length/mass/angle) is a documented negative: no unit-system structure exists in the decoded territories. Coordinates are plausible millimetres but no unit field was decoded, so an AI must treat units as an assumption, not a decoded fact.
- **unnamed_stream_bulk** (unknown, unknown) — The unnamed stream bulk: the largest undecoded territory (up to 172 MB per file), high entropy but record-structured, plausibly dense coordinates. Its codec and record semantics are open.

## container

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `container_kind_law` | both | confirmed | container_table: presence of CATPrtCont / CATProdCont / CATMechProdCont among the record names | Whether the document is a .CATPart or a .CATProduct: a table naming CATPrtCont is a part; CATProdCont/CATMechProdCont without CATPrtCont is a product; no table is unknown. |
| `container_table` | both | confirmed | scan: anchor dword 02 00 81 20 (0x20810002) at record offset S+32, first 2 MB after the header | The container inventory: one record per named container (CATProdCont, CATPrtCont, CGMGeom, ...) with its table id, weight and object GUID. It is the closest thing the format carries to a feature/container list and the source of the part/product kind. |
| `container_table.directory` | both | candidate | container_table: 40-byte records immediately before the name records, same order | Directory row per container record. Its d6 joins the name table's stream_id and d5 is the prefix sum of weights, which is the only measured ordering law in the file. The parser skips it deliberately; no L1 field needs it. |
| `header.outer` | both | confirmed | fixed_offset: bytes 0-32 of the file | Outer container header: identifies a CATIA V5 document, locates the named-region catalog at the tail, and records the writer generation (standard ff x 8 or the older dual-region variant). |
| `nested_store` | part | confirmed | region_rule: inside a CATStdCont block region, bounded by the next storage block / outer dword8 / EOF | The nested stream store: the CATIA container architecture one level down inside a part's geometry container. It is where the tessellated representation lives, so it is the gateway to all mesh data. |
| `nested_store.catalog_tail` | part | confirmed | relative_to_marker: CATIA_V5 CB0001 at store origin + dword8; trailer laws at its end | The nested catalog tail. Validating it (CB__END, C == D, G == length) is how the exporter bounds the store body and recovers the dword8-overshoot and padded-tail variants. |
| `tail_catalog` | both | confirmed | fixed_offset: at header dword8; length dword12; magic CATIA_V5 CB0001\0 | The named-region catalog: a list of entries each naming a file region (UTF-16 name + start/length), plus a final record that is the trailer. Together the named regions tile the file body. It is the format's own map of what every byte region is for. |
| `tail_catalog.entry` | both | confirmed | framing_rule: entry start = previous name field's end; 184-byte fixed part + UTF-16 name | One catalog entry: names a region and gives its absolute start (X) and length (Y). A designer/AI reads this to know which byte span is the directory table, the name records, a container payload, a property set, or a stream. |
| `trailer` | both | confirmed | fixed_offset: last 36 bytes; present only when the file ends with CB__END\0 | File trailer: closes the named-region catalog and points at the writer registration block. G is the tail length, A/C/D/E are structural constants or final-region fields, F scopes the writer generation. |
| `trailer.registration` | both | confirmed | relative_to_marker: at absolute offset B (trailer field), byte-exact 41-byte pattern | Writer registration block: names the CAD vendor and product. It is a payload block the trailer points at, not tail content; the same 41-byte pattern occurs many times per file and what selects the B target is open. |

## metadata

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `document_name` | both | confirmed | relative_to_marker: identity block name2: a0 02 00 00 00 00 34 <len> <ascii> <0x9f\|type-tag> | The file name at save time, with its extension. It equals the current basename on 37/40 present cases; the 3 exceptions are renamed files that keep the old name. It is metadata, never a current-name assertion. |
| `identity_block` | both | confirmed | scan: the unique storage block whose name1 is CATIA; 16-zero-byte GUID slot | The CATIA identity block: one per file, names the document itself. It is the only place the save-time file name is stored. |
| `storage_block` | both | confirmed | scan: every ASCII CATStorageProperty prefixed by 34 12 | A CATStorageProperty block: the payload container header that names what a region holds (geometry, product structure, property set) and carries its GUID. Every named payload region in the file starts with one. |
| `string_framing` | both | confirmed | framing_rule: inside payload regions and property sections | The length-prefixed string framings that carry names, property keys and stream names inside payload regions. They are how an AI finds human-readable identifiers in an otherwise binary stream. |
| `unit_system` | both | negative | scan: fixed vocabulary of 29 unit tokens, framed patterns only | The model unit system (length/mass/angle) is a documented negative: no unit-system structure exists in the decoded territories. Coordinates are plausible millimetres but no unit field was decoded, so an AI must treat units as an assumption, not a decoded fact. |
| `version_marker` | both | confirmed | scan: CNEXTINFOS-anchored V5RxxSPxxHFxx token in the first 8 KB, fallback first 64 KB | The CATIA release that wrote the file (detected_version). It is what a designer or AI needs to scope every other claim to a release; files without it fall in the unknown bucket. |

## assembly-structure

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `catprodcont_object_stream` | product | candidate | framing_rule: objects tagged ea <oid:u32le> 00 00 00 in the CATProdCont stream | The CATProdCont object stream: a dense object-id space where some objects carry placement matrices. It is the candidate structure that would let placements bind per object; the object type discriminator is not decoded. |
| `connector_frame_law_c` | product | candidate | framing_rule: matrix body byte-identical across >= 2 documents of the walked set | A matrix body shared by several documents is a connector frame, not an instance placement. Law C prevents the assembly from being placed at connector coordinates; law R bounds it: a count-matched shared body with a non-identity rotation does bind. |
| `constraint_separation` | product | confirmed | framing_rule: dot-shaped names whose prefix matches the CATIA constraint vocabulary | Assembly constraints (Coincidence.1, Offset.2, Fix.1, ...) use the same X.N naming as instances. They must be filtered out or the assembly tree gets phantom parts. |
| `instance_binding` | product | confirmed | framing_rule: count relation between transform records and pool instances | How placement records map to instances. The anti-masking rule is part of the meaning: an undecodable placement is classified as such, never silently placed at the origin. |
| `pairing_laws` | product | confirmed | framing_rule: item order in the pool: PartNumber before _InstanceName before InstanceName | How pool strings group into instances: the component part number and its instance name. This is what lets an AI enumerate what the assembly contains and what each instance is called. |
| `position_layer` | product | candidate | framing_rule: _Position-adjacent run-length layer before 8d 81 | The _Position run-length layer: the compact matrix encoding beside the 8d 81 marker, plus the full e6-double variant. This is the layer that actually carries per-instance placement in most files. |
| `product_name_table_v5r26` | product | candidate | framing_rule: V5R26 interned name table: one _InstanceName item, PRDBAGREP followed by 3DIC | In V5R26 products the pool is an interned name table, not per-instance markers: names appear once and multiplicity is lost. Ownership own(D) = names(D) minus child names restores the tree. |
| `product_pool` | product | confirmed | framing_rule: record anchored at fe 7c 02; length law ln = 6 + tb + pool_span | The .CATProduct structure pool: the framed record that lists component part numbers, instance names, attributes and relation strings. It is the assembly's bill of materials as stored. |
| `product_pool.items` | product | confirmed | framing_rule: inside the pool span, zero padding, zero delimiters | Pool items: the strings of the assembly structure (part numbers, instance names, _Position, _Connector tokens). SHORT items are plain strings; LONG items carry relations like CtorToProd:... |
| `transform_record` | product | confirmed | framing_rule: CATCtorProxyCont block or Cont_* tail region; 129-byte or 81-byte record | An instance placement: the translation and rotation that puts a component in the assembly. Decoding it is what makes a product viewable in 3D instead of a list of names. |

## feature-history/spec-tree

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `feature_name_framing` | part | confirmed | framing_rule: length byte L (4..40) followed by exactly L-1 name bytes of [A-Za-z0-9_.] | How the writer stores feature-type names (Sketch, Pad1, EdgeFillet, ...). This is the only decoded structure of the specification tree: the feature history as names, without parameters or hierarchy. |
| `feature_type_vocabulary` | part | confirmed | framing_rule: measured type words with >= 1 framed occurrence | The measured feature-type vocabulary. It tells a designer/AI which modeling operations a part's history contains; the list is a floor (only types seen framed in the BLANK population). |
| `spec_tree_structure` | part | negative | unknown: beyond framed feature names | The specification tree's real structure (parent/child feature relationships, sketches inside pads, ordering) is not decoded. Only the flat framed names are readable; an AI cannot reconstruct the feature graph from the bytes today. |

## parameters

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `assembly_constraints` | product | candidate | framing_rule: constraint-prefixed dot names in the pool | Assembly constraints are only *identified by name* and filtered; their records (references to faces/axes, offsets) are not decoded. An AI can tell a constraint exists but not what it constrains. |
| `constraints` | part | negative | unknown: sketch/feature constraint records | Geometric constraints inside sketches (coincidence, distance, angle) are not decoded at all. This blocks parametric editing and diffing at the design-intent level. |
| `parameters` | part | negative | unknown: parametric streams outside the named containers | Feature parameter values (pad length, fillet radius, hole diameter, sketch dimensions) are not decoded. Only parameter *type* names (Volume/Density/Area/Mass) frame as a mass-properties block, not as editable parameters. |

## exact-geometry

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `cgm_geom_dictionary` | part | confirmed | region_rule: CGMGeom storage block region; property preamble then object dictionary | The exact-model (CGM) container: the part's precise geometry dictionary. It carries object ids and the identity of the geometry container, plus the NURBS/knot payloads of exact curves and surfaces. |
| `cgm_id_run` | part | candidate | framing_rule: marker [u32le 0x0004000k] (k 0..15) + [u32le x][u8 flag][count] + ids + 00 00 | Object id-run records: groups of geometry object ids. They index the exact-model objects but their type semantics are not decoded. |
| `cgm_identity_record` | part | confirmed | fixed_offset: block start + 0x6a writer id | The CGM container identity: which geometry container this is and which writer build produced it. The 041803P token is a writer stamp, not a version discriminator. |
| `curve_record` | part | confirmed | framing_rule: 7-byte header <u8 a><u8 b><u16le id><00><u16le len> + family 33 3X + payload | Exact curve records: lines, circles, mid-rings and conics. These are the analytic boundary curves of the B-rep, the exact-geometry counterpart to the tessellation. |
| `curve_record.circle_33_37` | part | confirmed | framing_rule: family 33 37, 18-byte payload | Circle record: centre and radius, no orientation. It contributes a centre point but no polyline because the plane normal is not stored. |
| `curve_record.conic_33_38` | part | confirmed | framing_rule: family 33 38, 30-byte payload | Conic record: centre, in-plane direction, semi-axes a and b. Together with the circle families it covers the analytic boundary curves. |
| `curve_record.line_33_32` | part | candidate | framing_rule: family 33 32, canonical len == 2 | Line record: first triple is point P, second is displacement Q, trailing float is \|Q\|. It is the one curve family whose endpoints are pinned, so it yields real segments. |
| `curve_record.midring_33_33` | part | candidate | framing_rule: family 33 33, 26-byte payload | Mid-ring circle: a centre, an in-plane direction pair and a radius. The direction pair is unit whenever mid-range, matching the conic record shape. |
| `edge_group` | part | candidate | framing_rule: wrapper 10 24 04 ff ff 00 00 00 + 01 02 + P1g count + 02 <n> <n refs> | The edge/rim table of the composite index space: polylines connecting element indices. It is the topological skeleton the facet loops and the B-rep graph both reference. |
| `exact_solid_graph` | part | candidate | framing_rule: B-rep topology graph assembled from facet loops, edge groups and surfaces | The exact B-rep graph: topology (faces, edges, vertices) plus fitted surface readings, feeding the STEP exporter. It refuses rather than invents: 0/76 closed shells satisfy the pairing law and exact STEP exports are 0/1,442 parts. |
| `nurbs_signatures` | part | candidate | scan: runs of >= 8 f64le in the knot-array signature, or >= 4 exact 1.0 weights | Content-based NURBS detector: knot vectors and rational weights. It flags where B-spline control data likely sits but does not prove a NURBS record, nor distinguish curve from surface knots. |
| `quadric_recognition` | part | candidate | framing_rule: per ty strip loop of an accepted strip record, in the facet tessellation | Tessellation-level quadric recognition: classifies a face patch as plane, cylinder, cone or sphere from its triangles and normals. It recovers surface type without exact B-rep, useful for AI comparison and for STEP hints. |
| `surface_patch` | part | candidate | framing_rule: a5 03 34 surface frame / E5 dialect in the store body | Exact B-spline surface patches (NURBS/Bezier) stored as pole nets and knot vectors. This is the precise surface geometry, the highest-value target for exact export and for AI-driven modification. |
| `unwrapped_edge_list` | part | candidate | framing_rule: 01 01 <count> + the same record grammar, strict end-alignment | Edge lists that appear without the wrapper. They are the same polyline records, located by exact end-alignment, and they enlarge the measurable edge territory. |

## tessellation

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `composite_edge_table` | part | candidate | framing_rule: 10 24 04 ff ff 00 00 00 + 01 02 group | The composite edge/rim table: polylines whose endpoints index the full composite element space. It is the topological wiring of the mesh. |
| `composite_element_table` | part | confirmed | framing_rule: after the zero block: ceil(element_count/4) bytes, LSB-first 2-bit slots | The per-element write-shape table. It says which coordinates each element writes, which is how the point region stays compressed while remaining randomly indexable. |
| `composite_global_numbering` | part | candidate | framing_rule: element space = pool vertices + node point lists + curve entries | The global numbering law of the composite space. The identity reading is established on two anchors and measured corpus-wide (coplanar + skip-ref + multi-plane = 0.957 of testable loops), but it stays below the 0.98 house bar, so it is candidate. |
| `composite_list_node` | part | confirmed | framing_rule: list node: header + token ff ff 02 00 01 + counts + zero block + 2-bit table + point region | The scene-graph list node: the composite element space that facet and edge references index. Its 2-bit table is a prefix-compressed coordinate encoding, the heart of the composite decode. |
| `curve_entries` | part | candidate | framing_rule: 7-byte header + family 33 3X in the 00 00-group bodies | Curve entries: the skip slots of the composite point region. A skip slot has no coordinates in the region; its coordinates are the bit-exact copy of the preceding written element (dup-prev law). |
| `face_gp_50` | part | confirmed | framing_rule: CATSurfacicRep span with flag 0x50 | The counter-table framing of the same patch: the same triangles with an explicit count table. It is the variant that opened 8 no-facet parts and is decoded 100/100 on the 44-carrier population. |
| `face_gp_51` | part | candidate | framing_rule: CATSurfacicRep span: 30 04 04 ff ff ff d2 d2 + flag 0x51 | The CAT3DFaceGP patch sub-record: an indexed triangle/strip/fan patch over the record's declared f32 point array. It is the remaining geometry carrier of the bag-rep family. |
| `facet_count_p1g` | part | confirmed | framing_rule: count table entries; u8 with ff escaping to u32le | The P1g count encoding: a one-byte count that escapes to a 32-bit value on ff. It is reused by facet counts, edge-group counts and list-node counts, so it is a shared primitive of the geometry grammar. |
| `facet_index_space` | part | candidate | framing_rule: reference width per record; index meaning per store class | What a facet reference points at. On pool-only stores it is the lexicographic rank of the pool coordinate; on composite stores it is an identity element index. Getting this wrong corrupts the mesh silently. |
| `facet_markers` | part | candidate | framing_rule: marker byte after 01 | The facet marker families and their primitive readings. Knowing which marker is a strip, a polygon or a triangle list is what turns raw indices into oriented triangles. |
| `facet_record` | part | confirmed | framing_rule: 01 <marker 0x41-0x4f> [<ty>] [b3] ff [u32le n][12B normal][k u8 counts][n refs] | A facet record: one face patch as loops of indices into the element space, with an optional stored normal. It is the actual surface description of the tessellated part. |
| `grid_e5` | part | candidate | framing_rule: e5 0d record payload or content-prefix f64 allocation | Structured point grids: a rectangular lattice of f64 points fitted from a numeric run. The grid is decoded; the triangulation is an inference (candidate), never a decoded surface. |
| `seebody_compact_lcp` | part | candidate | framing_rule: inside CATSeeBodyCont/CATBRepModeContainer: 04 04 fd ff node with ff ff 02 00 <P1g> | The compact see-body face-GP stream of the official empty-mesh parts: a 2-bit LCP table writes only changed coordinates, then 0x51/0x50 records reference that node's own element space. It is the only geometry in those parts. |
| `strip_records` | part | confirmed | framing_rule: inside the CATStdCont store body: 01 <marker 0x41-0x4f> <type> ff [u32le n][n x u16be] | The strip-index records: the raw connectivity list inside the store. Verified on 36/44 parts; density scales with model content (177,061 records in one 237.9 MB part). |
| `vertex_pool` | part | confirmed | framing_rule: wrapper 10 24 04 ff ff 00 00 00 + 01 06 + vertex count | The vertex pool: the mesh's coordinate table. Every tessellated face references into it, so it is the geometric substrate of the displayed part. |
| `vertex_record` | part | confirmed | framing_rule: inside a pool group after the count | One vertex: an interleaved f32 xyz triplet. The 15-byte stride is exact, so the pool is a plain coordinate array. |

## display/attributes

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `catcgrcont` | part | negative | region_rule: CATCGRCont storage block region | The graphical-representation container. It is declared in every part but carries no bulk payload (max 31,982 B, median ~265 B), so it is not where the tessellation lives. A documented negative that prevents wasted decoding effort. |
| `display_carriers` | part | confirmed | scan: 3-divisible f64 point runs, 33 3X curve records, bag-rep f32 arrays | Display carriers for a part with no surface: a faithful point cloud plus the segments a curve law actually pins. It never reconstructs a surface; it shows exactly what the bytes decode. |
| `feature_tree_panel` | part | confirmed | ui: Feature / Spec Tree panel in the viewer | The viewer panel that renders framed feature names as a tree with a feature-tree-only label and a no-geometry badge. It is the human-facing surface of the feature-history layer; it never credits geometry. |
| `graphic_attributes` | part | confirmed | framing_rule: 8-byte header [0x20\|0x30] 04 04 ff ff <B> <G> <R> before a face-GP record | Per-face graphic attributes: solid vs open surface and the native BGR color. It is display data attached to geometry, useful for rendering fidelity but not for shape. |

## unknown

| Entry | File kind | Confidence | Locator | Meaning |
|---|---|---|---|---|
| `facet_open_families` | part | unknown | framing_rule: markers 0x44, 0x4b, 0x4e and the 5-byte header variant | Facet families whose primitive reading is still open: 0x44 (649 records), the 5-byte 0x4b/0x4e variant, and the no-normal 0x41. Their byte laws hold but what they mean geometrically is unproven. |
| `osmx_header` | both | unknown | scan: OSMX stream headers inside payload regions | OSMX stream headers. The payload region rule treats an OSMX match as a region boundary, but whether every match is a real stream header is unproven. |
| `tail_open_fields` | both | unknown | fixed_offset: tail header slots and unusual generations | Open fields of the tail catalog: the count high byte, the file-dependent header bytes, the 0x55 tag generation and the entry-0 quantum driver. They are recorded so a future decode does not re-discover them. |
| `u32le_subformat` | both | unknown | framing_rule: <u32le n> <n ascii> inside stream regions | The u32le attribute-string sub-format. It is dominant at corpus scale but its own grammar is unproven, so an AI reading stream strings cannot fully trust the length field. |
| `unnamed_stream_bulk` | part | unknown | region_rule: stream territory between property sections; claimed by no tail-catalog entry | The unnamed stream bulk: the largest undecoded territory (up to 172 MB per file), high entropy but record-structured, plausibly dense coordinates. Its codec and record semantics are open. |
