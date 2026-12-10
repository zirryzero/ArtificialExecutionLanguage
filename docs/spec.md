# AXL 0.1 — contrato del núcleo semántico

**Estado.** La semántica v1 acepta IR construida en Rust y programas compilados con cinco superficies de producción: `infija@1`, `exp04@1`, `exp05@1`, `exp07@1` y `arbol@1`. Las gramáticas restantes (`prefija`, `posfija`, `filas`) conservan su función de control experimental. Ninguna superficie constituye aún sintaxis definitiva. La edición incremental sigue en investigación.

## Frontends de producción (`infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`)

Una línea contiene una definición de función o una expresión de entrada. Las líneas vacías se ignoran. La expresión de entrada solo puede aparecer al final, debe tener tipo `unit` y normaliza a una función `main():unit`. Es un error combinarla con una definición explícita de `main`. El frontend recolecta todas las cabeceras antes de resolver cuerpos (admitiendo referencias adelantadas y recursión mutua) e infiere tipos de expresiones y enlaces locales.

- **`infija@1`:** exige tipos explícitos en todos los parámetros y resultados de firma; omitirlos produce `T_SIGNATURE`.
- **`exp04@1`:** comparte la gramática de expresiones de `infija@1` y hace opcionales las anotaciones `:tipo` en parámetros y resultados, resolviéndolas mediante inferencia monomórfica determinista compartida.
- **`exp05@1`:** hereda la inferencia de firmas de `exp04@1` y añade operadores compactos amigables para tokenizadores: condicional ternario (`cond?si:no`), enlace compacto (`id=init;cuerpo`) y secuencia compacta (`a;b`), manteniendo compatibilidad con `if(...)`, `let(...)` y `seq(...)`.
- **`exp07@1`:** notación prefija de aridad fija sin paréntesis en cuerpos, con descubrimiento de aridades de funciones en dos pasadas (referencias adelantadas, recursión y recursión mutua), segmentación determinista de operandos (`P_EOF` ante operandos faltantes y `P_TRAILING` ante sobrantes), enteros negativos contiguos (`-42`) diferenciados de la resta binaria (`- a b`), e inferencia monomórfica con anotaciones opcionales.
- **`arbol@1`:** representación explícita en árbol S-expresión (`(op arg...)`, `(@fn arg...)`, `(let:x init cuerpo)`), enteros negativos contiguos diferenciados de `(- a b)`, aridades exactas verificadas en parseo y resolución, soportando firmas explícitas y opcionalmente inferidas más entrada implícita.

La inferencia monomórfica propaga restricciones exactas sobre `{int, bool, str, unit}` (incluyendo la restricción no-`unit` para `==`, `!=` y `print`) mediante unificación acotada. Nunca adivina un tipo indeterminado: cualquier parámetro, resultado o enlace que permanezca sin tipo concreto tras propagar restricciones produce `T_AMBIGUOUS` (fase `type`, salida `2`), exigiendo una anotación explícita. Los conflictos de tipo producen `T_MISMATCH` o `T_UNIT_OPERAND`. Programas equivalentes en las cinco superficies deben producir IR canónica, salida, valores, trampas y combustible idénticos.

Las precedencias binarias de menor a mayor son disyunción, conjunción, igualdad, orden, suma/resta y producto/división/resto. Cada nivel binario asocia a izquierda. Los prefijos tienen mayor precedencia. El signo menos inmediatamente anterior a un token decimal forma un literal firmado; aplicado a una expresión compuesta produce un nodo de negación. La agrupación carece de coste semántico. Cada nodo emitido recibe un rango de bytes de origen.

El frontend sella la IR exclusivamente mediante `axl::verify`. La representación canónica, el combustible y el orden observable pertenecen al núcleo. [Límites y comandos](benchmark-invocation.md)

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

La máquina abstracta mantiene marcos de llamada, expresiones pendientes, entorno de enlaces, combustible y una secuencia de bytes de salida. Empieza evaluando el cuerpo de `main` con entorno vacío. Una llamada evalúa sus argumentos de izquierda a derecha, crea un marco con los valores obtenidos y devuelve el valor del cuerpo al llamador. La implementación usa marcos y continuaciones explícitos en Rust.

