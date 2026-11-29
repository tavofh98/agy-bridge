---
name: agy-bridge
description: Comunica a Claude con `agy` (CLI de Antigravity, modelos Gemini) para delegarle una tarea o pedirle su opinión. Úsala cuando el usuario nombre agy, Gemini o Antigravity o pida delegar, cuando un problema importante merezca la mirada de otra familia de modelos (verificar un análisis, criticar un plan), para una investigación web en paralelo a la tuya o para una tarea definida que conviene sacar de tu contexto. No la uses para tareas cortas que harías en pocos pasos.
allowed-tools: Bash(python ${CLAUDE_SKILL_DIR}/scripts/bridge.py *), Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/bridge.py *), Bash(py ${CLAUDE_SKILL_DIR}/scripts/bridge.py *)
---

# Puente hacia agy

Gemini piensa distinto que Claude. Su valor está en ver lo que tú no ves, y eso solo pasa si el
brief le da los datos sin decirle qué pensar. Tú decides qué pedir y verificas lo que vuelve.

## 1. Elige el modo antes de escribir

| Modo | Cuándo | Qué le das | Qué NO le das |
|---|---|---|---|
| Verificar | "¿Qué pasó aquí?", "revisa que esté bien" | Los datos, la pregunta y lo que ya está comprobado | Tu hipótesis ni tu conclusión. Tampoco una lista de cosas a revisar que señale la respuesta |
| Criticar | "¿Mi plan o análisis tiene fallos?" | Tu propuesta, marcada como tuya, y la orden de atacarla y proponer alternativas | Tus razones para creer que está bien |
| Ejecutar | Una tarea con resultado definido | Qué hacer, dónde, y cuándo está terminada | Pasos que él puede decidir mejor |
| Investigar | Búsqueda web en paralelo a la tuya | La pregunta y qué fuentes ya tienes | Tus respuestas provisionales |

Si el usuario pide "que lo verifique" y tú ya tienes una hipótesis, es modo Verificar. Guárdala
y compárala con lo que vuelva. Ese contraste es lo que vale.

## 2. Escribe el brief

Escríbelo en un archivo y pásalo con `--brief-file`. Gemini no ve esta conversación, así que el
brief debe bastarse solo:

```
Pregunta central: una sola. Cita textual la petición del usuario y, aparte, tu interpretación.
Para qué: qué decisión depende de la respuesta.
Hechos comprobados: cada uno con su fuente (ruta, comando, URL).
Archivos: rutas que debe leer. Da la ruta, no resumas el contenido de memoria.
Alcance: qué entra y qué no. Puede escribir solo dentro del proyecto.
```

- **Solo lo que el usuario pidió.** Si crees que algo más merece revisión, hazlo tú antes o
  pregúntale al usuario. No lo cueles en el brief: Gemini repartirá el esfuerzo y la pregunta
  central quedará sin respuesta clara.
- **Describe su entorno, no el tuyo.** Gemini solo ve la carpeta del proyecto. No le ofrezcas
  intérpretes, entornos ni archivos de fuera de ella. Si necesita calcular, dile que use lo que
  encuentre en el proyecto o que razone sobre los datos y lo diga.
- Pide `NO SÉ` antes que inferir y, en investigación, URL y cita textual de cada afirmación.

El bridge añade al final del brief el formato de respuesta: línea `ESTADO`, `## Resumen` de
cinco líneas con la respuesta directa, y después el detalle. No hace falta pedirlo.

## 3. Lanza

```bash
python ${CLAUDE_SKILL_DIR}/scripts/bridge.py --brief-file <ruta/brief.md>
```

- Modelo: el que pida el usuario (`--model <id>`). Si no pide ninguno, elige uno de tu nivel o
  inferior, nunca uno más capaz que tú: quien escribe el brief limita lo que el otro puede
  aportar. Equivalencia aproximada:

  | Gemini | Equivale a |
  |---|---|
  | `gemini-4-hydrogen` (por defecto) | Sonnet |
  | `gemini-4-neon` | Opus |

  Si eres Sonnet o Haiku, usa Hydrogen. Si eres Opus, puedes usar Neon cuando la tarea lo
  justifique.
- `--thread <nombre>` separa líneas de trabajo y `--continue` sigue el hilo. Abre uno nuevo si
  cambia la naturaleza del trabajo.
- `--timeout <min>` (por defecto 20). Una verificación que necesita más de 15 minutos suele ser
  un encargo mal acotado.
- Permisos: `auto` por defecto. `agy` hace lo seguro y deniega lo que necesitaría aprobación, y
  eso cancela el turno entero. `--permissions skip` solo si el usuario lo pide.
- `--help` lista el resto de opciones.

## 4. Al recibir la respuesta

1. Mira `ESTADO`. Si es `INCOMPLETO`, o hay `[AGY_DENIED]` o `[AGY_FAILED]`, lee el motivo.
2. Si el resultado parece mal, relee primero tu brief (`*.brief.md`, ruta en `[AGY_LOG]`). ¿Tenía
   los datos correctos y completos? ¿Le describiste bien su entorno?
3. Si el fallo venía del brief, corrígelo y relanza una vez. Si el brief era correcto, el error
   es de Gemini: díselo así al usuario.
4. Comprueba tú las afirmaciones que vayas a usar. En modo Verificar o Criticar, compara con tu
   hipótesis y muéstrale al usuario los acuerdos y los desacuerdos, no solo una conclusión.
5. Si ves `[AGY_TRUNCATED]`, solo recibiste el resumen. Lee el archivo completo si lo necesitas.

## Señales

| Señal | Significado |
|---|---|
| `[AGY_THREAD]` / `[AGY_METRICS]` / `[AGY_DELTA]` | Hilo y modelo, consumo acumulado y consumo de esta llamada |
| `[AGY_LOG]` | Archivos de la bitácora (brief y respuesta) |
| `[AGY_TRUNCATED]` | Respuesta larga: se muestra solo el resumen |
| `[AGY_WARNING]` | Hilo sin fijar, o respuesta sin línea `ESTADO` |
| `[AGY_INCOMPLETE]` + salida 3 | Gemini dice que no terminó la tarea |
| `[AGY_DENIED]` + salida 3 | Acción denegada o respuesta vacía |
| `[AGY_FAILED]` + salida 1 | Error, timeout o binario ausente |
| `[AGY_NO_GUARDIAN]` | Modo `skip` sin hook que frene a `agy` |
