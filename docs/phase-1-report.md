# Fase 1 — informe de entrega del núcleo semántico

**Resultado.** AXL ejecuta programas construidos en Rust mediante una biblioteca pública. El ejemplo que construye `twice(21)` produjo `42` y LF. El núcleo está listo para revisión arquitectónica. La fase 2 queda pendiente de aprobación.

## Implementación y archivos

| Componente | Archivos | Responsabilidad |
|---|---|---|
| API e IR | `src/lib.rs`, `src/ir.rs` | Valores y tipos, IDs calificados, arenas de expresiones, funciones y constructor de programas. |
| Frontera de ejecución | `src/verify.rs` | Validación estructural y de tipos, resolución de alcance y llamadas, propiedad privada del módulo verificado. |
| Intérprete | `src/runtime.rs` | Marcos y continuaciones explícitos, orden de efectos, aritmética comprobada, invocación con argumentos y cuotas. |
| Intercambio | `src/canonical.rs`, `src/diagnostic.rs`, `docs/diagnostic-v1.schema.json` | Proyección canónica, errores estructurados y procedencia UTF-8. |
| Conformidad | `docs/conformance.md`, `tests/common/mod.rs`, `tests/execution.rs`, `tests/verification.rs`, doctests y oráculo unitario en la biblioteca | Vectores definidos antes de implementar, pruebas de límites y comparación con aritmética de 128 bits. |
| Uso y validación | `examples/semantic.rs`, `Cargo.toml`, `Cargo.lock`, `.github/workflows/core.yml` | Ejemplo ejecutable, dependencia JSON fijada, matriz de CI. |
| Investigación | `benchmarks/implicit-entry.mjs`, `benchmarks/implicit-entry.json`, `benchmarks/README.md` | Ensayo adicional reproducible, aislado del resultado de fase 0. |
| Documentación | `README.md`, `AGENTS.md`, `docs/spec.md`, `docs/decisions.md`, este informe | Contratos vigentes, decisiones y criterios de revisión. |

Se retiraron `src/ast.rs` (borrador de sentencias) y `src/main.rs` (binario «Hello, world!»). El artefacto principal es la biblioteca. El ejemplo se ejecuta con Cargo desde la raíz que contiene `Cargo.toml`.

## Decisiones y correcciones de especificación

1. El verificador recibe un árbol de ocurrencias en arena plana. Recorre todos los hijos, valida ámbito, firmas y tipos antes de sellar el programa. La máquina solo ofrece ejecución sobre `VerifiedModule`. Dos pruebas de compilación ejercitan esta frontera desde el punto de vista de un consumidor externo.
2. Se conserva el contrato de retorno por expresión de ADR 007. La IR almacena `i64`, por lo que el error de convertir un literal textual fuera de rango queda en la futura frontera de construcción desde texto. La aritmética de ejecución incluye `MIN % −1 = 0` y una trampa distinta para `MIN / −1`.
3. Se unificaron la propuesta `phase:type` y el viejo esquema del CLI en un esquema v1 con `phase:verify` para la comprobación de IR. El mensaje admite traducciones. Código, sujeto, tipos y detalles son los campos de decisión automática.
4. El llamador externo suministra valores ya evaluados. Abrir su marco respeta profundidad y carece de cargo sintético por llamada. Una firma externa incorrecta produce fallo de anfitrión antes de evaluar un nodo.
5. La IR canónica conserva IDs nominales y orden semántico. El volcado enumera ocurrencias en preorden independientemente de la arena original. `serde_json` es la única dependencia directa, con serialización segura para nombres y cadenas arbitrarias dentro del dominio de cada tipo. [ADR 011–013](decisions.md)

## Evidencia de validación

**Ejecutada localmente en Windows x86-64 MSVC**, Rust y Cargo 1.100.1, Node v22.20.0. Tras descargar los paquetes del lockfile se pudo ejecutar el ejemplo en modo offline.

