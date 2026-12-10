# Experimentos de packed escalable y edición compacta

[English](../en/scalable-exp-alpha.md)

exp12-packed@2 amplía la gramática packed opcional. Los alias de cuatro dígitos @0000 a @9999 se traducen a nombres canónicos f0000 a f9999. La cabecera @0000/1=CUERPO declara un parámetro. Una llamada consume exactamente cuatro dígitos después de @; los dígitos siguientes inician un operando. Se conservan f,g,h,j. Los tokens posicionales opcionales estilo exp13, $0 a $4, representan a hasta e; su posición debe estar dentro de la aridad declarada. $ consume un dígito. Siguen vigentes los límites de 1.024 funciones totales (incluida main), 50.000 nodos, profundidad predeterminada 32 y cinco parámetros packed. No incluye módulos separados ni construcción general de grafos.

~~~sh
cargo run --locked --bin axl-agent -- --packed2 examples/packed_indexed.axl
~~~

Los comandos compactos opcionales exp18@1-alpha usan prefijo x:

| Comando | Respuesta |
|---|---|
| x v | =[protocolo,revisión,cantidad de nodos] |
| x i ID | =[id,tipo,clase,dato,hijos] |
| x at NOMBRE RUTA | Inspección por ruta desde raíz |
| x find REV NOMBRE JSON | =ID de una ocurrencia literal exacta y única |
| x p REV ID VALOR | ="nueva revisión" |
| x pa REV NOMBRE RUTA VALOR | Parche de literal/operador por ruta |
| x u REV | ="nueva revisión" |

RUTA es - para raíz o índices de hijos desde cero separados por puntos, hasta 48. Los nombres de función son canónicos, como f0000. Tipos i/b/s/u: int/bool/str/unit. Clases l/r/c/b/?/s/p/u/o: literal/ref/call/binding/if/seq/print/unary/binary. Datos enteros y revisiones siguen siendo cadenas decimales. Errores !CÓDIGO; una búsqueda ambigua devuelve !E_AMBIGUOUS sin elegir un candidato. La búsqueda se limita a una función y comprueba revisión. Las inspecciones consultan la revisión actual; toda mutación delega en el verificador existente y exige revisión. Los diagnósticos completos y parches estructurales siguen disponibles mediante los comandos originales. No cambia semántica, caché ni política de recursos.

El benchmark code-scale compara fuentes indexed y positional con el corpus previo, y mide intercambios reales de inspección anterior, búsqueda de literal único y parche por ruta. La ruta directa supone conocerla; la búsqueda supone conocer función y literal anterior. Sin generación de LLM, compresión arbitraria ni afirmación de superioridad general. Se reproduce en el job corpus de Semantic core.
