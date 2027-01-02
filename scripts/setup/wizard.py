"""Desktop front end for the offline installer, using only the private Python runtime."""

from collections import deque
import json
import locale
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox
from zipfile import ZipFile


WINDOWS = os.name == "nt"
WORKBENCH = "OEA-Workbench.exe" if WINDOWS else "OEA-Workbench"
STAGES = {
    8: "检查安装目录与数据位置",
    20: "安装专用 Python 运行环境",
    42: "安装应用程序和依赖",
    68: "验证依赖和原生组件",
    78: "安装工作台和维护工具",
    86: "注册快捷方式和卸载入口",
    92: "备份并升级已停止的工作区",
    100: "安装完成",
}


def existing(home):
    return any((home / name).exists() for name in ("data", "runtime", "bin/" + WORKBENCH))


def run_installer(command, events):
    """Keep the GUI responsive, including while waiting for upgrade consent."""
    tail = deque(maxlen=8)
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace",
                              creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0) as process:
            for raw in process.stdout:
                line = raw.strip()
                if line == "OEA_UPGRADE_CONFIRM":
                    events.put(("confirm", process.stdin))
                elif line.startswith("OEA_SESSIONS "):
                    events.put(("confirm", process.stdin, json.loads(line.split(" ", 1)[1])))
                elif line.startswith("OEA_PROGRESS "):
                    _, value, label = line.split(" ", 2)
                    events.put(("progress", int(value), label))
                elif line:
                    tail.append(line)
            code = process.wait()
        if code:
            events.put(("error", "\n".join(tail) or f"Setup exited with code {code}"))
        else:
            events.put(("complete",))
    except (OSError, ValueError) as exc:
        events.put(("error", str(exc)))


