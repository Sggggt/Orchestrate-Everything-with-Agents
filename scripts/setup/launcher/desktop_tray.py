"""Desktop UI threads. Network, file hashing and Host requests run outside the UI loop."""

import ctypes as c
import os
import queue
import shutil
import subprocess
import sys


def graphical():
    if os.name == "nt":
        user = c.windll.user32
        user.GetProcessWindowStation.restype = c.c_void_p
        flags = (c.c_uint * 3)()
        # A service/session-zero window station cannot display a tray.
        return bool(user.GetUserObjectInformationW(c.c_void_p(user.GetProcessWindowStation()), 1,
                                                    flags, c.sizeof(flags), None) and flags[2] & 1)
    return bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))


def notify_linux(text):
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "OEA", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        print(text, file=sys.stderr)


class Tray:
    def __init__(self, desktop):
        self.desktop = desktop
        self.messages = queue.SimpleQueue()

    def post(self, kind="refresh", text=""):
        self.messages.put((kind, text))
        self.signal()

    def dispatch(self):
        while not self.messages.empty():
            kind, text = self.messages.get()
            if kind == "close":
                self.close()
                break
            if kind == "info":
                self.dialog(text)
            elif kind == "notify":
                self.notify(text)
            self.refresh()
        return 0

    def select(self, action):
        if action == "install":
            approved = self.desktop.setup
            prompt = self.desktop.confirmation(approved)
            if not prompt or not self.dialog(prompt, confirm=True):
                return
            self.desktop.perform(action, approved)
            return
        self.desktop.perform(action)


