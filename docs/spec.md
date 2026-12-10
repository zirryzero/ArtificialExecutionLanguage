# AXL 0.1 — borrador técnico para revisión

**Estado.** Propuesta de fase 0. El contrato siguiente permite discutir equivalencia, construir oráculos y estimar el coste de modificaciones. Las reglas de superficie se versionan por separado. El corpus usa la revisión experimental 0 de cada superficie.

## Unidad semántica

Un programa es un conjunto finito de funciones con nombre. Cada función declara una secuencia ordenada de parámetros con tipo, un tipo de resultado y una expresión que calcula el valor devuelto. La entrada es `main():unit`. Los nombres son sensibles a mayúsculas. Se resuelven primero todas las firmas del módulo, incluidas las recursivas. Cada llamada es estática y usa argumentos posicionales.

La sintaxis abstracta de los cuerpos contiene literales, uso de enlace, llamada, operación unaria o binaria, `Let(nombre,inicializador,cuerpo)`, `If(condición,sí,no)`, `Seq(primera,segunda)` y `Print(valor)`. La última expresión de una función devuelve su valor, también cuando es una llamada recursiva o una selección. `If` con valor evita escribir dos retornos y un punto de unión. La forma inicial de secuenciación es binaria y explícita.

## Tipos y alcance

| Forma | Premisas de tipado | Resultado |
|---|---|---|
| Literales | Entero decimal con signo de 64 bits, booleano, cadena UTF-8 o `unit` | `int`, `bool`, `str` o `unit` |
| Referencia | El enlace existe en el entorno léxico actual | Tipo del enlace |
| `Let(x,a,b)` | Inferir `a:T` en el entorno exterior. Comprobar `b:U` extendiendo ese entorno con `x:T` | `U` |
| `Seq(a,b)` | `a:unit` y `b:T` | `T` |
| `If(c,a,b)` | `c:bool` y ambas ramas tienen idéntico tipo `T` | `T` |
| `Call(f,args)` | Firma conocida. Cantidad, orden y tipos coinciden | Resultado declarado |
| `+ - * / %` binarios, negación aritmética | Operandos `int` | `int` |
| `< <= > >=` | Dos `int` | `bool` |
| `== !=` | Dos operandos del mismo tipo entre `int, bool, str` | `bool` |
| Negación, conjunción y disyunción lógicas | Operandos `bool` | `bool` |
| `Print(a)` | `a:int`, `a:bool` o `a:str` | `unit` |

El tipo del cuerpo debe coincidir exactamente con el resultado declarado. Se comprueban también las ramas inalcanzables. Todo valor es inmutable. Los nombres de funciones son únicos en el módulo. Los nombres de parámetros y enlaces locales son únicos dentro de cada función, incluso en ramas hermanas. Esta restricción provisional hace inequívoco un ID local basado en nombre. Los nombres de funciones y de valores ocupan espacios distintos. El inicializador de un enlace carece de acceso al enlace que introduce. La inferencia es local, monomórfica y carece de conversiones implícitas.

## Valores y ejecución

La máquina abstracta mantiene marcos de llamada, expresiones pendientes, entorno de enlaces, combustible y una secuencia de bytes de salida. Empieza evaluando el cuerpo de `main` con entorno vacío. Una llamada evalúa sus argumentos de izquierda a derecha, crea un marco con los valores obtenidos y devuelve el valor del cuerpo al llamador. La implementación prevista usa marcos y continuaciones explícitos en Rust.

- Un literal produce su valor. Una referencia recupera el valor ya calculado. `Let` evalúa el inicializador una sola vez y luego el cuerpo en el entorno extendido. `Seq` completa la primera expresión antes de comenzar la segunda.
- `If` evalúa la condición y exactamente una rama. `&&` omite el operando derecho cuando el izquierdo es falso, `||` cuando es verdadero. Los demás operadores evalúan los operandos de izquierda a derecha. Las cinco notaciones respetan el orden de hijos de la IR, incluido el recorrido de un programa escrito en filas.
- Cada operación entera se calcula en los enteros matemáticos y comprueba el intervalo [−2⁶³, 2⁶³−1]. La división trunca hacia cero. El resto es `a − trunc(a/b) × b` calculado matemáticamente. Así, `−7 % 3 = −1` y `MIN % −1 = 0`. `MIN / −1` y la negación de `MIN` producen `R_OVERFLOW`. División o resto con divisor cero producen `R_ZERO`. Un literal fuera del intervalo genera `T_LITERAL_RANGE` durante la comprobación. En infija el signo menos aplicado directamente a una magnitud literal forma el literal firmado antes de validar su rango.
- Las cadenas contienen valores escalares Unicode. Se comparan por secuencia exacta, sin normalización. `Print` evalúa su argumento, añade su representación y un LF. Los enteros se escriben en decimal sin ceros iniciales, los booleanos como `true` o `false` y las cadenas por sus bytes UTF-8 decodificados. Una trampa detiene el programa y conserva la salida de impresiones anteriores.
- Propuesta de perfil de referencia: 100 000 unidades de combustible, 256 marcos activos contando `main` y 1 MiB de salida. Cada entrada a un nodo de expresión consume una unidad antes de visitar hijos, incluidos literales y referencias. La entrada implícita en `main` no añade un nodo `Call`. Las ramas omitidas cuestan cero. Superar el límite de marcos se comprueba después de evaluar los argumentos y antes de entrar al cuerpo. Cada impresión reserva toda la línea después de evaluar el argumento, para que los errores de cuota no dejen líneas parciales. La ejecución produce `R_FUEL`, `R_DEPTH` o `R_OUTPUT` al intentar exceder el límite correspondiente. El perfil y la versión semántica forman parte de cada resultado.
- Para una IR verificada, mismo perfil y entrada vacía, el contrato observable es el par (bytes de salida, terminación normal o código de trampa). Reloj, aleatoriedad, entorno, archivos, red, orden de tablas hash y servicios de IA quedan fuera del modelo de ejecución. Los fallos del dispositivo de salida son fallos del anfitrión, diferenciados de las trampas del programa.

