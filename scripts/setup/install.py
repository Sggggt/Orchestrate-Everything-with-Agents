"""Personal, offline Setup. Runs under the extracted CPython, never a system pip."""

from contextlib import ExitStack, closing
from pathlib import Path
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

from maintenance import COMMAND, PROGRAMS as BINARIES, WINDOWS, data_root, integrate, lock, previous


def progress(percent, label):
    print(f"OEA_PROGRESS {percent} {label}", flush=True)


PROGRAMS = "Scripts" if WINDOWS else "bin"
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


def command(*args):
    subprocess.run([str(a) for a in args], check=True, cwd=ROOT)


def prepare(runtime, version):
    progress(20, "Installing the private Python runtime")
    base = runtime / "base" / "python"
    shutil.copytree(ROOT / "python", base, symlinks=True)
    private = base / PYTHON
    command(private, "-I", "-B", "-m", "venv", "--without-pip", runtime)
    python = runtime / PROGRAMS / ("python.exe" if WINDOWS else "python")
    pip = [sys.executable, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check", "--python", python]
    package = f"orchestrate-everything-with-agents[web,mcp,workbench]=={version}"
    progress(42, "Installing application files and dependencies")
    command(*pip, "install", "--quiet", "--no-cache-dir", "--no-compile", "--no-index",
            "--only-binary=:all:", "--find-links", ROOT / "wheels", package)
    progress(68, "Verifying dependencies and native components")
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


def check_sessions(db):
    from compatibility import setup_impact

    db.row_factory = sqlite3.Row
    affected = setup_impact(db, *json.loads((ROOT / "compatibility.json").read_text(encoding="utf-8")))
    if not affected:
        return
    if sys.argv[4] == "wizard":
        print("OEA_SESSIONS " + json.dumps(affected), flush=True)
        if sys.stdin.readline().strip() != "yes":
            raise ValueError("Update cancelled. Your program and data are unchanged.")
        return
    summary = ", ".join(f"{name} ({count})" for name, count in affected.items())
    print(f"Remote conversations may not resume after this update: {summary}. "
          "Keep the original app and adapter to continue, or review synced history and start a new chat.", flush=True)
    if "--allow-incompatible-sessions" not in sys.argv[5:]:
        raise ValueError("Program and data unchanged. To continue, use --allow-incompatible-sessions.")


def confirm_upgrade(data):
    database = data / "oea.sqlite"
    if not database.is_file():
        return False
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        metadata = dict(db.execute("SELECT key,value FROM metadata"))
        if db.execute("SELECT 1 FROM pragma_table_info('hosted_provider_projections') WHERE name='workspace_json'").fetchone():
            check_sessions(db)
    if (metadata.get("schema_revision") == (ROOT / "schema.txt").read_text(encoding="ascii")
            and metadata.get("protocol_version") == "9.0"):
        return False
    question = "Existing OEA data needs an offline upgrade. Back it up in the OEA backups folder and upgrade it now?"
    answer = sys.argv[4] == "approve"
    if sys.argv[4] == "wizard":
        print("OEA_UPGRADE_CONFIRM", flush=True)
        answer = sys.stdin.readline().strip() == "yes"
    elif sys.argv[4] == "ask":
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
    progress(8, "Checking installation and data locations")
    if home == home.parent or home == Path.home().resolve():
        raise ValueError("Choose a dedicated OEA home.")
    data = data_root(home)
    if any(c in str(home) for c in "\r\n") or (WINDOWS and ";" in str(home)):
        raise ValueError("Choose a dedicated directory without line breaks or path separators.")
    previous_data = os.environ.get("OEA_DATA_DIR")
    if previous_data and not os.environ.get("OEA_HOME") and not (data / "oea.sqlite").exists():
        if (Path(previous_data).expanduser() / "oea.sqlite").is_file():
            raise ValueError("Relocate the old OEA data directory offline before installing.")
    for path in (home, data):
        check_location(path)
    runtime = home / "runtime"
    binaries = home / "bin"
    for path in (runtime, binaries, home / "backups"):
        if path.is_symlink() or path.is_junction():
            raise ValueError("The OEA runtime and bin must be local directories.")
    if runtime.exists() and not (runtime / PROGRAMS / COMMAND).is_file():
        raise ValueError("An unrecognized runtime directory is already in use.")
    if not runtime.exists() and not (data / "oea.sqlite").is_file():
        for path in (data, binaries):
            if path.is_dir() and any(entry != data / "host.lock" for entry in path.iterdir()):
                raise ValueError(f"Choose an empty, dedicated OEA installation folder. {path} is already in use.")
    home.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        lock(stack, home / "setup.lock")
        offline = stack.enter_context(ExitStack())
        if data.is_dir():
            lock(offline, data / "host.lock")
        with zipfile.ZipFile(sys.argv[0]) as archive:
            archive.extractall(ROOT)
        upgrade = confirm_upgrade(data)
        registration = previous(home)
        binaries.mkdir(exist_ok=True)
        upgrading = runtime.exists()
        backup = None
        if upgrading or upgrade or any(os.path.lexists(binaries / n) for n in BINARIES):
            backups = home / "backups"
            backups.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix="setup-", dir=backups))
            print("Previous program files:", backup)
        with ExitStack() as undo:
            if upgrading:
                runtime.rename(backup / "runtime")
                undo.callback((backup / "runtime").rename, runtime)
            runtime.mkdir()
            undo.callback(shutil.rmtree, runtime)
            prepare(runtime, version)
            if upgrading and WINDOWS:
                # Retire only unmodified legacy launchers installed by earlier packages.
                for path in (binaries / "Start-Workspace.cmd", binaries / "Start-Workspace.ps1"):
                    if path.is_file() and not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() in {
                        "1df7409cc329a168d09b6448f0756ab6886cecb47ba96481076dd0b098655adf",
                        "c809469809d919533e439f469c9e807753f68e5dc55e07899dd9d79c7ac782f0",
                    }:
                        path.rename(backup / path.name)
                        undo.callback((backup / path.name).rename, path)
            progress(78, "Installing application and maintenance tools")
            with zipfile.ZipFile(runtime / "uninstall.pyz", "w") as maintenance:
                maintenance.write(ROOT / "uninstall.py", "__main__.py")
                maintenance.write(ROOT / "maintenance.py", "maintenance.py")
            for name in BINARIES:
                target = binaries / name
                if os.path.lexists(target):
                    if target.is_dir():
                        raise ValueError(f"Cannot replace a directory at {target}")
                    target.rename(backup / name)
                    undo.callback((backup / name).rename, target)
                undo.callback(target.unlink, missing_ok=True)
                if name != COMMAND:
                    shutil.copy2(ROOT / name, target)
                    if name in ("OEA-Workbench", "OEA-Uninstall"):
                        target.chmod(0o755)
                elif WINDOWS:
                    shutil.copy2(runtime / PROGRAMS / name, target)
                else:
                    target.symlink_to(runtime / PROGRAMS / name)
            command(binaries / COMMAND, "--version")
            python = runtime / PROGRAMS / ("python.exe" if WINDOWS else "python")
            progress(86, "Registering desktop shortcuts and uninstall options")
            integrate(home, version, sys.argv[3], ROOT, python, registration, undo)
            if upgrade:
                offline.close()
                progress(92, "Backing up and upgrading the stopped workspace")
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
            # The offline conversion commits last. No failure-prone shell changes follow it.
            undo.pop_all()
        progress(100, "Installation complete")


if __name__ == "__main__":
    try:
        install(Path(sys.argv[1]).resolve(), sys.argv[2])
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"Setup failed: {exc}")
