# Oráculo de fidelidad nivel F sobre corpus (r11) — corrida cortada por presupuesto de turno

Fecha: 2026-11-29. Rama: `fleet/t3-fidelity-oracle-corpus-r11` (base `b627204` de
`origin/fleet/t3-fidelity-oracle`, verificada con `git log -1 --oneline`).

## Objetivo

Correr `scripts/triage/fidelity_level_f.py` (commit `b627204`, el oráculo de nivel F
del audit-honesty §2.1) sobre el corpus en su modo por defecto `F_x` (sin
referencia): la corrida corpus-wide que su autor no pudo hacer por falta de corpus
en su máquina. Presupuesto de turno: time-box de 45 min del despacho, con corte
pedido a las 18:25, estirado hasta las 18:41 (el oráculo escribe todo al final;
ver paso 6) y sin rebasar el límite de las 18:50; la corrida completa no cupo.

## Comandos ejecutados (todos verificados en esta sesión)

1. **Entorno** (dentro del worktree):

       python -m venv .venv && .venv/bin/pip install -q -e .
       .venv/bin/python -c "import catpart; print(catpart.__file__)"
       # -> src/catpart/__init__.py

   Nota: `pip install -e . --no-build-isolation` falla en un venv Python 3.12+
   (sin `setuptools` preinstalado); el install aislado normal sí funcionó. El
   paquete no declara dependencias runtime.

2. **CLI**. La rama NO trae nota de evidencia con el comando corpus-wide:
   `grep -rln fidelity_level_f docs/evidence/` devuelve 0 resultados (el docstring
   dice "reproduction commands live in the evidence note", pero esa nota todavía
   no existe). La CLI se derivó del `--help`:

       --corpus-manifest CORPUS_MANIFEST   # manifests/corpus-manifest.csv (del repo)
       --corpus-root CORPUS_ROOT           # /home/alan/dev/catpart-corpus (en gallifrey)
       [--split SPLIT] [--limit LIMIT]     # filtro de split y humo
       [--max-samples N]                   # stride de Hausdorff SOLO de F_ext
       [--max-exact-samples N]             # presupuesto de muestras exactas de F_x (default 2,000,000)
       [--jsonl JSONL]                     # una fila por pieza

3. **Manifiesto**: `manifests/corpus-manifest.csv` del repo tiene 1,824 filas de
   datos; 1,442 con `kind == "part"` (los `--limit`/`--split` del oráculo filtran
   solo `kind == "part"`). La columna `local_path` se une directa contra
   `--corpus-root` (`_corpus_file_path`, con fallback sin el prefijo `corpus/`);
   el corpus root tiene `corpus/` y `heldout-v2/`.

4. **Humo de 3 piezas** (rutas + cronómetro):

       time .venv/bin/python -B scripts/triage/fidelity_level_f.py \
         --corpus-manifest manifests/corpus-manifest.csv \
         --corpus-root /home/alan/dev/catpart-corpus \
         --limit 3 \
         --jsonl /home/alan/.local/state/catpart-parser/fx-r11-smoke3.jsonl
       # (rutas locales: corpus y artefacto fx-r11 en gallifrey)

   * Las 3 rutas resolvieron bajo `/home/alan/dev/catpart-corpus` (en gallifrey;
     ninguna cayó al
     fallback sin prefijo).
   * Muro total: **0.34 s** (0.2 s la pieza medible; las otras dos,
     `no-exact-surfaces`, 0.0 s cada una).
   * Resumen stdout (cifras propias del humo):

         {"parts": 3,
          "outcomes": {"measured": 1, "no-exact-surfaces": 2},
          "f_ext": {"pairs": 0, "valid": 0, "invalid_oracle": 0},
          "f_x": {"parts": 3, "parts_with_exact_surfaces": 0, "measured": 1,
                  "p95_exact_to_mesh_mm": {"median": 0.009563552844596824,
                                           "p10": .../p90: igual, "max": ...}}}

   * Pieza medible `SP02_ALPHA5_SEPA2_RETENUE_ROULEMENT` (dev,
     `povdoigt/SP-02`): census `e5_decoded 2 / e5_evaluable 2 / e5_tessellated 0`,
     `grid_points 36`, 414 muestras exactas (stride 1), p95 exacto→malla
     **0.00956 mm**, máx 0.01613 mm; malla 1,092 triángulos, cerrada, 1
     componente; quality `status "inferred"`, `dup_pin_loops 46`. Como
     `e5_tessellated == 0`, la malla viene de la ruta de display: esta distancia
     es el cruce independiente verdadero (la lectura del prototipo del audit).