- Un literal produce su valor. Una referencia recupera el valor ya calculado. `Let` evalúa el inicializador una sola vez y luego el cuerpo en el entorno extendido. `Seq` completa la primera expresión antes de comenzar la segunda.
- `If` evalúa la condición y exactamente una rama. `&&` omite el operando derecho cuando el izquierdo es falso, `||` cuando es verdadero. Los demás operadores evalúan los operandos de izquierda a derecha. Las cinco notaciones respetan el orden de hijos de la IR, incluido el recorrido de un programa escrito en filas.
- Cada operación entera se calcula en los enteros matemáticos y comprueba el intervalo [−2⁶³, 2⁶³−1]. La división trunca hacia cero. El resto es `a − trunc(a/b) × b` calculado matemáticamente. Así, `−7 % 3 = −1` y `MIN % −1 = 0`. `MIN / −1` y la negación de `MIN` producen `R_OVERFLOW`. División o resto con divisor cero producen `R_ZERO`. Un literal fuera del intervalo genera `T_LITERAL_RANGE` durante la comprobación. En infija el signo menos aplicado directamente a una magnitud literal forma el literal firmado antes de validar su rango.
- Las cadenas contienen valores escalares Unicode. Se comparan por secuencia exacta, sin normalización. `Print` evalúa su argumento, añade su representación y un LF. Los enteros se escriben en decimal sin ceros iniciales, los booleanos como `true` o `false` y las cadenas por sus bytes UTF-8 decodificados. Una trampa detiene el programa y conserva la salida de impresiones anteriores.
- El perfil de referencia asigna 100 000 unidades de combustible, 256 marcos activos contando `main` y 1 MiB de salida. Cada entrada a un nodo de expresión consume una unidad antes de visitar hijos, incluidos literales y referencias. La entrada implícita en `main` no añade un nodo `Call`. Las ramas omitidas cuestan cero. Superar el límite de marcos se comprueba después de evaluar los argumentos y antes de entrar al cuerpo. Cada impresión reserva toda la línea después de evaluar el argumento, para que los errores de cuota no dejen líneas parciales. La ejecución produce `R_FUEL`, `R_DEPTH` o `R_OUTPUT` al intentar exceder el límite correspondiente. El perfil y la versión semántica forman parte de cada resultado.
- Para una IR verificada, mismo perfil y entrada vacía, el contrato observable es el par (bytes de salida, terminación normal o código de trampa). Reloj, aleatoriedad, entorno, archivos, red, orden de tablas hash y servicios de IA quedan fuera del modelo de ejecución. Los fallos del dispositivo de salida son fallos del anfitrión, diferenciados de las trampas del programa.

## Contrato entre componentes

| Etapa de arquitectura | Entrada → salida | Responsabilidad |
|---|---|---|
| Selector y frontend por superficie | (revisión explícita, UTF-8) → AST de superficie con rangos | Lexer y parser adecuados a cada gramática. Las formas de aridad implícita leen todas las cabeceras antes de segmentar cuerpos. |
| Normalización | AST de superficie → árbol común sin tipos + mapa de procedencia | Traducir notación, agrupar por precedencia, reconstruir operandos y retirar etiquetas de filas. Conservar cada ocurrencia y el orden de los hijos. |
| Resolución y tipado | Árbol común + firmas → IR estructurada con tipos e IDs | Resolver alcance y comprobar aridades, operadores y resultados. |
| Verificador independiente | IR construida → módulo verificado o diagnósticos | Validar referencias, alcance, unicidad, número y orden de hijos, anotaciones y firma de entrada. Solo un módulo verificado puede ejecutarse. |
| Intérprete | Módulo verificado + perfil → observación | Implementar las reglas anteriores. |
| CLI prevista | `axl check`, `axl ir`, `axl run` | Compartir la misma biblioteca. `ir` proyecta la IR en un formato canónico versionado. `run` entrega salida de programa por stdout y diagnósticos por stderr. |

El identificador externo de una función es la tupla (`fn`, nombre) y el de un enlace (`bind`, función, nombre). La serialización usa componentes separados. Se pueden internar las tuplas en índices densos durante una sesión. Estos índices nunca salen como identidad persistente. Insertar otra función, añadir un hermano, reformatear o cambiar de superficie conserva los IDs existentes. Renombrar cambia la clave, por lo que una operación futura de renombrado deberá aportar una correspondencia explícita. Las etiquetas de filas identifican ocurrencias editables dentro de su función y revisión de superficie. El árbol compartido mantiene su procedencia en una tabla lateral.

