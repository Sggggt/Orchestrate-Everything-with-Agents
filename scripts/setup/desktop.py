"""Stage logo-bearing shell entries. Setup applies them with the other reversible changes."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def destination(folder, name, suffix, owned):
    for number in range(1, 101):
        path = folder / (name + ("" if number == 1 else f" ({number})") + suffix)
        if not os.path.lexists(path):
            return path, None
        if path.is_symlink() or not path.is_file():
            continue
        raw = path.read_bytes()
        if owned(path):
            return path, hashlib.sha256(raw).hexdigest()
    raise FileExistsError(f"Cannot find a free OEA shortcut name in {folder}")


def windows(home, override, staging):
    from win32com.shell import shell, shellcon
    import pythoncom

    def shortcut():
        return pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                          shell.IID_IShellLink)

    def owned(path):
        link = shortcut()
        try:
            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
            return Path(link.GetPath(shell.SLGP_RAWPATH)[0]) == target and link.GetArguments() == arguments
        except pythoncom.com_error:
            return False

    target = home / "bin/OEA-Workbench.exe"
    desktop = Path(override or shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, 0, 0))
    programs = desktop / "Menu" if override else Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, 0, 0))
    for folder, name, arguments in ((desktop, "OEA", ""), (programs, "Exit OEA", "--stop")):
        path, before = destination(folder, name, ".lnk", owned)
        pending = staging / (name + ".lnk")
        link = shortcut()
        link.SetPath(str(target))
        link.SetArguments(arguments)
        link.SetWorkingDirectory(str(home))
        link.SetIconLocation(str(home / "bin/oea.ico"), 0)
        link.SetDescription("Orchestrate Everything with Agents")
        link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(pending), True)
        yield {"destination": str(path), "before": before, "source": pending.name}


def linux(home, override, staging):
    def launch(name):
        escaped = str(home / "bin" / name).replace("%", "%%")
        for symbol in ('\\', '"', chr(96), '$'):
            escaped = escaped.replace(symbol, '\\' + symbol)
        return 'Exec="' + escaped.replace('\\', '\\\\') + '"'

    icon = str(home / "bin/oea.png").replace('\\', '\\\\')
    user = Path.home()
    menu = Path(os.environ.get("XDG_DATA_HOME") or user / ".local/share") / "applications"
    if override and not os.environ.get("XDG_DATA_HOME"):
        menu = Path(override) / "Menu"
    entries = [(menu, "OEA"), (menu, "Uninstall OEA")]
    if override:
        entries.append((Path(override), "OEA"))
    else:
        desktop = user / "Desktop"
        if shutil.which("xdg-user-dir"):
            result = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True)
            if result.returncode == 0 and result.stdout.strip():
                desktop = Path(result.stdout.strip())
        if desktop.is_absolute() and desktop != user and (desktop.exists() or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
            entries.append((desktop, "OEA"))
    for index, (folder, name) in enumerate(entries):
        command = launch("OEA-Workbench" if name == "OEA" else "OEA-Uninstall")
        body = ["[Desktop Entry]", "Type=Application", "Name=" + name,
                "Comment=Orchestrate Everything with Agents", command, "Icon=" + icon,
                "Terminal=false", "Categories=Development;"]
        if name == "OEA":
            body.extend(["Actions=Quit;", "", "[Desktop Action Quit]", "Name=Exit OEA", command + " --stop"])
        else:
            body.append("Name[zh_CN]=卸载 OEA")
        path, before = destination(folder, name, ".desktop",
                                   lambda p: command in p.read_text(encoding="utf-8", errors="replace").splitlines())
        pending = staging / f"entry-{index}.desktop"
        pending.write_text("\n".join(body) + "\n", encoding="utf-8")
        yield {"destination": str(path), "before": before, "source": pending.name}


if __name__ == "__main__":
    staging = Path(sys.argv[3])
    entries = list((windows if os.name == "nt" else linux)(Path(sys.argv[1]), sys.argv[2], staging))
    (staging / "entries.json").write_text(json.dumps(entries), encoding="utf-8")