5. **Presupuestos elegidos**:

   * `--max-samples` no se pasó: sin `--pairs-json`, F_ext corre 0 pares (el humo
     lo confirma: `f_ext.pairs 0`), y ese stride solo aplica al Hausdorff de F_ext.
     El presupuesto relevante en F_x es `--max-exact-samples`, dejado en su
     default comprometido **2,000,000** (una brecha produce el outcome nombrado
     `exact-samples-capped`, nunca adelgazamiento silencioso).
   * Stride registrado en las filas del humo: **1** (n=414, total_samples=414).
   * Estimación de corrida completa: con el humo (0.11 s/pieza promedio) sería
     ~2.7 min para 1,442 piezas, pero solo hay 1 pieza con superficies exactas en
     la muestra; las piezas pesadas pueden pedir hasta 2M de muestras exactas
     c/u. **No hay estimación verificada de la corrida completa**: la corrida real
     no terminó en 30 min y se cortó sin filas.

6. **Corrida corpus-wide** (comando exacto):

       nohup nice -n 5 .venv/bin/python -B scripts/triage/fidelity_level_f.py \
         --corpus-manifest manifests/corpus-manifest.csv \
         --corpus-root /home/alan/dev/catpart-corpus \
         --jsonl /home/alan/.local/state/catpart-parser/fx-r11-full.jsonl \
         > /home/alan/.local/state/catpart-parser/fx-r11-summary.json \
         2> /home/alan/.local/state/catpart-parser/fx-r11-stderr.log
       # (rutas locales: corpus y artefactos fx-r11-* en gallifrey)

   * Lanzada 18:10 CST con `nice -n 5`, en background y esperada en primer plano.
   * Un primer lanzamiento (18:08) murió con una interrupción del orquestador;
     el segundo sobrevivió una interrupción más.
   * El script acumula todas las filas en memoria y escribe el JSONL **al final**:
     mientras corre no hay nada en disco. Por eso el corte pedido a las 18:25 se
     estiró hasta **18:41 CST** (cortar antes o después produce el mismo cero de
     filas) y se ejecutó `pkill` antes de la hora límite de 18:50.
   * **Resultado del intento: 0 filas en disco.** `fx-r11-full.jsonl` no llegó a
     crearse; `summary` quedó en 0 bytes; `stderr` vacío (sin errores de proceso).
     No se reportan totales: no hay.

## Tablas pedidas por el despacho (NO DISPONIBLES)

Distribución del nivel F por split, cruce E5-exacto contra malla (piezas con
superficie exacta `a5 03 34` / `0x00e7`), conteo de `invalid-oracle` y peores
casos: requieren la corrida corpus-wide, que se cortó sin filas. Lo único medido
es el humo de 3 piezas de arriba. Los cuatro campos necesarios ya salen de la
infraestructura verificada: `split` por fila del JSONL (agregación propia, el
stdout no separa por split), `surface_census.a5_decoded + e5_decoded` por fila,
outcome `invalid-oracle` del resumen `f_ext` (solo producido por el gate de F_ext
con pares de referencia — en modo F_x sin `--pairs-json` es 0 **por construcción,
no empíricamente**), y `f_x.exact_to_mesh.p95_mm` máximo por pieza para los peores
casos.

## Cotejo con audit-honesty §2.1 (qué cifra es de quién)

| Cifra | Fuente |
|---|---|
| Humo: 3 piezas, 1 `measured`, 2 `no-exact-surfaces`, p95 mediana 0.00956 mm (n=1 pieza), `f_ext.pairs 0` | **propia** (esta sesión) |
| Humo: pieza con 2 superficies E5 decodificadas, 0 teseladas; cruce exacto→malla p95 0.00956 mm | **propia** (esta sesión) |
| Nivel F en tres familias (F_ext / F_int / F_x) y publicación como distribución (mediana, p10, nº con oráculo) | audit-honesty §2.1 |
| Gate de validez del par: < 50 % de triángulos emparejados + bbox fuera → `invalid-oracle` (caso Dodge, extensión 10.16×) | audit-honesty §2.1 y docstring del oráculo |
| Prototipo F_x previo: cilindros p95 0.0015 mm en `Board~U5Q5` | audit-honesty §2.1 (census-1128) |
| Falsos negativos del método µm (26.9 % audi / 22.9 % ducati) corregidos por snap 2e-3 mm | docstring del oráculo (remite a §1.3 / fase 4) |

La corrección del §2.1 (faltante neto 0.02 % Audi / 0.00 % Ducati re-medido sobre
el decodificador actual; cifra verificada en `docs/evidence/audit-honesty.md:103`)
es de esa nota, no de esta sesión: esta sesión no midió pares con referencia.

## Estado al cierre

* Rama `fleet/t3-fidelity-oracle-corpus-r11`, base `b627204`; esta nota es el
  único cambio commiteado (nada bajo `fitness/`, nada en `main` ni en la rama
  del oráculo).
* Pendiente: re-lanzar la corrida completa sin límite de turno (comando del paso
  6, salidas a `docs/evidence/data/`); opción recomendada: vuelco incremental del
  JSONL (flush por fila) en `run_corpus` para que un corte futuro deje parcial
  real. Con el JSONL en mano, las tablas del §anterior se agregan en minutos.
