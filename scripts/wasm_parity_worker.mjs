// The shipped-WASM side of scripts/wasm_parity.py (honesty audit
// 2026-11-29, Phase 3.2): load the exact viewer bundle
// (site/viewer/pkg, byte-identical to port/pkg) in node, decode every path
// read from stdin (one per line) with decode_export, and print one JSON line
// per path: the parsed summary plus sha256 digests of the vertex, triangle
// and per-triangle native color arrays the viewer would render.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const pkgDir = process.argv[2] || join(here, "..", "site", "viewer", "pkg");
const { initSync, decode_export } = await import(join(pkgDir, "port.js"));
initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });

const sha = (typed) =>
  createHash("sha256")
    .update(Buffer.from(typed.buffer, typed.byteOffset, typed.byteLength))
    .digest("hex");

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const path of lines) {
  if (!path) continue;
  let row;
  try {
    const out = decode_export(readFileSync(path));
    row = {
      path,
      ok: true,
      summary: out.summary,
      vertices_sha: sha(out.vertices),
      triangles_sha: sha(out.triangles),
      tri_colors_sha: sha(out.triColors),
      tri_colors_len: out.triColors.length,
    };
  } catch (err) {
    const cls = err && typeof err === "object" && "error_class" in err ? err.error_class : null;
    row = { path, ok: false, error_class: cls, raw: cls ? null : String(err) };
  }
  process.stdout.write(JSON.stringify(row) + "\n");
}
