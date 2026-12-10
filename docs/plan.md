# Plan incremental y criterios de revisión

## Secuencia propuesta

| Hito | Entregable y dependencia | Condición para avanzar |
|---|---|---|
| 0. Revisión técnica | Especificación, EBNF, cinco candidatas, corpus fijo y mediciones. | Reproducir los conteos, revisar alcance de IDs, perfil de ejecución, métricas y decisión de financiar el piloto. |
| 1. Semántica ejecutable en Rust | Tipos, IR construida a mano, verificador, mapa de procedencia e intérprete con cuotas. Depende del contrato revisado. | Pasar vectores de conformidad, casos límite y pruebas negativas. Misma salida y trampa en debug/release y dos sistemas operativos. |
| 2. Primer recorrido completo | Implementar un frontend de árbol, por la delimitación explícita de cada nodo, como herramienta de referencia. Añadir lexer, AST, diagnósticos y `check/ir/run` con selector de superficie. | Pruebas unitarias de precedencia donde aplique, aridad, alcance y spans. Pruebas de integración de los tres comandos y sus códigos de salida. |
| 3. Equivalencia de frontends | Añadir infija y posfija, después prefija y filas, sin modificar reglas del intérprete. Expandir ejemplos a programas grandes. | Las cinco codifican al menos 100 árboles de prueba y producen exactamente la misma IR canónica, salida y trampa. 100 % de invariantes de identidad bajo inserción y reordenamiento en la suite. |
| 4. Laboratorio de generación y reparación | Adaptador de modelo independiente del compilador, manifiesto por intento, ejecutores de Rust/Python, oráculos ocultos y conjunto de edición. | Ensayo piloto reproducible con presupuestos y registros completos. Ejecutar código generado en un entorno aislado, con tiempo y recursos acotados. |
| 5. Decisión experimental | Comparación pareada por modelo, tarea y condición de contexto. | Aplicar los umbrales predefinidos. Conservar una frontera de opciones cuando generación completa y edición favorezcan superficies distintas. |

Al cerrar cada hito Rust se exigirán `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings` y `cargo test`. La fase 0 no tiene un frontend candidato que pueda superar estas pruebas de lenguaje.

## Protocolo de evaluación para generaciones reales

1. Congelar dos particiones por familia de tarea: desarrollo para ajustar el frontend y evaluación reservada para decidir. Propuesta inicial de evaluación: 30 tareas de generación y 30 de modificación de programas existentes, al menos dos modelos de familias distintas y cinco réplicas por tarea, lenguaje y modelo. Incluir desde un nodo hasta programas de múltiples funciones. Aumentar muestra si los intervalos son demasiado anchos. Mantener fuera del conjunto reservado los seis casos publicados.
2. Congelar en un manifiesto el enunciado común, guía mínima y ejemplos de cada lenguaje, oráculos y sus hashes, revisiones del lenguaje y del modelo, tokenizador, fecha, versiones de herramientas, hardware o proveedor, temperatura, top-p, límite de salida, semillas cuando existan, política de caché y límites de tiempo. Aleatorizar el orden de las variantes en bloques por tarea y modelo. Registrar condiciones frías y calientes por separado.
3. Permitir un intento inicial y hasta dos reintentos. El reparador recibe el mismo tipo de información en cada lenguaje: fuente anterior, diagnóstico y fallo público del oráculo si lo hay. El oráculo oculto determina el éxito final. Evitar revelar soluciones o pruebas reservadas en el mensaje de reparación. Registrar también truncamientos, tiempos agotados y fracasos tras los tres intentos.
4. Guardar un registro JSONL por intento con IDs de experimento, modelo, tarea, lenguaje, réplica e intento, prompt y respuesta íntegros o referencias por hash, programa extraído, estado del verificador, stdout, stderr, tiempo de compilación y ejecución, resultados de pruebas y revisión base del parche. Guardar la latencia hasta primer token y hasta respuesta completa con reloj monótono si el proveedor las expone. Incluir espera, reparaciones y validación en el tiempo hasta solución. Datos no observados usan `null`. Las repeticiones de una API remota son observaciones nuevas aun si comparten una semilla.
5. Aplicar `axl check`, `rustc` y `py_compile` como verificaciones de aceptación. Python cubre sintaxis/bytecode y no ofrece el mismo filtro estático. El oráculo funcional común compara salida, terminación y casos límite dentro del dominio compartido. Para funciones, usar un controlador de prueba y múltiples entradas ocultas que impidan aprobar por imprimir una constante. Registrar la sobrecarga del controlador aparte del código generado.
6. En edición, fijar revisión, cambio solicitado y comportamientos que deben conservarse. Comparar reemisión del programa y parche con contexto local. Contabilizar selección del objetivo, firmas, guía, revisión y todos los reintentos. Medir tamaño del cambio en tokens, entidades intactas con el mismo ID, éxito al aplicar el parche y regresiones.
7. Resumir por modelo y tipo de tarea. Calcular intervalos del 95 % con remuestreo pareado por tarea completa, manteniendo juntas sus réplicas y variantes. Fijar semilla y número de remuestreos (10 000). Seleccionar finalistas en desarrollo y contrastar en la partición reservada. Publicar denominadores y efectos absolutos además de porcentajes.

