# exp19–exp24: prototipos acotados

## exp19 — plantillas semánticas

`cargo run --locked --bin axl -- run --surface exp19 examples/exp19_repeat.axl`

Formato JSON [cantidad,inicio,paso,argumento,cuerpo]. Genera funciones f0000... con parámetro a; {i} es índice desde cero y {k} es inicio + paso*i (i64 comprobado). La entrada suma las llamadas con un argumento común mediante un árbol balanceado. Expande a exp05 y verifica con el núcleo normal. Máx. 1023 funciones auxiliares, 4096 bytes de cuerpo, límite normal de fuente expandida, nodos, profundidad y tokens. No macros recursivas ni lenguaje de plantillas general. El benchmark compara 10/100/1000 funciones repetitivas; no generalizar a código heterogéneo.

## exp20 — streaming CSV nativo

`cargo run --locked --release --bin axl-stream -- examples/data_records.csv`

Solicitud por línea: ["sum","status","ok","amount"] devuelve =200. count usa tres argumentos; min/max cuatro. CSV UTF-8 estricto, cabecera única no vacía, comas, CRLF/LF, comillas escapadas y multilínea, BOM inicial. Máximo 1.000.000.000 bytes leídos por consulta, 64 KiB de registro incluyendo terminador, 256 columnas. Enteros decimales canónicos, acumulación i64 en orden de archivo, min/max vacío D_EMPTY. Todas las filas se validan estructuralmente; solo se convierte el importe de las coincidencias. La ruta se concede al inicio; stdin no puede abrir archivos. Archivo abierto de solo lectura, se rebobina por consulta; no hay snapshot inmutable ni aislamiento del SO. El anfitrión debe protegerlo de cambios concurrentes. No JSON streaming, sort global, join, escritura ni pipeline arbitrario. Se prueba hasta 100 MB, no se afirma haber probado 1 GB. Memoria de datos acotada por buffers/registro/cabecera, no se ha medido RSS.

## exp21 — selección adaptativa

Selector Node con js-tiktoken fijado 1.0.21, entre candidatos ya disponibles y equivalentes (el benchmark verifica IR canónica). Minimiza tokens de fuente para o200k/cl100k/p50k. No genera candidatos, no selecciona automáticamente dentro de una IA, no cuenta coste de obtener candidatos ni guías. Desempate lexicográfico.

## exp22 — unidades semánticas

API Rust axl_frontend::modules::ModuleSet. replace(revisión, lista de pares nombre/fuente exp14, límites) enlaza estáticamente las unidades, verifica todas las funciones y confirma atómicamente solo si es válido. Hasta 64 unidades; presupuesto agregado normal, una main, nombres globales únicos, referencias entre unidades. No ABI, imports, compilación independiente, caché de módulos ni preservación de IDs entre relinks. El llamador conserva la versión anterior si falla.

## exp23 — primitivas de intención

Alias exp17 S/C/L/H: suma, cuenta, mínimo y máximo condicionados por igualdad. Ejemplo @1;S "/status","ok","/amount". C omite el último argumento. Operaciones puras sobre JSON ya retenido, sin intermediarios de filtro/select; preservan resultados de pipelines equivalentes en datos válidos, pero el orden de diagnóstico puede diferir en entradas inválidas. Suma i64 comprobada; min/max vacío D_EMPTY. Admiten planes editables. No inferencia de intención mediante IA.

## exp24 — contexto acotado

x ctx REV ID PROFUNDIDAD CANTIDAD devuelve =[revisión,truncado,filas compactas] en orden BFS desde el nodo solicitado. Profundidad 0..8, cantidad 1..64, respuesta hasta 4096 bytes, revisión obligatoria. Si un nodo no cabe se devuelve el prefijo y truncado=true. No cambia el programa. Selección explícita de alcance, no modelo automático de relevancia ni recuperación paginada completa.

Todas son versiones alpha; los formatos no sustituyen los anteriores. No hay dependencias Rust nuevas ni cambios en core@1. No hay pruebas de generación con LLM.
