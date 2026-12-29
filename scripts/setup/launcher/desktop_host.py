"""Private entry point embedded in the desktop executable."""

import _thread
import asyncio
import hashlib
import os
from pathlib import Path
import sys
import threading

from oea.interfaces.client import PlatformClient
from oea.interfaces.launch import serve
from oea.workspace.paths import resolve_data_dir


data = resolve_data_dir()
windows = os.name == "nt"
if windows:
    import win32event
    import win32api
    event_name = "Local\\OEA-Desktop-" + hashlib.sha256(str(data).casefold().encode()).hexdigest()
else:
    pipe = Path(os.environ["OEA_HOME"]) / "desktop-exit"


async def request_exit():
    async with PlatformClient.from_data_dir(data) as client:
        status = await client.call("host.status")
        if Path(status["data_dir"]).resolve() != data or status["active_executions"] or status["active_artifact_uploads"]:
            sys.exit(4)
    if windows:
        win32event.SetEvent(win32event.OpenEvent(2, False, event_name))
    else:
        fd = os.open(pipe, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            import stat
            if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                sys.exit(3)
            os.write(fd, b"q")
        finally:
            os.close(fd)


def listen():
    if windows:
        event = win32event.CreateEvent(None, False, False, event_name)
        if win32api.GetLastError() == 183:  # An earlier desktop launch owns it.
            return
        win32event.WaitForSingleObject(event, win32event.INFINITE)
    else:
        try:
            os.mkfifo(pipe, 0o600)
        except FileExistsError:
            if not pipe.is_fifo() or pipe.is_symlink():
                return
        with pipe.open("rb", buffering=0) as stream:
            if stream.read(1) != b"q":
                return
    _thread.interrupt_main()


if sys.argv[1:] == ["--stop"]:
    asyncio.run(request_exit())
else:
    threading.Thread(target=listen, daemon=True).start()
    try:
        serve(data, allow_commands=True, open_browser=True)
    except KeyboardInterrupt:
        pass
