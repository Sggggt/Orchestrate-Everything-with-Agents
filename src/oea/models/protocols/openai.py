"""OpenAI Chat Completions request encoding."""


PATH = "/chat/completions"
# Chat Completions already uses the shared completion-delta representation.
Decoder = None


def headers(credential):
    return {"Authorization": "Bearer " + credential} if credential else {}


def request_body(model, messages, tools, output):
    body = {"model": model.model, "messages": messages, "stream": True,
            "stream_options": {"include_usage": True}}
    if output is not None:
        body[model.token_parameter] = output
    if model.temperature is not None:
        body["temperature"] = model.temperature
    if model.reasoning_effort is not None:
        body["reasoning_effort"] = model.reasoning_effort
    if model.thinking is not None:
        body["thinking"] = {"type": model.thinking}
    if tools:
        body["tools"] = tools
    return body
