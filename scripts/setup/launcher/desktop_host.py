"""Private desktop owner. Reopening uses the existing authenticated Host."""
import asyncio
import ctypes
import hashlib
import locale
import os
from pathlib import Path
import stat
import sys
import threading
import time
import webbrowser

import httpx

import desktop_tray
import desktop_update
from oea import __version__
from oea.contracts.errors import RuntimeFault
from oea.interfaces.client import PlatformClient
from oea.interfaces.launch import serve
from oea.workspace.paths import resolve_data_dir


WINDOWS = os.name == "nt"
if WINDOWS:
    import win32event
    CHINESE = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff == 4
else:
    CHINESE = (locale.getlocale()[0] or "").startswith("zh")

DAY = 24 * 60 * 60


def text(chinese, english):
    return chinese if CHINESE else english


def busy(status):
    return (status["active_executions"] or status["active_artifact_uploads"]
            or status.get("active_provider_executions") or status.get("active_provider_requests")
            or any(counts.get(state) for counts in (status["runs"], status["workflows"])
                   for state in ("accepted", "running")))


async def inspect_host(data, *, open_browser=False):
    async with PlatformClient.from_data_dir(data) as client:
        status = await client.call("host.status")
        if Path(status["data_dir"]).resolve() != data or not status["opened"] or status["closing"]:
            raise RuntimeError("Host unavailable")
        if open_browser and not await asyncio.to_thread(webbrowser.open, await client.browser_url()):
            raise RuntimeError("Browser unavailable")
        return status


def status_text(status):
    runs, flows = status["runs"], status["workflows"]
    return "\n".join((
        text("OEA {} 正在后台运行", "OEA {} is running in the background").format(status["version"]),
        text("智能体任务 {} · 工作流 {} · 第三方会话 {}", "Agent tasks {} · Workflows {} · Provider sessions {}").format(
            status["active_agent_executions"] + runs.get("accepted", 0),
            status["active_workflow_executions"] + flows.get("accepted", 0),
            status.get("active_provider_executions", 0)),
        text("上传 {} · 等待中 {} · 待核对 {}", "Uploads {} · Waiting {} · Needs review {}").format(
            status["active_artifact_uploads"], runs.get("waiting", 0) + flows.get("waiting", 0),
            runs.get("needs_review", 0) + flows.get("needs_review", 0))))


