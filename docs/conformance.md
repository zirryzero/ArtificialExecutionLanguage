# Contrato de aceptación de fase 1

Orden de trabajo: fijar estos oráculos, construir IR y diagnósticos, verificar estructura y tipos, ejecutar con continuaciones, comparar perfiles y reproducir el ensayo de entrada implícita.

| Entrada construida en Rust | Resultado observable |
|---|---|
| Función duplicada, main ausente o main con parámetros/resultado distinto de unit | Diagnóstico de verificación de firma o identidad |
| Índice fuera de rango, nodo compartido, ciclo o nodo huérfano | Rechazo antes de ejecutar |
| Referencia al propio let en su inicializador o a un enlace de otra función | Error de alcance |
| Parámetro y let homónimos, incluso en ramas distintas | Error de identidad duplicada |
| Condición entera, ramas de tipos distintos, anotación de nodo falsa | Error con tipos esperados y real, incluso en una rama omitida |
| Invocar una función con 0, 1 o varios argumentos | Comprobación de la firma antes de consumir combustible |
| MIN % -1, -7 % 3, 7 % -3, MIN / -1, 1 / 0 | 0, -1, 1, R_OVERFLOW, R_ZERO |
| MAX + 1, MIN - 1, MAX * 2, -MIN | R_OVERFLOW en debug y release |
| false && trampa, true \|\| trampa; if con rama no tomada que imprime | Solo visitar los nodos elegidos |
| Dos argumentos con impresión y una llamada que agota profundidad | Ambas líneas preceden al diagnóstico de profundidad |
| print("é") con cuota 2 o 3 | Cero bytes y R_OUTPUT, o tres bytes con LF |
| Combustible 0 o 1 para print(1) | R_FUEL sin salida; con 2 se imprime la línea |
| Recursión directa y paridad por recursión mutua | Resultado por argumento; trampa acotada ante recursión infinita |
| Invertir orden de funciones, permutar arena o adjuntar procedencia | Mismos bytes canónicos |
| Árbol profundo y ciclos adversos | Terminación sin recursión sobre la pila de Rust |
| Intentar ejecutar IR sin verificar, o construir el sello desde otro crate | Error de compilación |
| Fuente con caracteres multibyte y controles | Rango alineado con UTF-8 y JSON decodificable |

## Reconciliación previa

El cuerpo es una expresión con resultado, según ADR 007. Se retiran los borradores de sentencias y retornos explícitos de fase 0. Un literal en la IR contiene ya un i64; la conversión de una magnitud textual y T_LITERAL_RANGE corresponderán al futuro frontend. Las identidades de esta fase son nominales. La proyección canónica distingue tipo, operador y orden, omite procedencia y remapea índices de arena. El invocador del anfitrión comprueba argumentos externos y cuenta el primer marco y el cuerpo igual que la entrada main.
