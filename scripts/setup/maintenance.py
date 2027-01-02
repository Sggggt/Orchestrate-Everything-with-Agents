"""Installer ownership and reversible changes to per-user shell integration."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

WINDOWS = os.name == "nt"
COMMAND = "oea.exe" if WINDOWS else "oea"
UNINSTALL = "OEA-Uninstall.exe" if WINDOWS else "OEA-Uninstall"
WORKBENCH = "OEA-Workbench.exe" if WINDOWS else "OEA-Workbench"
PROGRAMS = (COMMAND, WORKBENCH, UNINSTALL, "oea.ico" if WINDOWS else "oea.png")
RECEIPT = "installation.json"
POINTER = Path.home() / ".oea" / "install-location"


def data_root(home):
    """Keep an existing in-home data binding without following arbitrary links."""
    data = home / "data"
    if not data.is_symlink() and not data.is_junction():
        return data
    bound = data.resolve(strict=True)
    database = bound / "oea.sqlite"
    if (bound.parent != home or bound.name.casefold() in {"runtime", "cache", "backups", "bin"}
            or not database.is_file() or database.is_symlink()):
        raise ValueError("The linked data directory is not a managed installation. Check OEA_HOME.")
    connection = sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        keys = dict(connection.execute("SELECT key, value FROM metadata"))
        if not all(keys.get(k) for k in ("schema_revision", "protocol_version", "schema_sha256")):
            raise ValueError("The linked directory is missing OEA state metadata.")
    finally:
        connection.close()
    return bound


def lock(stack, path):
    if path.is_symlink() or path.is_junction():
        raise ValueError("Unexpected link at the OEA lock path")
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
        raise RuntimeError("Close OEA from the tray or application menu. For a foreground Host, press Ctrl+C "
                           "in its terminal. Close other installers before updating.") from exc


def fingerprint(path):
    if path.is_symlink():
        return "link:" + os.readlink(path)
    if path.is_file():
        with path.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest()
    return None


def owned_entry(path, digest, home):
    if not path.is_absolute() or not digest:
        return False
    if path == Path.home() / ".local/bin/oea":
        return path.is_symlink() and path.readlink() == home / "bin/oea"
    if path.is_symlink() or path.suffix != (".lnk" if WINDOWS else ".desktop"):
        return False
    return (path.stem.split(" (", 1)[0] in {"OEA", "Uninstall OEA", "Exit OEA"}
            and fingerprint(path) == digest)


def previous(home):
    path = home / "runtime" / RECEIPT
    if not path.exists():
        return {}
    result = json.loads(path.read_text(encoding="utf-8"))
    if Path(result["home"]) != home or result.get("product") != "OEA":
        raise ValueError("The install directory does not match this copy of OEA.")
    return result


def replace(path, data, mode):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / path.name
        if isinstance(data, Path):
            pending.symlink_to(data)
        else:
            pending.write_bytes(data)
            pending.chmod(mode)
        pending.replace(path)


def restore(path, original, mode, applied):
    if fingerprint(path) == applied:
        if original is None:
            path.unlink(missing_ok=True)
        else:
            replace(path, original, mode)


def change_file(undo, path, data, mode=0o644):
    original, old_mode = None, None
    if path.is_symlink():
        original = Path(os.readlink(path))
    elif path.exists():
        if not path.is_file():
            raise ValueError(f"Expected a file at {path}")
        original, old_mode = path.read_bytes(), path.stat().st_mode & 0o777
    if data is None:
        path.unlink(missing_ok=True)
        applied = None
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        replace(path, data, mode)
        applied = "link:" + str(data) if isinstance(data, Path) else hashlib.sha256(data).hexdigest()
    undo.callback(restore, path, original, old_mode, applied)
    return applied


def registry_paths(home, isolated):
    identity = hashlib.sha256(os.fsencode(str(home).casefold())).hexdigest()[:20]
    if isolated:
        # --desktop-dir exercises the same registry code without altering the user's applications or PATH.
        return "Software\\OEA-Test-Path-" + identity, "Software\\OEA-Test-App-" + identity
    return "Environment", r"Software\Microsoft\Windows\CurrentVersion\Uninstall\OEA-" + identity


def registry_value(key, name):
    import winreg
    try:
        return winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return None


def undo_value(location, name, before, applied):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, location, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        if registry_value(key, name) == applied:
            if before is None:
                winreg.DeleteValue(key, name)
            else:
                winreg.SetValueEx(key, name, 0, before[1], before[0])


def delete_empty(location):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, location) as key:
            if winreg.QueryInfoKey(key)[:2] != (0, 0):
                return
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, location)
    except FileNotFoundError:
        pass


@contextmanager
def registry_change(location, undo, *, remove=False):
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, location, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
    except FileNotFoundError:
        if remove:
            yield None, None
            return
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, location, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
        undo.callback(delete_empty, location)
    with key:
        def set_value(name, value=None, kind=winreg.REG_SZ):
            before = registry_value(key, name)
            applied = (value, kind) if value is not None else None
            if before == applied:
                return
            if applied is None:
                winreg.DeleteValue(key, name)
            else:
                winreg.SetValueEx(key, name, 0, kind, value)
            undo.callback(undo_value, location, name, before, applied)
        yield key, set_value
    if remove:
        delete_empty(location)


def broadcast_environment():
    import ctypes
    ctypes.windll.user32.SendMessageTimeoutW(0xffff, 0x1a, 0, "Environment", 2, 1000, None)


def register_windows(home, receipt, undo, *, remove=False):
    import winreg
    env, app = registry_paths(home, receipt["isolated"])
    binary = home / "bin" / UNINSTALL
    values = {"DisplayName": "OEA", "DisplayVersion": receipt["version"],
              "DisplayIcon": str(home / "bin" / "oea.ico"), "InstallLocation": str(home),
              "UninstallString": f'"{binary}"', "QuietUninstallString": f'"{binary}" --keep-data',
              "NoModify": 1, "NoRepair": 1}
    with registry_change(app, undo, remove=remove) as (key, change):
        if key is not None:
            current = registry_value(key, "InstallLocation")
            if current and Path(current[0]) != home:
                raise ValueError("A different installation owns this app registration.")
            for name, value in values.items():
                change(name, None if remove else value, winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ)

    if not receipt["isolated"]:
        undo.callback(broadcast_environment)
    with registry_change(env, undo, remove=remove) as (key, change):
        if key is None:
            return
        previous_path = registry_value(key, "Path")
        value, kind = previous_path or ("", winreg.REG_EXPAND_SZ)
        folder = str(home / "bin")
        entries = value.split(";") if value else []
        if not remove:
            if not any(item.rstrip("\\").casefold() == folder.casefold() for item in entries):
                change("Path", (value + ";" if value else "") + folder, kind)
                receipt["path_added"] = True
                receipt["created_path"] = previous_path is None
        elif receipt.get("path_added") and folder in entries:
            del entries[len(entries) - 1 - entries[::-1].index(folder)]
            change("Path", None if not entries and receipt.get("created_path") else ";".join(entries), kind)
    if not receipt["isolated"]:
        broadcast_environment()


def vacated(home):
    """Recheck the old uninstall location before committing a different one."""
    if (not home.is_absolute() or home == home.parent or not home.parent.is_dir()
            or home.is_symlink() or home.is_junction()):
        return False
    for name in ("data", "runtime", "bin", "setup.lock"):
        try:
            (home / name).lstat()
        except FileNotFoundError:
            continue
        return False
    return True


def integrate(home, version, override, root, python, old, undo):
    receipt = {"product": "OEA", "home": str(home), "version": version, "isolated": bool(override),
               "path_added": old.get("path_added", False), "created_path": old.get("created_path", False),
               "entries": {}, "programs": {name: fingerprint(home / "bin" / name) for name in PROGRAMS}}
    # A retry from the same wizard uses the same extraction root.
    staging = Path(tempfile.mkdtemp(dir=root, prefix="shortcuts-"))
    subprocess.run([python, "-I", "-B", "-X", "utf8", root / "desktop.py", home, override, staging], check=True)
    for item in json.loads((staging / "entries.json").read_text(encoding="utf-8")):
        path = Path(item["destination"])
        if fingerprint(path) != item["before"]:
            raise ValueError("Desktop entry changed during setup. Retry installation.")
        data = (staging / item["source"]).read_bytes()
        receipt["entries"][str(path)] = change_file(undo, path, data, 0o755)
    if WINDOWS:
        register_windows(home, receipt, undo)
    elif not override:
        link = Path.home() / ".local/bin/oea"
        target = home / "bin/oea"
        if not os.path.lexists(link):
            change_file(undo, link, target)
        if link.is_symlink() and link.readlink() == target:
            receipt["entries"][str(link)] = fingerprint(link)
    for name, digest in old.get("entries", {}).items():
        if name not in receipt["entries"] and owned_entry(Path(name), digest, home):
            change_file(undo, Path(name), None)
    if not override and (not os.getenv("OEA_HOME") or old.get("pointer")):
        if POINTER.is_symlink():
            raise ValueError("Another OEA installation is already registered.")
        saved = Path(POINTER.read_text(encoding="utf-8").rstrip("\r\n")) if POINTER.exists() else None
        if saved and saved != home and not vacated(saved):
            raise ValueError("Another OEA installation is already registered.")
        if home != POINTER.parent.resolve():
            change_file(undo, POINTER, str(home).encode("utf-8"), 0o600)
            receipt["pointer"] = True
        elif saved:
            change_file(undo, POINTER, None)
    (home / "runtime" / RECEIPT).write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
