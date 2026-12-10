# Ejecución incremental — Fase 4E alfa

[English](../en/incremental-alpha.md) · [Parches estructurales](structural-patches-alpha.md)

El agente exp15@3-alpha añade ejecución incremental opcional mediante memoización de llamadas exitosas a funciones transitivamente puras. La reutilización opera por función, no por cualquier nodo arbitrario.

## Comandos

Inicia el agente:

~~~sh
cargo run --locked --bin axl-agent -- examples/incremental.axl
~~~

~~~text
ri
ri
f f
i 1
p 0 3 4
ri
u 1
ri
c
q
~~~

El programa imprime inicialmente 51. Editar el multiplicador de f cambia el resultado a 71. La reversión restaura 51. La función independiente h puede permanecer en caché durante ambos cambios. El comando r continúa ejecutando sin memoización; ri incluye estadísticas de caché en su observación JSON. c limpia la caché sin modificar la revisión. f e i inspeccionan la raíz y sus hijos; no supongas que los IDs del ejemplo sirven para otro programa.

## Garantías y alcance

- Argumentos tipados exactos (int, bool, unit) e identidad de función direccionan las entradas. No se cachean argumentos/resultados de cadena ni firmas superiores a 128 argumentos.
- Print vuelve inelegible a la función y sus llamadores transitivos, incluso en ramas no ejecutadas. Los argumentos se evalúan normalmente antes de reutilizar una llamada.
- Solo se guardan llamadas exitosas completadas. Una subllamada pura exitosa puede conservarse aunque la llamada exterior falle después.
- Se comparan cuerpos canónicos exactos durante ediciones confirmadas y reversión. Se invalidan funciones modificadas y llamadores transitivos; se mantienen llamadas independientes intactas. No se depende de supuestos de ausencia de colisiones hash.
- Las llamadas cacheadas conservan combustible lógico y máxima profundidad relativa. Si algún presupuesto es insuficiente, se ejecutan normalmente para preservar el diagnóstico y la salida previa. No se reproduce salida desde caché.
- Cada sesión conserva hasta 256 entradas, con expulsión ordenada determinista y no LRU. No hay persistencia entre sesiones o en disco.
- La verificación independiente completa sigue siendo obligatoria. Se reconstruyen metadatos de todo el módulo. No hay verificación incremental, primitivas nuevas ni backend nativo de AXL.

Métricas: hits/misses cuentan búsquedas de funciones elegibles; evaluated_nodes cuenta entradas de nodos realmente ejecutadas; reused_nodes cuenta entradas lógicas evitadas. Su suma equivale al fuel_used lógico intacto. Entries indica ocupación. Son contadores de trabajo, no tiempo transcurrido ni ahorro de tokens de modelos. La caché puede añadir sobrecoste a funciones pequeñas; la latencia debe medirse por separado.

La suite compara resultados completos e incrementales, diagnósticos de recursos, recursión, efectos, argumentos, invalidación tras ediciones escalares/estructurales, reversión y almacenamiento acotado. CI debe pasar antes de integrar.
