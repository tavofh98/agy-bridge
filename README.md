# agy-bridge

Skill de Claude Code que delega trabajo al CLI de Antigravity (`agy`, modelos Gemini). Claude
diseña, verifica y sintetiza; `agy` ejecuta. Funciona en Linux y Windows (Python 3.8+).

## Instalación

```bash
git clone <url-de-este-repo> ~/.claude/skills/agy-bridge
```

En Windows la ruta es `C:\Users\<usuario>\.claude\skills\agy-bridge`. Nada que editar tras
clonar: `SKILL.md` usa `${CLAUDE_SKILL_DIR}` y `bridge.py` toma el proyecto del directorio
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
| `AGY_BRIDGE_LOG_MODE` | `user` | `user`: brief y respuesta; `developer`: además JSON crudo, stderr y comando |
| `AGY_BRIDGE_LOG_KEEP` | `50` | Llamadas que se conservan por proyecto |
| `AGY_BRIDGE_HOME` | ver abajo | Carpeta de estado y bitácora |

Cada opción tiene su bandera equivalente por llamada (`--model`, `--effort`, `--permissions`,
`--timeout`, `--log-mode`).

## Dónde guarda las cosas

Nada dentro del proyecto. Estado de hilos y bitácora van a `%LOCALAPPDATA%\agy-bridge` en
Windows y a `~/.local/state/agy-bridge` en Linux (o `$XDG_STATE_HOME`), en una subcarpeta por
proyecto (`projects/<nombre>-<hash>/`, con `project.txt` indicando la ruta). `bridge.py --list`
la muestra. Los hilos creados con versiones anteriores en `<proyecto>/.agy_state/` se siguen
pudiendo retomar; esa carpeta ya no se escribe y puede borrarse.

## Permisos

Con `auto` (por defecto), `agy` hace lo que su modo Auto considera seguro y deniega el resto; el
bridge lo reporta con `[AGY_DENIED]` y salida 3. En Linux el modo Auto encierra los comandos en
un sandbox; en Windows no está comprobado. Si allí no funciona, fija
`AGY_BRIDGE_PERMISSIONS=skip` en esa máquina. Con `skip`, `agy` actúa sin pedir permiso y sin
sandbox; el único freno es un hook `PreToolUse` de Antigravity, y el bridge avisa con
`[AGY_NO_GUARDIAN]` si no lo encuentra.

## Señales que devuelve

| Señal | Significado |
|---|---|
| `[AGY_THREAD]` | Hilo, ID, nuevo o retomado, modelo y permisos |
| `[AGY_METRICS]` | Consumo acumulado de la conversación |
| `[AGY_DELTA]` | Consumo y tiempo de esta llamada |
| `[AGY_LOG]` | Archivos de la bitácora de esta llamada |
| `[AGY_WARNING]` | El hilo no quedó fijado |
| `[AGY_NO_GUARDIAN]` | Modo `skip` sin hook |
| `[AGY_FAILED]` + salida 1 | No completó la tarea |
| `[AGY_DENIED]` + salida 3 | Acción denegada o respuesta vacía, aunque `agy` reporte SUCCESS |
