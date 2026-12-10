# AXL

- Lee `docs/spec.md`, `docs/grammar.ebnf` y `docs/decisions.md` antes de modificar la semántica.
- Flujo del núcleo: lexer → parser → AST → análisis de tipos e IR → intérprete.
- Normaliza las variantes superficiales en el frontend. Mantén las decisiones de ejecución en la IR y el intérprete.
- Conserva los códigos de diagnóstico y la identidad de entidades cuando cambie la superficie. Actualiza la especificación y las pruebas cuando cambie un contrato.
- Verifica con `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` y `cargo test`.
- Las comparaciones experimentales distinguen corpus fijo y generaciones reales. Registra el tokenizador, la configuración y las entradas. Si una métrica no se ha medido, usa `null`.
