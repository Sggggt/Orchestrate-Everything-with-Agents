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
    from win32com.shell import shell, shellcon
    import pythoncom

    def shortcut():
        return pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                          shell.IID_IShellLink)

    def owned(path):
        if path.is_symlink() or not path.is_file():
            return False
        link = shortcut()
        try:
            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
            return Path(link.GetPath(shell.SLGP_RAWPATH)[0]) == target
        except pythoncom.com_error:
            return False  # Preserve malformed or inaccessible third-party shortcuts.

    target = home / "bin/OEA-Workbench.exe"
    desktop = Path(override or shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, 0, 0))
    shortcuts = [(desktop, "OEA", "")]
    if not override:
        programs = shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, 0, 0)
        shortcuts.append((Path(programs), "Exit OEA", "--stop"))
    for folder, name, arguments in shortcuts:
        for path in destinations(folder, ".lnk", name):
            if not os.path.lexists(path) or owned(path):
                break
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            pending = Path(staging) / "OEA.lnk"
            link = shortcut()
            link.SetPath(str(target))
            link.SetArguments(arguments)
            link.SetWorkingDirectory(str(home))
            link.SetIconLocation(str(home / "bin/oea.ico"), 0)
            link.SetDescription("Orchestrate Everything with Agents")
            link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(pending), True)
            pending.replace(path)
        print("Shortcut:", path)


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
