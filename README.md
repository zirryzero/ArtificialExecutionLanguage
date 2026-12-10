# AXL — Artificial Execution Language

AXL estudia el coste total de generar, verificar y modificar programas mediante agentes de IA. **La fase 1 entrega una biblioteca Rust para construir y ejecutar programas a partir de IR tipada.** El contrato observable incluye el valor devuelto, la salida UTF-8 y cualquier trampa. El intérprete funciona localmente y el programa puede ejecutarse sin un modelo.

## Ejecutar el ejemplo

~~~sh
cargo run --locked --example semantic
~~~

El ejemplo construye las funciones `twice` y `main`, verifica el módulo y escribe `42` seguido de LF. Se pueden invocar otras funciones por ID con argumentos posicionales y un perfil de ejecución propio. [Ejemplo completo](examples/semantic.rs) · [API de la biblioteca](src/lib.rs)

| Operación | Contrato |
|---|---|
| `Function::push` | Añade un nodo con tipo y actualiza la raíz del cuerpo. |
| `verify(Program)` | Resuelve funciones y enlaces, comprueba estructura, alcance y tipos, y sella el módulo. |
| `VerifiedModule::run` / `invoke` | Ejecuta con marcos y continuaciones explícitos. Devuelve resultado, salida, combustible consumido, perfil y versión semántica. |
| `canonical_json` | Emite IR versión 1 con orden estable, independiente de la disposición de la arena. |
| `Diagnostic::to_json` | Devuelve un diagnóstico estructurado con código, categoría, fase, sujeto, procedencia y tipos. |

## Validación

~~~sh
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
cargo test --release
~~~

La suite local incluye oráculos aritméticos, programas malformados, efectos bajo cuotas, recursión profunda y pruebas de compilación que ejercitan el límite de ejecución. [Informe de fase 1](docs/phase-1-report.md) · [Especificación](docs/spec.md) · [Vectores](docs/conformance.md) · [Decisiones](docs/decisions.md)

## Investigación de superficies

Las cinco candidatas continúan en evaluación. Sus gramáticas, corpus, investigación y 126 observaciones originales están disponibles para reproducir el ensayo. El experimento separado de entrada implícita reduce de 124 a 100 tokens los seis programas infijos con `o200k_base`. La entrada semántica de esta versión sigue siendo `main():unit`. [Laboratorio](benchmarks/README.md) · [Candidatas](docs/candidates.md) · [EBNF](docs/grammar.ebnf) · [Fuentes](docs/research.md) · [Plan experimental](docs/plan.md)

Los frontends textuales, la CLI de lenguaje y la compilación nativa son trabajo futuro. La revisión del núcleo precede a la fase 2.
