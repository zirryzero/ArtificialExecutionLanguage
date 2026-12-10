# Inicio rápido y referencia del lenguaje

[English](../en/guide.md) · [Español](../es/guide.md) · [Documentación](README.md) · [AXL](../../README.es.md)

## Compilar y ejecutar

Requisitos: Git y Rust/Cargo estable compatible con la edición 2024. El núcleo y el CLI no requieren Python, Node.js, GPU ni modelo de IA. Python y Node.js se usan en el laboratorio separado de benchmarks.

~~~sh
git clone https://github.com/zirryzero/ArtificialExecutionLanguage.git
cd ArtificialExecutionLanguage
cargo build --locked --release --bin axl
cargo run --locked --bin axl -- --version
cargo run --locked --bin axl -- run --surface exp05@1 examples/exp05_factorial.axl
~~~

En Linux/macOS el binario release es target/release/axl; en Windows es target/release/axl.exe. Los comandos siguientes usan Cargo para facilitar la portabilidad.

## Cinco superficies ejecutables

Cada ejemplo imprime 120 para el factorial de 5. Selecciona la revisión exacta mediante --surface. No se ha elegido una sintaxis definitiva.

### infija@1

Firmas explícitas.

~~~text
fact(n:int):int=if(n<=1,1,n*fact(n-1))
print(fact(5))
~~~

### exp04@1

Inferencia monomórfica de firmas.

~~~text
fact(n)=if(n<=1,1,n*fact(n-1))
print(fact(5))
~~~

### exp05@1

Infija compacta, ternario, enlace y secuencia.

~~~text
fact(n)=n<=1?1:n*fact(n-1)
print(fact(5))
~~~

### exp07@1

Prefija de aridad fija.

~~~text
fact(n)=if <= n 1 1 * n fact - n 1
print fact 5
~~~

### arbol@1

Árbol explícito de expresiones S.

~~~text
fact(n:int):int=(if (<= n 1) 1 (* n (@fact (- n 1))))
main():unit=(print (@fact 5))
~~~

## Semántica del núcleo

Un módulo contiene funciones con nombre. Cada cuerpo es una expresión y su valor es el retorno. Una expresión final implícita debe ser unit y se convierte en main():unit. No la combines con un main explícito. Se admiten llamadas adelantadas y recursión mutua.

| Tipo | Significado |
|---|---|
| int | Entero con signo de 64 bits comprobado |
| bool | true / false |
| str | Cadena Unicode inmutable |
| unit | Sin valor de retorno significativo |

Operadores infijos: +, -, *, /, %, ==, !=, <, <=, >, >=, &&, || y los unarios - / !. La precedencia sigue la gramática; los operadores binarios de un mismo nivel asocian a izquierda. La conjunción y disyunción usan cortocircuito. La igualdad admite operandos int, bool o str del mismo tipo. El orden compara enteros. La división trunca hacia cero; el resto sigue esa división. El desbordamiento produce R_OVERFLOW; la división por cero, R_ZERO. MIN % -1 es cero. Las cadenas comparan secuencias exactas de escalares Unicode sin normalización.

Los valores son inmutables. Los nombres de funciones son únicos por módulo; los parámetros y enlaces locales son únicos por función, incluso en ramas hermanas. La inferencia es monomórfica, no genérica. Anota las firmas ambiguas en lugar de esperar que el compilador adivine.

### exp05@1

~~~text
tax(x)=v=x*19;v/100
print(tax(1000))
~~~

Devuelve un importe entero de impuesto e imprime 190. El enlace compacto es id=inicializador;cuerpo. La secuencia a;b exige que la primera expresión devuelva unit. El ternario condition?then:else evalúa solo la rama elegida. También funcionan if(c,t,e), let(x,a,b), seq(a,b).

La prefija usa let:x, neg, not, && y ||; el árbol usa (let:x a b), (neg a), (not a) y (@fn args...). Para consultar todas las producciones, revisa la [EBNF](../grammar.ebnf).

## CLI

~~~sh
cargo run --locked --bin axl -- check --surface exp05@1 examples/exp05_factorial.axl
cargo run --locked --bin axl -- ir --surface exp05@1 examples/exp05_factorial.axl
cargo run --locked --bin axl -- invoke --surface exp05@1 --function fact --args-json '[6]' examples/exp05_factorial.axl
~~~

| Comando | Salida exitosa |
|---|---|
| check | stdout vacío; verifica fuente |
| ir | JSON de IR canónica |
| run | Salida exacta del programa |
| invoke | Observación JSON, con resultado etiquetado |
| --version | Revisiones del paquete, superficies y núcleo |

El ejemplo invoke devuelve un int etiquetado con la cadena decimal 720. Invoke admite un arreglo JSON: booleanos, cadenas, null y enteros i64 exactos. Argumento entero portátil:

~~~json
[{"int":"-9223372036854775808"}]
~~~

El esquema de comunicación 1 usa status, value, output, fuel_used y code. Los enteros y el combustible de las observaciones son cadenas decimales. Conserva la precisión al consumir la exportación separada de IR canónica, que usa números enteros JSON.

| Código de salida | Significado |
|---:|---|
| 0 | Éxito |
| 2 | Fuente rechazada |
| 3 | Trampa de ejecución o agotamiento de recursos |
| 4 | Error de anfitrión, CLI o configuración |

Los diagnósticos usan campos estables phase/code, rangos semiabiertos opcionales de bytes UTF-8 e información estructurada de tipos. Las trampas conservan la salida previa.

## Límites de recursos

| Opción | Predeterminado |
|---|---:|
| --max-source-bytes | 1,048,576 |
| --max-tokens | 100,000 |
| --max-depth | 32 (max 48) |
| --max-functions | 1,024 |
| --max-parameters | 128 |
| --max-nodes | 50,000 |
| --max-string-bytes | 65,536 |
| --max-diagnostic-bytes | 4,096 |
| --fuel | 100,000 |
| --max-frames | 256 |
| --max-output-bytes | 1,048,576 |

Estos límites del lenguaje no son un sandbox del sistema operativo. Usa aislamiento separado de procesos, memoria y tiempo para ejecución no confiable. Detalles completos: [CLI contract](../benchmark-invocation.md).

## Rust API

~~~sh
cargo run --locked --example semantic
~~~

El ejemplo construye un programa tipado en Rust e imprime 42. Function::push crea nodos en la arena; verify(Program) sella un VerifiedModule; run/invoke lo ejecutan con un perfil explícito; canonical_json exporta IR canónica; Diagnostic::to_json exporta diagnósticos estructurados.

[Ejemplo Rust](../../examples/semantic.rs) · [Biblioteca](../../src/lib.rs) · [Especificación del núcleo](../spec.md)
