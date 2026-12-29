"""Project-host execution policy, cross-platform descriptions and expired writes."""

import os
import secrets
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from oea import AgentDefinition, Completion, Model, RunSpec
from oea.contracts.configuration import Tools
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import encode

from model_support import register_model
from test_peer_transport import PeerCase, call, eventually


class PeerWorkspaceScopeTests(PeerCase):
    async def open_host(self, name):
        return await super().open_host(name, allow_commands=name == "b")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.b.projects.create("Remote", project_id="p", visibility="shared")
        self.aid, self.bid = await self.pair(self.a, self.b)
        await self.catalog(self.a, "p")
        await self.a.projects.create("Local", project_id="client", visibility="private")
        model = await register_model(self.a, Model(base_url="https://example.invalid/v1", model="example"))
        await self.a.agents.save(AgentDefinition(id="source", name="Local", project_id="client", model_ref=model,
                                               tools=Tools(local=("apply_patch", "exec_command"))))
        binding = await call(self.a, "peers.bind", peer_id=self.bid, project_id="p", agent_id="source", name="Copy")
        self.scope = dict(project_id="p", agent_id=binding["agent_id"], run_id=secrets.token_hex(16))

    async def workspace(self, operation, key=None, **fields):
        return await call(self.a, "peers.request", peer_id=self.bid, operation="workspace." + operation,
                          params=self.scope | fields, idempotency_key=key)

    async def test_host_description_is_preserved_in_the_model_context(self):
        with self.assertRaises(RuntimeFault):
            await self.workspace("describe", agent_id="source")
        actual = await self.workspace("describe")
        self.assertEqual((actual["os"], actual["sandbox"]), (os.name, "native"))
        self.assertTrue(Path(actual["work_dir"]).is_relative_to(self.b.root))
        foreign = ({"os": "posix", "work_dir": "/srv/project one/work", "shell": ["/bin/sh", "-c"]}
                   if os.name == "nt" else
                   {"os": "nt", "work_dir": r"D:\Project One\work", "shell": ["pwsh.exe", "-Command"]})
        description = dict(foreign, sandbox="native", commands_enabled=True)
        complete = AsyncMock(return_value=Completion(text="Ready", usage={"prompt_tokens": 25, "completion_tokens": 3}))
        self.a.model_api = SimpleNamespace(complete=complete)
        session = await self.a.sessions.create("client")
        instance = await self.a.instances.create(session["id"], self.scope["agent_id"])
        original = self.b.peers.workspace.dispatch

        async def remote_description(peer_id, operation, params, key):
            if operation == "workspace.describe":
                return description
            return await original(peer_id, operation, params, key)

        with patch.object(self.b.peers.workspace, "dispatch", remote_description):
            run = await self.a.runs.submit(RunSpec(instance_id=instance["id"], input="Check", idempotency_key="check"))
            state = await eventually(lambda: self.a.runs.get(run.id), lambda r: r["state"] not in {"accepted", "running"})
            self.assertEqual(state["state"], "completed", state.get("error"))
        complete.assert_awaited_once()
        messages = complete.await_args.args[1]
        self.assertTrue(any(encode(description) in item["content"] for item in messages))

    async def test_grant_only_approves_selected_actions_and_expires(self):
        async def prepare(name):
            key = secrets.token_hex(16)
            args = dict(tool="apply_patch", arguments={"operation": "add", "path": name, "content": "sample"})
            return await self.workspace("prepare", key, **args)

        first, second, third = [(await prepare(name))["approval_id"] for name in ("a", "b", "c")]
        binding = [self.aid, "p", self.scope["agent_id"]]
        page = await call(self.b, "inbox.list", binding=binding, status="pending")
        self.assertEqual({entry["id"] for entry in page["items"]}, {first, second, third})
        for item in page["items"]:
            self.assertTrue(item["display_name"])
            self.assertEqual((item["peer_id"], item["agent_name"], item["project_name"]), (self.aid, "Copy", "Remote"))
            self.assertTrue(item["preview"]["scope"]["commands"])
            self.assertNotIn("request", item)
        grant = dict(request_id=first, approve=True, always=True)
        with self.assertRaises(RuntimeFault):
            await call(self.b, "inbox.resolve", **grant)
        with self.assertRaises(RuntimeFault):
            await call(self.b, "inbox.resolve", **grant, duration="hour", approve_ids=["workspace_unknown"])
        self.assertEqual((await call(self.b, "inbox.list", status="pending"))["unread"], 3)
        await call(self.b, "inbox.resolve", **grant, duration="hour", approve_ids=[second])
        pending, = (await call(self.b, "inbox.list", status="pending"))["items"]
        self.assertEqual(pending["id"], third)
        self.assertEqual((await prepare("d"))["status"], "ready")
        with patch("oea.peer.remote_workspace.now_ms", return_value=pending["expires_at"]):
            self.assertEqual((await prepare("e"))["status"], "awaiting_approval")
        self.assertEqual((await call(self.b, "inbox.resolve", request_id=third, approve=False))["status"], "rejected")

    async def test_offline_approval_expires_when_project_revision_changes(self):
        key = secrets.token_hex(16)
        fields = dict(tool="apply_patch", arguments={"operation": "add", "path": "late.txt", "content": "late"})
        pending = await self.workspace("prepare", key, **fields)
        self.assertEqual(pending["status"], "awaiting_approval")
        await call(self.a, "peers.update", peer_id=self.bid, action="pause")
        await self.online(self.b, self.aid, False)
        await self.b.projects.update("p", "Changed")
        result = await call(self.b, "inbox.resolve", request_id=pending["approval_id"], approve=True)
        self.assertEqual(result["status"], "cancelled")
        await call(self.a, "peers.update", peer_id=self.bid, action="connect")
        await self.online(self.a, self.bid)
        with self.assertRaises(RuntimeFault) as denied:
            await self.workspace("invoke", key, **fields)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        self.assertFalse(list(self.root.rglob("late.txt")))

    @unittest.skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires the matching native sandbox")
    async def test_authorized_command_cannot_read_the_peer_vault_or_write_outside_the_project(self):
        native = Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])
        self.enterContext(patch("oea.workspace.native.executable", return_value=native))
        await call(self.b, "peers.workspace_grant", peer_id=self.aid, project_id="p",
                   agent_id=self.scope["agent_id"], expected_revision=1, policy="allow", duration="hour")
        target = self.root / "outside.txt"
        vault = self.b.root / "peer-keys.enc"
        self.assertTrue(vault.is_file())
        script = """from pathlib import Path
import sys
try:
    Path(sys.argv[1]).open("rb").close()
except OSError:
    print("protected")
Path(sys.argv[2]).write_text("outside")
"""
        result = await self.workspace("invoke", secrets.token_hex(16), tool="exec_command",
                                      arguments={"argv": [sys.executable, "-B", "-c", script, str(vault), str(target)]})
        self.assertIn("protected", result.get("stdout", ""), result.get("error"))
        self.assertFalse(target.exists())
        write = await self.workspace("invoke", secrets.token_hex(16), tool="apply_patch",
                                     arguments={"operation": "add", "path": str(target), "content": "outside"})
        self.assertEqual(write["error"]["code"], "PERMISSION_DENIED")
        self.assertFalse(target.exists())
