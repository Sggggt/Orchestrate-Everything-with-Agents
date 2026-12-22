"""A separately installed provider reaches group chat without any Host or UI registration."""

import asyncio
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest

from oea import MessageSpec, RuntimeFault
from oea.interfaces.mcp import conversation_id
from oea.plugins.contracts import PLUGIN_SCHEMA
from oea.runtime.host import Host


ADAPTER = """
import os

from oea.plugins.providers.api import AgentProvider


class Provider(AgentProvider):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls = {}
        self.created = set()

    async def new(self, context_window=None, launch_mode=None):
        tid = f"window-{context_window}-{os.getpid()}" if context_window else launch_mode or "new-thread"
        self.created.add(tid)
        return await self.resolve(tid)

    async def resolve(self, thread_id):
        return {"thread_id": thread_id, "state": "idle", "empty": thread_id in self.created and not self.calls.get(thread_id)}

    async def prepare(self, thread_id):
        return await self.resolve("foreign" if thread_id == "bad" else thread_id)

    async def send(self, thread_id, text):
        self.calls.setdefault(thread_id, []).append("private " + text)
        return {"state": "idle"}

    async def wake(self, thread_id, message):
        self.calls.setdefault(thread_id, []).append("mention " + message["content"])
        await self.emit({"kind": "provider", "thread_id": thread_id})
        return {"state": "idle"}

    async def history(self, thread_id, cursor=None):
        return {"thread_id": thread_id, "state": "idle", "pid": os.getpid(),
                "items": [{"id": str(i), "role": "assistant", "text": v}
                          for i, v in enumerate(self.calls.get(thread_id, []))]}
"""


class ProviderPluginsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.host = await self.enterAsyncContext(Host(root / "state"))
        folder = root / "workspace"
        folder.mkdir()
        await self.host.projects.create("Example", project_id="p", folder=folder)
        sid = (await self.host.sessions.create("p"))["id"]
        self.group = dict(project_id="p", session_id=sid)
        self.board = next(item["id"] for item in (await self.host.boards.list(**self.group))["items"]
                          if item["scope"] == "session")
        self.package = root / "plugin"
        self.package.mkdir()
        self.manifest = {"$schema": PLUGIN_SCHEMA, "name": "provider-sample", "version": "1.0.0",
                         "extensions": {"org.oea": {"agent_provider": {
                             "protocol": 2, "native_id": "thread_id", "logo": "logo.png", "id": "sample", "name": "Sample CLI",
                             "thread_metadata": [["sample", "thread"]]}}}}
        (self.package / "provider.py").write_text(ADAPTER, encoding="utf-8")
        logo = Path(__file__).parents[1] / "examples/provider-example-chat/logo.png"
        (self.package / "logo.png").write_bytes(logo.read_bytes())

    async def install(self):
        (self.package / "plugin.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        return await self.host.plugins.install(str(self.package), "install")

    async def call(self, action, **args):
        if action == "new" and not args.get("thread_id"):
            args.update(await self.call("account_create", name="Test", key=secrets.token_hex(16)))
        return await self.host.providers.call("provider." + action, {**self.group, "provider": "sample", **args})

    async def join(self, tid):
        return await self.host.registry.call("members.join", self.group, consumer_id="test-" + tid,
            agent_name="Sample CLI", provider_thread_id=tid)

    async def mention(self, member):
        spec = MessageSpec(board_id=self.board, external_mentions=[member["id"]], content="Please check",
                           idempotency_key=secrets.token_hex(12))
        receipt = await self.host.messages.send_public(spec, lambda db: None)
        await asyncio.gather(*self.host.providers.wakes)
        return await self.host.messages.get(receipt["id"], project_id="p")

    async def test_install_wake_and_revoke(self):
        plugin = await self.install()
        catalog = await self.host.providers.call("provider.list", {"project_id": "p"})
        self.assertIn("sample", {item["id"] for item in catalog["items"] if item["available"]})
        self.assertFalse(self.host.providers.clients)
        exported = await self.host.plugins.export(plugin["id"], "portable")
        self.assertEqual((Path(exported["path"]) / "provider.py").read_text(encoding="utf-8"), ADAPTER)
        preview = await self.host.plugins.inspect_source(exported["path"])
        self.assertEqual(preview["components"][0]["kind"], "agent_provider")
        tid = conversation_id(self.host.providers.metadata(), "Sample CLI", {"sample": {"thread": "active"}})
        member = await self.join(tid)
        self.assertFalse((await self.mention(member))["issues"])
        self.assertEqual([r["id"] for r in (await self.call("threads"))["items"]], ["active"])
        history = await self.call("history", thread_id=tid)
        self.assertNotEqual(history["pid"], os.getpid())
        self.assertEqual(history["items"][0]["text"], "mention Please check")
        created = await self.call("new", key=secrets.token_hex(16))
        await self.call("send", thread_id=created["id"], key=secrets.token_hex(16), text="hello")
        self.assertEqual((await self.call("history", thread_id=created["id"]))["items"][0]["text"], "private hello")
        # An adapter with only resolve() can reopen a saved conversation.
        await self.call("leave", thread_id=created["id"])
        choices = (await self.call("accounts", thread_id=created["id"]))["items"]
        self.assertEqual([a["registration_no"] for a in choices if a["available"]], [created["registration_no"]])
        reopened = await self.call("open", thread_id=created["id"], registration_no=created["registration_no"],
                                   key=secrets.token_hex(16))
        self.assertEqual(reopened["id"], created["id"])
        self.assertEqual((await self.call("history", thread_id=reopened["id"]))["items"][0]["text"], "private hello")
        with self.assertRaisesRegex(RuntimeFault, "插件不支持"):
            await self.call("stop", thread_id=tid)
        disabled = await self.host.plugins.set_enabled(plugin["id"], False, plugin["revision"])
        self.assertNotIn("sample", self.host.providers.registry)
        self.assertFalse(self.host.providers.clients)
        with self.assertRaises(RuntimeFault):
            await self.call("history", thread_id=tid)
        self.assertTrue((await self.mention(member))["deliveries"])
        self.assertFalse(self.host.providers.clients)
        await self.host.plugins.set_enabled(plugin["id"], True, disabled["revision"])
        self.assertFalse(any(row["logged_in"] for row in (await self.call("threads"))["items"]))
        self.assertEqual((await self.join(tid))["id"], member["id"])

    async def test_manifest_drives_optional_isolated_launch_without_product_branches(self):
        mode = {"id": "review", "name": "Review", "description": "Isolated review"}
        self.manifest["extensions"]["org.oea"]["agent_provider"]["launch_modes"] = [mode]
        await self.install()
        async def modes():
            result = await self.host.providers.call("provider.list", {"project_id": "p"})
            return next(row["launch_modes"] for row in result["items"] if row["id"] == "sample")
        self.assertEqual(await modes(), [])
        self.host.tools.providers["exec_command"].commands_enabled = True
        self.assertEqual(await modes(), [mode])
        with self.assertRaises(RuntimeFault):
            await self.call("new", launch_mode="unknown", key=secrets.token_hex(16))
        plain = await self.call("new", key=secrets.token_hex(16))
        isolated = await self.call("new", launch_mode="review", key=secrets.token_hex(16))
        self.assertEqual(isolated["id"], mode["id"])
        self.assertIn(mode["name"], isolated["title"])
        first = await self.call("history", thread_id=plain["id"])
        second = await self.call("history", thread_id=isolated["id"])
        self.assertNotEqual(first["pid"], second["pid"])
        await self.call("leave", thread_id=isolated["id"])
        self.assertEqual((await self.call("history", thread_id=plain["id"]))["pid"], first["pid"])

    async def test_window_replacement_stays_in_the_isolated_login(self):
        spec = self.manifest["extensions"]["org.oea"]["agent_provider"]
        spec["capabilities"] = ["context_window"]
        spec["launch_modes"] = [{"id": "review", "name": "Review", "description": "Isolated review"}]
        self.host.tools.providers["exec_command"].commands_enabled = True
        await self.install()
        plain = await self.call("new", key=secrets.token_hex(16))
        original = await self.call("new", launch_mode="review", key=secrets.token_hex(16))
        worker = (await self.call("history", thread_id=original["id"]))["pid"]
        replacement = await self.call("new", thread_id=original["id"], context_window=4096,
                                      key=secrets.token_hex(16))
        self.assertEqual(replacement["id"], f"window-4096-{worker}")
        self.assertEqual(replacement["registration_no"], original["registration_no"])
        self.assertEqual(replacement["title"], original["title"])
        self.assertEqual((await self.call("history", thread_id=replacement["id"]))["pid"], worker)
        self.assertNotEqual((await self.call("history", thread_id=plain["id"]))["pid"], worker)
        with self.assertRaises(RuntimeFault) as changed:
            await self.call("history", thread_id=original["id"])
        self.assertEqual(changed.exception.code, "LOGIN_CHANGED")

    async def test_host_shutdown_waits_for_all_provider_processes(self):
        self.manifest["extensions"]["org.oea"]["agent_provider"]["launch_modes"] = [
            {"id": "separate", "name": "Separate", "description": "Fresh process"}]
        self.host.tools.providers["exec_command"].commands_enabled = True
        await self.install()
        await self.call("new", key=secrets.token_hex(16))
        await self.call("new", launch_mode="separate", key=secrets.token_hex(16))
        pipes = [client.rpc for client in self.host.providers.clients.values()]
        await self.host.aclose()
        self.assertEqual(len(pipes), 2)
        for rpc in pipes:
            self.assertTrue(rpc.reader.done())
            self.assertTrue(rpc.transport.is_closing())
            self.assertIsNotNone(rpc.process.returncode)

    async def test_shutdown_joins_worker_already_retiring_on_member_leave(self):
        self.manifest["extensions"]["org.oea"]["agent_provider"]["isolated"] = True
        await self.install()
        created = await self.call("new", key=secrets.token_hex(16))
        worker = next(client for client in self.host.providers.clients.values() if client.worker)
        watcher = self.host.providers.watchers[worker.scope]
        closing, release = asyncio.Event(), asyncio.Event()
        close = worker.close

        async def delayed_close():
            closing.set()
            await release.wait()
            await close()

        worker.close = delayed_close
        await self.host.registry.call("members.leave", self.group, consumer_id="leaving",
                                      agent_name="Sample CLI", provider_thread_id=created["id"])
        try:
            await asyncio.wait_for(closing.wait(), 5)
            shutdown = asyncio.create_task(self.host.aclose())
            await asyncio.wait_for(asyncio.gather(watcher, return_exceptions=True), 5)
        finally:
            release.set()
        await shutdown
        self.assertTrue(worker.rpc.reader.done())
        self.assertIsNotNone(worker.rpc.process.returncode)

    async def test_wrong_thread_never_receives_body_and_update_invalidates_login(self):
        plugin = await self.install()
        member = await self.join("bad")
        receipt = await self.mention(member)
        self.assertEqual(receipt["issues"][0]["reason"], "WAKE_UNCONFIRMED")
        self.assertEqual((await self.call("history", thread_id="bad"))["items"], [])
        self.manifest["version"] = "1.0.1"
        (self.package / "plugin.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        updated = await self.host.plugins.update(plugin["id"], str(self.package), plugin["revision"], "change")
        self.assertFalse(any(row["logged_in"] for row in (await self.call("threads"))["items"]))
        await self.host.plugins.remove(plugin["id"], updated["revision"])
        self.assertNotIn("sample", self.host.providers.registry)

    async def test_duplicate_display_name_cannot_capture_native_metadata(self):
        self.manifest["extensions"]["org.oea"]["agent_provider"]["name"] = "CODEX"
        with self.assertRaises(RuntimeFault) as caught:
            await self.install()
        self.assertEqual(caught.exception.code, "PLUGIN_CONFLICT")
        self.assertNotIn("sample", self.host.providers.registry)

    async def test_unsupported_protocol_is_rejected_at_install(self):
        self.manifest["extensions"]["org.oea"]["agent_provider"]["protocol"] = 3
        with self.assertRaises(RuntimeFault):
            await self.install()
        self.assertNotIn("sample", self.host.providers.registry)

    async def test_desktop_home_keeps_initial_origin_across_logins(self):
        await self.install()
        await self.join("native")
        created = await self.call("new", key=secrets.token_hex(16))

        async def directory():
            page = await self.host.providers.call("provider.home", self.group, desktop=True)
            return {t["id"]: t for t in page["threads"] if t["provider"] == "sample"}

        items = await directory()
        self.assertFalse(items["native"]["managed"])
        self.assertTrue(items[created["id"]]["managed"])
        self.assertNotIn("items", items[created["id"]])
        await self.call("logout", thread_id="native", registration_no=items["native"]["registration_no"],
                        login_id=items["native"]["login_id"])
        self.assertFalse((await directory())["native"]["logged_in"])
        opened = await self.call("open", thread_id="native", registration_no=items["native"]["registration_no"],
                                 key=secrets.token_hex(16))
        self.assertFalse(opened["managed"])
        self.assertFalse((await directory())["native"]["managed"])
        other = await self.host.sessions.create("p")
        page = await self.host.providers.call("provider.home", dict(self.group, session_id=other["id"]), desktop=True)
        self.assertEqual(page["threads"], [])

    async def test_missing_native_id_or_untrusted_logo_cannot_be_installed(self):
        spec = self.manifest["extensions"]["org.oea"]["agent_provider"]
        for field in ("native_id", "logo"):
            value = spec.pop(field)
            with self.assertRaises(RuntimeFault):
                await self.install()
            spec[field] = value
        spec["logo"] = "../logo.png"
        with self.assertRaises(RuntimeFault):
            await self.install()
        spec["logo"] = "logo.png"
        (self.package / "logo.png").write_bytes(b"not an image")
        with self.assertRaises(RuntimeFault):
            await self.install()
        self.assertNotIn("sample", self.host.providers.registry)

    async def test_wrong_native_field_rejected_before_group_binding(self):
        self.manifest["extensions"]["org.oea"]["agent_provider"]["native_id"] = "conversation_id"
        await self.install()
        with self.assertRaises(RuntimeFault) as fault:
            await self.call("new", key=secrets.token_hex(16))
        self.assertEqual(fault.exception.code, "PROVIDER_ERROR")
        self.assertEqual((await self.call("threads"))["items"], [])