class Wizard:
    def __init__(self, root, archive, home, version, desktop, mode, auto, chinese):
        self.root, self.archive = root, archive
        self.original, self.desktop, self.version = Path(home), desktop, version
        self.mode, self.auto, self.chinese = mode, auto, chinese
        self.updating = existing(self.original)
        self.fixed = self.updating or bool(os.getenv("OEA_HOME"))
        self.busy = self.declined = False
        self.events = SimpleQueue()
        self.path = tk.StringVar(root, home)
        self.launch = tk.BooleanVar(root, True)
        self.result = 3
        tr = self.tr
        root.title(tr("OEA 安装向导", "OEA Setup"))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.configure(bg="white")
        self.font = ("Microsoft YaHei UI" if chinese else "Segoe UI") if WINDOWS else "sans-serif"
        self.scale = max(1, root.winfo_fpixels("1i") / 96)
        px = self.px
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)
        with ZipFile(archive) as package:
            mark = tk.PhotoImage(master=root, data=package.read("wizard.png"), format="png")
        root.iconphoto(True, mark)
        self.logo = mark.subsample(max(1, round(128 / px(54))))
        top = tk.Frame(root, bg="white")
        top.grid(sticky="ew", padx=px(32), pady=(px(24), px(12)))
        tk.Label(top, image=self.logo, bg="white").pack(side="left")
        self.label(top, "OEA", 18, bold=True).pack(side="left", padx=px(12))
        self.label(top, "v" + version, 10, "#596e8b").pack(side="right")
        self.header = tk.Frame(root, bg="white")
        self.header.grid(sticky="ew", padx=px(32))
        title = tr("更新 OEA", "Update OEA") if self.updating else tr("安装 OEA", "Install OEA")
        self.title = self.label(self.header, title, 16, bold=True)
        self.title.pack(anchor="w")
        self.subtitle = self.label(self.header, self.intro(), 10, "#475b76")
        self.subtitle.pack(fill="x", pady=(px(6), px(16)))
        self.body = tk.Frame(root, bg="white")
        self.body.grid(sticky="nsew", padx=px(32), pady=(0, px(22)))
        self.body.columnconfigure(0, weight=1)
        self.label(self.body, tr("安装位置", "Installation folder"), 10, bold=True).grid(sticky="w")
        row = tk.Frame(self.body, bg="white")
        row.grid(sticky="ew", pady=(px(7), px(12)))
        row.columnconfigure(0, weight=1)
        self.entry = tk.Entry(row, textvariable=self.path, font=(self.font, 10), relief="flat", bd=px(7),
                              highlightthickness=1, highlightbackground="#bdcadd", highlightcolor="#2563ec",
                              fg="#152945", readonlybackground="#f5f8fc")
        self.entry.grid(sticky="ew")
        self.browse = self.button(row, tr("浏览…", "Browse…"), self.choose)
        if self.fixed:
            self.entry.configure(state="readonly")
        else:
            self.browse.grid(row=0, column=1, padx=(px(10), 0))
        self.info = self.label(self.body, "", 10, "#526781")
        self.info.grid(sticky="ew")
        self.bar = tk.Canvas(self.body, height=px(7), bd=0, highlightthickness=0, bg="#e5ecf7")
        self.bar.grid(sticky="ew", pady=(px(9), px(4)))
        self.bar.grid_remove()
        self.detail = tk.Text(self.body, height=4, width=1, wrap="word", font=(self.font, 9), bg="#fdf2f1",
                              fg="#9c2f29", relief="flat", padx=px(10), pady=px(8))
        tk.Frame(root, bg="#e4ebf4", height=1).grid(sticky="ew")
        footer = tk.Frame(root, bg="#f7f9fc")
        footer.grid(sticky="ew")
        self.action = self.button(footer, tr("更新", "Update") if self.updating else tr("安装", "Install"),
                                  self.start, primary=True)
        self.action.pack(side="right", padx=(px(10), px(32)), pady=px(16))
        self.cancel = self.button(footer, tr("取消", "Cancel"), self.close)
        self.cancel.pack(side="right")
        self.checkbox = tk.Checkbutton(footer, text=tr("启动 OEA 工作台", "Open OEA Workbench"), variable=self.launch,
                                       font=(self.font, 10), fg="#152945", bg="#f7f9fc", activebackground="#f7f9fc")
        root.update_idletasks()
        width, height = max(px(620), root.winfo_reqwidth()), max(px(420), root.winfo_reqheight())
        root.minsize(width, height)
        root.geometry(f"+{max(0, (root.winfo_screenwidth()-width)//2)}+{max(0, (root.winfo_screenheight()-height)//2)}")
        self.action.focus_set()
        root.bind("<Escape>", lambda _: self.close())
        if auto:
            root.after_idle(self.start)

    def px(self, value):
        return round(self.scale * value)

    def tr(self, zh, en):
        return zh if self.chinese else en

    def label(self, parent, text, size, color="#122846", bold=False):
        return tk.Label(parent, text=text, bg="white", fg=color, anchor="w", justify="left",
                        wraplength=self.px(550), font=(self.font, size, "bold" if bold else "normal"), bd=0)

    def button(self, parent, text, command, primary=False):
        button = tk.Button(parent, text=text, command=command, font=(self.font, 10),
                           padx=self.px(18), pady=self.px(6), cursor="hand2", bd=0, relief="flat",
                           fg="white" if primary else "#18355c", bg="#185bd3" if primary else "#e7edf7",
                           disabledforeground="white" if primary else "#53647c",
                           activeforeground="white" if primary else "#18355c",
                           activebackground="#134797" if primary else "#d6e1f3")
        button.bind("<Return>", lambda _: button.invoke())
        return button

    def intro(self):
        if self.updating:
            return self.tr("已找到原工作区，将在原位置更新。请先退出 OEA。需要升级数据时，会单独征求你的同意。",
                           "Setup found your workspace. Exit OEA before updating in place. Any required data upgrade needs separate confirmation.")
        return self.tr("程序和工作区数据将保存在同一目录下。安装包已包含 Python 和应用依赖。",
                       "The selected folder will hold the application and your workspace data. Python and all application dependencies are included.")

    def choose(self):
        path = filedialog.askdirectory(parent=self.root, initialdir=self.path.get(),
                                       title=self.tr("选择 OEA 专用目录", "Choose a dedicated OEA folder"))
        if path:
            self.path.set(path)

    def close(self):
        if self.busy:
            messagebox.showinfo("OEA", self.tr("正在安装，请等待安装结束。", "Please wait for installation to finish."),
                                parent=self.root)
            return
        self.root.destroy()

    def start(self):
        if self.busy:
            return
        path = Path(self.path.get())
        if not path.is_absolute():
            self.error(self.tr("请选择完整的安装路径。", "Select an absolute installation path."))
            return
        if path != self.original and (self.fixed or existing(self.original)):
            self.error(self.tr("请沿用原安装位置，避免切换到空工作区。", "Use the existing installation folder to keep your workspace."))
            return
        self.home = path
        self.busy, self.declined = True, False
        self.cancel.configure(state="disabled")
        self.action.configure(state="disabled", text=self.tr("安装中…", "Installing…"))
        self.entry.configure(state="readonly")
        self.browse.configure(state="disabled")
        self.detail.grid_remove()
        self.title.configure(text=self.tr("正在安装 OEA", "Installing OEA"))
        self.subtitle.configure(text=self.tr("请保持此窗口打开，安装完成后将显示结果。",
                                             "Keep this window open until installation finishes."))
        self.bar.grid()
        self.progress(0, self.tr("准备安装", "Preparing installation"))
        command = [sys.executable, "-I", "-B", "-X", "utf8", self.archive, self.home, self.version, self.desktop, self.mode]
        Thread(target=run_installer, args=(command, self.events), daemon=True).start()
        self.root.after(60, self.receive)

    def receive(self):
        while self.busy:
            try:
                kind, *values = self.events.get_nowait()
            except Empty:
                self.root.after(60, self.receive)
                return
            if kind == "confirm":
                self.confirm(*values)
            elif kind == "progress":
                self.progress(*values)
            elif kind == "complete":
                self.complete()
            else:
                self.error(values[0])

    def confirm(self, stream, sessions=None):
        if sessions:
            title = self.tr("检查远程对话", "Check remote conversations")
            summary = ", ".join(f"{name} ({count})" for name, count in sessions.items())
            text = self.tr("更新后，以下远程对话可能无法继续。\n\n{0}\n\n如需继续原对话，请保留原客户端和插件版本。也可以查看已同步的历史后新建对话。\n\n仍要更新吗？",
                           "These remote conversations may not resume after the update.\n\n{0}\n\nKeep the original app and plugin to continue them, or review synced history and start a new chat.\n\nUpdate anyway?").format(summary)
        else:
            title = self.tr("升级工作区", "Upgrade workspace")
            text = self.tr("当前工作区需要离线升级。是否先备份数据，再升级到新版本？\n\n备份目录",
                           "Your workspace needs an offline upgrade. Back up your data and upgrade now?\n\nBackup folder")
            text += f"\n{self.home / 'backups'}"
        self.declined = not messagebox.askyesno(title, text, parent=self.root, default="no")
        try:
            stream.write("no\n" if self.declined else "yes\n")
            stream.flush()
        except BrokenPipeError:
            pass  # The worker will report its exit and diagnostics.

    def progress(self, percent, label):
        if self.chinese:
            label = STAGES.get(percent, label)
        self.info.configure(text=f"{percent}%   {label}")
        self.bar.delete("all")
        self.bar.create_rectangle(0, 0, self.bar.winfo_width() * percent / 100, self.px(7), fill="#185bd3", width=0)

    def error(self, detail):
        self.busy = False
        self.bar.grid_remove()
        self.info.configure(text="")
        self.title.configure(text=self.tr("安装未完成", "Installation incomplete"))
        if self.declined:
            detail = self.tr("已取消更新，程序和数据保持原样。", "Update cancelled. Your program and data are unchanged.")
        self.subtitle.configure(text=self.tr("请根据提示处理后重试。", "Review the message below, then try again."))
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("end", detail[-4000:])
        self.detail.see("end")
        self.detail.configure(state="disabled")
        self.detail.grid(sticky="ew")
        self.cancel.configure(state="normal", text=self.tr("关闭", "Close"))
        self.action.configure(state="normal", text=self.tr("重试", "Retry"))
        if not self.fixed:
            self.entry.configure(state="normal")
            self.browse.configure(state="normal")

    def complete(self):
        self.busy, self.result = False, 0
        self.title.configure(text=self.tr("安装完成", "Installation complete"))
        self.subtitle.configure(text=self.tr("你可以从桌面快捷方式或应用菜单打开工作台。",
                                             "Open the workbench from your desktop shortcut or application menu."))
        self.progress(100, "OEA is ready")
        self.cancel.pack_forget()
        self.checkbox.pack(side="left", padx=self.px(32))
        self.action.configure(state="normal", text=self.tr("完成", "Finish"), command=self.finish)
        if self.auto:
            self.root.after(750, self.finish)

    def finish(self):
        if self.launch.get():
            try:
                subprocess.Popen([self.home / "bin" / WORKBENCH], cwd=self.home, env=dict(os.environ, OEA_HOME=str(self.home)),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as exc:
                messagebox.showerror(self.tr("无法启动工作台", "Could not launch the workbench"), str(exc), parent=self.root)
                return
        self.close()


def main(archive, home, version, desktop, mode, auto):
    if WINDOWS:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
        chinese = (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff) == 4
    else:
        chinese = (locale.getlocale()[0] or "").lower().startswith("zh")
    root = tk.Tk()
    wizard = Wizard(root, archive, home, version, desktop, mode, auto == "true", chinese)
    root.mainloop()
    return wizard.result
