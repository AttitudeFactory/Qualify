#!/usr/bin/env python3
"""Keep this machine's main checkout and its `.venv` current (m-25398258).

Dependabot updates `uv.lock` in the repo, but nothing brought it to each developer's machine.
Claude Code sessions read their agent list from the MAIN checkout (even from a worktree) and
every worktree uses its `.venv`, so those two are what must stay current.

Modes:
  (default)  SessionStart hook: reads only local state, prints ONE line when behind (else
             nothing) and starts the slow parts (`git fetch origin main`, the environment
             comparison) detached, at most every 30 minutes. Always exits 0. Silent in cloud
             sessions, in CI and with no `.venv`.
  --now      `just actualizar`: fast-forward the main checkout and sync its `.venv`.
             --esperar waits for processes using the `.venv`; --forzar updates anyway.
  --check    print the state in detail (local refs, no fetch); exit 1 when behind.

Commit drift is computed live from the local `origin/main`. Environment drift is computed in
the background with `uv sync --check --inexact` (extra packages are not drift) and only
reported while HEAD, `uv.lock` and the installed distributions are the same as then.

A process "uses" the `.venv` when its executable is inside it (or it is a python running a path
inside it). Days-old orphaned multiprocessing helpers count too: we cannot know they are idle.
Nothing is ever killed. Not detected: an activated venv whose command line is a bare `python`.

State, locks and version backups live in `<git common dir>/qualify-machine-update/`.
Migrations are never run. Never resets, stashes, checks out or deletes anything.

Runs outside any venv on macOS, Linux and Windows (Git Bash): system `python3`, standard
library only.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

THROTTLE_SECONDS = 30 * 60
MANY_COMMITS = 50
RELEVANT = ("uv.lock", ".claude", "CLAUDE.md")
MIGRATIONS = "migrations/postgres/versions"
WAIT_SECONDS = 5 * 60
POLL_SECONDS = 5
IMPORTS = "import qualify_api, qualify_shared, qualify_creative, anthropic, psycopg"
STATE_DIR = "qualify-machine-update"
FIX = "just actualizar"

_EXTRA_PATH = (os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin")


def _env() -> dict[str, str]:
    env = dict(os.environ)
    # These would point uv or python somewhere other than the main checkout's .venv.
    for name in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_FROZEN", "PYTHONPATH"):
        env.pop(name, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    if env.get("QUALIFY_UPDATE_EXACT_PATH"):  # tests: no fallback dirs, so a stub can be missing
        return env
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    env["PATH"] = os.pathsep.join(parts + [p for p in _EXTRA_PATH if p not in parts])
    return env


def _run(cmd: list[str], cwd: str, timeout: int = 30) -> tuple[int, str, str] | None:
    """(exit code, stdout, stderr), or None when the program is missing or hangs."""
    program = shutil.which(cmd[0], path=_env()["PATH"]) or cmd[0]
    try:
        out = subprocess.run(
            [program, *cmd[1:]],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.returncode, out.stdout, out.stderr


def _git(root: str, *args: str) -> str | None:
    out = _run(["git", *args], root)
    return out[1].strip() if out and out[0] == 0 else None


class Checkout:
    """The main checkout, resolved from any of its worktrees."""

    def __init__(self, root: str, common: str) -> None:
        self.root = root
        self.venv = os.path.join(root, ".venv")
        self.state_dir = os.path.join(common, STATE_DIR)

    def path(self, name: str) -> str:
        os.makedirs(self.state_dir, exist_ok=True)
        return os.path.join(self.state_dir, name)

    def python(self) -> str:
        sub = ("Scripts", "python.exe") if sys.platform == "win32" else ("bin", "python")
        return os.path.join(self.venv, *sub)

    def distributions(self) -> list[str]:
        """`name==version` of everything installed, read from the dist-info directory names."""
        base = glob.escape(self.venv)
        found = []
        for pattern in (("lib", "python*"), ("Lib",)):
            sites = os.path.join(base, *pattern, "site-packages", "*.dist-info")
            for path in glob.glob(sites):
                name, _, version = os.path.basename(path)[: -len(".dist-info")].partition("-")
                found.append(f"{name}=={version}")
        return sorted(set(found))

    def groups(self) -> list[str]:
        """Keep `ml` when torch is installed: alternating the two breaks the venv."""
        has_torch = any(d.startswith("torch==") for d in self.distributions())
        return ["--group", "ml"] if has_torch else []


def resolve(start: str) -> Checkout | None:
    common = _git(start, "rev-parse", "--git-common-dir")
    if not common:
        return None
    if not os.path.isabs(common):
        common = os.path.join(start, common)
    common = os.path.realpath(common)
    return Checkout(os.path.dirname(common), common)


def _behind(co: Checkout) -> tuple[int, list[str]]:
    """(commits origin/main has and HEAD lacks, which RELEVANT paths they touch)."""
    count = _git(co.root, "rev-list", "--count", "HEAD..origin/main")
    if not count or count == "0":
        return 0, []
    names = _git(co.root, "diff", "--name-only", "HEAD...origin/main", "--", *RELEVANT) or ""
    changed = names.splitlines()
    touched = [p for p in RELEVANT if any(n == p or n.startswith(p + "/") for n in changed)]
    return int(count), touched


def _env_drift(co: Checkout) -> tuple[str, list[str]]:
    """('current' | 'drift' | 'unknown', changes such as `anthropic 1.15.0 -> 2.3.0`)."""
    cmd = ["uv", "sync", "--project", co.root, "--locked", "--inexact", "--check"]
    out = _run(cmd + co.groups(), co.root, timeout=120)
    if out is None:
        return "unknown", []
    code, stdout, stderr = out
    if code == 0:
        return "current", []
    text = stdout + stderr
    # Exit 1 also covers a lock that no longer matches pyproject.toml: that is not drift.
    if code != 1 or "environment is outdated" not in text:
        return "unknown", []
    old: dict[str, str] = {}
    new: dict[str, str] = {}
    for sign, name, version in re.findall(r"^ ([-+~]) ([\w.-]+)(?:==(\S+))?", text, re.M):
        (old if sign == "-" else new)[name] = version
    changes = []
    for name in sorted(set(old) | set(new)):
        before, after = old.get(name), new.get(name)
        if before and after and before != after:
            changes.append(f"{name} {before} → {after}")
        else:
            changes.append(name)
    # Version changes first: they are what tells the reader something.
    changes.sort(key=lambda c: "→" not in c)
    return "drift", changes


def _describe(changes: list[str]) -> str:
    if not changes:
        return "el entorno no coincide con uv.lock"
    sample = ", ".join(changes[:2])
    return f"el entorno no coincide con uv.lock ({len(changes)} paquetes, p. ej. {sample})"


def _key(co: Checkout) -> dict[str, str]:
    """What an environment comparison was made against."""
    with open(os.path.join(co.root, "uv.lock"), "rb") as fh:
        lock = hashlib.sha256(fh.read()).hexdigest()
    installed = hashlib.sha256("\n".join(co.distributions()).encode()).hexdigest()
    return {"head": _git(co.root, "rev-parse", "HEAD") or "", "lock": lock, "env": installed}


def _stored_drift(co: Checkout) -> list[str] | None:
    """The background result, only if it still applies."""
    try:
        with open(os.path.join(co.state_dir, "state.json"), encoding="utf-8") as fh:
            state = json.load(fh)
        if state["drift"] is None or state["key"] != _key(co):
            return None
        return [str(c) for c in state["drift"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _try_lock(fh: object) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _fetch(co: Checkout) -> bool:
    out = _run(["git", "fetch", "--quiet", "origin", "main"], co.root, timeout=120)
    return bool(out and out[0] == 0)


def refresh(co: Checkout) -> None:
    """The detached part of the hook: fetch, compare the environment, store the result."""
    with open(co.path("refresh.lock"), "w") as lock:
        if not _try_lock(lock):
            return
        with open(co.path("checked"), "w") as fh:
            fh.write(str(int(time.time())))
        _fetch(co)
        key = _key(co)  # taken before the check: a change during it discards the result
        status, changes = _env_drift(co)
        state = {"key": key, "drift": changes if status == "drift" else None}
        tmp = co.path(f"state.json.tmp-{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, co.path("state.json"))


def _throttled(co: Checkout) -> bool:
    try:
        age = time.time() - os.stat(os.path.join(co.state_dir, "checked")).st_mtime
    except OSError:
        return False
    return age < THROTTLE_SECONDS


def _spawn(cmd: list[str]) -> None:
    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": _env(),
    }
    if sys.platform != "win32":
        subprocess.Popen(cmd, start_new_session=True, **kwargs)
        return
    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, + CREATE_BREAKAWAY_FROM_JOB when allowed.
    flags = 0x00000008 | 0x00000200
    try:
        subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kwargs)
    except PermissionError:
        subprocess.Popen(cmd, creationflags=flags, **kwargs)


def _hook_cwd() -> str:
    """The session cwd from the hook JSON, then $CLAUDE_PROJECT_DIR, then $PWD."""
    if not sys.stdin.isatty():
        try:
            data = json.loads(sys.stdin.read() or "{}")
            cwd = data.get("cwd") if isinstance(data, dict) else None
            if isinstance(cwd, str) and os.path.isdir(cwd):
                return cwd
        except (OSError, ValueError):
            pass
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("PWD") or os.getcwd()


def hook() -> None:
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        return
    if os.environ.get("CI", "").lower() not in ("", "0", "false"):
        return
    co = resolve(_hook_cwd())
    if co is None or not os.path.isdir(co.venv):
        return
    parts = []
    count, touched = _behind(co)
    if touched or count >= MANY_COMMITS:
        what = f", con cambios en {', '.join(touched)}" if touched else ""
        parts.append(f"la copia principal está {count} commits atrás de origin/main{what}")
    drift = _stored_drift(co)
    if drift is not None:
        parts.append(_describe(drift))
    if parts:
        print(f"equipo desactualizado: {'; '.join(parts)} — ejecuta: {FIX}")
    if not _throttled(co):
        _spawn([sys.executable, os.path.abspath(__file__), "--background", co.root])


# --- --check and --now -------------------------------------------------------------------------


def check(co: Checkout) -> int:
    branch = _git(co.root, "branch", "--show-current") or "(sin rama)"
    count, touched = _behind(co)
    print(f"Copia principal: {co.root} (rama {branch})")
    what = f" (cambian {', '.join(touched)})" if touched else ""
    print(f"Commits atrás del último origin/main descargado: {count}{what}")
    if not os.path.isdir(co.venv):
        print("Entorno: no hay .venv — créalo con: just sync")
        return 1
    status, changes = _env_drift(co)
    if status == "current":
        print("Entorno: coincide con uv.lock")
    elif status == "drift":
        print(f"Entorno: {len(changes)} paquetes no coinciden con uv.lock")
        for change in changes:
            print(f"  {change}")
    else:
        print("Entorno: no se pudo comparar (¿falta uv, o uv.lock no corresponde a pyproject?)")
    if count or status != "current":
        print(f"Para ponerte al día: {FIX}")
        return 1
    return 0


def update_checkout(co: Checkout) -> tuple[bool, bool]:
    """(checkout ended current, it is safe to sync the environment to its lock)."""
    branch = _git(co.root, "branch", "--show-current")
    if branch != "main":
        print(f"Código: no lo toqué, la copia principal está en «{branch or 'sin rama'}».")
        print(f"  Cambia a main en {co.root} y vuelve a ejecutar {FIX}. No toco el entorno.")
        return False, False
    own = _git(co.root, "rev-list", "--count", "origin/main..HEAD")
    if own != "0":
        print(f"Código: no lo toqué, main tiene {own or '?'} commits propios que no están en")
        print("  origin/main. Pásalos a otra rama y abre un PR. No toco el entorno.")
        return False, False
    status = _git(co.root, "status", "--porcelain", "--untracked-files=no")
    deps = _git(
        co.root, "status", "--porcelain", "--untracked-files=no", "--", "uv.lock", "*pyproject.toml"
    )
    safe = deps == ""
    count = _git(co.root, "rev-list", "--count", "HEAD..origin/main")
    if count == "0":
        print("Código: la copia principal ya está al día.")
        return True, True
    if status != "":
        print("Código: no lo toqué, hay archivos modificados en la copia principal:")
        for line in (status or "(git status falló)").splitlines()[:10]:
            print(f"  {line}")
        print("  Guárdalos en una rama (commit) y vuelve a ejecutar el comando.")
        return False, safe
    before = _git(co.root, "rev-parse", "HEAD")
    out = _run(["git", "merge", "--ff-only", "origin/main"], co.root, timeout=300)
    if out is None or out[0] != 0:
        print("Código: git no pudo adelantar main. No se cambió nada:")
        for line in (out[2] if out else "git no respondió").strip().splitlines()[:12]:
            print(f"  {line}")
        print("  Si nombra archivos sin seguimiento, muévelos o renómbralos y repite.")
        return False, safe
    print(f"Código: main adelantado {count} commits.")
    added = _git(
        co.root, "diff", "--name-only", "--diff-filter=A", before or "", "HEAD", "--", MIGRATIONS
    )
    if added:
        print(f"Base de datos: llegaron {len(added.splitlines())} migraciones; falta: just migrate")
    return True, True


def _short_command(command: str) -> str:
    """Program plus script or module name only: arguments may hold secrets."""
    words = command.split()
    name = os.path.basename(words[0]) if words else "?"
    rest = [w for w in words[1:] if w not in ("-B", "-u", "-E", "-I", "-s")]
    if "multiprocessing" in command:
        return f"{name} (ayudante de multiprocessing)"
    if len(rest) > 1 and rest[0] == "-m" and re.fullmatch(r"[\w.]+", rest[1]):
        return f"{name} -m {rest[1]}"
    if rest and os.sep in rest[0] and not rest[0].startswith("-"):
        return f"{name} {os.path.basename(rest[0])}"
    return name


def venv_users(co: Checkout) -> list[tuple[int, str, str]] | None:
    """(pid, elapsed, short command) of processes using the venv; None if unlistable."""
    if sys.platform == "win32":
        return None
    out = _run(["ps", "-axo", "pid=,ppid=,etime=,command="], co.root)
    if out is None or out[0] != 0:
        return None
    rows = {}
    for line in out[1].splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and fields[0].isdigit() and fields[1].isdigit():
            rows[int(fields[0])] = (int(fields[1]), fields[2], fields[3])
    mine = {os.getpid()}
    pid = os.getppid()
    while pid > 0 and pid not in mine:
        mine.add(pid)
        pid = rows.get(pid, (0,))[0]
    roots = {co.venv + os.sep, os.path.realpath(co.venv) + os.sep}
    users = []
    for pid, (_, elapsed, command) in sorted(rows.items()):
        if pid in mine or "machine-update.py" in command:
            continue
        first = os.path.basename(command.split()[0])
        inside = command.startswith((*roots, ".venv/", "./.venv/"))
        if inside or (
            first.lower().startswith("python") and any(f" {r}" in command for r in roots)
        ):
            users.append((pid, elapsed, _short_command(command)))
    return users


def venv_is_free(co: Checkout, *, wait: bool, force: bool) -> bool:
    users = venv_users(co)
    limit = float(os.environ.get("QUALIFY_UPDATE_WAIT_SECONDS", WAIT_SECONDS))
    deadline = time.monotonic() + limit
    if wait and users:
        print(f"Entorno: espero a que terminen {len(users)} procesos (hasta {limit:.0f} s)…")
        # Days-old processes (etime "D-hh:mm:ss") are not going to finish by waiting.
        while users and time.monotonic() < deadline and not all("-" in u[1] for u in users):
            time.sleep(min(POLL_SECONDS, max(deadline - time.monotonic(), 0.1)))
            users = venv_users(co)
    if users is None:
        print("Entorno: no puedo ver qué procesos usan el .venv en este equipo.")
        if not force:
            print(f"  Cierra la app, los workers y las pruebas y ejecuta: {FIX} --forzar")
        return force
    if not users:
        return True
    print("Entorno: estos procesos están usando el .venv (pid, tiempo activo, programa):")
    for pid, elapsed, command in users:
        print(f"  {pid}  {elapsed}  {command}")
    if force:
        print("  Sigo porque usaste --forzar; reinícialos después.")
        return True
    print("  No actualicé el entorno. Ciérralos, o usa --esperar (procesos cortos) o")
    print("  --forzar (actualiza aunque estén abiertos; no mata ninguno).")
    return False


def _unhide_pth(co: Checkout) -> None:
    """macOS: Python 3.12 skips `.pth` files flagged hidden (see the qualify-dev-env skill)."""
    if not hasattr(os, "chflags"):
        return
    pattern = os.path.join(glob.escape(co.venv), "lib", "python*", "site-packages", "*.pth")
    for path in glob.glob(pattern):
        try:
            flags = os.stat(path).st_flags
            if flags & stat.UF_HIDDEN:
                os.chflags(path, flags & ~stat.UF_HIDDEN)
        except OSError:
            pass  # the import check below is the real verdict


def _save_versions(co: Checkout) -> str:
    path = co.path(f"versions-{time.strftime('%Y%m%d-%H%M%S')}.txt")
    with open(path, "w", encoding="utf-8") as fh:
        # The workspace's own packages are editable installs, not on any index.
        fh.writelines(f"{d}\n" for d in co.distributions() if not d.startswith("qualify"))
    return path


def update_env(co: Checkout, *, wait: bool, force: bool) -> bool:
    if not os.path.isdir(co.venv):
        print("Entorno: no hay .venv en la copia principal; créalo con: just sync")
        return False
    status, changes = _env_drift(co)
    saved = ""
    if status != "current":
        if status == "drift":
            print(f"Entorno: {_describe(changes)}.")
        if not venv_is_free(co, wait=wait, force=force):
            return False
        saved = _save_versions(co)
        print(f"Entorno: versiones actuales guardadas en {saved}")
        cmd = ["uv", "sync", "--project", co.root, "--locked", "--inexact", *co.groups()]
        out = _run(cmd, co.root, timeout=900)
        if out is None or out[0] != 0:
            print("Entorno: uv sync falló:")
            for line in (out[2] if out else "uv no está o no respondió").strip().splitlines()[-8:]:
                print(f"  {line}")
            _print_rollback(co, saved)
            return False
    _unhide_pth(co)
    imported = _run([co.python(), "-c", IMPORTS], co.venv, timeout=120)
    if imported is None or imported[0] != 0:
        error = imported[2].strip().splitlines() if imported else []
        print(f"Entorno: la prueba de importación falló. {error[-1] if error else ''}")
        if saved:
            _print_rollback(co, saved)
        else:
            print("  Revisa la skill qualify-dev-env (trampas del .venv).")
        return False
    print("Entorno: al día y las librerías cargan bien.")
    return True


def _print_rollback(co: Checkout, saved: str) -> None:
    print(f'  Para volver atrás: uv pip install --python "{co.python()}" -r "{saved}"')


def now(co: Checkout, *, wait: bool, force: bool) -> int:
    with open(co.path("now.lock"), "w") as lock:
        if not _try_lock(lock):
            print("Ya hay otra actualización en curso; espera a que termine.")
            return 1
        fetched = _fetch(co)
        if not fetched:
            print("Aviso: no pude descargar origin/main (¿sin conexión?); uso lo último que hay.")
        code_ok, env_safe = update_checkout(co)
        env_ok = update_env(co, wait=wait, force=force) if env_safe else False
        if fetched and code_ok and env_ok:
            print("Listo: tu equipo está al día. Abre una sesión nueva de Claude Code.")
            return 0
        print("Quedaron cosas sin actualizar (ver arriba).")
        return 1


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError, ValueError):
        pass
    if not argv or argv[0] == "--background":
        try:  # hook mode and its child: every failure path exits 0
            if not argv:
                hook()
            else:
                root = argv[1]
                co = resolve(root)
                if co:
                    refresh(co)
        except Exception:
            pass
        return 0
    parser = argparse.ArgumentParser(prog=FIX)
    parser.add_argument("--now", action="store_true", help="actualizar")
    parser.add_argument("--check", action="store_true", help="solo mostrar el estado")
    parser.add_argument("--esperar", action="store_true", help="esperar procesos cortos")
    parser.add_argument("--forzar", action="store_true", help="actualizar aunque esté en uso")
    args = parser.parse_args(argv)
    if not (args.now or args.check):
        parser.error("usa --now o --check")
    co = resolve(os.getcwd())
    if co is None:
        print("Ejecútalo desde el repositorio o uno de sus worktrees.")
        return 1
    if args.check:
        return check(co)
    return now(co, wait=args.esperar, force=args.forzar)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
