# Structural Patch Engine — alfa

[English](../en/structural-patches-alpha.md) · [Agente compacto](compact-agent-alpha.md)

El protocolo experimental exp15@2-alpha amplía la sesión verificada con reemplazo de subárboles tipados. Conserva todos los comandos de exp15@1-alpha.

| Comando | Significado |
|---|---|
| rep REV ID EXPR | Reemplazar el objetivo por un fragmento tipado |
| ins REV ID EXPR | Envolver el objetivo en una expresión nueva; EXPR debe conservar @ID |
| del REV ID HIJO | Promover un hijo directo; debe tener el mismo tipo |
| dep ID | Consultar ancestros y llamadores transitivos conservadores |

Los fragmentos usan expresiones prefijas separadas por espacios. @ID conserva un subárbol existente; los escalares JSON crean valores nuevos; los operadores binarios, neg/not, ? (if), s (seq), p (print) crean operadores nuevos. Las cadenas entre comillas conservan espacios. El protocolo soporta esta gramática restringida; la API Rust también admite nodos nuevos tipados para llamadas, enlaces y referencias. Solo se pueden conservar subárboles disjuntos dentro del objetivo; se rechazan reutilizaciones externas, superpuestas, nodos repetidos, ciclos y fragmentos malformados. El verificador independiente comprueba alcance léxico y tipos tras construir el candidato.

Ejemplo: inicia axl-agent con un archivo packed que contenga `p/12 3`. Introduce:

~~~text
r
ins 0 2 * @2 2
r
dep 3
del 1 5 2
r
rep 2 2 + @3 @4
r
u 3
r
~~~

Salidas esperadas: 4, 8, 4, 15, 4 (en las observaciones de ejecución). Los nodos nuevos reciben IDs locales crecientes; los subárboles intactos o conservados explícitamente mantienen los suyos. La raíz de reemplazo puede tener ID nuevo. Los IDs eliminados desaparecen de inspección; la reversión restaura IDs originales pero no reutiliza IDs asignados en una revisión confirmada y descartada. Una transacción fallida no avanza revisión ni publica IDs provisionales. Los diagnósticos pueden incluir posiciones de arena del candidato; solo el ID de edición separado es utilizable, si existe.

El núcleo limita cada fragmento a 1.024 nodos y las ediciones estructurales exitosas a 50.000 nodos vivos. El protocolo limita también la profundidad a 32 y los comandos a 64 KiB. No es un sandbox del SO. La implementación clona, compacta y verifica completamente el candidato; cada ejecución se repite completa. Ancestros y llamadores son información conservadora de dependencias, no garantía de invalidación de caché ni ejecución incremental. No se agregan efectos nuevos, compilación nativa ni persistencia en disco. Las pruebas y CI son el criterio de validación.
