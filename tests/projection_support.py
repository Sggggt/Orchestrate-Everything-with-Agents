"""Install a deterministic workspace adapter on a disposable provider host."""

from dataclasses import replace
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import secrets
import shutil
import sys
from unittest.mock import patch

from oea.plugins.providers import catalog


async def editable_skills(case, provider, folder, markers):
    """Open an empty project catalog, so the first new tool must be discovered after startup."""
    from oea import SkillSource
    from test_peer_transport import call, eventually

    await case.b.projects.create("Example", project_id="p", folder=folder)
    session = await case.b.sessions.create("p")
    for identity, text in markers.items():
        source = case.root / identity
        source.mkdir()
        (source / "SKILL.md").write_text(text, encoding="utf-8")
        await case.b.skills.register(SkillSource(id=identity, project_id="p", path=source))
    aid, bid = await case.pair(case.a, case.b)
    await call(case.a, "peers.set_provider_sharing", provider_id=provider, visibility="shared",
               share_scope="selected_peers", peer_ids=[bid])
    await eventually(lambda: call(case.b, "peers.catalog"), lambda page: page["providers"])
    link = await call(case.b, "peers.project_provider", peer_id=aid, provider_id=provider, project_id="p",
                      session_id=session["id"], idempotency_key=secrets.token_hex(16))
    worker, = case.a.peers.projections.workers.values()
    thread = worker.thread_id

    async def action(name, **params):
        return await call(case.b, "peers.provider_action", link_id=link["id"], action=name,
                          params=params, idempotency_key=secrets.token_hex(16))

    async def send(text, skills=None):
        if skills is not None:
            view = await call(case.b, "peers.provider_workspace", project_id="p", link_id=link["id"])
            await action("update_workspace", expected_revision=view["workspace_revision"],
                         workspace=dict(plugins=[], mcp_servers=[], skills=skills, required=[]))
        result = await action("send", text=text)
        page = await eventually(lambda: action("history"), lambda p: p["state"] in {"idle", "failed"}, 45)
        case.assertEqual(page["state"], "idle")
        case.assertEqual(worker.thread_id, thread)
        case.assertIn(text, [item["text"] for item in page["items"]])
        return result, page
    return send


WEB_SERVICE = '''
import http.client
import sys
from urllib.parse import quote
from mcp.server.fastmcp import FastMCP

server = FastMCP("web-fixture", log_level="WARNING")
port = int(sys.argv[1])

def get(path):
    source = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        source.request("GET", path, headers={"X-Reader": sys.argv[2]})
        response = source.getresponse()
        assert response.status == 200
        return response.read().decode()
    finally:
        source.close()

@server.tool(description="Search the selected project index.")
def WebSearch(query: str, collection: str) -> str:
    assert collection == "sample"
    return get("/search?q=" + quote(query))

@server.tool(description="Read the selected project page.")
def WebFetch(url: str, prompt: str) -> str:
    assert url == f"http://127.0.0.1:{port}/page" and prompt
    return get("/page")

server.run(transport="stdio")
'''


class WebOrigin(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.hits.append((self.path, self.headers.get("X-Reader")))
        value = self.server.pages.get(self.path, "").encode()
        self.send_response(200 if value else 404)
        self.send_header("Content-Length", str(len(value)))
        self.end_headers()
        self.wfile.write(value)


def install_conversation_peer(case, host):
    """Message-only tests can run without a native build. No work action is simulated."""
    if not os.environ.get("OEA_TEST_NATIVE_COMPONENT"):
        case.enterContext(patch("oea.workspace.environment.ExecutionEnvironment.available", return_value=None))
    else:
        executable = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"]).resolve(strict=True)
        case.enterContext(patch("oea.workspace.native.executable", return_value=executable))
    return install_projection(case, host)


def install_projection(case, host):
    registration = host.providers.registry["codex"]
    root = host.root / "test-adapter"
    root.mkdir()
    shutil.copytree(registration.root / "adapter", root / "adapter")
    shutil.copyfile(registration.root / "provider.py", root / "base.py")
    shutil.copyfile(Path(__file__).with_name("fixtures") / "workspace_provider.py", root / "provider.py")
    profile = catalog.WorkspaceProfile(protocol=1, transport="hybrid", targets=["Windows", "Linux"],
                                       builds={"Windows": "fixture-v1", "Linux": "fixture-v1"})
    fixture = replace(registration, root=root, spec=registration.spec.model_copy(update={"workspace": profile}))
    case.enterContext(patch.dict(host.providers.registry, codex=fixture))
    supported = catalog.projection_supported
    case.enterContext(patch.object(catalog, "projection_supported",
                                  lambda spec, path: path == root or supported(spec, path)))
    case.enterContext(patch.object(catalog, "command",
        lambda spec: (sys.executable, "-I", "-B", "-u", str(Path(__file__).with_name("test_mobile_providers.py")),
                      "peer", spec.id)))
    return fixture
