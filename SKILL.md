---
name: agy-bridge
description: Usa esta skill para delegar trabajo a `agy` (el CLI de Antigravity, Gemini) siempre que el usuario nombre agy, Gemini o Antigravity, pida una segunda opinión o una crítica de un plan, un diseño o un análisis, necesite investigar en internet, o encargue trabajo mecánico y voluminoso sobre muchos archivos: análisis de datos, barridos, refactores repetitivos. Úsala aunque no pida delegar explícitamente. Lo que se delega no ocupa el contexto de esta conversación y los entregables quedan en disco.
allowed-tools: Bash(python ${CLAUDE_SKILL_DIR}/scripts/bridge.py *), Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/bridge.py *)
---

# Puente hacia agy

`agy` es el CLI de Antigravity (Gemini). Corre en su propio sandbox, así que su trabajo no
consume el contexto de esta conversación y los entregables quedan en disco. **Tú diseñas,
verificas y sintetizas; él ejecuta.**

Delegar cuesta el arranque del binario y el rato de redactar el encargo. Si escribir el brief
cuesta más que hacer la tarea, hazla tú.

## Invocación

```bash
python ${CLAUDE_SKILL_DIR}/scripts/bridge.py --brief-file <ruta/brief.md>
```

| Qué | Bandera |
|---|---|
| Seguir el hilo activo | `--continue` |
| Hilo con nombre (líneas paralelas) | `--thread <nombre>` |
| Retomar por ID de conversación | `--id <uuid>` |
| Ver los hilos del proyecto | `--list` |
| Trabajar sobre otro proyecto | `--project <ruta>` |
| Leer el brief de un archivo | `--brief-file <ruta>` |
| Otro modelo (por defecto `gemini-4-hydrogen`) | `--model <id>` (lista: `agy models`) |
| Otro esfuerzo (por defecto `high`) | `--effort low\|medium\|high\|xhigh\|max` |

El modelo y el esfuerzo por defecto se cambian con las variables `AGY_BRIDGE_MODEL` y
`AGY_BRIDGE_EFFORT`. Un id con sufijo (`gemini-4-neon-high`) ya fija el esfuerzo.

Sin `--project`, el proyecto es el **directorio actual**: es lo que se declara a `agy` como
workspace y donde se guarda el estado. Las rutas de la instrucción se resuelven desde ahí. Una
opción desconocida da error y salida 2, en vez de colarse como texto del brief.

Escribe el brief en un archivo y pásalo con `--brief-file` (o redirige la entrada estándar con
`< brief.md`). El bridge se lo entrega a `agy` por la entrada estándar: no hay límite de largo de
línea de comandos (unos 32 000 caracteres en Windows) y el brief no aparece en la lista de
procesos. Cada llamada guarda en `.agy_state/bitacora/` el brief (`*.brief.md`) junto a la
respuesta (`*.json`).

## Riesgo: agy corre sin supervisión

`bridge.py` invoca `agy` en modo headless con `--dangerously-skip-permissions`, porque en
headless no hay nadie que apruebe nada. El único freno es un hook `PreToolUse`, declarado en
el `.agents/` del proyecto o en `~/.gemini/config/`, ya sea en un `hooks.json` suelto o dentro
de un plugin (`plugins/<nombre>/hooks.json`). La señal `[AGY_NO_GUARDIAN]` avisa cuando no hay
ninguno. Comprueba que el archivo exista y declare un `PreToolUse`, no que `agy` lo haya
cargado: un plugin desactivado cuenta igual.

Eso gobierna cómo se redacta el brief: una vez enviado, `agy` no se detiene a pedir permiso a
mitad de camino.

## Cómo escribir el brief

El brief es lo único que `agy` recibe. No ve esta conversación ni puede pedirte aclaraciones
mientras trabaja, así que tiene que bastarse solo:

```
Objetivo: qué hay que averiguar o construir.
Archivos: las rutas concretas que debe mirar.
Restricciones: solo lectura; dónde guardar los scripts y los entregables.
Devuelve: qué formato esperas de vuelta.
```

Por el riesgo de la sección anterior, declara **solo lectura** de forma explícita en tareas de
análisis o de opinión, y confirma con el usuario antes de delegar cualquier cosa destructiva.

Como solo ves el resumen final y nunca su razonamiento intermedio, pide que sea concreto y
crítico en vez de complaciente, y que responda `NO SÉ` antes que inferir. En investigación,
exige la URL y la cita textual que sustenta cada afirmación: es lo único que te permite
verificar después sin repetir la búsqueda.

Reparte así el trabajo de investigación: `agy` descubre y recopila las fuentes; para verificar
una URL que ya tienes, baja la página tú y compruébalo sobre el texto crudo.

## Hilos

`--continue` retoma la conversación del hilo (sin `--thread`, opera sobre `principal`). Usa
hilos con nombre para líneas de trabajo que no deben contaminarse entre sí. Abre uno nuevo,
con brief compacto, cuando cambie la naturaleza del trabajo.

Para releer un bloque anterior, lee su JSON en `<proyecto>/.agy_state/bitacora/` en vez de
retomar el hilo: así no reinyectas todo el historial.

## Entregables

Los entregables viven en disco y el resumen que vuelve por el canal no los sustituye, así que
dile dónde guardarlos. Pide también que cada bloque analítico guarde el script que lo generó:
con eso puedes reproducirlo o corregirlo sin rehacer el análisis entero.

Para gráficos, pide dos verificaciones a su cargo: que aplique el verificador de layout del
proyecto si existe, y que abra el PNG y confirme que se lee. Ninguna sustituye a la tuya —
después abre tú el artefacto y juzga si sostiene el argumento.

## Señales de vuelta

| Señal | Significado |
|---|---|
| `[AGY_THREAD]` | Hilo, ID y si fue nuevo o retomado |
| `[AGY_METRICS]` / `[AGY_DELTA]` | Consumo. `[AGY_METRICS]` es el acumulado de la conversación; `[AGY_DELTA]` es lo de esta llamada (`n/d` si no hay registro previo del hilo) |
| `[AGY_WARNING]` | El hilo no quedó fijado |
| `[AGY_NO_GUARDIAN]` | No hay hook que frene a `agy`. Es un aviso, no un error |
| `[AGY_FAILED]` + salida 1 | No completó la tarea |
| `[AGY_DENIED]` + salida 1 | `agy` dijo SUCCESS pero denegó una acción o devolvió respuesta vacía: la tarea no está hecha |

Ante `[AGY_FAILED]`, haz el trabajo tú mismo y dile al usuario que `agy` falló y por qué. Los
fallos son deterministas, así que reintentar por delegación repite el mismo resultado. La
respuesta cruda del último intento queda en la bitácora aunque la ejecución falle.
