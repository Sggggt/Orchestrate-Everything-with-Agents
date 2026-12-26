from urllib.parse import urlsplit

from oea.plugins.providers.prompts import Prompt
from oea.storage.persistence import encode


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
            return Prompt(request, "Codex 需要你的回答", {}, {"answers": {}}, questions=questions, business_input=True)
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
