# Node Engine — alfa experimental

[English](../en/node-engine-alpha.md) · [Arquitectura](architecture.md)

Este hito introduce una API de edición en memoria en Rust, no una sintaxis nueva ni un servidor para agentes. Acepta un VerifiedModule de cualquiera de los frontends actuales y asigna IDs de edición locales a la sesión en preorden canónico. Los IDs son distintos de las posiciones internas de arena. Permanecen estables para los cambios soportados que conservan la topología; la persistencia entre sesiones y la inserción/eliminación aún no están implementadas.

## Ciclo de vida

1. Compilar una vez y crear EditSession.
2. Ejecutar el módulo verificado prestado con su perfil normal.
3. Traducir un diagnóstico localizado con diagnostic_node e inspeccionar sus hijos.
4. Aplicar un lote de reemplazos de literales u operadores unarios/binarios contra la revisión actual.
5. El motor clona la IR verificada, aplica los cambios y verifica completamente el candidato. Si falla, no cambia la revisión, el módulo ni la posición de reversión.
6. Ejecutar nuevamente la revisión verificada. La reversión de un nivel restaura el código anterior e incrementa la revisión para impedir que una revisión obsoleta vuelva a ser válida.

Ejecuta el ejemplo desde la raíz del repositorio:

~~~sh
cargo run --locked --example node_repair
~~~

Salida esperada:

~~~text
revision=0 code=R_ZERO node=2
revision=1 patched=4
4
~~~

El motor modifica el divisor de 12/0 a 3 sin regenerar fuente ni invocar un parser. El intérprete existente realiza una nueva ejecución completa. El resultado no es un benchmark de velocidad.

## Límites

- Sin cambios de topología o firmas, nodos nuevos, funciones nuevas, IDs entre sesiones, almacenamiento persistente, protocolo CLI de parches, caché ni ejecución incremental.
- Los parches conservan el tipo declarado y la clase del nodo. Los operadores con tipos incompatibles fallan mediante el verificador existente. Una edición válida puede introducir una trampa de ejecución.
- El candidato se clona y verifica completamente en cada confirmación. Se conserva un único módulo anterior. El uso de memoria/tiempo escala con el módulo, no solo con el tamaño del parche.
- Las funciones editadas descartan la procedencia de la fuente anterior; los diagnósticos siguen identificando sus nodos semánticos. La reversión restaura la procedencia original con el snapshot.
- Los IDs de edición son locales a una sesión. Un protocolo futuro debe verificar la propiedad de la sesión y transportar contexto de revisión. Cada diagnóstico debe asociarse con su revisión de origen.
- Sin semántica nueva ni cambios de IR canónica. La reversión restaura código, no efectos de ejecuciones anteriores.
- Las aplicaciones anfitrionas conservan la responsabilidad sobre límites de recursos y aislamiento del sistema operativo.

## Validación

Las pruebas cubren reparación de R_ZERO, atomicidad, revisiones obsoletas, objetivos/tipos/clases inválidos, objetivos duplicados, reversión, identidades estables y cinco superficies. CI es el requisito de integración. Esta es una primera etapa experimental; el siguiente trabajo debe incorporar reemplazo transaccional de subárboles, cuotas y un protocolo compacto para agentes antes de la ejecución incremental.
