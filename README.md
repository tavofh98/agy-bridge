# agy-bridge

> **Obsoleto.** Reemplazado por el plugin
> [gemini-bridge](https://github.com/tavofh98/gemini-bridge) (servidor MCP + skill). Este repo
> queda archivado como historial.

Skill de Claude Code para comunicar a Claude con el CLI de Antigravity (`agy`, modelos Gemini):
delegar tareas o pedir la opinión de otra familia de modelos. Funciona en Linux y Windows
(Python 3.8+).

## Instalación

```bash
git clone <url-de-este-repo> ~/.claude/skills/agy-bridge
```

En Windows la ruta es `C:\Users\<usuario>\.claude\skills\agy-bridge`. No hay nada que editar
tras clonar. `SKILL.md` usa `${CLAUDE_SKILL_DIR}` y `bridge.py` toma el proyecto del directorio
actual.

## Requisitos que no viajan en el repo

- **`agy` instalado y con sesión iniciada** en esa máquina. Se busca en el PATH y, en Windows,
  en `%LOCALAPPDATA%\agy\bin\agy.exe`.
- **`python`, `python3` o `py` en el PATH**, como declara `allowed-tools` en `SKILL.md`.

## Configuración

| Variable | Por defecto | Qué cambia |
|---|---|---|
| `AGY_BRIDGE_MODEL` | `gemini-4-hydrogen` | Modelo |
| `AGY_BRIDGE_EFFORT` | `high` | Esfuerzo de razonamiento |
| `AGY_BRIDGE_PERMISSIONS` | `auto` | `auto` (modo Auto de agy) o `skip` (`--dangerously-skip-permissions`) |
| `AGY_BRIDGE_TIMEOUT` | `20` | Minutos antes de detener a agy |
| `AGY_BRIDGE_LOG_MODE` | `user` | `user` guarda brief y respuesta. `developer` añade JSON crudo, stderr y comando |
| `AGY_BRIDGE_LOG_KEEP` | `50` | Llamadas que se conservan por proyecto |
| `AGY_BRIDGE_MAX_PRINT` | `6000` | Caracteres a partir de los cuales solo se muestra el resumen |
| `AGY_BRIDGE_HOME` | ver abajo | Carpeta de estado y bitácora |

Cada opción tiene su bandera equivalente por llamada (`--model`, `--effort`, `--permissions`,
`--timeout`, `--log-mode`). `bridge.py --help` las lista todas.

## Formato de respuesta

El bridge añade a cada brief un pie que pide a Gemini empezar con `ESTADO: COMPLETO` o
`ESTADO: INCOMPLETO - <motivo>`, seguido de `## Resumen` (cinco líneas como máximo) y el
detalle. Con eso el bridge detecta cuando Gemini no terminó aunque `agy` reporte SUCCESS, y
puede mostrar solo el resumen de una respuesta larga.

## Dónde guarda las cosas

Nada dentro del proyecto. El estado de los hilos y la bitácora van a `%LOCALAPPDATA%\agy-bridge`
en Windows y a `~/.local/state/agy-bridge` en Linux (o `$XDG_STATE_HOME`), en una subcarpeta por
proyecto (`projects/<nombre>-<hash>/`, con `project.txt` indicando la ruta). `bridge.py --list`
la muestra. Los hilos creados con versiones anteriores en `<proyecto>/.agy_state/` se siguen
pudiendo retomar. Esa carpeta ya no se escribe y puede borrarse.

## Permisos

Con `auto` (por defecto), `agy` hace lo que su modo Auto considera seguro y deniega el resto. El
bridge lo reporta con `[AGY_DENIED]` y salida 3. En Linux el modo Auto encierra los comandos en
un sandbox que solo ve la carpeta del proyecto. En Windows no está comprobado. Si allí no
funciona, fija `AGY_BRIDGE_PERMISSIONS=skip` en esa máquina. Con `skip`, `agy` actúa sin pedir
permiso y sin sandbox. El único freno es un hook `PreToolUse` de Antigravity, y el bridge avisa
con `[AGY_NO_GUARDIAN]` si no lo encuentra.

## Señales que devuelve

| Señal | Significado |
|---|---|
| `[AGY_THREAD]` | Hilo, ID, nuevo o retomado, modelo y permisos |
| `[AGY_METRICS]` | Consumo acumulado de la conversación |
| `[AGY_DELTA]` | Consumo y tiempo de esta llamada |
| `[AGY_LOG]` | Archivos de la bitácora de esta llamada |
| `[AGY_TRUNCATED]` | Respuesta larga: se muestra solo el resumen |
| `[AGY_WARNING]` | Hilo sin fijar, o respuesta sin línea `ESTADO` |
| `[AGY_NO_GUARDIAN]` | Modo `skip` sin hook |
| `[AGY_FAILED]` + salida 1 | No completó la tarea |
| `[AGY_INCOMPLETE]` + salida 3 | Gemini declara que no terminó |
| `[AGY_DENIED]` + salida 3 | Acción denegada o respuesta vacía, aunque `agy` reporte SUCCESS |
