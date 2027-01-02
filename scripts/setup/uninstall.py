"""Remove this installation's program files. User data requires separate consent."""

from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

from maintenance import (COMMAND, POINTER, PROGRAMS, WINDOWS, change_file, data_root, fingerprint,
                         lock, owned_entry, previous, register_windows)


def confirm(home):
    import tkinter as tk
    from tkinter import messagebox, ttk

    window = tk.Tk()
    window.title("OEA")
    window.resizable(False, False)
    if WINDOWS:
        import ctypes
        zh = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff == 4
    else:
        zh = os.environ.get("LANG", "").lower().startswith("zh")
    def tr(cn, en):
        return cn if zh else en
    outcome = None
    purge = tk.BooleanVar(value=False)
    def remove():
        nonlocal outcome
        if purge.get() and not messagebox.askyesno(
            tr("永久删除 OEA 数据？", "Delete OEA data permanently?"),
            tr("将永久删除本机 OEA 数据、密钥和受管工作区，无法撤销。", "This permanently removes local OEA data, secrets and managed workspaces.")
            + "\n\n" + str(home / "data"), icon="warning", default="no", parent=window):
            return
        outcome = purge.get()
        window.destroy()
    panel = ttk.Frame(window, padding=24)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text=tr("卸载 OEA", "Uninstall OEA"), font=("Segoe UI", 16, "bold")).pack(anchor="w")
    ttk.Label(panel, text=str(home), wraplength=460).pack(anchor="w", pady=(8, 18))
    ttk.Label(panel, wraplength=460, text=tr("移除程序和快捷方式。默认保留个人数据，重新安装后可继续使用。",
          "Remove the app and shortcuts. Keep your data for a future installation by default.")).pack(anchor="w")
    if data_root(home) == home / "data":
        ttk.Checkbutton(panel, text=tr("同时删除本机个人数据、密钥和受管工作区", "Also delete local data, secrets and managed workspaces"),
                        variable=purge).pack(anchor="w", pady=(14, 8))
    else:
        ttk.Label(panel, text=tr("将保留已链接的数据目录及原件。", "Linked data and originals will be retained.")).pack(anchor="w")
    ttk.Label(panel, wraplength=460, text=tr("外部项目文件和备份始终保留。", "External project folders and backups are always kept.")).pack(anchor="w")
    actions = ttk.Frame(panel)
    actions.pack(fill="x", pady=(22, 0))
    ttk.Button(actions, text=tr("卸载", "Uninstall"), command=remove).pack(side="right")
    ttk.Button(actions, text=tr("取消", "Cancel"), command=window.destroy).pack(side="right", padx=8)
    window.mainloop()
    return outcome


def uninstall(home, purge):
    if home == home.parent or home == Path.home().resolve():
        raise ValueError("Invalid OEA installation.")
    runtime, binaries, data = home / "runtime", home / "bin", data_root(home)
    if purge and data != home / "data":
        raise ValueError("Linked workspaces cannot be removed by Setup. Use --keep-data.")
    if any(p.is_symlink() or p.is_junction() for p in (home, runtime, binaries, data, home / "cache")):
        raise ValueError("A managed directory has been replaced by a link.")
    with ExitStack() as locks:
        lock(locks, home / "setup.lock")
        offline = locks.enter_context(ExitStack())
        if data.is_dir():
            lock(offline, data / "host.lock")
        record = previous(home)
        if not record or not (runtime / ("Scripts" if WINDOWS else "bin") / COMMAND).is_file():
            raise ValueError("This OEA installation is missing its installation record.")
        staging = Path(tempfile.mkdtemp(prefix="retiring-", dir=home))
        with ExitStack() as undo:
            def retire(path):
                dest = staging / path.name
                path.rename(dest)
                undo.callback(dest.rename, path)
            # Move the complete runtime before changing any entry points. Open
            # Windows program files prevent removal without affecting user data.
            retire(runtime)
            for name in PROGRAMS:
                target = binaries / name
                if fingerprint(target) == record["programs"][name]:
                    retire(target)
            for name, digest in record["entries"].items():
                path = Path(name)
                if owned_entry(path, digest, home):
                    change_file(undo, path, None)
            if WINDOWS:
                register_windows(home, record, undo, remove=True)
            # A never-started installation has no workspace to reconnect to.
            if (record.get("pointer") and not POINTER.is_symlink() and POINTER.is_file()
                    and Path(POINTER.read_text(encoding="utf-8").rstrip("\r\n")) == home
                    and (purge or not data.exists() or all(item.name == "host.lock" for item in data.iterdir()))):
                change_file(undo, POINTER, None)
            if purge:
                disabled = home / "desktop-updates.disabled"
                if disabled.is_file() and not disabled.is_symlink() and disabled.stat().st_size == 0:
                    retire(disabled)
                offline.close()
                if data.is_dir():
                    retire(data)
            cache = home / "cache"
            for name in ("desktop-updates", "pip", "tmp"):
                folder = cache / name
                if folder.is_dir() and not folder.is_symlink() and not folder.is_junction():
                    retire(folder)
            undo.pop_all()
        shutil.rmtree(staging)
    (home / "setup.lock").unlink(missing_ok=True)
    if not WINDOWS and (home / "desktop-exit").is_fifo():
        (home / "desktop-exit").unlink()
    for folder in (binaries, cache, home):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def run():
    home = Path(sys.argv[1])
    if sys.argv[2:] == ["--keep-data"]:
        purge = False
    elif sys.argv[2:] == ["--delete-data", "--confirm-delete-data"]:
        purge = True
    elif len(sys.argv) == 2:
        purge = confirm(home)
    else:
        raise ValueError("Choose --keep-data or --delete-data --confirm-delete-data.")
    if purge is None:
        return
    uninstall(home, purge)
    if len(sys.argv) == 2:
        from tkinter import messagebox
        messagebox.showinfo("OEA", "OEA 已卸载。 / OEA has been removed.")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as error:
        if len(sys.argv) == 2:
            from tkinter import messagebox
            messagebox.showerror("OEA", str(error))
        sys.exit(str(error))