| Comando | Resultado local |
|---|---|
| `cargo check --locked` | Biblioteca compilada. |
| `cargo fmt --check` | Código de salida 0. |
| `cargo clippy --all-targets -- -D warnings` | Código 0, cero advertencias de Clippy. |
| `cargo test` | 26 pruebas aprobadas, cero fallos. |
| `cargo test --release` | Las mismas 26 pruebas aprobadas, cero fallos. |
| `cargo run --offline --locked --example semantic` | Salida `42` y LF, código 0. |
| `node benchmarks/measure.mjs --verify` | Se reprodujeron las 126 observaciones originales. |
| `node benchmarks/implicit-entry.mjs` y luego `--verify` | 124 tokens con cabecera, 100 sin ella, seis pares medidos con `o200k_base`. |

Cada perfil ejecutó una prueba unitaria con 405 combinaciones de operandos y operadores, 11 pruebas de ejecución, 11 del verificador y 3 doctests (incluidos los dos de compilación negativa). Los casos profundos ejercitaron 30 000 negaciones anidadas y 20 000 llamadas recursivas por debajo del marco inicial. Se probaron conservación de salida ante trampas, atomicidad de línea por cuota, tipos de argumentos externos, entradas malformadas, numeración canónica y equivalencia de observaciones repetidas.

La matriz de GitHub Actions está configurada para Windows y Linux, y comprueba el corpus en Linux. **La CI remota y una ejecución local Linux están pendientes**. Los números de esta tabla corresponden exclusivamente al host local.

## Seguridad, límites y riesgos pendientes

- La biblioteca prohíbe Rust `unsafe`. Los nodos contienen índices y las llamadas usan pilas explícitas. El verificador descarta aristas fuera de rango, ciclos, múltiples padres, nodos huérfanos y referencias fuera de alcance. El intérprete aprovecha estas invariantes para leer operandos y marcos.
- El combustible acota entradas a nodos. No representa tiempo de CPU ni limita toda la memoria del proceso. El llamador controla el tamaño inicial del módulo, los valores anfitriones y las cuotas que elige. Un futuro importador de IR o texto tendrá que imponer límites de entrada antes de asignar memoria.
- La exportación canónica materializa el documento completo en memoria. Los consumidores que usen números de doble precisión deben cuidar los enteros de 64 bits. Las posiciones de arena sirven únicamente para la revisión que emitió el diagnóstico.
- Un dispositivo anfitrión puede aceptar parte de una escritura y luego fallar. `H_WRITE` distingue ese fallo del resultado de ejecución. La garantía de línea atómica se aplica a la traza de la máquina.
- La verificación es de módulo completo y reporta un error por invocación. La conservación de IDs ante un cambio de nombre, la verificación incremental y la equivalencia entre frontends requieren trabajo posterior.
- Quedan sin medir latencia de generación, reintentos, tasa de compilación de generaciones, rendimiento nativo y coste por solución. La reducción de 24 tokens corresponde solo al texto fijo de referencia.

## Hipótesis de investigación independientes

| Hipótesis | Experimento posterior |
|---|---|
| Entrada implícita | Repetir la ablación medida en tareas reservadas y comparar aceptación y contexto total; el frontend podría sintetizar la función de entrada. |
| Parámetros posicionales anónimos | Comparar nombres y posiciones en funciones de la misma aridad. Medir fallos tras insertar o permutar un parámetro. |
| Inferencia automática | Omitir anotaciones en superficie y reconstruirlas antes de verificar. Medir ahorro neto e intentos por ambigüedad. |
| Identidades persistentes independientes del nombre | Aplicar renombrados e inserciones y medir estabilidad de referencias y tokens de parche frente al esquema nominal actual. |
| Primitivas semánticas de alto nivel | Comparar una primitiva candidata con su expansión, fijando efectos, tipos y modelo de combustible. |
| Representación específica por modelo | Contrastar tokenizadores y modelos de familias distintas sobre tareas pareadas y coste por solución correcta. |
| Edición incremental | Reparar un cuerpo con un subconjunto de firmas, medir contexto y validar el resultado contra reverificación completa. |

## Requisitos previos para fase 2

Revisar y aprobar el contrato v1 de ejecución, errores y serialización; corroborar el resultado en Linux; acordar límites de entrada para un frontend; y fijar vectores de traducción a la misma IR para programas equivalentes. La elección de la sintaxis definitiva corresponde al experimento posterior de generación y edición. [Plan de evaluación](plan.md)
