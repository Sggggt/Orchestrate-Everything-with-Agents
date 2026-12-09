"""Anthropic Messages encoding and incremental SSE decoding."""

import json

from oea.contracts.errors import require


PATH = "/messages"


def headers(credential):
    return {"anthropic-version": "2023-06-01", **({"x-api-key": credential} if credential else {})}


def content_blocks(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    result = []
    for part in content or ():
        if part["type"] == "text":
            result.append({"type": "text", "text": part["text"]})
        elif part["type"] == "image_url":
            url = part["image_url"]["url"]
            prefix, separator, data = url.partition(";base64,")
            require(prefix.startswith("data:image/") and separator, "MODEL_PROTOCOL_ERROR",
                    "Anthropic images require an assigned base64 image", details={"request_sent": False})
            result.append({"type": "image", "source": {"type": "base64", "media_type": prefix[5:], "data": data}})
        else:
            require(False, "MODEL_PROTOCOL_ERROR", "Unsupported Anthropic input block", details={"request_sent": False})
    return result


def request_body(model, messages, tools, output):
    require(output is not None and output > 0, "MODEL_OUTPUT_LIMIT_REQUIRED", "Anthropic Messages requires a positive max_output_tokens value", details={"request_sent": False})
    system, turns = [], []
    for message in messages:
        role = message["role"]
        if role in {"system", "developer"}:
            system.extend(content_blocks(message.get("content")))
            continue
        if role == "tool":
            role, blocks = "user", [{"type": "tool_result", "tool_use_id": message["tool_call_id"],
                                      "content": message.get("content") or ""}]
        elif role == "assistant" and "provider_content" in message:
            blocks = [dict(block) for block in message["provider_content"]]
        else:
            blocks = content_blocks(message.get("content"))
            for call in message.get("tool_calls", ()):
                arguments = json.loads(call["function"]["arguments"])
                require(isinstance(arguments, dict), "MODEL_PROTOCOL_ERROR", "Tool input must be an object",
                        details={"request_sent": False})
                blocks.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"], "input": arguments})
        require(role in {"user", "assistant"}, "MODEL_PROTOCOL_ERROR", "Unsupported Anthropic message role",
                details={"request_sent": False})
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": list(blocks)})
    body = {"model": model.model, "messages": turns, "max_tokens": output, "stream": True}
    if system:
        body["system"] = system
    if tools:
        body["tools"] = [{"name": tool["function"]["name"], "description": tool["function"].get("description", ""),
                          "input_schema": tool["function"]["parameters"]} for tool in tools]
    if system:
        system[-1]["cache_control"] = {"type": "ephemeral"}
    marked = 0
    for turn in reversed(turns):
        eligible = next((block for block in reversed(turn["content"]) if block["type"] not in {"thinking", "redacted_thinking"}), None)
        if eligible is not None:
            eligible["cache_control"] = {"type": "ephemeral"}
            marked += 1
        if marked == 2:
            break
    if model.temperature is not None:
        body["temperature"] = model.temperature
    if model.thinking is not None:
        body["thinking"] = {"type": "adaptive" if model.thinking == "enabled" else "disabled"}
    if model.reasoning_effort is not None:
        body["output_config"] = {"effort": model.reasoning_effort}
    return body


class Decoder:
    """Normalize events while retaining native block order for signed continuation."""

    def __init__(self, append):
        self.append = append
        self.blocks = {}
        self.usage = {}
        self.stop_reason = None
        self.stopped = set()

    def feed(self, value):
        kind = value.get("type")
        if kind == "message_start":
            self.usage.update(value["message"].get("usage", {}))
        elif kind == "content_block_start":
            index, block = value["index"], value["content_block"]
            require(type(index) is int and index >= 0 and index not in self.blocks, "MODEL_PROTOCOL_ERROR", "Invalid Anthropic block index")
            block_type = block["type"]
            require(block_type in {"text", "tool_use", "thinking", "redacted_thinking"}, "MODEL_PROTOCOL_ERROR",
                    "Unsupported Anthropic output block")
            fields = {"text": ("text",), "tool_use": ("id", "name"), "thinking": ("thinking", "signature"),
                      "redacted_thinking": ("data",)}[block_type]
            state = {"type": block_type, **{name: [] for name in fields}}
            self.blocks[index] = state
            for name in fields:
                self.append(block.get(name, ""), state[name])
            if block_type == "tool_use":
                state["arguments"] = []
                state["input"] = block.get("input", {})
                if state["input"]:
                    self.append(json.dumps(state["input"], ensure_ascii=False), state["arguments"])
            if block_type == "text":
                return {"choices": [{"delta": {"content": block.get("text", "")}}]}
        elif kind == "content_block_delta":
            index, delta = value["index"], value["delta"]
            require(index in self.blocks and index not in self.stopped, "MODEL_PROTOCOL_ERROR", "Unknown or closed Anthropic block")
            block = self.blocks[index]
            delta_type = delta.get("type")
            field = {"text_delta": "text", "input_json_delta": "arguments", "thinking_delta": "thinking",
                     "signature_delta": "signature"}.get(delta_type)
            if field:
                require(field in block, "MODEL_PROTOCOL_ERROR", "Anthropic delta does not match its block")
                fragment = delta["partial_json" if field == "arguments" else field]
                self.append(fragment, block[field])
                if field == "text":
                    return {"choices": [{"delta": {"content": fragment}}]}
        elif kind == "content_block_stop":
            index = value["index"]
            require(index in self.blocks and index not in self.stopped, "MODEL_PROTOCOL_ERROR", "Unknown or closed Anthropic block")
            self.stopped.add(index)
        elif kind == "message_delta":
            self.usage.update(value.get("usage", {}))
            self.stop_reason = value.get("delta", {}).get("stop_reason") or self.stop_reason
        elif kind == "message_stop":
            require(self.stop_reason is not None and len(self.stopped) == len(self.blocks),
                    "MODEL_STREAM_INTERRUPTED", "Anthropic message ended without complete blocks", retryable=True, origin="transport")
            reason = {"end_turn": "stop", "stop_sequence": "stop", "tool_use": "tool_calls", "max_tokens": "length",
                      "model_context_window_exceeded": "length", "refusal": "refusal"}.get(self.stop_reason)
            require(reason is not None, "MODEL_PROTOCOL_ERROR", "Unsupported Anthropic stop reason")
            if reason in {"stop", "tool_calls"}:
                for block in self.blocks.values():
                    if block["type"] == "tool_use":
                        arguments = "".join(block["arguments"])
                        block["input"] = json.loads(arguments) if arguments else block["input"]
                        require(isinstance(block["input"], dict), "MODEL_PROTOCOL_ERROR", "Anthropic tool input must be an object")
            return {"choices": [{"delta": {}, "finish_reason": reason}], "usage": dict(self.usage)}
        return {"choices": [], "usage": dict(self.usage)}

    def calls(self, transform=lambda value: value):
        return tuple({"id": transform("".join(block["id"])), "type": "function",
                      "function": {"name": transform("".join(block["name"])),
                                   "arguments": transform("".join(block["arguments"]) or json.dumps(block["input"], ensure_ascii=False))}}
                     for _, block in sorted(self.blocks.items()) if block["type"] == "tool_use")

    def continuation(self, transform=None):
        if not any(block["type"] in {"thinking", "redacted_thinking"} for block in self.blocks.values()):
            return {}

        def project(value):
            if isinstance(value, str):
                return transform(value)
            if isinstance(value, dict):
                return {key: project(item) for key, item in value.items()}
            if isinstance(value, list):
                return [project(item) for item in value]
            return value

        blocks = []
        for index, block in sorted(self.blocks.items()):
            if index not in self.stopped and block["type"] == "tool_use":
                continue
            if block["type"] == "tool_use" and self.stop_reason not in {"tool_use", "end_turn", "stop_sequence"}:
                continue
            value = {key: "".join(parts) if isinstance(parts, list) else parts for key, parts in block.items() if key != "arguments"}
            blocks.append(project(value) if transform else value)
        return {"provider_content": blocks} if blocks else {}
