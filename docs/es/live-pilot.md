# Piloto con un modelo local

[English](../en/live-pilot.md) · [Español](../es/live-pilot.md) · [Documentación](README.md) · [AXL](../../README.es.md)

Estado: la herramienta está implementada y probada con un servidor simulado. **Todavía no hay resultados de ningún modelo real.**

El piloto responde una pregunta antes de invertir en un estudio mayor: con una guía corta y equivalente, ¿un modelo real escribe AXL correcto, y con cuántos tokens frente a Python?

## Ejecutar

Requiere Linux o WSL2 con bubblewrap, el [entorno del laboratorio](../../tools/benchmark/README.md) y un servidor local (Ollama, llama.cpp o vLLM). El entorno virtual de Python no puede estar dentro de `/tmp`, porque el aislamiento oculta esa carpeta. No hay llamadas de pago.

~~~sh
cargo build --locked --release --bin axl
export AXL_BIN="$PWD/target/release/axl"
cd tools/benchmark

# Solo el plan: no llama al modelo
.venv/bin/python -m generation_framework.pilot --model qwen2.5-coder:7b --out-dir ../../../axl-pilot-plan

# Ejecución real
.venv/bin/python -m generation_framework.pilot --model qwen2.5-coder:7b --out-dir ../../../axl-pilot --execute-live
~~~

Son 14 tareas en tres lenguajes (`exp05`, `infija` y Python): entre 42 y 126 llamadas, según los reintentos. Si se interrumpe, repite la orden con `--resume`. El resultado queda en `report.md`, y cada intento en `ledger.jsonl`.

## Diseño

- **Guías equivalentes.** Los tres lenguajes reciben los mismos cuatro ejemplos, que no son tareas del corpus. Las pruebas los compilan y ejecutan.
- **Punto de entrada.** AXL rechaza un programa sin entrada (`N_ENTRY`) y Python no la necesita. La guía lo explica y esos tokens cuentan contra AXL.
- **Controles del verificador.** Antes y después de generar, un programa correcto debe pasar y uno incorrecto debe fallar en cada lenguaje. Así un fallo del aislamiento detiene el piloto en vez de contarse como error del modelo.
- **Una sola réplica con temperatura 0.** Repetirla duplicaría datos sin añadir evidencia.
- **Tareas excluidas.** `semantic_modifications` describe cambios sobre un programa que la instrucción de generación no incluye.

## Regla de lectura

Está fijada en el código antes de tener resultados. Compara con Python, por tarea, con intervalos bootstrap del 95 %:

| Lectura | Condición |
|---|---|
| Incompleto | Faltan tareas o conteos de tokens |
| Modelo demasiado débil | Ninguno de los dos lenguajes llega a la mitad de las tareas |
| Menos correcto | Todo el intervalo de éxito está por debajo de Python |
| No concluyente | No se descarta una caída de éxito mayor de 10 puntos |
| Vale un estudio mayor | Éxito similar y todo el intervalo de tokens de salida por debajo de Python |
| Sin ahorro demostrado | Éxito similar, sin ahorro claro de tokens de salida |

## Límites

Usa tareas públicas, un modelo y 14 tareas: es exploratorio y no demuestra superioridad. Mide funciones pequeñas, no el flujo de reparación por nodos ni las microtareas de datos. Con tan pocas tareas, un resultado no concluyente es probable. Para confirmar hace falta el [protocolo reservado](../../research/holdout-evaluation-protocol.md).