class Desktop:
    def __init__(self, home, data, launcher_pid):
        self.home, self.data, self.launcher_pid = home, data, launcher_pid
        self.tray = self.server = self.setup = None
        self.lock = threading.Lock()
        self.exiting = threading.Lock()
        self.stopped = threading.Event()
        self.disabled = home / "desktop-updates.disabled"
        self.cache = home / "cache" / "desktop-updates"
        self.last_check = self.cache / "checked"
        self.checking = ""
        self.check_failed = False
        self.updates = os.getenv("OEA_DESKTOP_UPDATES") != "0"
        if WINDOWS:
            self.event_name = "Local\\OEA-Desktop-" + hashlib.sha256(str(data).casefold().encode()).hexdigest()
        else:
            self.pipe = home / "desktop-exit"

    def request_exit(self):
        if busy(asyncio.run(inspect_host(self.data))):
            sys.exit(4)
        if WINDOWS:
            win32event.SetEvent(win32event.OpenEvent(2, False, self.event_name))
        else:
            fd = os.open(self.pipe, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            try:
                if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                    sys.exit(3)
                os.write(fd, b"q")
            finally:
                os.close(fd)

    def listen(self):
        if WINDOWS:
            event = win32event.CreateEvent(None, False, False, self.event_name)
        else:
            try:
                os.mkfifo(self.pipe, 0o600)
            except FileExistsError:
                if not self.pipe.is_fifo() or self.pipe.is_symlink():
                    return
        while not self.stopped.is_set():
            if WINDOWS:
                win32event.WaitForSingleObject(event, win32event.INFINITE)
            else:
                with self.pipe.open("rb", buffering=0) as stream:
                    if stream.read(1) != b"q":
                        continue
            self.perform("quit")

    def ready(self, server):
        self.server = server
        threading.Thread(target=self.listen, daemon=True).start()
        if desktop_tray.graphical():
            threading.Thread(target=self.display, daemon=True).start()

    def display(self):
        try:
            (desktop_tray.WindowsTray if WINDOWS else desktop_tray.LinuxTray)(self).run()
        except OSError:
            self.unavailable()

    def unavailable(self):
        self.tray = None
        if not WINDOWS:
            desktop_tray.notify_linux(text("桌面不支持托盘。OEA 仍在后台运行，请从应用菜单打开或退出。",
                                           "No system tray. OEA is running. Use the application menu to open or quit."))

    def visible(self, tray):
        self.tray = tray
        if self.updates:
            old = self.cache / f"OEA-Setup-{__version__}-{desktop_update.PLATFORMS[sys.platform]}"
            try:
                if self.cache.resolve() == self.cache:
                    old.unlink(missing_ok=True)
            except OSError:
                pass  # Windows may still have the just-completed Setup open.
            threading.Thread(target=self.schedule, daemon=True).start()

    def schedule(self):
        delay = 15
        while not self.stopped.wait(delay) and self.tray:
            delay = DAY
            if self.disabled.exists():
                continue
            if self.last_check.is_file():
                remaining = self.last_check.stat().st_mtime + DAY - time.time()
                if 0 < remaining <= DAY:
                    delay = remaining
                    continue
            self.check(automatic=True)

    def title(self):
        return f"OEA {__version__} · " + (self.checking or text("后台运行中", "Running"))

    def menu(self):
        actions = {"open": text("打开工作台", "Open workbench"),
                   "status": text("运行状态和后台任务", "Status and background tasks")}
        if self.updates:
            setup = self.setup
            actions["check"] = self.checking or (text("重试检查更新", "Retry update check") if self.check_failed
                                                 else text("检查更新", "Check for updates"))
            actions["install"] = text("安装更新", "Install update") + (f" {setup.version}" if setup else "")
            actions["toggle"] = (text("开启自动检查", "Enable automatic checks") if self.disabled.exists()
                                 else text("关闭自动检查", "Disable automatic checks"))
        actions["quit"] = text("退出 OEA", "Exit OEA")
        return actions

    def post(self, kind="refresh", message=""):
        tray = self.tray
        if tray and not self.stopped.is_set():
            tray.post(kind, message)

    def check(self, *, automatic=False):
        if not self.updates or not self.lock.acquire(blocking=False):
            return
        def progress(version):
            self.checking = text("正在下载 {}", "Downloading {}").format(version)
            self.post()
        try:
            self.checking = text("正在检查更新…", "Checking for updates…")
            self.post()
            self.setup = desktop_update.check(self.home, __version__, sys.platform, self.stopped, progress)
            self.check_failed = False
            self.cache.mkdir(parents=True, exist_ok=True)
            if self.setup:
                # On restart, check the release again before offering the cached Setup.
                self.last_check.unlink(missing_ok=True)
                self.post("notify" if automatic else "info", text(
                    "OEA {} 已下载并校验，可通过托盘菜单安装。",
                    "OEA {} is verified and ready to install from the tray.").format(self.setup.version))
            else:
                self.last_check.touch()
                if not automatic:
                    self.post("info", text("已是最新版本。", "OEA is up to date."))
        except (httpx.HTTPError, ValueError, OSError, KeyError, TypeError):
            self.setup = None
            self.check_failed = True
            if not automatic:
                self.post("info", text("无法获取或校验更新，请检查网络后重试。",
                                       "Could not download or verify the update. Check your connection and retry."))
        finally:
            self.checking = ""
            self.lock.release()
            self.post()

    def confirmation(self, setup):
        if setup:
            return text("现在安装 OEA {} 并重新启动？将保留数据和旧版程序备份。安装目录为\n{}",
                        "Install OEA {} and restart? Your data and a backup of the previous program will be retained in\n{}"
                        ).format(setup.version, self.home)

    def perform(self, action, approved=None):
        threading.Thread(target=self.execute, args=(action, approved), daemon=True).start()

    def execute(self, action, approved=None):
        try:
            if action == "check":
                self.check()
            elif action == "toggle":
                if self.disabled.exists():
                    self.disabled.unlink()
                    self.post()
                    self.check(automatic=True)
                else:
                    self.disabled.touch()
                    self.post()
            elif action == "open":
                asyncio.run(inspect_host(self.data, open_browser=True))
            elif action == "status":
                self.post("info", status_text(asyncio.run(inspect_host(self.data))))
            elif action in ("quit", "install"):
                self.shutdown(action, approved)
        except (httpx.HTTPError, RuntimeError, RuntimeFault, OSError, ValueError):
            self.post("info", text("操作未完成，请检查工作台状态后重试。", "Action failed. Check the workbench and retry."))

    def shutdown(self, action, approved):
        if not self.exiting.acquire(blocking=False):
            return
        if action == "install" and not self.lock.acquire(blocking=False):
            self.exiting.release()
            self.post("info", text("正在处理更新，请稍后重试。", "An update is in progress. Please retry shortly."))
            return
        try:
            if self.stopped.is_set():
                return
            if action == "install" and (not approved or approved is not self.setup or not approved.verified()):
                self.setup = None
                self.post("info", text("更新包已变化，请重新检查更新。", "Setup changed. Check for updates again."))
                return
            if busy(asyncio.run(inspect_host(self.data))):
                self.post("info", text("仍有任务、第三方会话或上传正在执行，请结束后重试。",
                                       "Finish active work, provider turns and uploads before trying again."))
                return
            if action == "install":
                approved.start(self.home, self.launcher_pid)
            self.stopped.set()
            self.server.should_exit = True
        finally:
            if action == "install":
                self.lock.release()
            self.exiting.release()

    def close(self):
        self.stopped.set()
        if self.tray:
            self.tray.post("close")


def main(launcher_pid):
    desktop = Desktop(Path(os.environ["OEA_HOME"]).resolve(), resolve_data_dir(), launcher_pid)
    if sys.argv[1:] == ["--stop"]:
        desktop.request_exit()
        return
    try:
        serve(desktop.data, allow_commands=True, open_browser=True, desktop_ready=desktop.ready)
    except KeyboardInterrupt:
        pass
    finally:
        desktop.close()