## Métricas y umbrales propuestos

Los umbrales son objetivos para aprobar 0.1. Los controles de generación son Rust y Python medidos en el mismo experimento. Para cada métrica de coste se toma el **menor** coste de los dos controles y para tasas se toma la **mayor** tasa. Se informa el resultado desglosado de ambos.

| Métrica | Definición | Criterio provisional |
|---|---|---|
| Coste en tokens por solución | Suma de tokens de entrada y salida **de todos los intentos**, incluidos fracasos, dividida por número de tareas-réplica resueltas; coste infinito si ninguna se resuelve. Publicar asimismo solo salida y desglose de caché. | Reducción ≥15 % en estimación puntual y límite superior del IC del cociente <1 para cada modelo de evaluación. |
| Contexto para editar | Mediana de tokens de entrada del primer intento de edición, incluida la recuperación de dependencias. | Reducción ≥20 %, con el mismo criterio de corrección funcional. |
| Aceptación inicial | Primeros intentos que pasan la verificación propia / primeros intentos solicitados. Reportar errores por fase. | ≥95 % en AXL. |
| Corrección funcional | Proporción que supera **todas** las pruebas ocultas en primer intento y, por separado, en hasta tres intentos. | En ambas tasas, límite inferior del IC de la diferencia frente al mejor control ≥−3 puntos porcentuales. |
| Latencia | Mediana y p95 del tiempo de pared desde primer prompt hasta solución o fin de presupuesto. Informar también tiempos de generación por intento y de casos exitosos. | Mediana ≥10 % menor, p95 ≤110 % del control y corrección dentro del margen anterior. |
| Reparación | Intentos adicionales totales / tareas-réplica iniciadas. Informar por separado agotamientos y fallos de infraestructura. | Media ≤0,30 y tasa de agotamientos ≤5 %. |
| Correctitud del núcleo | Equivalencia estructural de superficies, determinismo y regresiones en los oráculos. | 100 % de pruebas de conformidad y equivalencia. Un fallo bloquea la selección. |

Se registrarán tokens facturados y coste monetario con tarifa fechada cuando estén disponibles. Tiempo de GPU o energía requieren instrumentación del ejecutor. El coste de tokenizar un archivo mide una actividad distinta de generar el programa.

## Riesgos técnicos y decisiones que los detectan

| Riesgo | Mecanismo de detección y respuesta |
|---|---|
| Una abreviatura reduce bytes y aumenta tokens o errores | Analizar conteos por vocabulario, tareas reservadas y corrección por modelo. Revisar solo los alias que mejoren el coste total. |
| Una firma ausente desincroniza toda una línea prefija | Indexar cabeceras primero, delimitar funciones por línea y señalar el primer callee desconocido. Comparar reintentos con árbol parentizado. |
| La traducción posfija ejecuta demasiado pronto, o dos filas comparten un efecto | Reconstruir y verificar el árbol antes de ejecutar. Incluir ramas omitidas con trampa y pruebas de unicidad de padre. |
| Renumeración global invalida parches, o una caché acepta una firma antigua | Usar IDs nominales, revisión base, prueba de reordenamiento y grafo inverso de dependencias. Rechazar parches obsoletos atómicamente. |
| La semántica entera depende del perfil de Rust o de la máquina | Usar operaciones comprobadas, probar `MIN/-1`, resto con signo, desbordamientos y orden de efectos en debug y release. |
| Entradas profundas agotan la pila antes de emitir diagnóstico | Limitar tamaño de entrada y profundidad también en frontend y verificador. Ensayar entradas adversas en los límites. Usar pila explícita para ejecución. |
| La inferencia global amplía el contexto necesario para reparar un cuerpo | Mantener firmas explícitas y síntesis de tipos local. Medir el número de firmas recuperadas y tokens de contexto. |
| La guía, los selectores o las etiquetas favorecen a una superficie | Congelar materiales, comparar guía fría frente a reutilizada y publicar prompts, hashes y costes de direccionamiento. |
| Un programa que compila satisface un ejemplo por coincidencia | Usar suites ocultas, variación de entradas, comparación de trazas y controles independientes de las traducciones. |

**Decisiones para revisión.** Validar el alcance de identidad nominal ante cambios de nombre, la elección de retornos por expresión, el coste por nodo y el margen de no inferioridad funcional antes de iniciar el hito 1. La elección de una superficie de producción corresponde al hito 5.
