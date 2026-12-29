"""Personal, offline Setup. Runs under the extracted CPython, never a system pip."""

from contextlib import ExitStack, closing
from pathlib import Path
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile


WINDOWS = os.name == "nt"
PROGRAMS = "Scripts" if WINDOWS else "bin"
COMMAND = "oea.exe" if WINDOWS else "oea"
PYTHON = Path("python.exe" if WINDOWS else "bin/python3")
ROOT = Path(sys.argv[0]).parent


def check_location(path):
    if any((folder / ".git").exists() or (folder / "src/oea/__init__.py").is_file()
           for folder in (path, *path.parents)):
        raise ValueError("Keep OEA outside Git and source directories.")
    if WINDOWS:
        import ctypes
        if str(path).startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 4:
            raise ValueError("Choose local storage for OEA.")
        for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            if os.environ.get(name) and path.is_relative_to(Path(os.environ[name]).resolve()):
                raise ValueError("Keep OEA outside synchronized directories.")


def lock(stack, path):
    stream = stack.enter_context(path.open("a+b"))
    stream.seek(0)
    try:
        if WINDOWS:
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise RuntimeError("Close OEA with Exit OEA in the Start menu or desktop menu. For a foreground Host, press Ctrl+C in its terminal. Close other installers before updating.") from exc


