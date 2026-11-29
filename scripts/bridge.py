"""Bridge to delegate tasks to the Antigravity CLI (agy), with named threads and a call log.

The skill folder is portable (~/.claude/skills/ or <project>/.claude/skills/), so nothing depends
on where this file lives. The project agy works on is the current directory, or --project.

State lives outside the project, in a per-user folder, so projects never get a folder to
gitignore:
  Windows: %LOCALAPPDATA%\\agy-bridge      Linux/macOS: $XDG_STATE_HOME/agy-bridge or ~/.local/state/agy-bridge
  (override with AGY_BRIDGE_HOME). Each project gets projects/<name>-<hash>/ with threads/ and log/.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

# The Windows console is often cp1252 and agy answers contain arrows and typographic quotes:
# without this, printing the answer raises UnicodeEncodeError after the work is done.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

WINDOWS_AGY_PATH = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
AGY_BIN = shutil.which("agy") or (str(WINDOWS_AGY_PATH) if WINDOWS_AGY_PATH.exists() else "agy")

# Defaults, each overridable per call (flag) or per machine (environment variable). The model
# is always passed to agy explicitly: agy has no setting for its headless default model,
# which may be an expensive one.
DEFAULT_MODEL = os.environ.get("AGY_BRIDGE_MODEL") or "gemini-4-hydrogen"
DEFAULT_EFFORT = os.environ.get("AGY_BRIDGE_EFFORT") or "high"
DEFAULT_PERMISSIONS = os.environ.get("AGY_BRIDGE_PERMISSIONS") or "auto"
DEFAULT_LOG_MODE = os.environ.get("AGY_BRIDGE_LOG_MODE") or "user"
LOG_KEEP = int(os.environ.get("AGY_BRIDGE_LOG_KEEP") or 50)  # calls kept per project
DEFAULT_TIMEOUT_MIN = os.environ.get("AGY_BRIDGE_TIMEOUT") or "20"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
EXIT_FAILED, EXIT_DENIED = 1, 3
MAX_PRINT_CHARS = int(os.environ.get("AGY_BRIDGE_MAX_PRINT") or 6000)  # longer answers print only the summary

# Appended to every brief by the bridge, so the answer format does not depend on the caller.
RESPONSE_PROTOCOL = """

---
Formato de la respuesta (lo exige el puente que te llama):
1. Primera línea, exactamente: `ESTADO: COMPLETO`, o `ESTADO: INCOMPLETO - <motivo>` si algo te
   bloqueó o no pudiste hacer parte de la tarea.
2. Después, `## Resumen`: como máximo 5 líneas, empezando por la respuesta directa a la pregunta
   central del encargo.
3. Después, el detalle.
"""
STATUS_RE = re.compile(r"^\W*ESTADO\W*:\W*(COMPLETO|INCOMPLETO)\b\W*(.*)$", re.IGNORECASE)


def parse_status(text: str):
    """Return ("COMPLETO" | "INCOMPLETO" | None, reason) from the first lines of the answer."""
    for line in text.splitlines()[:20]:
        match = STATUS_RE.match(line.strip())
        if match:
            return match.group(1).upper(), match.group(2).strip(" -—*`")
    return None, ""


def short_view(text: str) -> str:
    """Status line and the `## Resumen` section, or the first 1500 characters as a fallback."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip().lower().startswith("## resumen")), None)
    if start is None:
        return text[:1500]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    head = [line for line in lines[:start] if STATUS_RE.match(line.strip())]
    return "\n".join(head + lines[start:end]).strip()


def state_root() -> pathlib.Path:
    if os.environ.get("AGY_BRIDGE_HOME"):
        return pathlib.Path(os.environ["AGY_BRIDGE_HOME"]).expanduser()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return pathlib.Path(os.environ["LOCALAPPDATA"]) / "agy-bridge"
    xdg = os.environ.get("XDG_STATE_HOME")
    return (pathlib.Path(xdg) if xdg else pathlib.Path.home() / ".local" / "state") / "agy-bridge"


def project_dir(project: pathlib.Path) -> pathlib.Path:
    """Per-project state folder; the hash keeps two projects with the same name apart."""
    digest = hashlib.sha1(str(project).lower().encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^A-Za-z0-9_-]", "_", project.name) or "root"
    folder = state_root() / "projects" / f"{name}-{digest}"
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / "project.txt"
    if not marker.exists():
        marker.write_text(str(project) + "\n", encoding="utf-8")
    return folder


