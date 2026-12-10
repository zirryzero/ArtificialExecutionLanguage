# AXL — Artificial Execution Language

**Fase 0 · investigación y arquitectura en revisión.** AXL estudia cuánto cuesta a un agente producir, corregir y modificar un programa verificable. La propuesta combina funciones con firmas explícitas, inferencia local, una IR tipada e identidades que sobreviven al cambio de notación. La ejecución prevista es determinista y autónoma.

## Material de revisión

| Pregunta | Documento |
|---|---|
| ¿Qué aporta cada antecedente y qué conviene trasladar a AXL? | [Investigación y fuentes primarias](docs/research.md) |
| ¿Qué significa exactamente un programa y dónde se valida? | [Especificación técnica](docs/spec.md) |
| ¿Cómo se expresa el mismo programa de cinco maneras? | [Candidatas y ejemplo de edición](docs/candidates.md) · [EBNF por superficie](docs/grammar.ebnf) |
| ¿Cuáles son los resultados medidos y cómo se reproducen? | [Laboratorio](benchmarks/README.md) · [Fuentes del corpus](benchmarks/corpus.json) · [Resultados por observación](benchmarks/results.json) |
| ¿Qué se propone aprobar y con qué evidencia? | [Registro de decisiones](docs/decisions.md) · [Plan, riesgos y criterios de éxito](docs/plan.md) |

En los seis programas de referencia, infija y posfija suman 124 tokens cada una con `o200k_base`. Rust suma 146 y Python 100. La comparación varía con el vocabulario y aún queda por medir cuánto contexto y cuántos intentos necesita cada modelo para llegar a una solución correcta.

## Estado del repositorio

El artefacto ejecutable de esta fase es el medidor de tokens basado en Node. `src/main.rs` es el esqueleto inicial de Cargo. `src/ast.rs` y `src/diagnostic.rs` son borradores previos, desconectados del binario. La especificación de fase 0 es la referencia para revisar esos borradores.

Quedan pendientes el frontend, la IR verificable, el intérprete, las pruebas de lenguaje, los ejemplos ejecutables y los comandos `axl check`, `axl ir` y `axl run`. El siguiente hito comienza con los vectores de conformidad del núcleo. La decisión de implementar una superficie de referencia es independiente de la selección experimental de la sintaxis.
