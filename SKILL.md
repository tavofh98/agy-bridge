---
name: agy-bridge
description: Delega una tarea a `agy` (CLI de Antigravity, modelos Gemini). Úsala cuando el usuario nombre agy, Gemini o Antigravity o pida delegar; cuando quiera una segunda opinión independiente sobre un plan o un análisis; para una investigación web en paralelo a la tuya; o para trabajo mecánico y voluminoso sobre muchos archivos. No la uses para tareas cortas que harías en pocos pasos.
allowed-tools: Bash(python ${CLAUDE_SKILL_DIR}/scripts/bridge.py *), Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/bridge.py *), Bash(py ${CLAUDE_SKILL_DIR}/scripts/bridge.py *)
---

# Puente hacia agy

`agy` ejecuta en su propia sesión: su trabajo no ocupa tu contexto y los entregables quedan en
disco. **Tú diseñas, verificas y sintetizas; él ejecuta.** Si redactar el brief cuesta más que
hacer la tarea, hazla tú.

## Cuándo conviene

- Trabajo mecánico y voluminoso: barridos de muchos archivos, refactores repetitivos, análisis
  de datos con scripts.
- Segunda opinión: que critique un plan o un análisis sin ver tu razonamiento.
- Investigación web en paralelo: Gemini busca con Google y a veces encuentra fuentes que tú no.
  Lánzalo como búsqueda complementaria a la tuya, no como sustituto, y contrasta lo que traiga.

## Invocación

Escribe el brief en un archivo y pásalo con `--brief-file`:

```bash
python ${CLAUDE_SKILL_DIR}/scripts/bridge.py --brief-file <ruta/brief.md>
```

| Qué | Opción |
|---|---|
| Seguir el hilo activo | `--continue` |
| Hilo con nombre (líneas paralelas) | `--thread <nombre>` |
| Retomar por ID de conversación | `--id <uuid>` |
| Ver los hilos del proyecto y dónde está la bitácora | `--list` |
| Trabajar sobre otro proyecto | `--project <ruta>` |
| Otro modelo (por defecto `gemini-4-hydrogen`) | `--model <id>` (lista: `agy models`) |
| Otro esfuerzo (por defecto `high`) | `--effort low\|medium\|high\|xhigh\|max` |
| Permisos (por defecto `auto`) | `--permissions auto\|skip` |
| Límite de tiempo en minutos (por defecto 20) | `--timeout <min>` |
| Bitácora completa (por defecto `user`) | `--log-mode developer` |

Sin `--project`, el proyecto es el directorio actual: es el workspace de `agy` y las rutas del
brief se resuelven desde ahí. Una opción desconocida da error y salida 2.

Elige el modelo por la tarea: Hydrogen para lo procedimental; un modelo más capaz (por ejemplo
`gemini-4-neon`) solo si la tarea exige análisis profundo. Los valores por defecto de cada
máquina se fijan con `AGY_BRIDGE_MODEL`, `AGY_BRIDGE_EFFORT`, `AGY_BRIDGE_PERMISSIONS` y
`AGY_BRIDGE_LOG_MODE`.

## Permisos

- `auto` (por defecto) usa el modo Auto de `agy`: decide solo lo seguro y, como en headless nadie
  aprueba, deniega el resto y cancela el turno entero. El bridge lo reporta como `[AGY_DENIED]`
  con salida 3. Para no perder trabajo, di en el brief qué puede tocar: escribir dentro del
  proyecto sí, nada fuera.
- `skip` pasa `--dangerously-skip-permissions`: `agy` actúa sin pedir permiso y sin sandbox. Solo
  si el usuario lo pide. El único freno sería un hook `PreToolUse` de Antigravity;
  `[AGY_NO_GUARDIAN]` avisa si no hay.

En cualquiera de los dos, declara **solo lectura** en tareas de análisis u opinión, y confirma
con el usuario antes de delegar algo destructivo.

## Cómo escribir el brief

`agy` no ve esta conversación ni puede preguntarte nada: el brief es todo lo que sabe. Casi
todos los malos resultados vienen de un brief con datos equivocados o incompletos, así que
separa lo comprobado de lo que crees:

```
Objetivo: qué hay que averiguar o construir, y para qué.
Hechos verificados: cada uno con su fuente (ruta de archivo, comando, URL).
Supuestos: lo que crees pero no comprobaste. Pide que los verifique antes de usarlos.
Archivos: rutas concretas que debe leer. No resumas su contenido de memoria: da la ruta.
Restricciones: solo lectura o qué puede modificar; dónde guardar scripts y entregables.
Devuelve: formato de la respuesta.
```

Pide que sea concreto y crítico, que responda `NO SÉ` antes que inferir y que, en
investigación, dé la URL y la cita textual de cada afirmación.

## Al recibir la respuesta

1. Lee la respuesta y abre los entregables en disco; el resumen no los sustituye.
2. Si algo está mal, relee primero el brief (`*.brief.md` en la bitácora): ¿tenía los datos
   correctos y completos?
3. Si el error venía del brief, corrígelo y relanza (`--continue` o un hilo nuevo). Si el brief
   era correcto, el error es de `agy`: dilo así al usuario.
4. Verifica tú las afirmaciones que vayas a usar; no repitas sus conclusiones sin contrastarlas.

## Hilos y bitácora

`--continue` retoma la conversación del hilo (sin `--thread`, `principal`). Usa hilos con nombre
para líneas de trabajo que no deben mezclarse, y abre uno nuevo cuando cambie la naturaleza del
trabajo.

Estado y bitácora viven fuera del proyecto (`--list` muestra la carpeta): en Windows bajo
`%LOCALAPPDATA%\agy-bridge`, en Linux bajo `~/.local/state/agy-bridge`. Cada llamada guarda el
brief (`*.brief.md`) y la respuesta con su resumen (`*.response.md`); en modo `developer`,
además el JSON crudo, el stderr y el comando. Se conservan las últimas 50 llamadas por proyecto
(`AGY_BRIDGE_LOG_KEEP`). Para releer un resultado anterior, lee su archivo en vez de retomar el
hilo.

## Entregables

Dile dónde guardarlos y pide que cada bloque analítico guarde el script que lo generó, para
reproducirlo o corregirlo sin rehacer todo.

## Señales de vuelta

| Señal | Significado |
|---|---|
| `[AGY_THREAD]` | Hilo, ID, nuevo o retomado, modelo y permisos |
| `[AGY_METRICS]` | Consumo acumulado de la conversación |
| `[AGY_DELTA]` | Consumo y tiempo de esta llamada (`n/d` si no hay registro previo del hilo) |
| `[AGY_LOG]` | Archivos de la bitácora de esta llamada |
| `[AGY_WARNING]` | El hilo no quedó fijado o no tenía ID previo |
| `[AGY_NO_GUARDIAN]` | Modo `skip` sin hook que frene a `agy`. Aviso, no error |
| `[AGY_FAILED]` + salida 1 | `agy` falló (error, timeout, binario ausente) |
| `[AGY_DENIED]` + salida 3 | `agy` denegó una acción o devolvió respuesta vacía: la tarea no está hecha |

Ante `[AGY_FAILED]` o `[AGY_DENIED]`, mira el detalle y la bitácora. Si la causa es el brief o
los permisos, corrígela y relanza una vez; si no, haz el trabajo tú y dile al usuario qué pasó.