def has_pretooluse_hook(start_dir: pathlib.Path) -> bool:
    """Is there a usable hooks.json with a PreToolUse hook in the project, an ancestor or globally?

    Mirrors agy's workspace discovery plus the global ~/.gemini/config/. In each root it checks the
    loose hooks.json and each plugin's (plugins/<name>/hooks.json). Invalid JSON counts as absent.
    It checks the precondition, not that agy loaded the hook.
    """
    roots = [base / ".agents" for base in [start_dir, *start_dir.parents]]
    roots.append(pathlib.Path.home() / ".gemini" / "config")
    for root in roots:
        for candidate in [root / "hooks.json", *sorted(root.glob("plugins/*/hooks.json"))]:
            if not candidate.is_file():
                continue
            try:
                hooks_data = json.loads(candidate.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(hooks_data, dict) and any(
                    isinstance(group, dict) and group.get("PreToolUse") for group in hooks_data.values()):
                return True
    return False


def sanitize_thread_name(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]", "_", name.strip()).strip("_")
    return clean or "principal"


def load_thread_state(threads_dir: pathlib.Path, project: pathlib.Path, thread: str) -> dict:
    # Fall back to the old in-project location so threads started with earlier versions resume.
    for target in (threads_dir / f"{thread}.json", project / ".agy_state" / f"{thread}.json"):
        if target.exists():
            try:
                return json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
    return {}


def save_thread_state(threads_dir: pathlib.Path, thread: str, conversation_id: str, usage: dict) -> None:
    threads_dir.mkdir(parents=True, exist_ok=True)
    target = threads_dir / f"{thread}.json"
    temp = threads_dir / f"{thread}.json.tmp.{os.getpid()}"
    payload = {
        "conversation_id": conversation_id,
        "usage": usage,  # cumulative for the whole conversation, as agy reports it
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, target)  # atomic: a crash never leaves a half-written state file
    except OSError:
        temp.unlink(missing_ok=True)


def list_threads(state: pathlib.Path, project: pathlib.Path) -> int:
    files = sorted((state / "threads").glob("*.json"))
    print(f"Proyecto: {project}\nEstado y bitácora: {state}")
    if not files:
        print("No hay hilos registrados.")
        return 0
    for path in files:
        try:
            info = json.loads(path.read_text(encoding="utf-8"))
            tokens = (info.get("usage") or {}).get("input_tokens", 0)
            print(f"  - {path.stem}: id={info.get('conversation_id') or '(sin id)'} | "
                  f"input acumulado={tokens} | actualizado={info.get('updated_at', '?')}")
        except (OSError, ValueError):
            print(f"  - {path.stem}: (archivo corrupto)")
    return 0


def rotate_log(log_dir: pathlib.Path, keep: int) -> None:
    """Keep only the files of the newest `keep` calls (names start with a sortable timestamp)."""
    calls = sorted({p.name.split(".", 1)[0] for p in log_dir.iterdir() if p.is_file()})
    for old in calls[:-keep] if keep > 0 else []:
        for path in log_dir.glob(f"{old}.*"):
            path.unlink(missing_ok=True)


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="bridge.py", allow_abbrev=False,
        description="Delegate a task to agy (Antigravity). Brief from --brief-file, arguments or stdin.")
    parser.add_argument("prompt", nargs="*", help="short brief as text (prefer --brief-file)")
    parser.add_argument("--brief-file", help="read the brief from this file")
    parser.add_argument("--thread", help="named thread (default: principal)")
    parser.add_argument("--continue", dest="resume", action="store_true", help="resume the thread")
    parser.add_argument("--id", help="resume this conversation id")
    parser.add_argument("--list", action="store_true", help="list this project's threads")
    parser.add_argument("--project", help="project folder (default: current directory)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"agy model id (default: {DEFAULT_MODEL})")
    parser.add_argument("--effort", choices=EFFORTS, type=str.lower,
                        help=f"reasoning effort (default: {DEFAULT_EFFORT})")
    parser.add_argument("--permissions", choices=("skip", "auto"), default=DEFAULT_PERMISSIONS,
                        help="skip: --dangerously-skip-permissions; auto: agy Auto mode, approvals "
                             f"are auto-denied (default: {DEFAULT_PERMISSIONS})")
    parser.add_argument("--timeout", default=DEFAULT_TIMEOUT_MIN,
                        help=f"minutes before agy is stopped (default: {DEFAULT_TIMEOUT_MIN})")
    parser.add_argument("--log-mode", choices=("user", "developer"), default=DEFAULT_LOG_MODE,
                        help="user: brief and answer; developer: also raw JSON and stderr "
                             f"(default: {DEFAULT_LOG_MODE})")
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args(sys.argv[1:])
    # argparse does not validate defaults, which may come from environment variables.
    for name, value, allowed in (("AGY_BRIDGE_EFFORT", DEFAULT_EFFORT, EFFORTS),
                                 ("AGY_BRIDGE_PERMISSIONS", args.permissions, ("skip", "auto")),
                                 ("AGY_BRIDGE_LOG_MODE", args.log_mode, ("user", "developer"))):
        if value not in allowed:
            print(f"Error: {name}='{value}' no válido. Opciones: {', '.join(allowed)}.", file=sys.stderr)
            return 2
    try:
        timeout_min = int(args.timeout)
        if timeout_min < 1:
            raise ValueError
    except ValueError:
        print(f"Error: timeout '{args.timeout}' no válido; debe ser un entero de minutos >= 1.",
              file=sys.stderr)
        return 2
    timeout_secs = timeout_min * 60 + 60  # margin over agy's own --print-timeout

    # Resolve the real path: launched through a symlinked path, agy denies writes in its workspace.
    project = pathlib.Path(args.project or os.getcwd()).expanduser().resolve()
    if not project.is_dir():
        print(f"Error: el proyecto '{project}' no existe o no es un directorio.", file=sys.stderr)
        return 2
    state = project_dir(project)
    threads_dir, log_dir = state / "threads", state / "log"

    if args.list:
        return list_threads(state, project)

    if args.brief_file:
        if args.prompt:
            print("Error: usa --brief-file o el texto como argumento, no ambos.", file=sys.stderr)
            return 2
        try:
            prompt = pathlib.Path(args.brief_file).expanduser().read_text(encoding="utf-8-sig").strip()
        except OSError as exc:
            print(f"Error: no se pudo leer el brief '{args.brief_file}': {exc}", file=sys.stderr)
            return 2
    else:
        prompt = " ".join(args.prompt).strip()
        if not prompt and not sys.stdin.isatty():
            prompt = sys.stdin.read().strip()
    if not prompt:
        print("Error: se requiere un brief (--brief-file, texto o entrada estándar).", file=sys.stderr)
        return 2

    # An id with an effort suffix (gemini-4-neon-high) already sets the effort, and agy rejects a
    # conflicting --effort. Pass it only when the id has no suffix or the caller asked for it.
    model = args.model.strip()
    suffixed = model.rsplit("-", 1)[-1] in EFFORTS
    effort = args.effort or (None if suffixed else DEFAULT_EFFORT)
    effort_args = ["--effort", effort] if effort else []

    thread = sanitize_thread_name(args.thread or "principal")
    is_ephemeral = bool(args.id and not args.thread)

    # agy reports usage cumulated over the whole conversation. The per-call delta needs the totals
    # saved after the previous call, which exist only when resuming the conversation stored for
    # this thread; otherwise the baseline is unknown (None).
    baseline = None
    if is_ephemeral:
        target_id, is_resumed = args.id.strip(), True
    else:
        saved = load_thread_state(threads_dir, project, thread)
        saved_id = (saved.get("conversation_id") or "").strip()
        target_id, is_resumed = None, False
        if args.id:
            target_id, is_resumed = args.id.strip(), True
        elif args.resume:
            if saved_id:
                target_id, is_resumed = saved_id, True
            else:
                print(f"[AGY_WARNING] hilo '{thread}' sin ID previo; se abre conversación nueva")
        if not is_resumed:
            baseline = {}
        elif target_id == saved_id and isinstance(saved.get("usage"), dict):
            baseline = saved["usage"]

    if args.permissions == "skip" and not has_pretooluse_hook(project):
        print("[AGY_NO_GUARDIAN] Modo skip sin hook PreToolUse (ni en .agents/ del proyecto o sus "
              "ancestros, ni en ~/.gemini/config/): agy correrá sin freno.", file=sys.stderr)

    cmd = [
        # No -p: agy reads the prompt from stdin when -p is omitted ("-p -" would send a literal "-").
        AGY_BIN,
        "--model", model, *effort_args,
        "--disable-slash-commands",  # a brief starting with "/" would otherwise run a local CLI command
        "--add-dir", str(project),
        "--output-format", "json",
        "--print-timeout", f"{timeout_min}m",
    ]
    if args.permissions == "skip":
        cmd.append("--dangerously-skip-permissions")
    if target_id:
        cmd.extend(["--conversation", target_id])

    # Save the brief before running, so it survives a timeout or crash: when a result is wrong,
    # the first question is whether the brief carried the right data.
    log_base = log_dir / f"{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}_{'efimero' if is_ephemeral else thread}"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_base.with_suffix(".brief.md").write_text(prompt + RESPONSE_PROTOCOL, encoding="utf-8")
    except OSError:
        pass

    response_data, error_message, proc = None, "", None
    started = time.monotonic()  # measured here: agy's duration_seconds is time since the conversation started
    try:
        proc = subprocess.run(
            cmd, cwd=str(project), capture_output=True, text=True,
            encoding="utf-8", errors="replace", input=prompt + RESPONSE_PROTOCOL, timeout=timeout_secs,
        )
        response_data = json.loads(proc.stdout)
        if response_data.get("status") != "SUCCESS":
            error_message = response_data.get("error") or proc.stderr or proc.stdout
    except subprocess.TimeoutExpired:
        error_message = f"Timeout de {timeout_min} min excedido."
    except (json.JSONDecodeError, TypeError):
        error_message = (proc.stderr or proc.stdout if proc else "") or "Salida no JSON"
    except OSError as exc:
        error_message = f"No se pudo invocar el ejecutable '{AGY_BIN}': {exc}"
    elapsed = time.monotonic() - started

    data = response_data if isinstance(response_data, dict) else {}
    usage = {key: int(value) for key, value in (data.get("usage") or {}).items()
             if isinstance(value, (int, float))}
    conversation_id = data.get("conversation_id") or target_id or ""
    # Save the thread even after a failure or denial, so --continue can pick the conversation up.
    if not is_ephemeral and conversation_id:
        save_thread_state(threads_dir, thread, conversation_id, usage)

    def delta(key):
        if baseline is None:
            return "n/d"
        return str(max(usage.get(key, 0) - int(baseline.get(key) or 0), 0))

    response_text = data.get("response") or ""
    denied = data.get("denied_actions") or []
    lines = []
    if not is_ephemeral and not conversation_id:
        lines.append(f"[AGY_WARNING] sin conversation_id; el hilo '{thread}' no quedó fijado")
    lines += [
        f"[AGY_THREAD] hilo: {'(efimero)' if is_ephemeral else thread} | id: {conversation_id or '(sin id)'} | "
        f"modo: {'retomado' if is_resumed else 'nuevo'} | modelo: {model}{' ' + effort if effort else ''} | "
        f"permisos: {args.permissions}",
        f"[AGY_METRICS] (acumulado de la conversación) Input: {usage.get('input_tokens', 0)} | "
        f"Output: {usage.get('output_tokens', 0)} | Total: {usage.get('total_tokens', 0)} | "
        f"Cache leído: {usage.get('cache_read_tokens', 0)}",
        f"[AGY_DELTA] (esta llamada) Input: {delta('input_tokens')} | Output: {delta('output_tokens')} | "
        f"Thinking: {delta('thinking_tokens')} | Cache leído: {delta('cache_read_tokens')} | "
        f"Tiempo: {elapsed:.0f}s",
    ]
    code = 0
    if data.get("status") != "SUCCESS":
        lines.append(f"[AGY_FAILED] agy no completó la tarea. Detalle: {error_message.strip()[:300]}")
        code = EXIT_FAILED
    elif denied or not response_text.strip():
        # In headless mode agy auto-denies anything that needs approval, cancels the turn and
        # still reports SUCCESS with exit code 0. That is not a finished task.
        actions = ", ".join(str(d.get("action", d)) if isinstance(d, dict) else str(d) for d in denied)
        lines.append(f"[AGY_DENIED] agy no terminó la tarea: "
                     f"{'acciones denegadas: ' + actions if denied else 'respuesta vacía'}.")
        code = EXIT_DENIED
    else:
        status, reason = parse_status(response_text)
        if status == "INCOMPLETO":
            # agy may stop on a blocked action and explain it in prose, with no denied_actions.
            lines.append(f"[AGY_INCOMPLETE] agy dice que no terminó la tarea: {reason or 'sin motivo'}.")
            code = EXIT_DENIED
        elif status is None:
            lines.append("[AGY_WARNING] la respuesta no trae la línea ESTADO; revisa si terminó la tarea.")
    shown = response_text
    if len(response_text) > MAX_PRINT_CHARS:
        shown = short_view(response_text)
        lines.append(f"[AGY_TRUNCATED] respuesta de {len(response_text)} caracteres; aquí solo el resumen. "
                     f"Completa en {log_base}.response.md")
    lines.append(f"[AGY_LOG] {log_base}.*")

    summary = "\n".join(lines)
    print(shown + ("\n\n---\n" if shown else "") + summary)

    try:
        log_base.with_suffix(".response.md").write_text(
            response_text + "\n\n---\n" + summary + "\n", encoding="utf-8")
        if args.log_mode == "developer":
            if proc is not None:
                log_base.with_suffix(".raw.json").write_text(proc.stdout or "", encoding="utf-8")
                log_base.with_suffix(".stderr.txt").write_text(proc.stderr or "", encoding="utf-8")
            log_base.with_suffix(".cmd.txt").write_text(" ".join(cmd) + "\n", encoding="utf-8")
        rotate_log(log_dir, LOG_KEEP)
    except OSError:
        pass
    return code


if __name__ == "__main__":
    sys.exit(main())
