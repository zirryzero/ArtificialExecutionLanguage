# exp14 — construcción directa de grafos tipados

[English](../en/exp14-alpha.md)

El frontend experimental exp14@1-alpha construye directamente la IR semántica tipada, sin parser textual tradicional ni inferencia de tipos. Cada línea no vacía es un registro JSON de función: [nombre, parámetros, tipo de resultado, índice raíz, filas de nodos]. Los parámetros son [nombre,tipo]. Una fila de nodo es [tipo,operación,...operandos]. Su posición desde cero es su índice de construcción local a la función. Se permiten referencias hacia filas posteriores. Los identificadores son ASCII de hasta 256 bytes. Tipos i (int), b (bool), s (str), u (unit).

~~~text
["main",[],"u",3,[["i","l",12],["i","l",3],["i","/",0,1],["u","p",2]]]
~~~

Imprime 4. Los literales usan enteros JSON exactos, booleanos, cadenas o null. Los operandos de otras operaciones son índices de nodos, salvo nombres de bindings y funciones.

| Operación | Operand​​os |
|---|---|
| l | literal escalar |
| r | nombre de binding |
| c | función, cero o más índices de argumentos |
| b | binding, inicializador, cuerpo |
| ? | condición, rama verdadera, rama falsa |
| s | primero, segundo |
| p | hijo imprimible |
| neg, not | hijo |
| + - * / % == != < <= > >= && y OR lógico | dos índices |

OR lógico usa dos barras verticales ASCII. Se representan todas las operaciones de core@1. Cada nodo requiere su tipo de resultado. Se exige main explícita sin parámetros y con resultado unit. El verificador independiente rechaza referencias ausentes, hijos repetidos, ciclos, nodos huérfanos, ámbitos/firmas inválidos y tipos incorrectos. El núcleo actual representa árboles de ocurrencias y un grafo de llamadas, no DAG arbitrarios con nodos compartidos. Los índices de construcción no son IDs de edición estables; EditSession los asigna aparte. No se inventan posiciones de origen.

~~~sh
cargo run --locked --bin axl-agent -- --graph examples/graph_factorial.axl
cargo run --locked --bin axl -- run --surface exp14@1-alpha examples/graph_factorial.axl
~~~

El agente admite los comandos exp15 y exp18 existentes. La lista de superficies de referencia permanece intacta para los contratos anteriores; exp14 es un selector experimental explícito.

Se conservan los límites por defecto: 1 MiB de fuente, 100.000 tokens léxicos JSON (puntuación y escalares completos), 1.024 funciones, 128 parámetros/argumentos, 50.000 nodos, profundidad 32 (máx. 48), cadenas de 64 KiB. El parser JSON tiene su propio límite de anidamiento. La profundidad lógica se comprueba iterativamente. El benchmark de código grande usa un presupuesto léxico explícito de 300.000 solo para las tablas de grafo, registrado en los resultados, porque las aristas explícitas requieren más tokens léxicos. No se relajan los límites predeterminados. Sin nuevas dependencias ni cambios semánticos del núcleo.

Code-scale compara las cinco superficies de referencia, packed original donde aplica, packed indexado, posicional, tablas de grafo, Python y Rust; verifica compilación, ejecución y equivalencia canónica antes y después de editar. Son programas sintéticos deterministas, no pruebas de generación con modelos reales.
