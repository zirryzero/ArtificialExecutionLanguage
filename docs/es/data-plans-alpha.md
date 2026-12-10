# Fase 5C — archivos autorizados y planes de datos editables

[English](../en/data-plans-alpha.md) · [exp17](exp17-alpha.md)

El CLI axl-data admite instantáneas de archivos de solo lectura seleccionados explícitamente por el anfitrión. Solo los argumentos de inicio confiables conceden acceso; stdin no puede suministrar rutas ni otorgar permisos. Se leen una vez archivos regulares UTF-8 en el orden de los argumentos y se asignan IDs 1, 2, etc. No se emiten datos automáticamente. Los argumentos o archivos inválidos terminan el proceso. El anfitrión debe elegir rutas confiables y proteger el sistema de archivos de sustituciones concurrentes; no es un sandbox del SO, confinamiento de rutas ni protección ante un lanzador hostil.

~~~sh
cargo run --locked --bin axl-data -- --compact --read-json examples/data_records.json --read-csv examples/data_records.csv
~~~

CSV acepta comas, LF/CRLF, campos entre comillas, comillas dobles escapadas, campos multilínea entre comillas y BOM UTF-8 opcional. El primer registro es una cabecera única y no vacía por columna. Se rechazan filas de ancho desigual y comillas malformadas. Cada celda es una cadena; I en exp17 (ints en el protocolo anterior) convierte explícitamente un arreglo de cadenas decimales canónicas i64. No se infieren flotantes.

~~~text
meta @2
page @2 0 1
@2;s "/amount";I;+
plan 0 @2;s "/amount";I;+
pi
pr 1
pm
pe 1 3 M
pr 2
pm
~~~

La suma es 200; tras reemplazar la última etapa, el máximo es 120. pm informa [etapas evaluadas,etapas reutilizadas]: primero [3,0], después [1,2].

| Comando | Significado |
|---|---|
| meta @ID | [tipo, cantidad de elementos/claves/caracteres, bytes serializados] |
| page @ID OFFSET LIMIT | Página de arreglo desde cero, hasta 100 elementos |
| plan REV @ID;ETAPAS | Crear/reemplazar plan activo; revisión inicial 0 |
| pi | [revisión, referencia de entrada, IDs de etapas ordenados] |
| ps ID | Inspeccionar operación descriptiva y argumentos |
| pe REV ID ETAPA | Reemplazar etapa, conservando ID |
| pa REV ID ETAPA | Insertar antes del ID; ID 0 añade al final |
| pd REV ID | Eliminar etapa |
| pr REV | Ejecutar revisión actual |
| pv REV | Ejecutar y conservar resultado, devuelve referencia de datos |
| pm | Contadores del último intento de ejecución, o null |

Las ediciones validan nombres, aridad y límites antes de confirmar. Se permiten deliberadamente errores de ejecución de tipos, rutas y aserciones para poder reparar el plan; los errores indican la posición desde cero, que pi permite relacionar con IDs estables. Las ediciones requieren la revisión actual. IDs y revisiones crecen monotónicamente en la sesión. Los fallos de edición no modifican el plan. Un plan lineal activo, no un DAG general ni integración con la IR escalar.

La caché conserva un prefijo contiguo exitoso (hasta 256 KiB de valores serializados); reemplazar, insertar o eliminar invalida desde la posición afectada. Eliminar la referencia de entrada o limpiar valores invalida su caché y hace fallar la ejecución. Sin persistencia entre procesos ni reversión. Las etapas reutilizadas y normales usan el mismo evaluador puro nativo. Los contadores miden etapas, no tiempo de CPU. La carga de archivos solo está disponible por ahora en axl-data; los comandos de planes también funcionan mediante d17 de axl-agent.

Se conservan los límites de 64 KiB por valor/solicitud, 8.192 nodos de valores, 32 etapas y 256 KiB de almacén. La expansión CSV cuenta en el límite de valor. Las páginas siguen acotadas. La caché tiene presupuesto independiente de 256 KiB serializados, no tamaño real de heap. No se implementa todavía streaming de archivos, archivos de 100 MB, rutas arbitrarias, escritura, recorrido de directorios ni red.
