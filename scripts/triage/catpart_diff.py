#!/usr/bin/env python
"""Diff por secciones entre dos archivos CATIA V5 (.CATPart/.CATProduct).

Prototipo D1 (2026-11-29): demuestra que COMPARAR versiones de disenos
CATIA es factible hoy, sin CATIA, con el parser de solo lectura. Crear o
editar archivos NO lo es (los bytes no exponen el arbol de features ni
los parametros; eso exige CATIA o el SDK) — negativo documentado en
docs/agents/catpart-diff-prototype.md.

Uso:
  catpart_diff.py A.CATPart B.CATPart [--json]

Secciones (cada una declara si calculo o por que no; nada es silencioso):
  1. archivo      tamano, sha256, version detectada, document_name.
  2. contenedores tabla de nombres (catpart.containers): nodos
                  agregados / quitados / cambiados por nombre.
  3. geometria    malla L2 (pool G2 + facetas G3, ruta del exportador):
                  conteo de vertices/triangulos, caja envolvente, area
                  (suma de triangulos), volumen con signo (valido solo
                  si la malla cierra) y distancia aproximada A->B y
                  B->A sobre vertices muestreados. Con scipy usa
                  cKDTree; si no, fuerza bruta numpy sobre una muestra
                  acotada — se imprime cual se uso.

Limites (impresos junto a cada dato):
  - La geometria leida es la TESELACION guardada, no la B-Rep: caja,
    area y volumen son de la malla (error acotado por la tolerancia de
    teselado) y la distancia es aproximada (vertices muestreados).
  - Un solo cuerpo por archivo: el exportador L2 exporta la malla del
    store; productos o piezas sin store de geometria se declinan con la
    clase de error del exportador.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from catpart.cli import build_inspect_report  # noqa: E402
from catpart.geometry import mesh  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.geometry.export import _export_data  # noqa: E402

try:
    import numpy as np

    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

try:
    from scipy.spatial import cKDTree

    HAVE_SCIPY = True
except ImportError:
    HAVE_SCIPY = False

SAMPLE_CAP = 2000  # vertices muestreados por lado para la distancia


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sample(arr, cap=SAMPLE_CAP):
    """Muestra determinista (stride uniforme) de a lo sumo ``cap`` filas."""
    n = len(arr)
    if n <= cap:
        return arr
    idx = np.linspace(0, n - 1, cap).astype(int)
    return arr[idx]


def _nearest_stats(a, b, use_scipy):
    """Por cada vertice de ``a``: distancia al vecino mas cercano en ``b``.

    Devuelve (max, mean). Con scipy cKDTree; si no, fuerza bruta numpy
    por bloques (misma respuesta, mas memoria acotada).
    """
    if use_scipy:
        d, _ = cKDTree(b).query(a, k=1)
        return float(d.max()), float(d.mean())
    maxs, sums = [], 0.0
    for start in range(0, len(a), 256):
        block = a[start : start + 256]
        d = np.sqrt(((block[:, None, :] - b[None, :, :]) ** 2).sum(axis=2))
        row_min = d.min(axis=1)
        maxs.append(float(row_min.max()))
        sums += float(row_min.sum())
    return max(maxs), sums / len(a)


def section_file(a: Path, b: Path) -> dict:
    def one(path: Path):
        try:
            rep = build_inspect_report(path)
            return {
                "status": "ok",
                "size": rep["file_size"],
                "sha256": sha256_file(path),
                "detected_version": rep["detected_version"],
                "kind": rep["kind"],
                "document_name": rep["document_name"],
            }
        except (OSError, ValueError) as exc:
            return {"status": "reason", "reason": f"no se pudo leer/parsear: {exc}"}

    return {"a": one(a), "b": one(b)}


def section_containers(a: Path, b: Path) -> dict:
    def one(path: Path):
        try:
            rep = build_inspect_report(path)
            return {"status": "ok", "records": {r["name"]: r for r in rep["containers"]}}
        except (OSError, ValueError) as exc:
            return {"status": "reason", "reason": f"no se pudo leer/parsear: {exc}"}

    ra, rb = one(a), one(b)
    if ra["status"] != "ok" or rb["status"] != "ok":
        reasons = "; ".join(
            f"{side}: {r['reason']}"
            for side, r in (("A", ra), ("B", rb))
            if r.get("reason")
        )
        return {"status": "reason", "reason": "seccion omitida: " + reasons}
    na, nb = ra["records"], rb["records"]
    fields = ("parent_name", "table_id", "index", "stream_id", "weight", "guid")
    changed = {
        name: {
            field: {"a": na[name][field], "b": nb[name][field]}
            for field in fields
            if na[name][field] != nb[name][field]
        }
        for name in sorted(na.keys() & nb.keys())
        if any(na[name][f] != nb[name][f] for f in fields)
    }
    return {
        "status": "ok",
        "added": sorted(nb.keys() - na.keys()),
        "removed": sorted(na.keys() - nb.keys()),
        "changed": changed,
        "count_a": len(na),
        "count_b": len(nb),
    }


def section_geometry(a: Path, b: Path) -> dict:
    def one(path: Path):
        try:
            data = path.read_bytes()
        except OSError as exc:
            return {"status": "reason", "reason": f"no se pudo leer: {exc}"}
        try:
            summary, vertices, triangles = _export_data(data)
        except ExportError as exc:
            return {
                "status": "reason",
                "reason": f"malla declinada por el exportador: {exc.error_class}: {exc.detail}",
            }
        out = {"status": "ok", "vertex_count": len(vertices), "triangle_count": len(triangles)}
        if HAVE_NUMPY and vertices:
            pts = np.asarray(vertices, dtype=float)
            out["bbox_min"] = [round(float(v), 4) for v in pts.min(axis=0)]
            out["bbox_max"] = [round(float(v), 4) for v in pts.max(axis=0)]
            out["_pts"] = pts
        elif not HAVE_NUMPY:
            out["bbox_note"] = "caja omitida: numpy no disponible"
        else:
            out["bbox_note"] = "caja omitida: la pieza no tiene vertices"
        if HAVE_NUMPY and triangles and vertices:
            tri = np.asarray(triangles, dtype=int)
            if len(tri) and tri.max() < len(pts):
                v0, v1, v2 = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
                cross = np.cross(v1 - v0, v2 - v0)
                out["area"] = round(float(0.5 * np.linalg.norm(cross, axis=1).sum()), 6)
                out["signed_volume"] = round(
                    float(np.einsum("ij,ij->i", v0, np.cross(v1, v2)).sum() / 6.0), 6
                )
                stats = mesh.mesh_stats([tuple(t) for t in triangles])
                out["mesh_closed"] = stats.closed
                if not stats.closed:
                    out["volume_note"] = (
                        "volumen con signo NO fiable: la malla no cierra "
                        f"({stats.boundary_edges} aristas de frontera); es la suma "
                        "con signo de la teselada"
                    )
            else:
                out["area_note"] = "area/volumen omitidos: referencias fuera del pool"
        elif HAVE_NUMPY:
            out["area_note"] = "area/volumen omitidos: la pieza no tiene triangulos (pool solo vertices)"
        else:
            out["area_note"] = "area/volumen omitidos: numpy no disponible"
        return out

    ra, rb = one(a), one(b)
    if ra["status"] != "ok" or rb["status"] != "ok":
        reasons = "; ".join(
            f"{side}: {r['reason']}"
            for side, r in (("A", ra), ("B", rb))
            if r.get("reason")
        )
        return {"status": "reason", "reason": "seccion omitida: " + reasons}
    out = {"status": "ok", "a": ra, "b": rb, "diff": {}}
    for key in ("vertex_count", "triangle_count", "area", "signed_volume", "mesh_closed"):
        if key in ra and key in rb:
            out["diff"][key] = {"a": ra[key], "b": rb[key], "changed": ra[key] != rb[key]}
    method = "scipy.spatial.cKDTree" if HAVE_SCIPY else "fuerza bruta numpy (scipy no disponible)"
    if not HAVE_NUMPY:
        out["distance_note"] = "distancia omitida: numpy no disponible"
    elif "_pts" not in ra or "_pts" not in rb:
        out["distance_note"] = (
            "distancia omitida: se necesita malla con triangulos en ambas piezas"
        )
    else:
        out["distance_method"] = method
        out["distance"] = {}
        for name, x, y in (("a_to_b", ra["_pts"], rb["_pts"]), ("b_to_a", rb["_pts"], ra["_pts"])):
            dmax, dmean = _nearest_stats(_sample(x), _sample(y), HAVE_SCIPY)
            out["distance"][name] = {"max": round(dmax, 6), "mean": round(dmean, 6)}
    for side in ("a", "b"):
        out[side].pop("_pts", None)
    return out


def build_report(a: Path, b: Path) -> dict:
    return {
        "schema_version": "catpart-diff-prototype-v0",
        "a": str(a),
        "b": str(b),
        "file": section_file(a, b),
        "containers": section_containers(a, b),
        "geometry": section_geometry(a, b),
    }


def print_report(rep: dict) -> None:
    fa, fb = rep["file"]["a"], rep["file"]["b"]
    print("== 1. archivo ==")
    if fa["status"] != "ok" or fb["status"] != "ok":
        reasons = "; ".join(
            f"{side}: {r['reason']}"
            for side, r in (("A", fa), ("B", fb))
            if r.get("reason")
        )
        print(f"  OMITIDO - {reasons}")
    else:
        for key, label in (
            ("size", "tamano"),
            ("sha256", "sha256"),
            ("detected_version", "version"),
            ("kind", "kind"),
            ("document_name", "document_name"),
        ):
            mark = "  " if fa[key] == fb[key] else "->"
            print(f"  {mark} {label}: A={fa[key]!r}  B={fb[key]!r}")
    print("== 2. contenedores ==")
    cont = rep["containers"]
    if cont["status"] != "ok":
        print(f"  OMITIDO - {cont['reason']}")
    else:
        print(f"  registros: A={cont['count_a']}  B={cont['count_b']}")
        print(f"  agregados: {cont['added'] or '(ninguno)'}")
        print(f"  quitados : {cont['removed'] or '(ninguno)'}")
        if cont["changed"]:
            for name, fields in cont["changed"].items():
                print(f"  cambiado : {name}: {fields}")
        else:
            print("  cambiados: (ninguno)")
    print("== 3. geometria (malla L2 = teselacion guardada, no B-Rep) ==")
    geo = rep["geometry"]
    if geo["status"] != "ok":
        print(f"  OMITIDO - {geo['reason']}")
    else:
        for side in ("a", "b"):
            s = geo[side]
            print(f"  [{side.upper()}] vertices={s['vertex_count']} triangulos={s['triangle_count']}")
            for key in ("bbox_min", "bbox_max", "area", "signed_volume"):
                if key in s:
                    print(f"        {key}={s[key]}")
            for key in ("bbox_note", "area_note", "volume_note"):
                if s.get(key):
                    print(f"        NOTA: {s[key]}")
        d = geo.get("diff", {})
        if d:
            for key, val in d.items():
                print(f"  {'->' if val['changed'] else '  '} {key}: A={val['a']}  B={val['b']}")
        if geo.get("distance"):
            print(f"  distancia aproximada ({geo['distance_method']}, muestra<= {SAMPLE_CAP}):")
            print(f"    A->B: max={geo['distance']['a_to_b']['max']}  media={geo['distance']['a_to_b']['mean']}")
            print(f"    B->A: max={geo['distance']['b_to_a']['max']}  media={geo['distance']['b_to_a']['mean']}")
        if geo.get("distance_note"):
            print(f"  NOTA: {geo['distance_note']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="catpart_diff",
        description="Diff por secciones entre dos archivos CATIA V5 (prototipo D1).",
    )
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--json", action="store_true", help="reporte JSON en vez de texto")
    args = parser.parse_args(argv)
    rep = build_report(args.a, args.b)
    if args.json:
        json.dump(rep, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    else:
        print(f"A={args.a}\nB={args.b}")
        print_report(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
