# Decisiones arquitectónicas

Registro para revisión. Las entradas 001–005 documentan el planteamiento previo. Las entradas 006–010 definen la propuesta de fase 0 y prevalecen cuando hay diferencias. Ninguna constituye una selección experimental de sintaxis.

## 001. Núcleo en Rust con biblioteca estándar

El ejecutable y la biblioteca comparten el mismo frontend. La biblioteca estándar cubre el alcance inicial y permite compilar sin descargar dependencias de Rust.

## 002. Dos superficies explícitas

`palabras` es el valor predeterminado. `simbolos` cambia la escritura de las construcciones de control, declaraciones, impresión y booleanos. Ambas recorren el mismo parser después de normalizar los tokens. Mantener tipos, operadores y delimitadores permite estudiar el efecto del cambio de palabras clave.

## 003. Tipado antes de ejecutar

Las firmas son explícitas y los enlaces inmutables infieren el tipo de su inicializador. Se registran todas las firmas antes de analizar cuerpos, de modo que las referencias adelantadas y la recursión tienen las mismas reglas de resolución.

## 004. IR tipada, estructurada e independiente

Las llamadas y referencias usan IDs nominales calificados. La posición en el archivo y los offsets se reservan para diagnóstico. Renombrar una entidad cambia su identidad. La IR conserva bloques, condicionales y cortocircuito, y puede recibir otros backends sin volver a leer la sintaxis.

## 005. Experimentos reproducibles

Las pruebas del corpus fijo verifican el flujo de herramientas y los oráculos. Las generaciones se evalúan mediante un adaptador explícito y se registran con sus fuentes, prompts y latencias. Cada tokenizador se identifica por nombre y versión. La selección de una sintaxis requiere observaciones de generación y puede depender del modelo.

## 006. Cinco frontends experimentales con contrato de normalización

**Propuesta que sustituye a 002.** El ensayo compara estructura infija, árbol delimitado, prefija, posfija y filas con referencias explícitas. Renombrar palabras clave dejaba sin explorar el coste de la precedencia, las aridades implícitas y las ediciones localizadas. Cada frontend tiene gramática y revisión propias. La selección inicial es explícita. Para aprobar un frontend se exigirá equivalencia de IR y de comportamiento en el mismo corpus.

## 007. Un cuerpo es una expresión tipada

**Refina 003 y 004.** Las firmas permiten comprobar recursión y cambios locales. Una rama devuelve un valor y una secuencia explicita el orden de efectos. Esto reduce las decisiones sobre saltos, uniones y retornos que tendría que tomar el generador. El precio es representar secuencias largas y declaraciones mediante anidamiento. Se revisará con tareas grandes de edición.

## 008. Identidad nominal y procedencia independiente

**Propuesta.** La clave de una declaración usa clase, función contenedora cuando corresponde y nombre. Sobrevive a inserciones y reordenamientos. Un renombrado requiere una correspondencia. Los offsets cambian al formatear y los hashes de contenido cambian al editar el cuerpo. Ambos sirven como metadatos, mientras que la identidad nominal permite relacionar versiones. Las claves explícitas de filas permiten además experimentar con ediciones de ocurrencias.

## 009. Ejecución de referencia con trampas y límites definidos

**Propuesta.** La IR estructurada conserva evaluación perezosa en ramas y cortocircuitos. El intérprete cuenta entradas a nodos verificados, controla marcos y escribe líneas completas bajo cuota. Este contrato permite comparar notaciones aun en casos de error. Un backend futuro deberá reproducirlo o declarar un perfil distinto. El coste de chequeo y de combustible se medirá por separado de la latencia del modelo.

## 010. Decidir con coste por solución y corrección funcional

**Refina 005.** El primer ensayo aporta conteos reales sobre programas fijos. Antes de promover una superficie se medirán todos los intentos, incluidos errores, tokens de contexto y el tiempo hasta solución. Los umbrales, controles y criterios de no inferioridad constan en el [plan](plan.md). El empate de dos superficies con un vocabulario y la diferencia en otro motivan mantener abiertas las cinco candidatas.

## 011. Frontera de confianza y formato de la IR

