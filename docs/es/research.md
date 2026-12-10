# Investigación y benchmarks

[English](../en/research.md) · [Español](../es/research.md) · [Documentación](README.md) · [AXL](../../README.es.md)

## Qué se mide actualmente

El corpus público de fase 1 contiene 54 tareas, de las cuales 43 se ejecutan en core@1 y 11 requieren semántica futura. El experimento histórico de tokenización mide 16 representaciones con nueve implementaciones de tokenizadores (algunas históricas o aproximadas, no modelos propietarios actuales). El artefacto de referencia de fase 2C informa 214 vectores en cada una de cinco superficies, 1.070 invocaciones exitosas y 43 coincidencias de IR canónica. Estos números describen código de referencia y conformidad, no rendimiento de IA.

| Representación | o200k_base | Qwen2.5-Coder |
|---|---:|---:|
| exp05 | 1,316 | 1,376 |
| exp04 | 1,370 | 1,424 |
| exp07 | 1,404 | 1,460 |
| infija | 1,746 | 1,802 |
| Python | 1,795 | 1,861 |
| arbol | 2,134 | 2,185 |
| Rust | 2,231 | 2,474 |

Fuente: totals_executable_v0_1 del resumen de tokenización de fase 1, restringido a 43 tareas soportadas. exp05 usa aproximadamente 26,7% menos tokens de fuente de referencia que Python y 41,0% menos que Rust con o200k_base. Esto excluye instrucciones, envoltorio del prompt, razonamiento, reparaciones y ejecución. Las referencias Python corregidas incluyen división truncada exacta. No extrapoles conteos estáticos a coste o latencia de un agente real.

[Datos de tokenización](../../benchmarks/phase1/tokenization_summary.json) · [Artefacto de cinco superficies](../../benchmarks/phase2c/axl_5surface_cli_verification.json) · [Informe histórico de investigación](../research/phase-1-gemini-report.md)

## Reproducción

Ejecuta la suite Rust desde la raíz. La prueba de proyección usa el CLI real, no una simulación.

~~~sh
cargo test --locked -p axl-frontend --test cli
cargo test --locked --release
cargo build --locked --release --bin axl
~~~

Para el laboratorio Python/Node, usa sus dependencias fijadas y guía de instalación. En Linux, el código generado no confiable requiere aislamiento aprobado con bubblewrap/prlimit. Los Job Objects de Windows por sí solos no están aprobados para ejecución real no confiable. Esta documentación no autoriza ejecuciones reales de modelos ni llamadas de pago.

[Instalación del laboratorio](../../tools/benchmark/README.md) · [Diseño experimental](../../research/generation-benchmark-design.md)

## Siguiente experimento

Comienza con una prueba de instrumentación de modelo local y luego un piloto público exploratorio, antes de tareas privadas confirmatorias. En la revisión base de esta documentación, la preparación de fase 3A está separada de main y no se ha establecido ningún resultado de modelos reales. Congela revisión del modelo, cuantización, guías, corpus, compilador, decodificación, semillas y orden; verifica la configuración real. Cuenta tokens de entrada/salida, razonamiento si se informa por separado (sin duplicarlo), caché, todos los reintentos, llamadas a herramientas, latencia de verificación/ejecución y corrección. Los valores no disponibles permanecen null. Compara contexto frío y repetido solo con caché controlada. Repeticiones deterministas no son muestras independientes.

## Evaluación de microtareas de agentes

Prueba flujos completos, no solo funciones factoriales: transformaciones de datos estructurados, extracción, validación y varias reparaciones. Las operaciones de archivos/JSON/CSV siguen siendo exploratorias hasta implementarse. Incluye regeneración completa, edición localizada y edición por AST en Python, controles Rust cuando corresponda, y generación completa, reemplazo de funciones, parches directos de nodos y ejecución incremental AXL a medida que estén disponibles.

Usa pruebas funcionales independientes y conjuntos confidenciales reservados fuera del repositorio público. Compara tareas y presupuestos equivalentes; incluye documentación, metadatos de parches, recuperación de contexto, intentos fallidos y errores de infraestructura. El resultado principal son tokens totales medidos y tiempo de extremo a extremo por tarea resuelta correctamente, junto con tasas de éxito inicial y final. Publica denominadores, incertidumbre y limitaciones.

[Protocolo de evaluación reservada](../../research/holdout-evaluation-protocol.md) · [Criterios originales de evaluación](../plan.md)
