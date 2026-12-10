# Cinco representaciones candidatas

Se mantiene la misma cabecera de función en las cinco para controlar el coste de las firmas. Cada ejemplo imprime 14 y se reduce al árbol `Print(Add(2,Mul(3,4)))`. El identificador de superficie y su revisión viajan en la configuración del experimento. [Gramáticas completas](grammar.ebnf) · [Corpus de programas completos](../benchmarks/corpus.json)

| Candidata | Programa completo | Hipótesis y error que interesa medir |
|---|---|---|
| Infija | `main():unit=print(2+3*4)` | La precedencia reduce delimitadores. Al editar el operador de un subárbol puede cambiar la agrupación de sus vecinos. Sirve como control familiar. |
| Árbol parentizado | `main():unit=(print (+ 2 (* 3 4)))` | Cada subárbol tiene límites visibles. Medir cierres ausentes y tokens adicionales por anidamiento. |
| Prefija de aridad | `main():unit=print + 2 * 3 4` | El operador anuncia qué hijos faltan. Una firma o aridad errónea puede desplazar la interpretación del resto de la línea. |
| Posfija de aridad | `main():unit=2 3 4 * + print` | El siguiente operador consume árboles completos. Una permutación de dos operandos del mismo tipo puede pasar la comprobación y fallar en la prueba funcional. |
| Filas direccionables | Véase la fuente exacta debajo de la tabla. | Una edición puede identificar un nodo por clave, aun tras reordenar filas. Hay que medir cuánto cuestan las claves, su contexto y las referencias rotas. |

En la representación por filas, la primera clave indica dónde empieza la evaluación.

~~~text
main():unit=root | root print sum | sum + a prod | a 2 | prod * b c | b 3 | c 4
~~~

### Una misma rama en tres notaciones

~~~text
max(a:int,b:int):int=if(a>b,a,b)
max(a:int,b:int):int=if > a b a b
max(a:int,b:int):int=a b > a b if
~~~

Cada línea es una definición alternativa. Las tres producen `If(Gt(Ref(a),Ref(b)),Ref(a),Ref(b))`. Las ramas se construyen durante el análisis y se elige una sola al ejecutar, incluso en posfija. En filas, una referencia que apunta al mismo nodo desde dos padres se rechaza. Para reutilizar un valor se declara un enlace, lo que hace explícita la evaluación única.

### Una modificación que distingue a las candidatas

Para cambiar `3*4` por `3*(4+1)`, infija introduce agrupación, árbol sustituye una hoja por una lista, prefija sustituye `4` por `+ 4 1` y posfija por `4 1 +`. En filas se conserva `prod` y su hijo `c`; la definición `c 4` se reemplaza por `c + old step | old 4 | step 1`. Los ancestros y la referencia al producto conservan sus claves. La futura prueba pedirá aplicar el cambio sobre una revisión exacta y comprobará que el resultado es 17. El coste de referenciar, validar y transmitir el parche forma parte de la métrica.
