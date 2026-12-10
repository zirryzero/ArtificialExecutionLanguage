# Laboratorio de AXL — ensayo de tokenización 0

**Unidad de medida.** Un programa completo, incluido `main` cuando lo requiere su lenguaje. Seis tareas por siete variantes por tres codificaciones dan 126 observaciones. Los textos fueron preparados como corpus fijo. El oráculo de cada caso describe su salida esperada. La presente corrida solo tokeniza y comprueba que cada secuencia se puede decodificar exactamente al texto original.

## Resultados medidos

Cada celda suma **seis** programas tokenizados por separado.

| Codificación | Infija | Árbol | Prefija | Posfija | Filas | Rust | Python |
|---|---:|---:|---:|---:|---:|---:|---:|
| p50k_base | 153 | 148 | 128 | 127 | 308 | 195 | 114 |
| cl100k_base | 125 | 151 | 133 | 125 | 300 | 145 | 101 |
| o200k_base | 124 | 150 | 132 | 124 | 299 | 146 | 100 |

Con `o200k_base`, infija y posfija usan 22 tokens menos que Rust (15,1 %) y 24 más que Python (24,0 %). En `p50k_base`, la posfija necesita 26 tokens menos que la infija. El ejemplo de cortocircuito usa **78 bytes UTF-8** tanto en prefija como en posfija y produce **34 y 33 tokens**, respectivamente, con `o200k_base`. El número de bytes por sí solo habría ocultado esa diferencia.

Los tres vocabularios pertenecen a la familia de tokenizadores de OpenAI. `cl100k_base` y `o200k_base` se asocian, por ejemplo, con GPT-4 y GPT-4o, respectivamente. `p50k_base` sirve de contraste histórico para modelos de código. Se usaron las tablas de `js-tiktoken` 1.0.21 con Node v22.20.0. No hay llamadas a modelos en esta medición. [Mapa oficial de modelos](https://github.com/openai/tiktoken/blob/main/tiktoken/model.py) · [Tokenizador de referencia](https://github.com/openai/tiktoken)

### Alcance de la comparación

El corpus incluye texto Unicode, precedencia, llamada con dos parámetros, recursión, alcance, impresión ordenada y cortocircuito con un divisor cero en la rama omitida. Los nombres de funciones y variables compartidas, literales y algoritmos se mantienen entre candidatas. Rust y Python usan formas breves válidas en su lenguaje, incluidas la entrada implícita del script de Python y sus parámetros sin anotación. La envoltura de `main` pesa especialmente en tareas pequeñas. Los ejemplos sirven como controles de tarea, sin equiparar el sistema de tipos ni el comportamiento para todos los enteros de los tres lenguajes.

El corpus pequeño, la elección de etiquetas de filas, el espaciado y la familiaridad del modelo con cada notación pueden cambiar la clasificación. Los totales describen estos textos exactos. Latencia de generación, reintentos, compilación y corrección de generaciones figuran como `null`. Tampoco se infieren FLOPs, energía ni coste monetario de los conteos.

## Reproducir

Desde el directorio `benchmarks` con Node y npm:

~~~sh
npm ci --ignore-scripts
npm run measure
node measure.mjs --verify
~~~

Para comprobar el resultado guardado, basta ejecutar `npm ci --ignore-scripts` y luego `node measure.mjs --verify` antes de regenerar. El lockfile fija las versiones e integridad de las dependencias. Después de instalarlas, la medición funciona sin red.

- `corpus.json` conserva la descripción, la salida esperada y la cadena fuente exacta. Se tokeniza el valor del campo una vez decodificado el JSON, con LF internos, sin salto final, tokens especiales, delimitadores de chat, instrucciones ni prompt.
- `results.json` conserva versión de Node, integridad del paquete, codificaciones, sumas y registros individuales con SHA-256 del texto, bytes y tokens. El hash del corpus se calcula sobre su representación JSON compacta en orden de inserción para no depender de CRLF en el archivo contenedor.
- `measure.mjs` valida las variantes, comprueba la decodificación y recalcula los resultados desde los textos guardados. `--verify` compara con la corrida archivada sin escribir. En la fase de generación, el esquema se extenderá con el manifiesto definido en el [plan experimental](../docs/plan.md).

## Ensayo separado de entrada implícita

Con las dependencias instaladas, ejecutar `node implicit-entry.mjs --verify` en este directorio. Para regenerar el resultado, ejecutar `node implicit-entry.mjs`. El script exige exactamente una cabecera `main():unit=` al principio de una línea por programa infijo, quita solo esa cabecera y vuelve a tokenizar el programa completo con `o200k_base`. Conserva las funciones auxiliares y sus saltos de línea.

Resultado local: 124 tokens antes y 100 después, una reducción de 24/124 (19,35 %) en este corpus. Cada una de las seis parejas ahorra cuatro tokens. El archivo de resultados incluye las fuentes transformadas, hashes de entrada, integridad del paquete y conteos individuales. Se midió una transformación de textos de referencia; el núcleo implementado requiere `main():unit`. [Datos del ensayo](implicit-entry.json)
