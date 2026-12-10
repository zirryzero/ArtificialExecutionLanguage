# AXL — Artificial Execution Language

[English](README.md) · [Español](README.es.md)

**Created and founded by [zirryzero](https://github.com/zirryzero) · 2026**

> Lenguaje de programación y motor de ejecución AI-first para microtareas de agentes.

AXL es un proyecto de investigación de código abierto diseñado para reducir el coste total de generar, ejecutar, inspeccionar y reparar programas mediante agentes de IA. Los agentes suelen crear scripts temporales de Python al resolver tareas mayores; un fallo puede exigir otra llamada a herramientas, más contexto y una edición o reescritura del archivo. AXL investiga un flujo diferente: generación compacta, representación semántica tipada, diagnósticos precisos y reparación semántica directa.

La legibilidad humana es secundaria. La meta no es la oscuridad ni el texto más corto a cualquier precio, sino menos tokens, menos reintentos innecesarios y menos cómputo repetido con igual corrección. Los programas AXL se ejecutan sin un modelo de IA. El intérprete actual está implementado en Rust; la compilación nativa de programas AXL es trabajo futuro.

## Estado del proyecto

**0.1.0 — prototipo experimental de investigación.** Los cinco frontends, la IR tipada, el verificador independiente, el intérprete determinista y el CLI están disponibles en main. Están disponibles la edición semántica experimental por sesión, los parches estructurales, el agente compacto, la caché de llamadas puras y un pipeline nativo separado de datos. La persistencia en disco, los tipos JSON y colecciones de primera clase en la IR, las primitivas de archivos/CSV y la integración MCP siguen previstas. El corpus de investigación no demuestra superioridad en modelos reales.

Consulta [microtareas nativas de datos](docs/es/data-microtasks-alpha.md) y [motores experimentales](docs/es/README.md#motores-experimentales-y-biblioteca-de-datos).

## Inicio rápido

Instala Rust estable con Cargo (compatible con la edición 2024) y ejecuta:

~~~sh
git clone https://github.com/zirryzero/ArtificialExecutionLanguage.git
cd ArtificialExecutionLanguage
cargo build --locked --release --bin axl
cargo run --locked --bin axl -- --version
cargo run --locked --bin axl -- run --surface exp05@1 examples/exp05_factorial.axl
~~~

El ejemplo imprime `120`.

~~~text
fact(n)=n<=1?1:n*fact(n-1)
print(fact(5))
~~~

Cinco representaciones intercambiables comparten la misma semántica:

| Superficie | Propósito |
|---|---|
| `infija@1` | Firmas explícitas |
| `exp04@1` | Inferencia monomórfica de firmas |
| `exp05@1` | Infija compacta, ternario, enlace y secuencia |
| `exp07@1` | Prefija de aridad fija |
| `arbol@1` | Árbol explícito de expresiones S |

## Flujo actual y objetivo

Actual: fuente → frontend → IR tipada → verificación independiente → intérprete.

Agente experimental: fuente compacta → motor de nodos con revisiones → reparación localizada → ejecución verificada → reutilización acotada de llamadas puras. Usa `axl-agent` para estas operaciones. `axl-data` ofrece pipelines de datos acotados y separados. Los datos de primera clase en la IR y una ejecución incremental más amplia siguen siendo trabajo futuro.

## Evidencia

La fase 2C informa 47 pruebas automatizadas en Rust, 43 programas de referencia con IR canónica idéntica y 214 vectores por superficie (1.070 invocaciones en cinco superficies). Las otras 11 tareas exploratorias no son ejecutables con core@1. Los conteos estáticos de tokens y la ejecución de referencias son distintos de las mediciones reales de generación, reparación y latencia de modelos.

[Informe de fase 2C](docs/phase-2c-report.md) · [Artefacto de verificación](benchmarks/phase2c/axl_5surface_cli_verification.json)

## Documentación

- [Índice de documentación](docs/es/README.md)
- [Inicio rápido y referencia del lenguaje](docs/es/guide.md)
- [Arquitectura y visión de microtareas](docs/es/architecture.md)
- [Investigación y benchmarks](docs/es/research.md)
- [Hoja de ruta y contribuciones](docs/es/roadmap.md)

## Desarrollo

~~~sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo test --locked --release
~~~

Usa pull requests y conserva el verificador independiente y las pruebas de conformidad existentes. Consulta las pautas de contribución antes de proponer cambios de lenguaje o runtime.

## Autoría y licencia

AXL fue concebido y fundado por [zirryzero](https://github.com/zirryzero) en 2026. Se reconocen las aportaciones de sus colaboradores.

Copyright (c) 2026 zirryzero and AXL contributors. [MIT License](LICENSE).
