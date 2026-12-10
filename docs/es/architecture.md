# Arquitectura y visión de microtareas para agentes

[English](../en/architecture.md) · [Español](../es/architecture.md) · [Documentación](README.md) · [AXL](../../README.es.md)

## Principios de diseño

AXL está diseñado para agentes que generan programas auxiliares temporales o persistentes al resolver tareas mayores. Minimiza el coste total de un resultado correcto, incluidos contexto, tokens generados, llamadas a herramientas, verificación, reparación y ejecución. La legibilidad humana no es una meta prioritaria de optimización; una representación debe seguir siendo aprendible y generable de forma fiable por los modelos.

El núcleo implementado es un lenguaje determinista de expresiones, todavía no una plataforma general de microtareas. Todas las propuestas siguientes deben preservar el verificador independiente y la semántica observable.

## Arquitectura implementada

~~~text
infija / exp04 / exp05 / exp07 / arbol
                  |
          lex -> parse
                  |
          infer -> lower
                  |
               typed IR
                  |
          independent verifier
                  |
           VerifiedModule
                  |
         Rust interpreter
~~~

Los cinco adaptadores versionados se traducen a la misma representación intermedia tipada. Solo se ejecutan módulos verificados. El verificador comprueba independientemente tipos, aridades, alcance, referencias y estructura del árbol. Cada ocurrencia tiene un padre salvo la raíz; se rechazan ciclos, hijos compartidos y huérfanos. La ejecución usa marcos y continuaciones explícitos, aritmética i64 comprobada, ramas perezosas y cuotas por invocación. El resultado observable incluye valor tipado o trampa, salida UTF-8 y combustible.

| Componente | Ubicación |
|---|---|
| IR | [src/ir.rs](../../src/ir.rs) |
| Verifier | [src/verify.rs](../../src/verify.rs) |
| Runtime | [src/runtime.rs](../../src/runtime.rs) |
| Canonical export | [src/canonical.rs](../../src/canonical.rs) |
| Frontends | [frontend/src/](../../frontend/src/) |
| Benchmarks | [tools/benchmark/](../../tools/benchmark/) |

## Node Engine propuesto

**Solo diseño — no implementado en core@1.**

NodeId actual es un índice local de arena, no una identidad externa duradera. El JSON canónico renumera ocurrencias por recorrido. Los IDs de funciones y enlaces son nominales. La capa de edición debe separar identidad persistente de serialización semántica y almacenamiento en arena.

| Requisito | Intención de diseño |
|---|---|
| IDs persistentes | Conservar identidades no afectadas; asignar IDs nuevos al insertar; impedir reutilización accidental. |
| Revisiones | Cada edición indica revisión base; rechazar parches obsoletos. |
| Transacciones | Aplicar a candidato, verificar independientemente, confirmar atómicamente o dejar intacta la revisión anterior. |
| Recuperación de contexto | Devolver nodo objetivo, tipo, dependencias y diagnósticos pertinentes en lugar de todo el módulo. |
| Dependencias | Rastrear llamadores, enlaces y cómputos afectados; validar firmas y comportamiento dependiente. |
| Reversión | Restaurar una revisión verificada sin fingir que los efectos externos pueden deshacerse. |

Parche futuro ilustrativo (no es un comando soportado):

~~~text
patch task_01 rev=1 N04 21
~~~

Un protocolo real debe especificar tipos de parche, alcance, autorización, tipo esperado del nodo y manejo de errores. Mide el coste completo del protocolo, incluidos metadatos de sesión y revisión. El ejecutor de edición experimental existente aplica parches sobre fuente; aún no es este motor de edición semántica.

## Runtime persistente de microtareas propuesto

Un motor persistente en Rust podría aceptar operaciones compactas create, inspect, patch, execute, trace, rollback y destroy. Una sesión conservaría revisiones verificadas y metadatos de dependencias, evitando regenerar toda la fuente y arrancar procesos repetidamente. La verificación incremental puede ser una optimización, pero la primera implementación segura debe reverificar todo el candidato antes de optimizar.

Reutiliza resultados puros solo cuando identidad de entrada, revisión de código, dependencias, versión semántica y perfil de ejecución lo justifiquen. Un nodo puede ejecutarse repetidamente con distintos argumentos o marcos recursivos; su identidad sola no es una clave de caché. Conserva orden de efectos, trampas y contrato observable. Distingue combustible lógico de trabajo real cacheado; no afirmes equivalencia sin pruebas.

Las futuras operaciones de archivos, JSON, CSV, colecciones y texto deben tener contratos tipados y permisos explícitos por capacidad. Red, escrituras de archivos, pagos y modificaciones de bases de datos no deben repetirse automáticamente. Las sesiones necesitan cuotas y aislamiento, y los efectos externos autorización explícita. La compilación nativa (por ejemplo un backend posterior) es distinta del intérprete Rust actual; mide si beneficia a tareas cortas incluyendo su coste de compilación.

## Investigación de representaciones radicales

Los experimentos propuestos exp11–exp16 abarcan alias simbólicos, aridad fija, referencias posicionales, construcción directa de nodos, parches compactos y codificación dependiente del contexto. Son etiquetas provisionales de investigación, no selectores soportados ni gramáticas congeladas. Compara tokenización, coste de documentación, corrección y reparación entre modelos. El motor, no la IA, debe aportar información que pueda inferir determinísticamente.
