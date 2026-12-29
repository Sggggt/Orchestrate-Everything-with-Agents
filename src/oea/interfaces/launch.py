"""Start one host, or reuse the authenticated host already owning this state."""

import asyncio
import webbrowser
from urllib.parse import urlsplit

import httpx

from oea.contracts.errors import require
from oea.interfaces.client import PlatformClient
from oea.workspace.paths import resolve_data_dir


async def _open(url):
    if not await asyncio.to_thread(webbrowser.open, url):
        print("Could not start a browser. Run oea open --print-url in another terminal.")


def serve(data_dir=None, *, host="127.0.0.1", port=None, allow_commands=False, open_browser=False,
          desktop_ready=None):
    root = resolve_data_dir(data_dir)
    saved = None
    if (root / "client.json").is_file():
        saved = PlatformClient.from_data_dir(root)
        async def existing():
            try:
                async with saved:
                    status = await saved.call("host.status")
                    require(resolve_data_dir(status["data_dir"]) == root,
                            "HOST_DIRECTORY_MISMATCH", "Saved endpoint belongs to another data directory")
                    return await saved.browser_url() if open_browser and port in (None, urlsplit(saved.url).port) else True
            except httpx.ConnectError:
                return False
        login = asyncio.run(existing())
        if login:
            require(port is None or port == urlsplit(saved.url).port, "HOST_ALREADY_RUNNING",
                    "Stop the existing host before changing its port")
            if open_browser:
                asyncio.run(_open(login))
            print("Workspace: " + saved.url)
            return
    selected_port = port if port is not None else (urlsplit(saved.url).port if saved else 8890)
    import uvicorn
    from oea.web.app import create_app
    url = f"http://[{host}]:{selected_port}" if host == "::1" else f"http://{host}:{selected_port}"
    app = create_app(root, allow_commands=allow_commands, client_url=url)
    options = dict(host=host, port=selected_port, proxy_headers=False, timeout_graceful_shutdown=5)
    if not open_browser:
        return uvicorn.run(app, **options)

    class WorkbenchServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                if desktop_ready:
                    desktop_ready(self)
                ticket = app.state.browser_logins.issue()["ticket"]
                await _open(url + "/#oea-login=" + ticket)

    WorkbenchServer(uvicorn.Config(app, **options)).run()