La serialización canónica ordena las funciones por nombre ASCII, conserva orden de parámetros y operandos y omite rangos, etiquetas de filas y trivia. Ejemplo de subárbol normalizado para el primer programa aritmético: `Print(Add(Int(2),Mul(Int(3),Int(4)))) : unit`. Las cinco variantes deben producir una serialización idéntica. Este criterio comprueba estructura además de salida y evita que una coincidencia fortuita del oráculo esconda una traducción incorrecta.

### Diagnósticos y edición localizada

Rangos semiabiertos de bytes UTF-8, índices desde cero. Un error global puede tener rango nulo. Los consumidores usan códigos estables, fase, sujeto y tipos estructurados. Ejemplo para `print(true+1)` donde `true` ocupa los bytes [6,10) del fragmento:

~~~json
{"schema":1,"severity":"error","phase":"verify","category":"verification","code":"T_OPERAND","subject":["fn","main"],"span":{"source":"fragmento","start":6,"end":10},"expected":["int"],"actual":"bool","detail":{"node":0},"message":"Incompatible expression type"}
~~~

La interfaz de edición propuesta identifica la entidad y la revisión base. Para reparar un cuerpo, un agente puede recibir su firma, las firmas de las funciones referenciadas, el cuerpo y los diagnósticos locales. Al cambiar una firma se vuelven a comprobar los llamadores; al cambiar únicamente un cuerpo con firma idéntica basta revalidar ese cuerpo para tipado y volver a ejecutar las pruebas afectadas para comportamiento. Un parche sobre revisión obsoleta falla antes de modificar el módulo. Son hipótesis de diseño que se evaluarán midiendo los tokens de contexto y la corrección después del cambio.

## Vectores de conformidad para la implementación

Los vectores ampliados de fase 1 se fijaron antes de implementar el verificador. [Vectores](conformance.md)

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

## API y formatos implementados en fase 1

`verify(Program)` toma posesión de funciones con cuerpos previamente anotados. Valida IDs nominales ASCII no vacíos, unicidad, árbol completo, referencias por ID y ámbito léxico. La arena acepta índices en cualquier orden; cada ocurrencia tiene exactamente un padre salvo la raíz. Se rechazan ciclos, nodos compartidos, nodos huérfanos y procedencias para posiciones inexistentes. Los tipos de enlaces `let` se obtienen del inicializador; el verificador recalcula las restricciones de tipo independientemente de quien construyó la IR.

`run(profile)` usa `main`. `invoke(id,args,profile)` exige una firma verificada y valores posicionales de tipo exacto. Una llamada externa inválida devuelve diagnóstico de anfitrión con combustible cero. Un perfil con profundidad cero rechaza el marco inicial con `R_DEPTH`. Las cuotas se aplican por invocación. `Outcome` conserva el valor o diagnóstico, la salida anterior al fallo, el perfil, la versión semántica y los nodos evaluados. `write_output` permite exportar la traza y detectar fallos del dispositivo.

**IR canónica v1.** El documento JSON compacto UTF-8 contiene `schema`, `semantics` y `functions`. Las claves de objeto se ordenan lexicográficamente. Cada función contiene `id`, `params` ordenados, `result` y `nodes` en preorden desde la raíz (índice canónico cero). Un nodo se codifica como `[tipo,[operación,...metadatos],[índices_de_hijos]]`. Los enteros son números decimales exactos de 64 bits; un lector externo debe preservar esa precisión. Literales de tipo unit llevan `null`. Los metadatos identifican literal, enlace o destino de llamada. Identidad de declaración, posición en la arena y rango de fuente cumplen funciones distintas.

**Diagnósticos v1.** `verify` falla con el primer error. El campo `category` distingue `verification`, `trap`, `resource` y `host`. El sujeto identifica la función; `detail` puede incluir nodo, enlace calificado, aridades, argumento o error del sistema operativo. `expected` es una lista vacía cuando el error no es de tipo y `actual` puede ser nulo. Los offsets son bytes validados contra el texto suministrado al crear `Origin`. Un fallo global o de anfitrión puede carecer de procedencia. El esquema enumera los códigos que emite esta versión. [Esquema JSON](diagnostic-v1.schema.json)
