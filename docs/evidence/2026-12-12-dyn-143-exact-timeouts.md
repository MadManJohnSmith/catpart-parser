# dyn-143: perfiles de las cinco piezas `error,timeout` de dyn-125

Perfil de seguimiento de las cinco filas `error,timeout` de
[`dyn-125-dev-parts.csv`](data/dyn-125-dev-parts.csv), ejecutado en la Build VM
el 2026-12-12. Las etapas y funciones medidas, junto con el censo histórico de
triángulos utilizado por pieza, están en
[`dyn-143-exact-timeouts.csv`](data/dyn-143-exact-timeouts.csv). El script
reproducible es
[`profile_dyn143_exact_timeouts.py`](../../scripts/triage/profile_dyn143_exact_timeouts.py).

## Método

El script selecciona las cinco filas `status=error, primary_cause=timeout` de
dyn-125 y llama al perfilador existente
[`profile_emitter_timeouts.py`](../../scripts/triage/profile_emitter_timeouts.py)
una pieza por vez. Cada hijo tuvo un límite de 300 s y el padre 30 s de gracia;
se usó `cProfile` junto con los cronómetros de etapa de dyn-40. La corrida fue
foreground vía `cloud-build run`; la VM tenía el corpus de Dev y el entorno
OCCT disponibles. No se editaron archivos de `src/`.

La columna `triangles` es contexto de censos comprometidos, no una medición
recuperada del hijo: `dyn-131`/dyn-28 para las piezas que tienen ese cruce y,
en su ausencia, `w4-open-rate-files.csv` para las piezas con fila `MESH`.
`41e4f9c9cd83` no tiene fila `MESH` en ese censo y se deja vacío. Son lecturas
históricas de otra ejecución y pueden diferir del estado de esta corrida.

## Resultado

Las cinco ejecuciones instrumentadas alcanzaron el límite de 300 s. Cuatro
agotaron el perfil dentro de `refine-face-groups`; `13bb5c0c4961` agotó todo su
límite dentro de `mesh-export`. Los tiempos de etapa son inclusivos: las
funciones de ajuste quedan contabilizadas dentro de `refine-face-groups` y no
se deben sumar a esa etapa.

| parte (SHA-12) | triángulos históricos | etapa dominante | segundos | función dominante bajo esa etapa | segundos |
|---|---:|---|---:|---|---:|
| `086a4effaab7` | 352,349 | `refine-face-groups` | 225.465 | `refine_face_groups` | 225.465 |
| `13bb5c0c4961` | 270,136 | `mesh-export` | 300.000 | `export_mesh_with_faces` | 300.000 |
| `34aebc45ad63` | 21,816 | `refine-face-groups` | 297.280 | `fit_cylinder_group` | 147.431 |
| `41e4f9c9cd83` | — | `refine-face-groups` | 284.605 | `_levenberg_marquardt_generic` | 141.297 |
| `4d1b6c35efc8` | 30,765 | `refine-face-groups` | 289.493 | `fit_cylinder_group` | 178.451 |

Dyn-125 también tenía tiempo de emisión de ~300 s para las cinco piezas.
El perfil actual confirma la etapa dominante de `13bb` —dyn-131 ya le había
atribuido 279.400 s de `mesh-export`— y mide para las otras cuatro el trabajo
costoso dentro de `refine_face_groups`. Los nombres y duraciones de funciones
subyacentes distinguen dos perfiles de ajuste: ajuste cilíndrico para
`34aebc45ad63` y `4d1b6c35efc8`, y la Jacobiana de Levenberg–Marquardt para
`41e4f9c9cd83`. En `086a4effaab7` también aparecen ajuste de grupos
(`_fit_all_groups`, 71.946 s), cierre (`close_shells`, 58.104 s) y ajuste
cilíndrico (54.934 s); esas duraciones son inclusivas y no forman una suma.

## Límites

El `cProfile` agrega costo de instrumentación: las cuatro piezas que dyn-131
indicó que completaron en wave 5 en 130.9–261.1 s alcanzaron el tope durante
este perfil. Por eso, estos tiempos sirven para localizar trabajo y comparar
las etapas dentro de cada corrida; no son runtimes sin instrumentación ni una
medición que reemplace wave 5. Las funciones del CSV son tiempos inclusivos de
`cProfile`, que también se solapan entre sí. Los conteos de triángulos son
censos anteriores, no los buffers de entrada observados por estos hijos.

**Resumen medido:** 5/5 perfiles llegaron al tope; 4/5 dominaron
`refine-face-groups`, 1/5 `mesh-export`. Sin cambio de código de producción ni
afirmación de mejora.
