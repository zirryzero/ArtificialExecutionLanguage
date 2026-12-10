# exp17 — protocolo compacto de datos

[English](../en/exp17-alpha.md) · [Microtareas nativas](data-microtasks-alpha.md)

Selecciona explícitamente `cargo run --locked --bin axl-data -- --compact`. Sin esa opción, axl-data conserva el protocolo original con envoltorio JSON. En axl-agent antepone `d17 ` a cada comando compacto; solo esos comandos devuelven el formato compacto. La API Rust es axl::data::compact::DataSession. La función Rust agent::command original sigue siendo exclusivamente JSON.

Una solicitud por línea. Éxito: = seguido de un valor JSON; error: !CÓDIGO o !CÓDIGO:ETAPA (desde cero). Usa v para obtener ="exp17@1-alpha" una vez si se requiere. No se repiten metadatos en cada resultado exitoso. Los enteros JSON conservan i64 exacto; usa un decodificador sin pérdida.

~~~text
{"rows":[{"status":"ok","amount":120},{"status":"bad","amount":99},{"status":"ok","amount":80}]};g "/rows";f "/status","ok";s "/amount";+
~~~

Devuelve =200. Los puntos y coma separan etapas fuera de cadenas JSON. Los alias de etapa van seguidos de espacio ASCII y argumentos JSON separados por comas cuando corresponda. El escapado JSON no cambia. El pipeline Rust existente ejecuta todas las operaciones; este es un adaptador de comunicación, no otro evaluador.

| Alias | Operación | Alias | Operación |
|---|---|---|---|
| g | get | t | set |
| j | parse | J | stringify |
| s | select | f | filter |
| o | sort | + | sum |
| m | min | M | max |
| # | count | x | split |
| k | join | r | replace |
| ? | contains | l | length |
| a | assert | e | exists |

## Conservar datos

~~~text
put [10,20,30]
@1;+
save @1;o
@2;#
drop 1
clear
~~~

Respuestas esperadas =1, =60, =2, =3, =null, =null. put guarda un valor JSON; save guarda el resultado exitoso de un pipeline en vez de devolver su contenido. Ambos devuelven un identificador numérico u32. @ID selecciona la entrada inmutable conservada. Evaluar nunca la sobrescribe. drop libera un ID, clear libera todos. No se reciclan IDs durante la vida del proceso. Las solicitudes fallidas no crean IDs. Sin persistencia en disco, caché automática, IDs mutables de etapas ni operaciones con efectos.

Límites: los del motor de datos (64 KiB de solicitud y pipeline lógico expandido, 8.192 valores, profundidad 32, máximo 32 etapas), hasta 32 valores guardados y 256 KiB de datos serializados agregados. El uso real de memoria incluye sobrecoste de representación. El límite de línea del CLI incluye terminador y prefijo del agente. El almacén es independiente de la revisión del programa y caché escalar. No es un sandbox del SO.

## Reproducir el experimento

Desde la raíz, compila el binario real y ejecuta el benchmark con tokenizador fijado:

~~~sh
cargo build --locked --release --bin axl-data
cd benchmarks
npm ci --ignore-scripts
AXL_DATA_BIN=../target/release/axl-data node phase5b/measure.mjs
~~~

En Windows usa sintaxis PowerShell para definir la variable de entorno. Las 20 tareas válidas originales se comparten entre las pruebas de conformidad Rust y el benchmark. El script exige respuestas nativas reales de ambos protocolos y ejecuta los controles Python; no fabrica observaciones. Los conteos estáticos excluyen guías iniciales, inferencia del modelo, reintentos y envoltorio del transporte. Otro ejemplo de entrada compartida incluye los costes de carga y confirmación. No demuestra ahorro general ni superioridad de latencia.
