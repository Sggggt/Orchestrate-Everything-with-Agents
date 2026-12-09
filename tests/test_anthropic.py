"""Native Messages contracts with generated in-memory protocol frames."""

import asyncio
import json
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading

import httpx

from oea import Model
from oea.budgets.measurement import normalize
from oea.context.protocol import project_message
from oea.contracts.errors import RuntimeFault
from oea.models.api import ModelAPI, ModelFailure, ModelCancelled
from oea.models.request import prepare_request
from test_model_api import Stream, Transport, frame


def start():
    return frame({"type": "message_start", "message": {"usage": {"input_tokens": 12, "output_tokens": 1,
                  "cache_read_input_tokens": 4, "cache_creation_input_tokens": 2}}})


def block(index, kind, **values):
    return frame({"type": "content_block_start", "index": index, "content_block": {"type": kind, **values}})


def delta(index, kind, **values):
    return frame({"type": "content_block_delta", "index": index, "delta": {"type": kind, **values}})


def stop(index):
    return frame({"type": "content_block_stop", "index": index})


def finish(reason="end_turn"):
    return [frame({"type": "message_delta", "delta": {"stop_reason": reason}, "usage": {"output_tokens": 7}}),
            frame({"type": "message_stop"})]


class AnthropicTests(unittest.IsolatedAsyncioTestCase):
    def model(self, **values):
        return Model(protocol="anthropic", base_url="https://example.invalid/v1", model="model", credential_ref="vault:example", **{"max_output_tokens": 4096, **values})

    async def api(self, chunks, *, open_tail=False):
        self.requests, self.stream = [], Stream(chunks, open_tail=open_tail)
        def handle(request):
            self.requests.append(request)
            return httpx.Response(200, stream=self.stream, headers={"content-type": "text/event-stream"})
        transport = Transport(handle)
        self.addAsyncCleanup(transport.client.aclose)
        return ModelAPI(transport, secret=lambda reference: "test-credential")

    async def test_text_usage_auth_and_terminal_boundary(self):
        encoded = delta(0, "text_delta", text="结果🙂")
        api = await self.api([start(), block(0, "text", text="")] + [bytes([part]) for part in encoded] + [stop(0)] + finish(), open_tail=True)
        emitted = []
        async def emit(value):
            emitted.append(value["text"])
        result = await asyncio.wait_for(api.complete(self.model(), [{"role": "user", "content": "Work"}], emit=emit), 1)
        self.assertEqual((result.text, emitted, result.finish_reason), ("结果🙂", ["结果🙂"], "stop"))
        request = self.requests[0]
        self.assertEqual(request.url.path, "/v1/messages")
        self.assertEqual(request.headers["x-api-key"], "test-credential")
        self.assertEqual(request.headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("authorization", request.headers)
        usage = normalize(result.usage, self.model().usage_format)
        self.assertEqual((usage["input_total"], usage["cache_read"], usage["cache_write"], usage["output_total"]), (18, 4, 2, 7))
        self.assertTrue(self.stream.closed)

    def test_request_converts_system_images_tools_and_preserves_input(self):
        messages = [{"role": "system", "content": "System"}, {"role": "user", "content": [
            {"type": "text", "text": "Read"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "a", "function": {"name": "inspect", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "a", "content": "First"}, {"role": "tool", "tool_call_id": "b", "content": "Second"}]
        original = json.dumps(messages)
        tools = [{"type": "function", "function": {"name": "inspect", "description": "Inspect", "parameters": {"type": "object"}}}]
        body = json.loads(prepare_request(self.model(thinking="enabled", reasoning_effort="high"), messages, tools=tools, output_tokens=128).content)
        self.assertEqual(body["system"], [{"type": "text", "text": "System", "cache_control": {"type": "ephemeral"}}])
        self.assertEqual(body["messages"][0]["content"][1]["source"], {"type": "base64", "media_type": "image/png", "data": "AA=="})
        self.assertEqual(body["messages"][1]["content"][0]["type"], "tool_use")
        self.assertEqual([part["tool_use_id"] for part in body["messages"][2]["content"]], ["a", "b"])
        self.assertEqual(body["tools"][0]["input_schema"], {"type": "object"})
        self.assertEqual(body["thinking"], {"type": "adaptive"})
        self.assertEqual(body["output_config"], {"effort": "high"})
        self.assertEqual(body["max_tokens"], 128)
        self.assertNotIn("stream_options", body)
        self.assertNotIn("max_completion_tokens", body)
        self.assertEqual(json.dumps(messages), original)

    async def test_signed_thinking_and_parallel_tools_round_trip(self):
        chunks = [start(), block(0, "thinking", thinking="", signature=""), delta(0, "thinking_delta", thinking="retained"),
                  delta(0, "signature_delta", signature="opaque-signature"), stop(0), block(1, "text", text="Inspect"), stop(1),
                  block(2, "tool_use", id="a", name="inspect", input={}), delta(2, "input_json_delta", partial_json='{"x":'),
                  delta(2, "input_json_delta", partial_json='1}'), stop(2), block(3, "redacted_thinking", data="opaque-data"), stop(3),
                  block(4, "tool_use", id="b", name="inspect", input={}), stop(4)] + finish("tool_use")
        api = await self.api(chunks)
        model = self.model(thinking="enabled")
        result = await api.complete(model, [{"role": "user", "content": "Work"}])
        self.assertEqual(result.finish_reason, "tool_calls")
        self.assertEqual([call["id"] for call in result.tool_calls], ["a", "b"])
        self.assertEqual(json.loads(result.tool_calls[0]["function"]["arguments"]), {"x": 1})
        assistant = {"role": "assistant", "content": result.text, "tool_calls": list(result.tool_calls), **result.continuation}
        body = json.loads(prepare_request(model, [assistant, {"role": "tool", "tool_call_id": "a", "content": "done"}]).content)
        native = body["messages"][0]["content"]
        self.assertEqual([part["type"] for part in native], ["thinking", "text", "tool_use", "redacted_thinking", "tool_use"])
        self.assertEqual(native[0], {"type": "thinking", "thinking": "retained", "signature": "opaque-signature"})
        self.assertEqual(native[2]["input"], {"x": 1})
        self.assertEqual(native[3]["data"], "opaque-data")

    async def test_disconnect_keeps_partial_tools_and_usage(self):
        api = await self.api([start(), block(0, "tool_use", id="a", name="inspect", input={}), delta(0, "input_json_delta", partial_json="{")])
        with self.assertRaises(ModelFailure) as caught:
            await api.complete(self.model(), [{"role": "user", "content": "Work"}])
        failure = caught.exception
        self.assertEqual(failure.code, "MODEL_STREAM_INTERRUPTED")
        self.assertEqual(failure.partial.tool_calls[0]["function"]["arguments"], "{")
        self.assertEqual(failure.partial.usage["input_tokens"], 12)

    async def test_stop_reason_without_message_stop_remains_interrupted(self):
        api = await self.api([start(), block(0, "text", text="retained"), stop(0), finish()[0]])
        with self.assertRaises(ModelFailure) as caught:
            await api.complete(self.model(), [{"role": "user", "content": "Work"}])
        self.assertEqual(caught.exception.code, "MODEL_STREAM_INTERRUPTED")
        self.assertEqual(caught.exception.partial.text, "retained")

    async def test_plain_text_is_counted_once_and_does_not_duplicate_history(self):
        chunk = " " * (600 * 1024)
        api = await self.api([start(), block(0, "text", text="")] + [delta(0, "text_delta", text=chunk)] * 3 + [stop(0)] + finish())
        result = await api.complete(self.model(), [{"role": "user", "content": "Work"}], output_tokens=128)
        self.assertEqual(result.text, chunk * 3)
        self.assertEqual(result.continuation, {})
        self.assertEqual(result.measurements[-1]["value"], len(result.text))

    async def test_output_limit_retains_length_and_unfinished_tool(self):
        api = await self.api([start(), block(0, "tool_use", id="a", name="inspect", input={}), delta(0, "input_json_delta", partial_json="{"), stop(0)] + finish("max_tokens"))
        result = await api.complete(self.model(), [{"role": "user", "content": "Work"}])
        self.assertEqual(result.finish_reason, "length")
        self.assertEqual(result.tool_calls[0]["function"]["arguments"], "{")
        self.assertEqual(result.content_view["integrity"], "incomplete")

    async def test_cancellation_retains_received_blocks(self):
        api = await self.api([start(), block(0, "text", text=""), delta(0, "text_delta", text="retained")], open_tail=True)
        ready = asyncio.Event()
        async def emit(value):
            ready.set()
        task = asyncio.create_task(api.complete(self.model(), [{"role": "user", "content": "Work"}], emit=emit))
        await asyncio.wait_for(ready.wait(), 1)
        task.cancel()
        with self.assertRaises(ModelCancelled) as caught:
            await task
        self.assertEqual(caught.exception.partial.text, "retained")
        self.assertTrue(self.stream.closed)

    async def test_retention_limit_counts_native_thinking(self):
        api = await self.api([start(), block(0, "thinking", thinking="", signature="")] + [delta(0, "thinking_delta", thinking="r" * (600 * 1024))] * 4)
        with self.assertRaises(ModelFailure) as caught:
            await api.complete(self.model(), [{"role": "user", "content": "Work"}])
        self.assertEqual(caught.exception.code, "MODEL_RESPONSE_TOO_LARGE")
        self.assertEqual(len(caught.exception.partial.continuation["provider_content"][0]["thinking"]), 3 * 600 * 1024)

    def test_protocol_switch_strips_native_state_without_changing_history(self):
        model = self.model()
        message = {"role": "assistant", "content": "Done", "provider_content": [{"type": "text", "text": "Done"}]}
        row = {"body_json": json.dumps(message), "model_origin": json.dumps([model.base_url, model.model, model.credential_ref, model.thinking, "anthropic"]), "run_id": "r"}
        self.assertEqual(project_message(row, model, "r"), message)
        portable = project_message(row, model.model_copy(update={"protocol": "openai"}), "r")
        self.assertEqual(portable, {"role": "assistant", "content": "Done"})
        self.assertEqual(json.loads(row["body_json"]), message)
        legacy = {**message, "anthropic_content": message["provider_content"]}
        legacy.pop("provider_content")
        historical = {**row, "body_json": json.dumps(legacy)}
        self.assertEqual(project_message(historical, model, "r"), message)
        self.assertEqual(json.loads(historical["body_json"]), legacy)

    def test_existing_connections_default_to_openai(self):
        model = Model(base_url="https://example.invalid/v1", model="model")
        self.assertEqual((model.protocol, model.usage_format), ("openai", "openai"))
        self.assertNotIn("max_completion_tokens", json.loads(prepare_request(model, []).content))

    async def test_http_host_tool_receipts_and_restart_preserve_native_protocol(self):
        from oea import AgentDefinition, FunctionTool, RunSpec, Tools
        from oea.runtime.host import Host
        from oea.storage.persistence import rows

        requests, effects = [], []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, dict(self.headers), body))
                if len(requests) == 1:
                    chunks = [start(), block(0, "thinking", thinking="retained", signature="opaque-signature"), stop(0),
                              block(1, "tool_use", id="original-call", name="inspect", input={}),
                              delta(1, "input_json_delta", partial_json='{"value":3}'), stop(1)] + finish("tool_use")
                else:
                    chunks = [start(), block(0, "text", text="Complete"), stop(0)] + finish()
                data = b"".join(chunks)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        def inspect(value: int) -> int:
            effects.append(value)
            return value

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with tempfile.TemporaryDirectory(prefix="oea-messages-") as directory:
                root = Path(directory)
                async with Host(root) as host:
                    host.register_tool(FunctionTool(inspect))
                    await host.projects.create("Example", project_id="p")
                    saved = await host.model_profiles.save("Native", Model(protocol="anthropic", model="model", thinking="enabled", max_output_tokens=4096,
                        base_url=f"http://127.0.0.1:{server.server_port}/v1"))
                    saved = await host.model_profiles.set_credential(saved["id"], "test-credential", saved["revision"])
                    await host.agents.save(AgentDefinition(id="worker", name="Worker", project_id="p", model_ref=saved["id"],
                        tools=Tools(loading="eager", functions=("inspect",))))
                    session = await host.sessions.create("p")
                    instance = await host.instances.create(session["id"], "worker")
                    spec = RunSpec(instance_id=instance["id"], input="Work", idempotency_key="work")
                    run = await host.runs.submit(spec)
                    result = await host.runs.result(run.id, timeout=10)
                    self.assertEqual(result.text, "Complete")
                    self.assertEqual(effects, [3])
                    self.assertEqual(len(requests), 2)
                    self.assertTrue(all(path == "/v1/messages" for path, _, _ in requests))
                    native = next(message["content"] for message in requests[1][2]["messages"] if message["role"] == "assistant")
                    self.assertEqual(native[0]["signature"], "opaque-signature")
                    self.assertEqual(native[1]["id"], "original-call")
                    measurements = await host.store.call(lambda db: rows(db, "SELECT profile,normalized_json FROM usage_measurements"))
                    self.assertTrue(all(row["profile"] == "anthropic" for row in measurements))
                    self.assertEqual([json.loads(row["normalized_json"])["input_total"] for row in measurements], [18, 18])
                    self.assertEqual((await host.runs.submit(spec)).id, run.id)
                    self.assertEqual(len(requests), 2)
                async with Host(root) as host:
                    host.register_tool(FunctionTool(inspect))
                    saved_model = await host.model_profiles.get(saved["id"])
                    self.assertEqual(saved_model["model"]["protocol"], "anthropic")
                    following = await host.runs.submit(RunSpec(instance_id=instance["id"], input="Continue", idempotency_key="next"))
                    self.assertEqual((await host.runs.result(following.id, timeout=10)).text, "Complete")
                    self.assertEqual(len(requests), 3)
                    native = next(message["content"] for message in requests[2][2]["messages"] if message["role"] == "assistant")
                    self.assertEqual(native[0]["signature"], "opaque-signature")
                    self.assertEqual(effects, [3])
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()
