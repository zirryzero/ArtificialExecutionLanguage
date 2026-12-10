# Agente compacto alfa

[English](../en/compact-agent-alpha.md) · [Node Engine](node-engine-alpha.md)

Este adaptador experimental implementa un subconjunto restringido sin anotaciones de exp12-packed y el contenido de parches individuales exp15. No añade un selector de producción ni modifica los cinco frontends existentes. Compila con Rust estable:

~~~sh
cargo build --locked --bin axl-agent
cargo run --locked --bin axl-agent -- examples/packed_repair.axl
~~~

Introduce un comando por línea:

~~~text
v
r
i 2
p 0 4 3
r
q
~~~

Esperado: la primera ejecución produce R_ZERO en el nodo 2; la inspección muestra el divisor 4; el parche confirma la revisión 1; la segunda ejecución imprime 4 seguido de LF en la observación JSON. No se regenera la fuente. El proceso conserva el módulo verificado hasta EOF o q.

## Subconjunto de gramática compacta

Las cabeceras son f/N=cuerpo (alias f,g,h,j; N=0..5). Los parámetros implícitos son a,b,c,d,e en orden. La expresión final es una entrada unit. El escáner de coincidencia máxima reconoce enteros decimales con signo, cadenas, palabras ASCII minúsculas, operadores fijos, ? (if), p (print) y l:x (let). Los locales son letras minúsculas individuales excepto f,g,h,j,p. Separa palabras/números adyacentes cuando sea necesario; - seguido de dígito es un literal negativo, no resta. Cada cuerpo ocupa una línea. Palabras admitidas: true, false, unit, neg, not, seq. El parser exp07 existente comprueba aridad, alcance, tipos y diagnósticos. También se aplican límites de bytes y tokens expandidos. Los rangos posteriores corresponden a <packed-expanded>, no al texto original. Una inferencia ambigua requiere otro frontend soportado; este subconjunto no admite anotaciones de tipo ni nombres de función originales arbitrarios.

## Protocolo de sesión única

| Comando | Significado |
|---|---|
| v | Revisión, versión de protocolo, cantidad |
| f NOMBRE | ID de raíz de función |
| i ID | Inspeccionar nodo e IDs hijos |
| r | Ejecutar main verificado actual |
| p REV ID VALOR | Reemplazo atómico de literal u operador; revisión obligatoria |
| u REV | Reversión de un nivel; revisión obligatoria |
| q | Finalizar sesión |

Usa literales JSON escalares para parches de valores (incluidas cadenas entre comillas), símbolos para operadores binarios y neg/not para unarios. Los IDs pertenecen a una sesión; no se transfieren. Las revisiones son cadenas decimales en las respuestas. Se exige espacio ASCII entre campos y se limita cada comando a 64 KiB. El cliente debe seguir la revisión actual e inspeccionar los IDs reales; los IDs de una referencia externa renombrada no necesariamente coinciden. El binario recibe un único archivo fuente indicado explícitamente. No ofrece otros efectos de anfitrión. No es un sandbox del SO. El intérprete vuelve a ejecutar el programa completo; no hay caché de ejecución, servidor de red ni almacenamiento persistente. La reutilización de contexto de exp16 aquí consiste en conservar módulo y revisión, no en una gramática nueva ni ejecución incremental.

## Evidencia y límites

El experimento anterior de diez tareas midió 263 frente a 309 tokens de fuente o200k_base (14,9% menos) para packed frente a exp05, sin mapas de nombres, documentación ni prompts. Incluyendo mapas externos de nombres originales, packed subió a 318 tokens. Diez contenidos de parches individuales midieron 69 frente a 310 tokens de fuente completa (77,7% menos); se excluyen inspección real, respuestas de error y demás envoltorio del protocolo. No se ha demostrado generación con IA real, superioridad de latencia ni ahorro de flujo completo. Las pruebas cubren los diez programas compactos medidos contra exp05 renombrado, entradas inválidas y reparación/reversión. El adaptador no implementa mapas de nombres públicos originales. CI debe pasar antes de integrar.

Reproduce el experimento de tokens de fuente desde la raíz con `cd benchmarks`, `npm ci --ignore-scripts` y `node phase4c/measure.mjs`. La fixture compartida de diez casos se usa tanto en las pruebas Rust como en el script de tokenización. También mide un control exp05 con los mismos identificadores renombrados y la palabra real `print`, para separar el efecto de los alias del de la codificación. La suite inicia el proceso real axl-agent y comprueba reparación JSONL entre comandos.
