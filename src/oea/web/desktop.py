"""Native local file, folder and save dialogs for the desktop workbench."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

from oea.contracts.errors import RuntimeFault, require


def _normalize_initial_dir(initial_dir: str | Path | None) -> str | None:
    if not initial_dir:
        return None
    try:
        candidate = Path(initial_dir).expanduser()
        while not candidate.exists() and candidate.parent != candidate:
            candidate = candidate.parent
        if candidate.is_file():
            candidate = candidate.parent
        if candidate.is_dir():
            return str(candidate.resolve())
    except OSError:
        return None
    return None


def _win32_pick(mode: str, *, title: str, initial_dir: str | None, filters: list[tuple[str, str]], default_name: str):
    import ctypes
    from ctypes import POINTER, Structure, byref, c_uint, c_ulong, c_void_p, c_wchar_p, cast

    class GUID(Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_string(cls, text: str) -> "GUID":
            import uuid
            raw = uuid.UUID(text).bytes_le
            return cls.from_buffer_copy(raw)

    class COMDLG_FILTERSPEC(Structure):
        _fields_ = [("pszName", c_wchar_p), ("pszSpec", c_wchar_p)]

    CLSID_FileOpenDialog = GUID.from_string("{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}")
    IID_IFileOpenDialog = GUID.from_string("{D57C7288-D4AD-4768-BE02-9D969532D960}")
    CLSID_FileSaveDialog = GUID.from_string("{C0B4E2F3-BA21-4773-8DBA-335EC946EB8B}")
    IID_IFileSaveDialog = GUID.from_string("{84BCCD23-5FDE-4CDB-AEA4-AF64B83D78AB}")
    IID_IShellItem = GUID.from_string("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")

    COINIT_APARTMENTTHREADED = 0x2
    COINIT_DISABLE_OLE1DDE = 0x4
    CLSCTX_INPROC_SERVER = 0x1
    FOS_OVERWRITEPROMPT = 0x00000002
    FOS_NOCHANGEDIR = 0x00000008
    FOS_PICKFOLDERS = 0x00000020
    FOS_FORCEFILESYSTEM = 0x00000040
    FOS_PATHMUSTEXIST = 0x00000800
    FOS_FILEMUSTEXIST = 0x00001000
    SIGDN_FILESYSPATH = 0x80058000
    HRESULT_CANCELLED = -2147023673  # 0x800704C7

    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = c_void_p
    owner = user32.GetForegroundWindow()

    ole32.CoInitializeEx.argtypes = [c_void_p, c_ulong]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoCreateInstance.argtypes = [POINTER(GUID), c_void_p, c_ulong, POINTER(GUID), POINTER(c_void_p)]
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [c_void_p]
    ole32.CoTaskMemFree.restype = None
    shell32.SHCreateItemFromParsingName.argtypes = [c_wchar_p, c_void_p, POINTER(GUID), POINTER(c_void_p)]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long

    def vtable_fn(obj_ptr: c_void_p, index: int, restype, *argtypes):
        vtable = cast(obj_ptr, POINTER(POINTER(c_void_p))).contents
        proto = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
        return proto(vtable[index])

    def release(obj_ptr: c_void_p | None):
        if obj_ptr and obj_ptr.value:
            vtable_fn(obj_ptr, 2, c_ulong)(obj_ptr)

    hr_init = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE)
    if hr_init < 0:
        raise RuntimeFault("PICKER_UNAVAILABLE", "Unable to initialize the system file dialog")
    initialized = hr_init in (0, 1)
    dialog = c_void_p()
    folder_item = c_void_p()
    result_item = c_void_p()
    try:
        clsid = CLSID_FileSaveDialog if mode == "save" else CLSID_FileOpenDialog
        iid = IID_IFileSaveDialog if mode == "save" else IID_IFileOpenDialog
        hr = ole32.CoCreateInstance(byref(clsid), None, CLSCTX_INPROC_SERVER, byref(iid), byref(dialog))
        if hr < 0 or not dialog.value:
            raise RuntimeFault("PICKER_UNAVAILABLE", "Unable to open the Windows file dialog")

        get_options = vtable_fn(dialog, 10, ctypes.c_long, POINTER(c_uint))
        set_options = vtable_fn(dialog, 9, ctypes.c_long, c_uint)
        options = c_uint(0)
        get_options(dialog, byref(options))
        flags = options.value | FOS_FORCEFILESYSTEM | FOS_NOCHANGEDIR | FOS_PATHMUSTEXIST
        if mode == "folder":
            flags |= FOS_PICKFOLDERS
        elif mode == "file":
            flags |= FOS_FILEMUSTEXIST
        elif mode == "save":
            flags |= FOS_OVERWRITEPROMPT
        set_options(dialog, flags)

        if title:
            vtable_fn(dialog, 17, ctypes.c_long, c_wchar_p)(dialog, title)

        if mode != "folder" and filters:
            specs = (COMDLG_FILTERSPEC * len(filters))(*(COMDLG_FILTERSPEC(label, pattern) for label, pattern in filters))
            vtable_fn(dialog, 4, ctypes.c_long, c_uint, POINTER(COMDLG_FILTERSPEC))(dialog, len(filters), specs)
            vtable_fn(dialog, 5, ctypes.c_long, c_uint)(dialog, 1)
            if mode == "save":
                first_pattern = filters[0][1].split(";")[0].strip()
                if first_pattern.startswith("*.") and "*" not in first_pattern[2:]:
                    vtable_fn(dialog, 22, ctypes.c_long, c_wchar_p)(dialog, first_pattern[2:])

        if default_name and mode == "save":
            vtable_fn(dialog, 15, ctypes.c_long, c_wchar_p)(dialog, default_name)

        if initial_dir:
            if shell32.SHCreateItemFromParsingName(initial_dir, None, byref(IID_IShellItem), byref(folder_item)) >= 0 and folder_item.value:
                vtable_fn(dialog, 12, ctypes.c_long, c_void_p)(dialog, folder_item)

        # Own the native modal by the browser window, without a Python GUI/root.
        hr = vtable_fn(dialog, 3, ctypes.c_long, c_void_p)(dialog, owner)
        if hr == HRESULT_CANCELLED:
            return None
        if hr < 0:
            raise RuntimeFault("PICKER_FAILED", "System file dialog closed unexpectedly")

        if vtable_fn(dialog, 20, ctypes.c_long, POINTER(c_void_p))(dialog, byref(result_item)) < 0 or not result_item.value:
            raise RuntimeFault("PICKER_FAILED", "The system file dialog did not return a selected item")

        display = c_wchar_p()
        if vtable_fn(result_item, 5, ctypes.c_long, c_uint, POINTER(c_wchar_p))(result_item, SIGDN_FILESYSPATH, byref(display)) < 0:
            raise RuntimeFault("PICKER_FAILED", "The selected item has no local filesystem path")
        try:
            return display.value
        finally:
            if display.value is not None:
                ole32.CoTaskMemFree(cast(display, c_void_p))
    finally:
        release(result_item)
        release(folder_item)
        release(dialog)
        if initialized:
            ole32.CoUninitialize()


def _darwin_pick(mode: str, *, title: str, initial_dir: str | None, default_name: str):
    escaped_title = title.replace("\\", "\\\\").replace('"', '\\"')
    location = f' default location POSIX file "{initial_dir.replace(chr(34), "")}"' if initial_dir else ""
    if mode == "folder":
        script = f'POSIX path of (choose folder with prompt "{escaped_title}"{location})'
    elif mode == "save":
        name_part = f' default name "{default_name.replace(chr(34), "")}"' if default_name else ""
        script = f'POSIX path of (choose file name with prompt "{escaped_title}"{location}{name_part})'
    else:
        script = f'POSIX path of (choose file with prompt "{escaped_title}"{location})'
    completed = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=300)
    if completed.returncode != 0:
        if "-128" in completed.stderr:
            return None
        raise RuntimeFault("PICKER_UNAVAILABLE", "System file dialog is not available")
    return completed.stdout.strip() or None


def _linux_pick(mode: str, *, title: str, initial_dir: str | None, filters: list[tuple[str, str]], default_name: str):
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise RuntimeFault("PICKER_UNAVAILABLE", "No desktop display is available for the system picker")
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", f"--title={title or 'Select'}"]
        if mode == "folder":
            cmd.append("--directory")
        elif mode == "save":
            cmd.extend(["--save", "--confirm-overwrite"])
        if initial_dir:
            target = str(Path(initial_dir) / default_name) if mode == "save" and default_name else (initial_dir.rstrip("/") + "/")
            cmd.append(f"--filename={target}")
        if mode != "folder":
            for label, pattern in filters:
                cmd.append(f"--file-filter={label} | {' '.join(pattern.split(';'))}")
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if completed.returncode == 1:
            return None
        if completed.returncode != 0:
            raise RuntimeFault("PICKER_FAILED", "System file dialog failed")
        return completed.stdout.strip() or None
    raise RuntimeFault("PICKER_UNAVAILABLE", "Install zenity or paste a local path directly")


def pick_local_path(
    mode: str,
    *,
    title: str = "",
    initial_dir: str | Path | None = None,
    filters: list[tuple[str, str]] | None = None,
    default_name: str = "",
) -> str | None:
    """Open a native OS file, folder, or save dialog on a dedicated thread."""
    require(mode in {"file", "folder", "save"}, "INVALID_REQUEST", "Choose file, folder, or save mode")
    resolved_dir = _normalize_initial_dir(initial_dir)
    clean_filters = [(str(label)[:80], str(pattern)[:160]) for label, pattern in (filters or []) if label and pattern][:12]

    if sys.platform == "win32":
        outcome: dict[str, object] = {}

        def runner():
            try:
                outcome["value"] = _win32_pick(mode, title=title, initial_dir=resolved_dir, filters=clean_filters, default_name=default_name)
            except Exception as error:
                outcome["error"] = error

        worker = threading.Thread(target=runner, name="oea-file-dialog", daemon=True)
        worker.start()
        worker.join()
        if "error" in outcome:
            err = outcome["error"]
            if isinstance(err, RuntimeFault):
                raise err
            raise RuntimeFault("PICKER_UNAVAILABLE", "Unable to open the Windows file dialog") from err
        return outcome.get("value")  # type: ignore[return-value]

    if sys.platform == "darwin":
        return _darwin_pick(mode, title=title, initial_dir=resolved_dir, default_name=default_name)

    return _linux_pick(mode, title=title, initial_dir=resolved_dir, filters=clean_filters, default_name=default_name)


def reveal_local_path(path: str | Path) -> str:
    """Open the system file manager highlighting a file or opening a directory."""
    target = Path(path).expanduser().resolve()
    require(target.exists(), "NOT_FOUND", "Target file or directory does not exist")
    if sys.platform == "win32":
        if target.is_file():
            subprocess.Popen(["explorer", "/select," + str(target)])
        else:
            subprocess.Popen(["explorer", str(target)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(target)] if target.is_file() else ["open", str(target)])
    else:
        opener = shutil.which("xdg-open")
        require(opener is not None, "PICKER_UNAVAILABLE", "System file manager is unavailable")
        subprocess.Popen([opener, str(target.parent if target.is_file() else target)])
    return str(target)