def command(*args):
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def prepare(runtime, version):
    print("Installing OEA and its bundled dependencies offline...", flush=True)
    base = runtime / "base" / "python"
    shutil.copytree(ROOT / "python", base, symlinks=True)
    private = base / PYTHON
    command(private, "-I", "-B", "-m", "venv", "--without-pip", runtime)
    python = runtime / PROGRAMS / ("python.exe" if WINDOWS else "python")
    pip = [sys.executable, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", python]
    package = f"orchestrate-everything-with-agents[web,mcp,workbench]=={version}"
    command(*pip, "install", "--quiet", "--no-cache-dir", "--no-compile", "--no-index",
            "--only-binary=:all:", "--find-links", ROOT / "wheels", package)
    command(*pip, "check")
    command(python, "-I", "-B", "-c", """
import hashlib, json, subprocess, sys
from importlib.metadata import version
import oea, fastapi, mcp, langgraph, iroh
from oea.workspace.native import executable
exe = executable()
manifest = json.loads(exe.with_name('manifest.json').read_text(encoding='utf-8'))
if hashlib.sha256(exe.read_bytes()).hexdigest() != manifest['sha256']:
    raise SystemExit('Unexpected native component hash')
info = json.loads(subprocess.check_output([exe, '--inspect'], timeout=30))
if not (info['version'] == manifest['version'] == oea.__version__ == version('orchestrate-everything-with-agents') == sys.argv[1]):
    raise SystemExit('Unexpected OEA or native component version')
""", version)
    shutil.copytree(ROOT / "notices", runtime / "notices")


def add_entry(home):
    if os.environ.get("OEA_HOME"):
        return
    if WINDOWS:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            try:
                value, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                value, kind = "", winreg.REG_EXPAND_SZ
            if str(home / "bin").casefold() not in [s.rstrip("\\").casefold() for s in value.split(";")]:
                winreg.SetValueEx(key, "Path", 0, kind, (value.rstrip(";") + ";" if value else "") + str(home / "bin"))
        import ctypes
        ctypes.windll.user32.SendMessageTimeoutW(0xffff, 0x1a, 0, "Environment", 2, 1000, None)
    else:
        link = Path.home() / ".local/bin/oea"
        link.parent.mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(link):
            link.symlink_to(home / "bin/oea")


def confirm_upgrade(data):
    database = data / "oea.sqlite"
    if not database.is_file():
        return False
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        metadata = dict(db.execute("SELECT key,value FROM metadata"))
    if (metadata.get("schema_revision") == (ROOT / "schema.txt").read_text(encoding="ascii")
            and metadata.get("protocol_version") == "9.0"):
        return False
    question = "Existing OEA data needs an offline upgrade. Back it up in the OEA backups folder and upgrade it now?"
    answer = sys.argv[4] == "approve"
    if sys.argv[4] == "ask":
        if WINDOWS:
            import ctypes
            answer = ctypes.windll.user32.MessageBoxW(None, question, "OEA Setup", 0x124) == 6
        elif sys.stdin.isatty():
            answer = input(question + " [y/N] ").strip().lower() in {"y", "yes"}
        elif shutil.which("zenity"):
            answer = subprocess.run(["zenity", "--question", "--default-cancel", "--title=OEA Setup",
                                     "--text", question]).returncode == 0
    if not answer:
        raise ValueError("Your data and program are unchanged. To proceed, authorize backup and migration with --upgrade-state.")
    return True


def install(home, version):
    if home == home.parent or home == Path.home().resolve():
        raise ValueError("Choose a dedicated OEA home.")
    data = (home / "data").resolve()
    previous_data = os.environ.get("OEA_DATA_DIR")
    if previous_data and not os.environ.get("OEA_HOME") and not (data / "oea.sqlite").exists():
        if (Path(previous_data).expanduser() / "oea.sqlite").is_file():
            raise ValueError("Relocate the old OEA data directory offline before installing.")
    for path in (home, data):
        check_location(path)
    runtime = home / "runtime"
    binaries = home / "bin"
    for path in (runtime, binaries):
        if path.is_symlink() or path.is_junction():
            raise ValueError("The OEA runtime and bin must be local directories.")
    if runtime.exists() and not (runtime / PROGRAMS / COMMAND).is_file():
        raise ValueError("An unrecognized runtime directory is already in use.")
    home.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        lock(stack, home / "setup.lock")
        offline = stack.enter_context(ExitStack())
        if data.is_dir():
            lock(offline, data / "host.lock")
        with zipfile.ZipFile(sys.argv[0]) as archive:
            archive.extractall(ROOT)
        upgrade = confirm_upgrade(data)
        names = [COMMAND, "OEA-Workbench.exe", "oea.ico"] if WINDOWS else [COMMAND, "OEA-Workbench", "oea.png"]
        binaries.mkdir(exist_ok=True)
        previous = runtime.exists()
        backup = None
        if previous or upgrade or any(os.path.lexists(binaries / n) for n in names):
            backups = home / "backups"
            backups.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix="setup-", dir=backups))
            print("Previous program files:", backup)
        moved, created = [], []
        try:
            if previous:
                runtime.rename(backup / "runtime")
                moved.append((runtime, backup / "runtime"))
            runtime.mkdir()
            created.append(runtime)
            prepare(runtime, version)
            if previous and WINDOWS:
                # Retire only unmodified legacy launchers installed by earlier packages.
                for path in binaries.iterdir():
                    if path.suffix.lower() in {".cmd", ".ps1"} and path.is_file() and not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() in {
                        "1df7409cc329a168d09b6448f0756ab6886cecb47ba96481076dd0b098655adf",
                        "c809469809d919533e439f469c9e807753f68e5dc55e07899dd9d79c7ac782f0",
                    }:
                        path.rename(backup / path.name)
                        moved.append((path, backup / path.name))
            for name in names:
                target = binaries / name
                if os.path.lexists(target):
                    if target.is_dir():
                        raise ValueError(f"Cannot replace a directory at {target}")
                    target.rename(backup / name)
                    moved.append((target, backup / name))
                created.append(target)
                if name != COMMAND:
                    shutil.copy2(ROOT / name, target)
                    if name == "OEA-Workbench":
                        target.chmod(0o755)
                elif WINDOWS:
                    shutil.copy2(runtime / PROGRAMS / name, target)
                else:
                    target.symlink_to(runtime / PROGRAMS / name)
            command(binaries / COMMAND, "--version")
            python = runtime / PROGRAMS / ("python.exe" if WINDOWS else "python")
            command(python, "-I", "-B", "-X", "utf8", ROOT / "desktop.py", home, sys.argv[3])
            add_entry(home)
            if upgrade:
                offline.close()
                print("Checking stopped data and creating a verified backup...", flush=True)
                command(python, "-I", "-B", "-c", """
from pathlib import Path
from oea.migration.upgrade import upgrade_state
import sys
root, backup = map(Path, sys.argv[1:])
report = upgrade_state(root, in_place=True)
if report["changed"]:
    result = upgrade_state(root, in_place=True, apply=True, backup_dir=backup)
    print("Original data backup:", result["backup_dir"])
""", data, backup / "data")
        except BaseException:
            for path in reversed(created):
                if path == runtime:
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            for path, saved in reversed(moved):
                saved.rename(path)
            raise


if __name__ == "__main__":
    try:
        install(Path(sys.argv[1]).resolve(), sys.argv[2])
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"Setup failed: {exc}")
