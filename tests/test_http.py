"""The existing-host client and browser gateway share the current services."""

import json
import hashlib
import tempfile
import unittest
import sys
from pathlib import Path

import httpx

from model_support import register_model

from oea import Agent, AgentDefinition, Completion, Model, PlatformClient, RunSpec, Tools, Workspace
from oea.contracts.errors import RuntimeFault
from oea.runtime.host import Host
from oea.web.app import create_app


class ModelFixture:
    def __init__(self):
        self.calls = 0

    async def complete(self, model, messages, **options):
        self.calls += 1
        return Completion(text="Verified delivery", usage={"prompt_tokens": 40, "completion_tokens": 4})


class HTTPTests(unittest.IsolatedAsyncioTestCase):
    async def test_architecture_sdk_and_browser_share_versions_and_precise_updates(self):
        from oea import AgentArchitecture, ArchitectureClient, ArchitectureBinding, ArchitectureOptions
        await self.seed()
        sdk = ArchitectureClient(self.client)
        graph = (await sdk.templates("react"))["graph"]
        graph["metadata"] = {"advanced": {"retained": True}}
        await sdk.create(AgentArchitecture(id="architecture", project_id="p", name="Architecture"), graph)
        saved = await self.client.call("architectures.adjust", {"architecture_id": "architecture", "project_id": "p", "expected_revision": 1, "options": {"max_steps": 300}})
        self.assertEqual(saved["draft"]["metadata"], graph["metadata"])
        self.assertTrue((await sdk.validate("architecture", "p"))["valid"])
        published = await sdk.publish("architecture", "p", 2)
        await sdk.bind("review", "p", ArchitectureBinding(architecture_id="architecture", version=published["version"]), 1)
        status = await sdk.status("review", "p")
        self.assertEqual(status["binding"]["version"], 1)
        self.assertIsNone(status["blocker"])
        self.assertNotIn("draft", await sdk.preview("architecture", "p", version=1))

    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="oea-http-")
        self.root = Path(self.temporary.name)
        self.model = ModelFixture()
        self.host = await Host(self.root / "state", model_api=self.model, allow_commands=True).__aenter__()
        self.app = create_app(host=self.host, client_url="http://127.0.0.1:8899")
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.transport = httpx.ASGITransport(app=self.app)
        self.client = await PlatformClient("http://127.0.0.1:8899", self.app.state.token, transport=self.transport).__aenter__()

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)
        await self.host.aclose()
        self.temporary.cleanup()

    async def seed(self):
        await self.client.call("projects.create", {"name": "Project", "project_id": "p"})
        definition = AgentDefinition(id="review", name="Review", project_id="p", model_ref=await register_model(self.host, Model(base_url="https://example.invalid/v1", model="protocol-fixture")))
        await self.client.call("agents.save", {"definition": definition.model_dump(mode="json")})
        session = await self.client.call("sessions.create", {"project_id": "p"})
        instance = await self.client.call("instances.create", {"session_id": session["id"], "agent_id": "review"})
        return session, instance

    async def test_external_account_connection_close_reuses_number_and_retains_offline_delivery(self):
        session, _ = await self.seed()
        scope = {"session_id": session["id"], "project_id": "p"}
        board = next(row["id"] for row in (await self.client.call("boards.list", scope))["items"] if row["scope"] == "session")
        await self.client.call("members.join", scope, agent_name="Antigravity")
        async with PlatformClient(self.client.url, self.app.state.token, transport=self.transport,
                                  consumer_id="first-chat", agent_name="Codex") as peer:
            member = await peer.call("members.join", scope)
        sent = await self.client.call("messages.send", {"spec": {"board_id": board, "content": "Offline delivery",
            "external_mentions": [member["id"]], "idempotency_key": "offline"}})
        self.assertIsNone(sent["deliveries"][0]["run_id"])
        self.assertEqual(sent["deliveries"][0]["status"], "queued_offline")
        async with PlatformClient(self.client.url, self.app.state.token, transport=self.transport,
                                  consumer_id="next-chat", agent_name="Codex") as peer:
            accounts = await peer.call("external_agents.list")
            self.assertEqual(len(accounts["items"]), 1)
            self.assertFalse(accounts["items"][0]["occupied"])
            await peer.call("external_agents.login", {"registration_no": member["registration_no"]})
            inbox = await peer.call("members.inbox", scope)
            self.assertEqual([row["id"] for row in inbox["items"]], [sent["id"]])
            self.assertEqual((await peer.call("members.join", scope))["id"], member["id"])
            await peer.call("members.leave", scope)
        listed = await self.client.call("members.list", scope)
        self.assertEqual(len(listed["items"]), 1)
        self.assertNotIn(member["id"], [row["id"] for row in listed["items"]])
        rejected = await self.client.call("messages.send", {"spec": {"board_id": board, "content": "After exit",
            "external_mentions": [member["id"]], "idempotency_key": "after-exit"}})
        self.assertEqual(rejected["deliveries"], [])
        self.assertTrue(rejected["issues"])

    async def test_directed_message_defaults_and_original_receipt_share_http_service(self):
        session, instance = await self.seed()
        board = next(item for item in (await self.client.call("boards.list", {"project_id": "p", "session_id": session["id"]}))["items"] if item["scope"] == "session")
        await self.client.call("members.join", {"session_id": session["id"], "project_id": "p"})
        base = {"board_id": board["id"], "content": "Review the request", "mentions": [instance["id"]]}
        notice = await self.client.call("messages.send", {"spec": base | {"notify_only": True, "idempotency_key": "notice"}})
        self.assertIsNone(notice["deliveries"][0]["run_id"])
        params = {"spec": base | {"idempotency_key": "work"}}
        sent = await self.client.call("messages.send", params)
        run_id = sent["deliveries"][0]["run_id"]
        self.assertIsNotNone(run_id)
        self.assertFalse(sent["notify_only"])
        self.assertEqual((await self.client.call("runs.result", {"run_id": run_id, "timeout": 10}))["text"], "Verified delivery")
        replay = await self.client.call("messages.send", params)
        self.assertTrue(replay["reused"])
        self.assertEqual(replay["deliveries"][0]["run_id"], run_id)
        self.assertEqual(self.model.calls, 1)

    async def test_workspace_toml_uses_the_shared_configuration_contract(self):
        rendered = await self.client.call("configuration.render",{"kind":"workspace","value":{
            "write_scope":"configured","environment":{"CUSTOM":"preserved"}}})
        self.assertEqual(rendered["filename"],"config.toml")
        self.assertIn("[workspace.environment]",rendered["content"])
        parsed = await self.client.call("configuration.parse",{"kind":"workspace","content":rendered["content"]})
        self.assertEqual(parsed["value"]["write_scope"],"configured")
        self.assertEqual(parsed["value"]["environment"],{"CUSTOM":"preserved"})

    async def test_streamed_upload_exceeds_rpc_body_limit_and_keeps_original_source(self):
        await self.client.call("projects.create", {"name": "Project", "project_id": "p"})
        session = await self.client.call("sessions.create", {"project_id": "p"})
        source = self.root / "中文 原文件.txt"
        body = ("bounded evidence\n" * 200000).encode("utf-8")
        source.write_bytes(body)
        digest = hashlib.sha256(body).hexdigest()
        uploaded = await self.client.upload_artifact(source, project_id="p", session_id=session["id"], idempotency_key="selected-file")
        self.assertGreater(uploaded["bytes"], 2 * 1024 * 1024)
        self.assertEqual(uploaded["sha256"], digest)
        self.assertEqual(uploaded["origin"], "upload")
        self.assertIsNone(uploaded["run_id"])
        self.assertIsNone(uploaded["instance_id"])
        replay = await self.client.upload_artifact(source, project_id="p", session_id=session["id"], idempotency_key="selected-file")
        self.assertEqual(replay["id"], uploaded["id"])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)
        response = await self.client.client.get("/api/artifacts/" + uploaded["id"] + "/content", params={"project_id": "p"})
        self.assertEqual(response.content, body)
        download = await self.client.download_artifact(uploaded["id"], self.root / "downloaded.txt", project_id="p")
        self.assertEqual(download["sha256"], digest)
        self.assertEqual((self.root / "downloaded.txt").read_bytes(), body)
        with self.assertRaises(RuntimeFault) as exists:
            await self.client.download_artifact(uploaded["id"], self.root / "downloaded.txt", project_id="p")
        self.assertEqual(exists.exception.code, "DESTINATION_EXISTS")
        spoofed = await self.client.client.put("/api/artifact-uploads/" + uploaded["id"] + "/content", params={"project_id": "p"},
            headers={"X-OEA-Consumer-ID": "another-consumer"}, content=body)
        self.assertEqual(spoofed.status_code, 403)
        self.assertEqual(self.model.calls, 0)
        self.assertEqual((await self.client.call("instances.list", {"session_id": session["id"]}))["items"], [])

    async def test_command_download_reads_full_saved_bytes_without_new_execution(self):
        session, instance = await self.seed()
        class CommandModel:
            calls = 0
            async def complete(self, model, messages, **options):
                self.calls += 1
                if self.calls == 1:
                    arguments = {"argv":[sys.executable,"-B","-c","import sys; print('retained-output'*10000); sys.exit(7)"],"yield_time_ms":1000}
                    return Completion(tool_calls=({"id":"command","type":"function","function":{"name":"exec_command","arguments":json.dumps(arguments)}},),finish_reason="tool_calls")
                return Completion(text="Completed")
        model = self.host.model_api = CommandModel()
        definition = (await self.host.agents.get("review"))["definition"]
        definition["tools"] = Tools(local=("exec_command",)).model_dump(mode="json")
        definition["workspace"] = Workspace(sandbox="trusted").model_dump(mode="json")
        await self.host.agents.save(AgentDefinition.model_validate(definition), expected_revision=1)
        run = await self.host.runs.submit(RunSpec(instance_id=instance["id"],input="Capture output",idempotency_key="download"))
        await self.host.runs.result(run.id, timeout=10)
        detail = await self.host.runs.inspect(run.id)
        action = next(row for row in detail["actions"] if row["name"] == "exec_command")
        self.assertTrue(action["result_is_error"])
        self.assertEqual(action["exit_code"], 7)
        command = action["command_session_id"]
        receipt = await self.client.call("runs.command", {"run_id":run.id,"command_session_id":command,"project_id":"p"})
        self.assertGreater(receipt["output_refs"][0]["saved_bytes"], len(receipt["stdout"]))
        path = self.root / "stdout.bin"
        result = await self.client.download_command(run.id, command, "stdout", path, project_id="p")
        self.assertEqual(result["bytes"], receipt["output_refs"][0]["saved_bytes"])
        self.assertEqual(path.read_text().strip(), "retained-output"*10000)
        with self.assertRaises(RuntimeFault) as denied:
            await self.client.download_command(run.id, command, "stdout", self.root / "denied.bin", project_id="other")
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")
        self.assertEqual(model.calls, 2)

    async def test_sdk_client_receipts_and_http_errors_match_local_service(self):
        session, instance = await self.seed()
        run = await self.client.call("runs.submit", {"spec": RunSpec(instance_id=instance["id"], input="Deliver", idempotency_key="intent").model_dump(mode="json")})
        result = await self.client.call("runs.result", {"run_id": run["id"], "timeout": 10})
        self.assertEqual(result["text"], "Verified delivery")
        replay = await self.client.call("runs.submit", {"spec": {"instance_id": instance["id"], "input": "Deliver", "idempotency_key": "intent"}})
        self.assertTrue(replay["reused"])
        self.assertEqual(self.model.calls, 1)
        with self.assertRaises(RuntimeFault) as error:
            await self.client.call("removed.operation", {})
        self.assertEqual(error.exception.code, "METHOD_NOT_FOUND")
        with self.assertRaises(RuntimeFault) as local_error:
            await self.host.registry.call("removed.operation", {})
        self.assertEqual(error.exception.as_dict()["diagnostic"], local_error.exception.as_dict()["diagnostic"])
        listing = await self.client.call("runs.list", {"session_id": session["id"], "project_id": "p"})
        self.assertEqual([item["id"] for item in listing["items"]], [run["id"]])

    async def test_agent_from_saved_executes_rpc_configuration_without_a_save(self):
        session, _ = await self.seed()
        before = await self.client.call("agents.get", {"agent_id": "review"})
        async with Agent.from_saved("review", client=self.client, session_id=session["id"]) as agent:
            result = await agent.arun("Use saved configuration", idempotency_key="saved-sdk")
        self.assertEqual(result.text, "Verified delivery")
        self.assertEqual(await self.client.call("agents.get", {"agent_id": "review"}), before)
        self.assertTrue(self.client.opened)
        self.assertTrue(self.host.opened)

    async def test_auth_same_origin_and_explicit_protocol_reject_invalid_clients(self):
        async with httpx.AsyncClient(transport=self.transport, base_url=self.client.url) as raw:
            self.assertEqual((await raw.get("/api/protocol")).status_code, 401)
            self.assertEqual((await raw.get("/api/protocol", headers={"Authorization": "Bearer " + self.app.state.token, "Origin": "https://example.invalid"})).status_code, 403)
            self.assertEqual((await raw.get("/api/protocol", headers={"Authorization": "Bearer " + self.app.state.token, "Host": "example.invalid"})).status_code, 403)
            self.assertEqual((await raw.get("/api/protocol", headers={"Authorization": "Bearer " + self.app.state.token, "X-OEA-Protocol-Version": "1.0"})).status_code, 409)
            index = await raw.get("/")
            self.assertEqual(index.status_code, 200)
            self.assertNotIn("set-cookie", index.headers)
            self.assertIn("frame-ancestors 'none'", index.headers["content-security-policy"])
            self.assertEqual((await raw.get("/api/protocol")).status_code, 401)
            from urllib.parse import parse_qs, urlsplit
            login = await self.client.browser_url()
            self.assertNotIn(self.app.state.token, login)
            ticket = parse_qs(urlsplit(login).fragment)["oea-login"][0]
            authenticated = await raw.post("/api/browser-login/redeem", json={"ticket": ticket})
            self.assertIn("HttpOnly", authenticated.headers["set-cookie"])
            self.assertEqual((await raw.get("/api/protocol")).status_code, 200)
            self.assertEqual((await raw.post("/api/browser-login/redeem", json={"ticket": ticket})).status_code, 403)

    async def test_group_message_user_identity_comes_from_browser_authentication(self):
        from urllib.parse import parse_qs, urlsplit

        session, _ = await self.seed()
        boards = await self.client.call("boards.list", {"project_id": "p", "session_id": session["id"]})
        board = next(item["id"] for item in boards["items"] if item["scope"] == "session")

        def params(key):
            return {"spec": {"board_id": board, "content": key, "idempotency_key": key}}

        member = await self.client.call("members.join", {"session_id": session["id"], "project_id": "p"})
        for name in (None, "external-agent", "leader", "user"):
            external = await self.client.call("messages.send", params("external-" + str(name)), agent_name=name)
            self.assertEqual(external["source"], {"kind": "external", "name": "External Agent", "product": "External Agent", "registration_no": member["registration_no"], "consumer_id": self.client.consumer_id, "member_id": member["id"]})

        async with httpx.AsyncClient(transport=self.transport, base_url=self.client.url) as browser:
            ticket = parse_qs(urlsplit(await self.client.browser_url()).fragment)["oea-login"][0]
            await browser.post("/api/browser-login/redeem", json={"ticket": ticket})
            body = {"protocol_version": "9.0", "operation": "messages.send", "params": params("browser"), "request_id": "browser-send"}
            sent = (await browser.post("/api/rpc", json=body)).json()["result"]
            self.assertEqual(sent["source"], {"kind": "user", "name": "user"})
            replay = (await browser.post("/api/rpc", json=body)).json()["result"]
            self.assertTrue(replay["reused"])
            self.assertEqual(replay["source"], sent["source"])
            body["params"] = params("bearer-with-cookie")
            external = (await browser.post("/api/rpc", json=body,
                headers={"Authorization": "Bearer " + self.app.state.token, "X-OEA-Consumer-ID": self.client.consumer_id, "X-OEA-Connection-ID": self.client.connection_id})).json()["result"]
            self.assertEqual(external["source"]["kind"], "external")

        spoofed = await self.client.client.post("/api/rpc", json=body | {"user_initiated": True})
        self.assertEqual(spoofed.json()["error"]["code"], "INVALID_REQUEST")
        saved = await self.client.call("messages.list", {"session_id": session["id"], "project_id": "p"})
        self.assertEqual(next(item for item in saved["items"] if item["id"] == sent["id"])["source"], sent["source"])
        self.assertEqual(self.model.calls, 0)

    async def test_sse_reconnect_reads_saved_cursor_without_reexecuting_work(self):
        session, instance = await self.seed()
        run = await self.client.call("runs.submit", {"spec": {"instance_id": instance["id"], "input": "Deliver", "idempotency_key": "intent"}})
        await self.client.call("runs.result", {"run_id": run["id"], "timeout": 10})
        first = [frame async for frame in self.client.events(run["id"])]
        facts = [frame for frame in first if frame["kind"] == "event"]
        self.assertTrue(any(frame["event"]["kind"] == "model.completed" for frame in facts))
        cursor = max(frame["position"] for frame in facts)
        second = [frame async for frame in self.client.events(run["id"], after=cursor)]
        self.assertFalse(any(frame["kind"] == "event" for frame in second))
        self.assertEqual(second[-1]["result"]["text"], "Verified delivery")
        self.assertEqual(self.model.calls, 1)
        local = await self.host.events_service.list("p", session_id=session["id"], run_id=run["id"])
        self.assertEqual(local["position"], cursor)

    async def test_model_secret_is_write_only_and_rotates_the_configuration_reference(self):
        await self.seed()
        value = "test-only-value-" + "x" * 24
        definition = self.host.definitions["review"]
        ref = definition.model_ref
        result = await self.client.call("models.set_credential", {"model_ref": ref, "value": value, "expected_revision": 1})
        first_secret_ref = self.host.model_profiles.resolve(definition).model.credential_ref
        self.assertEqual(self.host.secret(first_secret_ref), value)
        saved = await self.client.call("agents.get", {"agent_id": "review"})
        self.assertTrue(result["has_credential"])
        self.assertNotIn(value, json.dumps(saved))
        self.assertNotIn(value, json.dumps(result))
        self.assertNotIn("credential_ref", result["model"])
        changed = await self.client.call("models.set_credential", {"model_ref": ref, "value": value + "y", "expected_revision": 2})
        second_secret_ref = self.host.model_profiles.resolve(definition).model.credential_ref
        self.assertEqual(self.host.secret(second_secret_ref), value + "y")
        self.assertNotEqual(first_secret_ref, second_secret_ref)
        self.assertEqual(changed["revision"], 3)
        events = await self.client.call("events.list", {"project_id": "p"})
        self.assertNotIn(value, json.dumps(events))
