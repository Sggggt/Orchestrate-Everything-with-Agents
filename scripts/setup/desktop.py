"""Create shell-native, logo-bearing entry points for the installed workbench."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile


def destinations(folder, suffix, name="OEA"):
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(1, 101):
        yield folder / ((name if number == 1 else f"{name} ({number})") + suffix)
    raise FileExistsError(f"Cannot find a free OEA shortcut name in {folder}")


def windows(home, override):
    from win32com.client.dynamic import Dispatch

    shell = Dispatch("WScript.Shell")
    desktop = Path(override or shell.SpecialFolders("Desktop"))
    target = home / "bin/OEA-Workbench.exe"
    shortcuts = [(desktop, "OEA", "")]
    if not override:
        shortcuts.append((Path(shell.SpecialFolders("Programs")), "Exit OEA", "--stop"))
    for folder, name, arguments in shortcuts:
        windows_link(shell, folder, target, home, name, arguments)


def windows_link(shell, desktop, target, home, name, arguments):
    for path in destinations(desktop, ".lnk", name):
        if not os.path.lexists(path):
            break
        if path.is_file() and not path.is_symlink() and Path(shell.CreateShortcut(str(path)).TargetPath) == target:
            break
    with tempfile.TemporaryDirectory(dir=desktop) as staging:
        pending = Path(staging) / "OEA.lnk"
        link = shell.CreateShortcut(str(pending))
        link.TargetPath = str(target)
        link.Arguments = arguments
        link.WorkingDirectory = str(home)
        link.IconLocation = f"{home / 'bin/oea.ico'},0"
        link.Description = "Orchestrate Everything with Agents"
        link.Save()
        pending.replace(path)
    print("Desktop:", path)


def linux(home, override):
    target = str(home / "bin/OEA-Workbench")
    escaped = target.replace("%", "%%")
    for symbol in ('\\', '"', '`', '$'):
        escaped = escaped.replace(symbol, '\\' + symbol)
    command = 'Exec="' + escaped.replace('\\', '\\\\') + '"'
    icon = str(home / "bin/oea.png").replace('\\', '\\\\')
    body = "\n".join(("[Desktop Entry]", "Type=Application", "Name=OEA",
                       "Comment=Orchestrate Everything with Agents", command, "Icon=" + icon,
                       "Terminal=false", "Categories=Development;", "Actions=Quit;", "",
                       "[Desktop Action Quit]", "Name=Exit OEA", command + " --stop", ""))
    user = Path.home()
    folders = [Path(os.environ.get("XDG_DATA_HOME") or user / ".local/share") / "applications"]
    if override:
        folders.append(Path(override))
    else:
        desktop = user / "Desktop"
        if shutil.which("xdg-user-dir"):
            result = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                desktop = Path(result.stdout.strip())
        if desktop.is_absolute() and desktop != user and (desktop.exists() or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
            folders.append(desktop)
    for folder in folders:
        for path in destinations(folder, ".desktop"):
            if not os.path.lexists(path) or (path.is_file() and not path.is_symlink()
                    and command in path.read_text(encoding="utf-8", errors="replace").splitlines()):
                break
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            pending = Path(staging) / "OEA.desktop"
            pending.write_text(body, encoding="utf-8")
            pending.chmod(0o755)
            pending.replace(path)
        print("Application entry:", path)


if __name__ == "__main__":
    (windows if os.name == "nt" else linux)(Path(sys.argv[1]), sys.argv[2])
