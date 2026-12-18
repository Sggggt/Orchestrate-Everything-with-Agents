"""One active client request owns its response choices and form fields."""

import math
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from oea.contracts.errors import require
from oea.storage.persistence import encode


@dataclass
class Prompt:
    request: str | int
    prompt: str
    yes: dict
    no: dict
    session: dict | None = None
    questions: list = field(default_factory=list)
    properties: dict = field(default_factory=dict)

    def view(self, token):
        return {"id": token, "prompt": self.prompt, "questions": self.questions,
                "session": self.session is not None}

    def reply(self, allow, session, answers):
        require(not session or (allow and self.session is not None),
                "INVALID_REQUEST", "此请求不支持会话授权。")
        if not allow:
            return self.no
        result = self.session if session else self.yes
        require(answers.keys() <= {q["id"] for q in self.questions},
                "INVALID_REQUEST", "回答与问题不匹配。")
        if not self.questions:
            return result
        values = {}
        for question in self.questions:
            key = question["id"]
            selected = answers.get(key, [])
            if not selected:
                require(not question["required"], "INVALID_REQUEST", "请回答必填问题。")
                continue
            if not question.get("multiple"):
                require(len(selected) == 1, "INVALID_REQUEST", "只可回答一项。")
            if question["choices"] and not question.get("other"):
                choices = {v["id"] for v in question["choices"]}
                require(all(value in choices for value in selected), "INVALID_REQUEST", "请选择有效选项。")
            if self.properties:
                values[key] = form_value(selected, self.properties[key])
            else:
                values[key] = {"answers": selected}
        return result | {"content" if self.properties else "answers": values}


def form_value(selected, schema):
    kind, value = schema["type"], selected[0]
    if kind == "boolean":
        return value == "true"
    if kind in ("number", "integer"):
        try:
            number = int(value) if kind == "integer" else float(value)
        except ValueError:
            number = None
        require(number is not None and (kind == "integer" or math.isfinite(number))
                and (schema.get("minimum") is None or number >= schema["minimum"])
                and (schema.get("maximum") is None or number <= schema["maximum"]),
                "INVALID_REQUEST", "请输入范围内的有效数值。")
        return number
    if kind == "array":
        require(len(set(selected)) == len(selected)
                and len(selected) >= (schema.get("minItems") or 0)
                and (schema.get("maxItems") is None or len(selected) <= schema["maxItems"]),
                "INVALID_REQUEST", "所选数量不符合要求。")
        return selected
    require(len(value) >= (schema.get("minLength") or 0)
            and (schema.get("maxLength") is None or len(value) <= schema["maxLength"]),
            "INVALID_REQUEST", "填写的内容长度不符合要求。")
    return value


def form_questions(schema):
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return None
    fields = schema.get("properties", {})
    required = schema.get("required") or []
    if not isinstance(fields, dict) or not isinstance(required, list) or any(k not in fields for k in required):
        return None
    questions = []
    for key, spec in fields.items():
        kind = spec.get("type") if isinstance(spec, dict) else None
        if kind not in ("string", "integer", "number", "boolean", "array"):
            return None
        values = spec.get("items") if kind == "array" else spec
        if not isinstance(values, dict):
            return None
        choices = []
        if kind == "boolean":
            choices = [{"id": "true", "name": "是"}, {"id": "false", "name": "否"}]
        elif "enum" in values:
            labels = values.get("enumNames") or []
            for i, value in enumerate(values["enum"]):
                choices.append({"id": value, "name": labels[i] if i < len(labels) else value})
        elif "oneOf" in values or "anyOf" in values:
            choices = [{"id": v["const"], "name": v.get("title") or v["const"]}
                       for v in values.get("oneOf") or values.get("anyOf") or []]
        if kind == "array" and not choices or any(
            not isinstance(v["id"], str) or not isinstance(v["name"], str) for v in choices
        ):
            return None
        label = spec.get("title") or key
        if spec.get("description"):
            label += "\n" + spec["description"]
        constraints = [name + " " + str(spec[name]) for name in (
            "minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength", "format")
            if spec.get(name) is not None]
        if constraints:
            label += "\n" + " · ".join(constraints)
        questions.append({"id": key, "label": label, "required": key in required,
                          "choices": choices, "multiple": kind == "array"})
    return questions


def elicitation(request, params, commands):
    prompt = f"MCP · {params['serverName']}\n{params['message']}"
    if params.get("mode") == "url":
        url = params.get("url", "")
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
            return Prompt(request, prompt + "\n请在浏览器中完成操作后再确认。\n" + url,
                          {"action": "accept"}, {"action": "decline"})
        return None
    if params.get("mode", "form") not in ("form", "openai/form", "openaiForm"):
        return None
    schema = params.get("requestedSchema")
    questions = form_questions(schema)
    if questions is None:
        return None
    meta = params.get("_meta")
    accept = {"action": "accept", "content": {}}
    session = None
    if isinstance(meta, dict) and meta.get("codex_approval_kind") == "mcp_tool_call":
        if meta.get("tool_params"):
            prompt += "\n" + encode(meta["tool_params"])
        if commands and isinstance(meta.get("persist"), list) and "session" in meta["persist"]:
            session = accept | {"_meta": {"persist": "session"}}
    return Prompt(request, prompt, accept, {"action": "decline"}, session, questions,
                  schema.get("properties", {}))


def permission(request, method, params, changes, commands):
    if method == "mcpServer/elicitation/request":
        return elicitation(request, params, commands)
    if method == "item/tool/requestUserInput":
        questions = []
        for q in params["questions"]:
            choices = [{"id": v["label"], "name": " · ".join(filter(None, (v["label"], v.get("description"))))}
                       for v in q.get("options") or []]
            questions.append({"id": q["id"], "label": "\n".join(filter(None, (q.get("header"), q["question"]))),
                              "required": True, "choices": choices, "secret": bool(q.get("isSecret")),
                              "other": bool(q.get("isOther"))})
        if questions and len({q["id"] for q in questions}) == len(questions):
            return Prompt(request, "Codex 需要你的回答", {}, {"answers": {}}, questions=questions)
    elif method == "session/request_permission":
        options = {o["kind"]: o["optionId"] for o in params["options"]}
        tool = params["toolCall"]
        if "allow_once" in options and "reject_once" in options and tool.get("title"):
            prompt = tool["title"]
            raw = tool.get("rawInput")
            if isinstance(raw, dict):
                for key in ("command", "cwd", "filePath", "path"):
                    if raw.get(key):
                        prompt += "\n" + str(raw[key])
            return Prompt(request, prompt, *({"outcome": {"outcome": "selected", "optionId": options[k]}}
                                             for k in ("allow_once", "reject_once")))
    elif method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        target = params.get("command") or changes.get(params.get("itemId")) or params.get("grantRoot")
        if params.get("networkApprovalContext"):
            target = encode(params["networkApprovalContext"])
        if target:
            action = "执行命令" if "commandExecution" in method else "修改文件"
            prompt = "\n".join(filter(None, (action, target, params.get("cwd"), params.get("reason"))))
            return Prompt(request, prompt, {"decision": "accept"}, {"decision": "decline"},
                          {"decision": "acceptForSession"} if commands else None)
    elif method == "item/permissions/requestApproval" and params.get("permissions"):
        prompt = "授予权限\n" + encode(params["permissions"]) + "\n" + (params.get("reason") or "")
        grant = {"permissions": params["permissions"], "scope": "turn"}
        return Prompt(request, prompt, grant, {"permissions": {}}, grant | {"scope": "session"} if commands else None)
