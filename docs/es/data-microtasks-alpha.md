# Microtareas nativas de datos — Fase 5A alfa

[English](../en/data-microtasks-alpha.md) · [Motor incremental](incremental-alpha.md)

AXL incorpora una biblioteca experimental separada en Rust, `axl-data@1-alpha`, usando la dependencia existente serde_json. Procesa datos JSON explícitos sin generar un script de propósito general. Se puede invocar mediante el CLI independiente o el comando `d` del agente compacto (exp15@4-alpha).

~~~sh
cargo run --locked --bin axl-data
~~~

Introduce una solicitud por línea y cierra stdin al terminar. En el proceso axl-agent existente, antepone `d ` a la misma solicitud.

~~~text
pipe [{"rows":[{"status":"ok","amount":120},{"status":"bad","amount":99},{"status":"ok","amount":80}]},[["get","/rows"],["filter","/status","ok"],["select","/amount"],["sum"]]]
~~~

Observación esperada: `{"schema":1,"protocol":"axl-data@1-alpha","status":"ok","value":200}` (el orden de campos puede variar). La entrada se suministra una sola vez; los resultados intermedios permanecen en memoria. Un fallo identifica su etapa de pipeline desde cero y no devuelve resultados parciales.

## Operaciones nativas

Todos los argumentos son un arreglo JSON explícito. Los alias compactos y los nombres descriptivos son equivalentes. Cada operación recibe primero sus datos.

| Compacto | Descriptivo | Argumentos |
|---|---|---|
| parse | json.parse | texto JSON |
| stringify | json.stringify | valor |
| get | json.get | valor, puntero JSON |
| set | json.set | valor, puntero existente, reemplazo |
| select | list.select | arreglo, puntero relativo a cada elemento |
| filter | list.filter_eq | arreglo, puntero, valor esperado |
| sort | list.sort | arreglo de enteros, ascendente |
| sum | list.sum | arreglo de enteros, suma comprobada de izquierda a derecha |
| min | list.min | arreglo no vacío de enteros |
| max | list.max | arreglo no vacío de enteros |
| count | list.count | arreglo |
| split | text.split | cadena, delimitador no vacío |
| join | text.join | arreglo de cadenas, delimitador |
| replace | text.replace | cadena, texto buscado no vacío, reemplazo |
| contains | text.contains | cadena, texto literal buscado |
| length | text.length | cadena, cuenta escalares Unicode |
| assert | assert.eq | valor, esperado; devuelve entrada si coincide |
| exists | assert.exists | valor, puntero; devuelve entrada si existe |
| pipe | — | valor inicial, etapas [operación, argumentos adicionales] |

El puntero JSON vacío selecciona la raíz. Se admiten escapes ~0 y ~1. Una ruta ausente es un error, distinto de null presente. Set solo reemplaza valores existentes. Select y filter rechazan campos ausentes; filter conserva el orden de entrada. La igualdad es exacta de valores JSON. Las sumas generan error por desbordamiento i64 aunque un término posterior lo compensara. Sumar un arreglo vacío devuelve cero; min/max vacíos fallan. No hay flotantes ni precisión arbitraria. Las claves duplicadas usan el comportamiento de serde_json de conservar el último valor; usa claves únicas. Los enteros de comunicación son números JSON exactos, por lo que los clientes necesitan parseo sin pérdida fuera del rango seguro de JavaScript. El texto se procesa literalmente, distingue mayúsculas y no normaliza Unicode.

## Límites y seguridad

Solicitudes y valores serializados de hasta 64 KiB, 8.192 valores JSON, 32 niveles de anidamiento, punteros de hasta 1.024 bytes y pipelines de hasta 32 etapas. El límite de línea del CLI incluye el terminador. La amplificación de texto se comprueba al construir la salida. Son límites de lenguaje/API, no un sandbox del SO. No se exponen lecturas o escrituras de archivos, red, subprocesos, predicados arbitrarios, CSV, eval general ni efectos externos. La biblioteca está separada de core@1: los datos aún no son valores de primera clase de la IR, las etapas no tienen IDs persistentes y no usan la caché escalar. Cada solicitud es independiente. El comando d no puede modificar la revisión del código.

Las pruebas cubren resultados nativos, fallos localizados, enteros exactos, Unicode, límites, un subproceso real axl-data e integración con el agente. Esta etapa aún no demuestra ahorro de tokens o latencia frente a Python.
