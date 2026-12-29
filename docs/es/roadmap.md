# Hoja de ruta y contribuciones

[English](../en/roadmap.md) · [Español](../es/roadmap.md) · [Documentación](README.md) · [AXL](../../README.es.md)

## Prioridades

La hoja de ruta incorpora la visión del fundador de microtareas para agentes y reparación directa. Es una priorización propuesta, no un compromiso de lanzamiento. Se conservan informes históricos y umbrales experimentales originales.

| Hito | Estado | Criterio de aceptación |
|---|---|---|
| Núcleo y cinco superficies | Implementado | Semántica determinista verificada y equivalencia |
| [Piloto local de IA](live-pilot.md) | Listo para ejecutar, sin resultados | Generación real, guías comparables, métricas medidas y aislamiento aprobado |
| Representaciones radicales | Propuesto | Comparar exp11–exp16 con controles sin seleccionar solo por bytes |
| Node Engine | Experimental (alpha), sin persistencia en disco | IDs persistentes, parches atómicos con revisión, rechazo obsoleto, sin regresiones |
| Microtask Runtime | Experimental (alpha), parcial | Aislamiento de sesiones, invalidación correcta, reutilización segura de trabajo puro |
| Primitivas nativas | Experimental (alpha), fuera del núcleo | Colecciones tipadas, texto, JSON/CSV y archivos limitados por capacidades |
| Integración con agentes | Propuesto | Protocolo compacto, SDK/API y posible adaptador MCP |
| Benchmarks completos de microtareas | Propuesto | Comparar flujos completos con controles sólidos Python y Rust |
| Compilación nativa | Propuesto | Demostrar beneficio incluyendo coste de compilación y equivalencia semántica |

Ambiciones de investigación: estudiar 50% menos tokens de generación, 90% menos tokens de modificación, 80% menos contexto recuperado y 50% menos latencia total, junto con la conservación completa de identidades no afectadas. Son metas aspiracionales, no resultados medidos, y no sustituyen criterios confirmatorios prerregistrados ni justifican menor corrección.

## Contribuciones

AXL fue concebido y fundado por [zirryzero](https://github.com/zirryzero). Se agradecen contribuciones bajo la licencia MIT del repositorio. Discute cambios importantes de semántica, protocolo o seguridad antes de implementarlos. Usa ramas separadas y pull requests hacia main; conserva la protección de la rama. No integres sin aprobación del propietario.

Para cambios del compilador, documenta semántica y compatibilidad, añade pruebas positivas y negativas, conserva equivalencia canónica entre superficies soportadas y ejecuta estas comprobaciones:

~~~sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo test --locked --release
~~~

Para cambios de investigación, separa datos medidos, simulados, exploratorios y no ejecutados. Fija dependencias y entradas; no modifiques salidas esperadas solo para aprobar pruebas. Mantén conjuntos confidenciales, credenciales y archivos de usuarios fuera de Git. Ejecuta candidatos no confiables solo en el entorno de aislamiento aprobado. Solicita aprobación explícita antes de APIs de pago o experimentos reales.

Para cambios de documentación, actualiza juntas las versiones en inglés y español. Mantén consistentes ejemplos, identificadores, comandos y evidencia numérica. Distingue comportamiento implementado de propuestas futuras. Conserva informes históricos y enlaza la especificación normativa en lugar de modificarla silenciosamente.

[Decisiones de arquitectura](../decisions.md) · [MIT License](../../LICENSE)
