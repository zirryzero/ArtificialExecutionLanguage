# AXL

- Revisa `docs/spec.md`, `docs/conformance.md` y `docs/decisions.md` antes de modificar contratos. Los cambios de semántica o de serialización requieren vectores que distingan la versión anterior.
- La biblioteca acepta IR tipada construida en Rust. El verificador consume el programa completo y es el único constructor de `VerifiedModule`. El intérprete recibe únicamente el módulo verificado.
- Mantén el recorrido de IR, su destrucción y la pila de ejecución independientes de la profundidad de la pila nativa. Cuenta combustible al entrar en cada nodo realmente evaluado.
- Conserva la identidad nominal de funciones y enlaces, el orden de hijos y la independencia de la procedencia. Las claves temporales de la arena son locales a una revisión.
- Verifica con `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test` y `cargo test --release`.
- Conserva el corpus, los resultados de fase 0 y las cinco gramáticas. Los ensayos de tokenización se guardan por separado de las mediciones de generación.
- Mantén los frontends en el crate `axl-frontend`. Ejecuta las pruebas del workspace con el lockfile y contrasta el protocolo de invocación con los vectores antes de modificarlo. [Contrato del benchmark](docs/benchmark-invocation.md)