**Implementada.** Las funciones contienen arenas planas. El verificador consume la IR, indexa las firmas, exige un árbol alcanzable por cuerpo y comprueba cada anotación contra sus hijos, la firma o el entorno léxico. Comprueba también las ramas omitidas por la ejecución. El módulo sellado posee los datos y expone métodos de solo lectura. El modelo plano admite construcción adversa, destrucción iterativa y cambios de disposición sin renumerar identidades públicas.

## 012. Continuaciones y contabilidad

**Implementada.** La máquina entra una vez por nodo evaluado y recuerda los efectos pendientes mediante continuaciones. Las comprobaciones de cuota se hacen en los puntos definidos en la especificación. La API anfitriona valida los parámetros y abre un primer marco sin consumir combustible adicional. Así pueden probarse funciones frente a múltiples entradas con la misma semántica que una llamada del programa.

## 013. JSON versionado y reproducible

**Implementada; actualiza ADR 001.** La única dependencia Rust directa es `serde_json`, fijada mediante `Cargo.lock`. Elimina la concatenación manual de JSON de los borradores. La proyección canónica numera nodos en preorden y ordena claves de objeto. La representación plana mantiene acotada la profundidad de anidación del JSON. La procedencia y los diagnósticos viajan fuera de la proyección semántica.

## 014. Frontera de superficie en un crate independiente

La interfaz `Frontend` acepta bytes, etiqueta de origen y límites, y devuelve un módulo verificado. El crate del núcleo conserva sus tipos y carece de dependencias sobre sintaxis. La revisión `infija@1` usa AST acotado, precedencia explícita y firmas conocidas antes de resolver referencias. La expresión final normaliza a la identidad nominal de entrada existente. Esta elección permite comparar coste de generación sin cambiar el resultado ni el combustible.

## 015. Transporte exacto de vectores

El CLI devuelve enteros como cadenas decimales etiquetadas e incluye la salida parcial y el código de trampa al invocar una función. Esto permite que un evaluador distinga un valor correcto, una impresión y un fallo esperado incluso en clientes con números de doble precisión. Las 214 observaciones de referencia se prueban ejecutando el binario.

## 016. Superficies experimentales `exp04@1` y `exp05@1` con inferencia monomórfica compartida

**Implementada; extiende ADR 014.** Las superficies `exp04@1` (firmas con tipos inferidos) y `exp05@1` (operadores compactos `? :`, `;`, `id=init;cuerpo` sobre firmas inferidas) reutilizan el mismo lexer parametrizado, parser de expresiones acotado, motor compartido de inferencia monomórfica (`infer.rs`), bajada a IR (`lower.rs`) y verificador del núcleo (`axl::verify`). La inferencia usa unificación iterativa acotada sobre `{int, bool, str, unit}` más la restricción no-`unit` para `==`/`!=`/`print`, soporta referencias adelantadas y recursión mutua, y rechaza explícitamente tipos indeterminados con `T_AMBIGUOUS` sin adivinar nunca un tipo. `infija@1` conserva compatibilidad estricta (exigiendo firmas explícitas con `T_SIGNATURE` y rechazando `?`/`;` con `L_TOKEN`). Esta incorporación amplía las superficies medibles en Fase 2 sin seleccionar una sintaxis definitiva y sin modificar la semántica del núcleo.

## 017. Completitud multi-superficie con `exp07@1` y `arbol@1`

**Implementada; extiende ADR 014 y 016.** Se completan las cinco superficies de producción requeridas para los experimentos comparativos de Fase 2 añadiendo `exp07@1` (prefija de aridad fija) y `arbol@1` (árbol explícito S-expresión) sobre el mismo pipeline (`lex -> parse -> infer -> lower -> axl::verify`). `exp07@1` descubre todas las aridades de función en una primera pasada antes de segmentar operandos, diferenciando enteros negativos contiguos (`-42`) de la resta binaria (`- a b`) y diagnosticando operandos faltantes (`P_EOF`) o sobrantes (`P_TRAILING`). `arbol@1` habilita `@` únicamente en su modo léxico y valida aridades explícitas en `(op ...)` y `(@fn ...)`. Las cinco superficies (`infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`) producen IR canónica, valores, trazas, trampas y combustible bit a bit idénticos en los 43 programas de referencia y 214 vectores de regresión. Ninguna superficie queda fijada como sintaxis definitiva antes de las pruebas con modelos.
