"""Puente para delegar tareas al CLI de Antigravity (agy) con hilos con nombre.

Vive dentro de la carpeta de la skill y se referencia con ${CLAUDE_SKILL_DIR},
de modo que la carpeta entera es portatil: copiala a ~/.claude/skills/ y sirve
en todos los proyectos, o a <proyecto>/.claude/skills/ y sirve solo en ese.

Por eso NADA cuelga de la ubicacion de este archivo. El proyecto sobre el que
agy trabaja es el directorio actual, o el que se pase con --project, y ahi
mismo vive el estado de los hilos.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

# La consola de Windows suele ser cp1252 y las respuestas de agy traen flechas y
# comillas tipograficas: sin esto, imprimir la respuesta revienta con
# UnicodeEncodeError despues de que el trabajo ya se hizo.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

WINDOWS_AGY_PATH = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
AGY_BIN = shutil.which("agy") or (str(WINDOWS_AGY_PATH) if WINDOWS_AGY_PATH.exists() else "agy")

# Default model and effort; override with --model/--effort or AGY_BRIDGE_MODEL/AGY_BRIDGE_EFFORT.
# Always passed to agy explicitly: agy has no setting for its headless default model,
# which may be an expensive one.
DEFAULT_MODEL = os.environ.get("AGY_BRIDGE_MODEL") or "gemini-4-hydrogen"
DEFAULT_EFFORT = os.environ.get("AGY_BRIDGE_EFFORT") or "high"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TIMEOUT_SECS = 1380

VALUE_FLAGS = ("--thread", "--id", "--project", "--model", "--effort", "--brief-file")
BARE_FLAGS = ("--continue", "--list")

STATE_DIR = None  # se fija en main() a partir del proyecto


def has_pretooluse_hook(start_dir: pathlib.Path) -> bool:
    """¿Hay un `hooks.json` utilizable en el proyecto, en algun ancestro o en el global?

    Replica la busqueda que hace agy al descubrir el workspace (CONTRATO_AGY §1), mas
    la configuracion global `~/.gemini/config/`, que aplica a todos los proyectos. En
    cada raiz mira el `hooks.json` suelto y el de cada plugin (`plugins/<nombre>/`).
    Un JSON invalido cuenta como ausencia: agy cargaria cero hooks en silencio.

    Comprueba la precondicion, no que agy haya cargado el hook: un plugin desactivado
    con `agy plugin disable` cuenta igual. Solo informa; la decision de correr sin el
    es de quien invoca.
    """
    roots = [base / ".agents" for base in [start_dir, *start_dir.parents]]
    roots.append(pathlib.Path.home() / ".gemini" / "config")
    candidates = []
    for root in roots:
        candidates.append(root / "hooks.json")
        candidates.extend(sorted(root.glob("plugins/*/hooks.json")))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            hooks_data = json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(hooks_data, dict):
            for group in hooks_data.values():
                if isinstance(group, dict) and group.get("PreToolUse"):
                    return True
    return False


def sanitize_thread_name(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", name.strip()).strip("_")
    return clean if clean else "principal"


def load_thread_state(thread: str) -> dict:
    target = STATE_DIR / f"{thread}.json"
    if not target.exists():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_thread_state(thread: str, conversation_id: str, usage: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    target = STATE_DIR / f"{thread}.json"
    temp = STATE_DIR / f"{thread}.json.tmp.{os.getpid()}"
    payload = {
        "conversation_id": conversation_id,
        "input_tokens": usage.get("input_tokens", 0),  # kept for --list and older readers
        "usage": usage,  # cumulative for the whole conversation, as agy reports it
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, target)
    except OSError:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def list_threads() -> int:
    state_files = sorted(STATE_DIR.glob("*.json")) if STATE_DIR.exists() else []
    if not state_files:
        print(f"No hay hilos registrados en {STATE_DIR.parent}.")
        return 0
    print(f"Hilos registrados en {STATE_DIR.parent}:")
    for path in state_files:
        try:
            info = json.loads(path.read_text(encoding="utf-8"))
            conversation_id = (info.get("conversation_id") or "").strip() or "(sin id)"
            # `actualizado` es la clave que escribian las versiones anteriores.
            updated = info.get("updated_at") or info.get("actualizado") or "(desconocido)"
            print(f"  - {path.stem}: id={conversation_id} | "
                  f"tokens={info.get('input_tokens') or 0} | actualizado={updated}")
        except Exception:
            print(f"  - {path.stem}: (archivo corrupto)")
    return 0


def main() -> int:
    global STATE_DIR
    args = sys.argv[1:]

    raw_thread, explicit_thread = "principal", False
    explicit_id = None
    should_continue = False
    wants_list = False
    raw_project = None
    model, effort, explicit_effort = DEFAULT_MODEL, DEFAULT_EFFORT, False
    brief_file = None
    prompt_args = []

    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--continue":
            should_continue = True
            i += 1
        elif arg == "--list":
            wants_list = True
            i += 1
        elif (arg in VALUE_FLAGS and i + 1 < len(args)) or \
                arg.startswith(tuple(f"{flag}=" for flag in VALUE_FLAGS)):
            if "=" in arg:
                key, value = arg.split("=", 1)
                i += 1
            else:
                key, value = arg, args[i + 1]
                i += 2
            if key == "--thread":
                raw_thread, explicit_thread = value, True
            elif key == "--id":
                explicit_id = value
            elif key == "--model":
                model = value.strip()
            elif key == "--effort":
                effort, explicit_effort = value.strip().lower(), True
            elif key == "--brief-file":
                brief_file = value
            else:
                raw_project = value
        elif arg in VALUE_FLAGS:
            print(f"Error: falta el valor de '{arg}'.", file=sys.stderr)
            return 2
        elif arg.startswith("--"):
            # Sin esto, un flag mal escrito se colaria dentro del prompt y se
            # enviaria a agy como texto, en silencio.
            known = ", ".join(BARE_FLAGS + VALUE_FLAGS)
            print(f"Error: opción desconocida '{arg}'. Conocidas: {known}.", file=sys.stderr)
            return 2
        else:
            prompt_args.append(arg)
            i += 1

    # El proyecto es el directorio actual salvo que se diga otra cosa. Nunca la
    # ubicacion de este script: la carpeta de la skill es portatil.
    project = (pathlib.Path(raw_project).expanduser().resolve() if raw_project
               else pathlib.Path.cwd().resolve())
    if not project.is_dir():
        print(f"Error: el proyecto '{project}' no existe o no es un directorio.", file=sys.stderr)
        return 2
    STATE_DIR = project / ".agy_state"

    if effort not in EFFORTS:
        print(f"Error: esfuerzo '{effort}' no válido. Opciones: {', '.join(EFFORTS)}.", file=sys.stderr)
        return 2
    # An id with an effort suffix (gemini-4-neon-high) already sets the effort, and agy rejects
    # a conflicting --effort. Pass it only when the id has no suffix or the caller asked for it.
    suffixed = model.rsplit("-", 1)[-1] in EFFORTS
    effort_args = ["--effort", effort] if (explicit_effort or not suffixed) else []

    if wants_list:
        return list_threads()

    # The brief comes from --brief-file, the arguments or stdin, in that order. A file or stdin
    # avoids the command-line length limit (about 32k characters on Windows) and keeps the
    # brief out of process listings.
    if brief_file:
        if prompt_args:
            print("Error: usa --brief-file o el texto como argumento, no ambos.", file=sys.stderr)
            return 2
        try:
            prompt = pathlib.Path(brief_file).expanduser().read_text(encoding="utf-8-sig").strip()
        except OSError as exc:
            print(f"Error: no se pudo leer el brief '{brief_file}': {exc}", file=sys.stderr)
            return 2
    else:
        prompt = " ".join(prompt_args).strip()
        if not prompt and not sys.stdin.isatty():
            prompt = sys.stdin.read().strip()
    if not prompt:
        print("Error: Se requiere una instrucción.", file=sys.stderr)
        return 2

    thread = sanitize_thread_name(raw_thread)
    is_ephemeral = bool(explicit_id and not explicit_thread)

    # agy reports usage cumulated over the whole conversation. The per-call delta
    # needs the totals saved after the previous call, which only exist when resuming the
    # conversation stored for this thread; otherwise the baseline is unknown (None).
    baseline = None
    if is_ephemeral:
        target_conversation_id = (explicit_id or "").strip()
        is_resumed = True
    else:
        state = load_thread_state(thread)
        saved_id = (state.get("conversation_id") or "").strip()
        target_conversation_id, is_resumed = None, False
        if explicit_id:
            target_conversation_id, is_resumed = explicit_id.strip(), True
        elif should_continue:
            if saved_id:
                target_conversation_id, is_resumed = saved_id, True
            else:
                print(f"[AGY_WARNING] hilo '{thread}' sin ID previo; se abre conversación nueva")
        if not is_resumed:
            baseline = {}  # new conversation: everything is new
        elif target_conversation_id == saved_id and isinstance(state.get("usage"), dict):
            baseline = state["usage"]

    # Solo informa. En headless nadie aprueba nada, asi que sin hook agy corre
    # con permisos totales; quien invoca decide si eso es aceptable aqui.
    if not has_pretooluse_hook(project):
        print(f"[AGY_NO_GUARDIAN] No hay hooks.json (suelto ni de plugin) en el .agents/ de {project} "
              "ni de sus ancestros, ni en ~/.gemini/config/: "
              "agy correrá sin hook, sin clasificador y sin captura previa.", file=sys.stderr)

    cmd = [
        # No -p: agy reads the prompt from stdin when -p is omitted ("-p -" would send a literal "-").
        AGY_BIN,
        "--model", model, *effort_args,
        "--disable-slash-commands",  # a brief starting with "/" would otherwise run a local CLI command
        "--add-dir", str(project),
        "--output-format", "json",
        "--dangerously-skip-permissions",
        "--print-timeout", "20m",
    ]
    if target_conversation_id:
        cmd.extend(["--conversation", target_conversation_id])

    # Un solo intento: los fallos observados son deterministas (binario ausente,
    # hook roto, error del agente) y reintentar solo gasta tiempo.
    # Save the brief before running, so it survives a timeout or crash: when a result is wrong,
    # the first question is whether the brief carried the right data.
    log_dir = STATE_DIR / "bitacora"
    log_base = f"{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}_{'efimero' if is_ephemeral else thread}"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / f"{log_base}.brief.md").write_text(prompt + "\n", encoding="utf-8")
    except OSError:
        pass

    response_data, error_message = None, ""
    proc = None
    # Measured here: agy's duration_seconds is the time since the conversation started.
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, cwd=str(project), capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            input=prompt, timeout=TIMEOUT_SECS,
        )
        if proc.stdout:
            try:
                (log_dir / f"{log_base}.json").write_text(proc.stdout, encoding="utf-8")
            except OSError:
                pass
        response_data = json.loads(proc.stdout)
        if response_data.get("status") != "SUCCESS":
            error_message = response_data.get("error") or proc.stderr or proc.stdout
    except subprocess.TimeoutExpired:
        error_message = f"Timeout ({TIMEOUT_SECS}s) excedido."
    except (json.JSONDecodeError, TypeError):
        error_message = (proc.stderr or proc.stdout if proc else "") or "Salida no JSON"
    except (FileNotFoundError, OSError) as exc:
        error_message = f"No se pudo invocar el ejecutable '{AGY_BIN}': {exc}"
    elapsed = time.monotonic() - started

    data = response_data or {}
    usage = {key: int(value) for key, value in (data.get("usage") or {}).items()
             if isinstance(value, (int, float))}
    final_conversation_id = data.get("conversation_id") or target_conversation_id or ""
    # Save the thread even after a failure or denial, so --continue can pick the conversation up.
    if not is_ephemeral and final_conversation_id:
        save_thread_state(thread, final_conversation_id, usage)

    if not response_data or response_data.get("status") != "SUCCESS":
        print(f"\n[AGY_FAILED] agy no completó la tarea.\nDetalle: {error_message.strip()[:300]}")
        return 1

    response_text = response_data.get("response") or ""
    denied = response_data.get("denied_actions") or []
    print(response_text)

    if not is_ephemeral and not final_conversation_id:
        print(f"[AGY_WARNING] respuesta sin conversation_id; el hilo '{thread}' no quedó fijado")

    def fmt_delta(key):
        if baseline is None:
            return "n/d"
        try:
            previous = float(baseline.get(key) or 0)
        except (TypeError, ValueError):
            return "n/d"
        return f"{max(usage.get(key, 0) - previous, 0):.0f}"

    print("\n---")
    print(f"[AGY_THREAD] hilo: {'(efimero)' if is_ephemeral else thread} | "
          f"id: {final_conversation_id or '(sin id)'} | "
          f"modo: {'retomado' if is_resumed else 'nuevo'} | "
          f"modelo: {model}{' ' + effort_args[1] if effort_args else ''}")
    print(f"[AGY_METRICS] (acumulado de la conversación) Input: {usage.get('input_tokens', 0)} | "
          f"Output: {usage.get('output_tokens', 0)} | Total: {usage.get('total_tokens', 0)} | "
          f"Cache leído: {usage.get('cache_read_tokens', 0)}")
    print(f"[AGY_DELTA] (esta llamada) Input: {fmt_delta('input_tokens')} | "
          f"Output: {fmt_delta('output_tokens')} | Thinking: {fmt_delta('thinking_tokens')} | "
          f"Cache leído: {fmt_delta('cache_read_tokens')} | Tiempo: {elapsed:.0f}s")

    # In headless mode agy auto-denies anything that needs approval, cancels the turn and still
    # reports SUCCESS with exit code 0. That is not a finished task.
    if denied or not response_text.strip():
        actions = ", ".join(str(d.get("action", d)) if isinstance(d, dict) else str(d) for d in denied)
        print(f"[AGY_DENIED] agy no terminó la tarea: "
              f"{'acciones denegadas: ' + actions if denied else 'respuesta vacía'}. "
              f"Revisa la bitácora y decide si relanzar con otro enfoque.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
