"""A real graph and remote native component with deterministic model turns."""

import asyncio
import json
import os
import secrets
import sys
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from model_support import register_model
from test_peer_transport import PeerCase, call, eventually

from oea import AgentDefinition, Completion, Model, RunSpec
from oea.contracts.configuration import Tools
from oea.storage.persistence import rows


class Writer:
    def __init__(self):
        self.messages = []

    async def complete(self, model, messages, **options):
        self.messages.append(messages)
        usage = {"prompt_tokens": 30, "completion_tokens": 10}
        if len(self.messages) == 1:
            fields = {"operation": "add", "path": "sample.txt", "content": "hello"}
            tool = {"id": "write", "type": "function", "function": {"name": "apply_patch", "arguments": json.dumps(fields)}}
            return Completion(tool_calls=(tool,), finish_reason="tool_calls", usage=usage)
        return Completion(text="Done", usage=usage)


class RemoteWorkspaceTests(PeerCase):
    async def run_patch(self, approve, *, upgrade=False):
        await self.b.projects.create("Remote", project_id="remote", visibility="shared")
        aid, bid = await self.pair(self.a, self.b)
        await self.catalog(self.a, "remote")
        self.a.model_api = Writer()
        await self.a.projects.create("Client", project_id="client")
        model = await register_model(self.a, Model(base_url="http://model.invalid", model="test"))
        await self.a.agents.save(AgentDefinition(id="source", name="Source", project_id="client", model_ref=model,
                                                tools=Tools(local=("apply_patch",), loading="eager")))
        bound = await self.a.registry.call("peers.bind", dict(peer_id=bid, project_id="remote", agent_id="source", name="Copy"))
        session = await self.a.sessions.create("client")
        instance = await self.a.instances.create(session["id"], bound["agent_id"], name="Writer")
        run = await self.a.runs.submit(RunSpec(instance_id=instance["id"], input="Write a file", idempotency_key="test"))
        async def settled():
            return await eventually(lambda: self.a.runs.get(run.id), lambda item: item["state"] not in {"running", "accepted"}, 15)
        paused = await settled()
        self.assertEqual(paused["state"], "waiting", paused.get("error"))
        item, = (await call(self.b, "inbox.list"))["items"]
        self.assertEqual(item["id"], paused["wait"]["approval_id"])
        self.assertEqual(item["kind"], "workspace")
        self.assertIn("sample.txt", item["summary"])
        self.assertFalse(item["summary"].lstrip().startswith("{"))
        if approve and os.environ.get("OEA_TEST_PEER_DELAY"):
            await asyncio.sleep(71)
        self.assertFalse(list(self.root.rglob("sample.txt")))
        if upgrade:
            await call(self.b, "peers.workspace_grant", peer_id=aid, project_id="remote",
                       agent_id=bound["agent_id"], expected_revision=1, policy="allow", duration="day",
                       approve_ids=[item["id"]])
            decision, = (await call(self.b, "inbox.list"))["items"]
            self.assertEqual(decision["status"], "approved")
        else:
            await asyncio.gather(*(call(self.b, "inbox.resolve", request_id=item["id"], approve=approve) for _ in range(2)))
        await eventually(lambda: self.a.runs.get(run.id), lambda item: item["state"] != "waiting")
        result = await settled()
        self.assertEqual(result["state"], "completed", result.get("error"))
        self.assertEqual(len(self.a.model_api.messages), 2)
        # Only file operations run on the project computer. Both model calls belong to the Agent host.
        agent, = (await call(self.a, "usage.summary"))["devices"]
        usage, = agent["items"]
        self.assertEqual((agent["id"], usage["count"], usage["input_tokens"], usage["output_tokens"]),
                         ("local", 2, 60, 20))
        self.assertEqual((await call(self.b, "usage.summary"))["devices"][0]["items"], [])
        self.assertFalse(list(self.a.root.rglob("sample.txt")))
        files = list(self.b.root.rglob("sample.txt"))
        actions = await self.b.store.call(lambda db: rows(db, "SELECT result_json FROM peer_receipts WHERE op='workspace.invoke'"))
        if approve:
            self.assertEqual(len(files), 1, actions)
            self.assertEqual(files[0].read_text(), "hello")
            self.assertEqual(len(actions), 1)
        else:
            self.assertEqual((files, actions), ([], []))

    async def test_denial_resumes_without_dispatch(self):
        await self.run_patch(False)

    @skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires the matching native sandbox")
    async def test_approved_once_on_project_host(self):
        with patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])):
            await self.run_patch(True)

    @skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires the matching native sandbox")
    async def test_expanding_workspace_permission_completes_the_suspended_action_once(self):
        with patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])):
            await self.run_patch(True, upgrade=True)

    @skipUnless(os.environ.get("OEA_TEST_NATIVE_COMPONENT"), "Requires the matching native sandbox")
    async def test_scoped_tools_use_remote_files_and_command_sessions(self):
        self.enterContext(patch("oea.workspace.native.executable", return_value=Path(os.environ["OEA_TEST_NATIVE_COMPONENT"])))
        host = await self.open_host("project", allow_commands=True)
        await host.projects.create("Project", project_id="shared", visibility="shared")
        aid, bid = await self.pair(self.a, host)
        await self.catalog(self.a, "shared")
        await self.a.projects.create("Client", project_id="client")
        await self.a.agents.save(AgentDefinition(id="agent", name="Agent", project_id="client"))
        bound = await self.a.peers.workspace.bind(bid, "shared", "agent", "Copy")
        identity = bound["agent_id"]
        await host.peers.workspace.grant(aid, "shared", identity, 1, "allow", duration="hour")
        base = {"agent_id": identity, "project_id": "shared", "run_id": "one"}

        async def invoke(tool, **args):
            data = await self.a.peers.request(bid, "workspace.invoke", dict(base, tool=tool, arguments=args), secrets.token_hex(16))
            self.assertFalse(data.get("isError"), data)
            return data

        await invoke("apply_patch", path="note.txt", operation="add", content="draft")
        draft = await invoke("edit_file", path="note.txt", operation="open")
        await invoke("edit_file", draft_id=draft["draft_id"], operation="write", content="final")
        await invoke("edit_file", draft_id=draft["draft_id"], operation="commit")
        self.assertEqual((await invoke("edit_file", operation="read", path="note.txt"))["text"], "final")
        artifact = (await invoke("publish_artifact", path="note.txt"))["artifact"]
        chunk = await self.a.peers.request(bid, "workspace.pull", dict(base, artifact_id=artifact["id"]))
        self.assertEqual(chunk["sha256"], artifact["sha256"])
        self.assertEqual(chunk["data"], "ZmluYWw=")
        from PIL import Image
        note, = host.root.rglob("note.txt")
        Image.new("RGB", (3, 3), "green").save(note.with_name("result.png"))
        image = (await invoke("view_image", path="result.png"))["artifact"]
        self.assertEqual(image["media_type"], "image/png")
        proc = await invoke("exec_command", argv=[sys.executable, "-B", "-c", "print(input())"], yield_time_ms=20)
        self.assertEqual(proc["state"], "running", proc)
        result = await invoke("write_stdin", command_session_id=proc["command_session_id"], chars="value\n", yield_time_ms=3000)
        self.assertEqual(result["stdout"].strip(), "value")