## Contrato entre componentes

| Etapa Rust propuesta | Entrada → salida | Responsabilidad |
|---|---|---|
| Selector y frontend por superficie | (revisión explícita, UTF-8) → AST de superficie con rangos | Lexer y parser adecuados a cada gramática. Las formas de aridad implícita leen todas las cabeceras antes de segmentar cuerpos. |
| Normalización | AST de superficie → árbol común sin tipos + mapa de procedencia | Traducir notación, agrupar por precedencia, reconstruir operandos y retirar etiquetas de filas. Conservar cada ocurrencia y el orden de los hijos. |
| Resolución y tipado | Árbol común + firmas → IR estructurada con tipos e IDs | Resolver alcance y comprobar aridades, operadores y resultados. |
| Verificador independiente | IR construida → módulo verificado o diagnósticos | Validar referencias, alcance, unicidad, número y orden de hijos, anotaciones y firma de entrada. Solo un módulo verificado puede ejecutarse. |
| Intérprete | Módulo verificado + perfil → observación | Implementar las reglas anteriores. |
| CLI prevista | `axl check`, `axl ir`, `axl run` | Compartir la misma biblioteca. `ir` proyecta la IR en un formato canónico versionado. `run` entrega salida de programa por stdout y diagnósticos por stderr. |

El identificador externo de una función será la tupla (`fn`, nombre) y el de un enlace (`bind`, función, nombre). La serialización usa componentes separados. Se pueden internar las tuplas en índices densos durante una sesión. Estos índices nunca salen como identidad persistente. Insertar otra función, añadir un hermano, reformatear o cambiar de superficie conserva los IDs existentes. Renombrar cambia la clave, por lo que una operación futura de renombrado deberá aportar una correspondencia explícita. Las etiquetas de filas identifican ocurrencias editables dentro de su función y revisión de superficie. El árbol compartido mantiene su procedencia en una tabla lateral.

La serialización canónica ordena las funciones por nombre ASCII, conserva orden de parámetros y operandos y omite rangos, etiquetas de filas y trivia. Ejemplo de subárbol normalizado para el primer programa aritmético: `Print(Add(Int(2),Mul(Int(3),Int(4)))) : unit`. Las cinco variantes deben producir una serialización idéntica. Este criterio comprueba estructura además de salida y evita que una coincidencia fortuita del oráculo esconda una traducción incorrecta.

### Diagnósticos y edición localizada

Rangos semiabiertos de bytes UTF-8, índices desde cero. Un error global puede tener rango nulo. Los consumidores usan códigos estables, fase, sujeto y tipos estructurados. Ejemplo propuesto para `print(true+1)` donde `true` ocupa los bytes [6,10) del fragmento:

~~~json
{"schema":1,"severity":"error","phase":"type","code":"T_OPERAND","subject":["fn","main"],"span":{"start":6,"end":10},"expected":["int"],"actual":"bool","message":"El operando izquierdo debe ser int."}
~~~

La interfaz de edición propuesta identifica la entidad y la revisión base. Para reparar un cuerpo, un agente puede recibir su firma, las firmas de las funciones referenciadas, el cuerpo y los diagnósticos locales. Al cambiar una firma se vuelven a comprobar los llamadores; al cambiar únicamente un cuerpo con firma idéntica basta revalidar ese cuerpo para tipado y volver a ejecutar las pruebas afectadas para comportamiento. Un parche sobre revisión obsoleta falla antes de modificar el módulo. Son hipótesis de diseño que se evaluarán midiendo los tokens de contexto y la corrección después del cambio.

## Vectores de conformidad para la implementación

| Caso | Observación exigida |
|---|---|
| `false && (1/0==0)` | `false`, sin trampa |
| `if(true,1,"x")` | Error estático de ramas incompatibles |
| `seq(print("a"),print(1/0))` | Salida `a\n` y `R_ZERO` |
| `let(x,x,1)` sin enlace exterior | Nombre desconocido en el inicializador |
| Función `int` cuyo cuerpo imprime `1` | Error estático de resultado |
| Reordenar dos funciones mutuamente recursivas | Mismas firmas, IDs e IR canónica |
| Evaluar con una unidad de combustible el cuerpo `print(1)` | `R_FUEL` antes del literal, salida vacía |
| Recursión sin caso base bajo el perfil de referencia | Trampa de cuota, sin desbordar la pila del anfitrión |