class WindowsTray(Tray):
    def run(self):
        import win32api
        import win32con as con
        import win32gui as gui
        self.gui, self.con = gui, con
        self.update_message, self.mouse = con.WM_APP + 1, con.WM_APP + 2
        wc = gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "OEA.Desktop.Tray"
        wc.lpfnWndProc = {
            gui.RegisterWindowMessage("TaskbarCreated"): lambda *_: self.add(),
            self.mouse: self.on_mouse,
            self.update_message: lambda *_: self.dispatch(),
            con.WM_DESTROY: lambda *_: gui.PostQuitMessage(0) or 0,
        }
        name = gui.RegisterClass(wc)
        self.window = gui.CreateWindow(name, "OEA", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
        self.icon = gui.LoadImage(0, str(self.desktop.home / "bin/oea.ico"), con.IMAGE_ICON, 0, 0,
                                  con.LR_LOADFROMFILE | con.LR_DEFAULTSIZE)
        self.add()
        self.desktop.visible(self)
        gui.PumpMessages()

    def add(self):
        gui = self.gui
        gui.Shell_NotifyIcon(gui.NIM_ADD, (self.window, 1, gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP,
                                         self.mouse, self.icon, self.desktop.title()))
        return 0

    def refresh(self):
        self.gui.Shell_NotifyIcon(self.gui.NIM_MODIFY, (self.window, 1, self.gui.NIF_TIP, 0, 0, self.desktop.title()))

    def notify(self, text):
        self.gui.Shell_NotifyIcon(self.gui.NIM_MODIFY, (self.window, 1, self.gui.NIF_INFO, 0, 0, "",
                                                     text, 10000, "OEA", self.gui.NIIF_INFO))

    def on_mouse(self, hwnd, msg, wparam, event):
        gui, con = self.gui, self.con
        if event == con.WM_LBUTTONDBLCLK:
            self.select("open")
        elif event == con.WM_USER + 5:  # NIN_BALLOONUSERCLICK
            self.select("install")
        if event == con.WM_RBUTTONUP:
            actions = self.desktop.menu()
            menu = gui.CreatePopupMenu()
            try:
                for i, (key, label) in enumerate(actions.items(), start=1):
                    flags = con.MF_GRAYED if key == "install" and not self.desktop.setup else con.MF_STRING
                    gui.AppendMenu(menu, flags, i, label)
                x, y = gui.GetCursorPos()
                gui.SetForegroundWindow(hwnd)
                choice = gui.TrackPopupMenu(menu, con.TPM_RIGHTBUTTON | con.TPM_RETURNCMD | con.TPM_NONOTIFY,
                                            x, y, 0, hwnd, None)
                gui.PostMessage(hwnd, con.WM_NULL, 0, 0)
                if choice:
                    self.select(list(actions)[choice - 1])
            finally:
                gui.DestroyMenu(menu)
        return 0

    def signal(self):
        self.gui.PostMessage(self.window, self.update_message, 0, 0)

    def dialog(self, text, confirm=False):
        return self.gui.MessageBox(self.window, text, "OEA", 0x124 if confirm else 0x40) == 6

    def close(self):
        self.gui.Shell_NotifyIcon(self.gui.NIM_DELETE, (self.window, 1))
        self.gui.DestroyIcon(self.icon)
        self.gui.DestroyWindow(self.window)


def bind(lib, name, returns, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, returns
    return fn


class LinuxTray(Tray):
    """Prefer the desktop's StatusNotifier host, with GTK's XEmbed fallback."""

    def run(self):
        ptr, text, integer = c.c_void_p, c.c_char_p, c.c_int
        self.gtk = gtk = c.CDLL("libgtk-3.so.0")
        for lib in ("libayatana-appindicator3.so.1", "libappindicator3.so.1"):
            try:
                self.indicator = c.CDLL(lib)
                break
            except OSError:
                continue
        else:
            self.indicator = None
            # XEmbed requires an X11 display, including when using XWayland.
            bind(gtk, "gdk_set_allowed_backends", None, text)(b"x11")
        if not bind(gtk, "gtk_init_check", integer, ptr, ptr)(None, None):
            raise OSError("No graphical session")
        self.callbacks = []
        self.idle = bind(gtk, "g_idle_add", c.c_uint, ptr, ptr)
        self.drain = c.CFUNCTYPE(integer, ptr)(lambda _: self.dispatch())
        self.widgets = {}
        self.menu = bind(gtk, "gtk_menu_new", ptr)()
        for key, label in self.desktop.menu().items():
            widget = bind(gtk, "gtk_menu_item_new_with_label", ptr, text)(label.encode())
            bind(gtk, "gtk_menu_shell_append", None, ptr, ptr)(self.menu, widget)
            self.connect(widget, b"activate", lambda *_, action=key: self.select(action), ptr, ptr)
            self.widgets[key] = widget
        bind(gtk, "gtk_widget_show_all", None, ptr)(self.menu)
        self.refresh()
        icon = os.fsencode(self.desktop.home / "bin/oea.png")
        if self.indicator:
            indicator = self.indicator
            self.icon = bind(indicator, "app_indicator_new", ptr, text, text, integer)(b"oea-workbench", icon, 0)
            bind(indicator, "app_indicator_set_menu", None, ptr, ptr)(self.icon, self.menu)
            bind(indicator, "app_indicator_set_status", None, ptr, integer)(self.icon, 1)
        else:
            self.icon = bind(gtk, "gtk_status_icon_new_from_file", ptr, text)(icon)
            bind(gtk, "gtk_status_icon_set_tooltip_text", None, ptr, text)(self.icon, self.desktop.title().encode())
            self.connect(self.icon, b"activate", lambda *_: self.select("open"), ptr, ptr)
            popup = bind(gtk, "gtk_menu_popup", None, ptr, ptr, ptr, ptr, ptr, c.c_uint, c.c_uint)
            self.connect(self.icon, b"popup-menu", lambda _, button, when, data: popup(
                self.menu, None, None, gtk.gtk_status_icon_position_menu, self.icon, button, when),
                ptr, c.c_uint, c.c_uint, ptr)
            self.embedded = c.CFUNCTYPE(integer, ptr)(self.check_embedded)
            bind(gtk, "g_timeout_add", c.c_uint, c.c_uint, ptr, ptr)(2000, self.embedded, None)
        self.desktop.visible(self)
        bind(gtk, "gtk_main", None)()

    def check_embedded(self, _):
        if not bind(self.gtk, "gtk_status_icon_is_embedded", c.c_int, c.c_void_p)(self.icon):
            self.desktop.unavailable()
            self.close()
        return 0

    def connect(self, source, name, callback, *args):
        ptr = c.c_void_p
        self.callbacks.append(c.CFUNCTYPE(None, *args)(callback))
        bind(self.gtk, "g_signal_connect_data", c.c_ulong, ptr, c.c_char_p, ptr, ptr, ptr, c.c_int)(
            source, name, self.callbacks[-1], None, None, 0)

    def refresh(self):
        labels = self.desktop.menu()
        for key, widget in self.widgets.items():
            bind(self.gtk, "gtk_menu_item_set_label", None, c.c_void_p, c.c_char_p)(widget, labels[key].encode())
            if key == "install":
                bind(self.gtk, "gtk_widget_set_sensitive", None, c.c_void_p, c.c_int)(widget, bool(self.desktop.setup))

    def signal(self):
        self.idle(self.drain, None)

    def dialog(self, text, confirm=False):
        gtk, ptr, integer = self.gtk, c.c_void_p, c.c_int
        create = bind(gtk, "gtk_message_dialog_new", ptr, ptr, integer, integer, integer, c.c_char_p, c.c_char_p)
        dialog = create(None, 0, 2 if confirm else 0, 4 if confirm else 1, b"%s", text.encode())
        bind(gtk, "gtk_window_set_title", None, ptr, c.c_char_p)(dialog, b"OEA")
        if confirm:
            bind(gtk, "gtk_dialog_set_default_response", None, ptr, integer)(dialog, -9)
        response = bind(gtk, "gtk_dialog_run", integer, ptr)(dialog)
        bind(gtk, "gtk_widget_destroy", None, ptr)(dialog)
        return response == -8

    notify = staticmethod(notify_linux)

    def close(self):
        bind(self.gtk, "gtk_main_quit", None)()
