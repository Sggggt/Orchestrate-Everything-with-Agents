"""Project a provider's own session choices onto the paired mobile composer."""

from oea.contracts.errors import require


PERMISSIONS = {"readOnly": "只读", "workspaceWrite": "工作区写入", "dangerFullAccess": "完全访问"}
ACP_MODES = {"default": "逐次确认", "plan": "计划", "accept-edits": "允许编辑", "auto": "自动"}
ACP_OPTIONS = {"model": "model", "thought_level": "effort",
               "reasoning_effort": "effort", "mode": "permission", "context_window": "window"}


def selection(value, choices):
    return {"value": value, "choices": [{"id": key, "name": name} for key, name in choices.items()]}


def acp_options(result, commands):
    options = {}
    for config in result.get("configOptions", []):
        key = ACP_OPTIONS.get(config["id"])
        if not key or config["type"] != "select":
            continue
        choices = {}
        for group in config["options"]:
            for item in group.get("options", [group]):
                value = item["value"]
                if key == "permission":
                    if value not in ACP_MODES or not commands and value not in ("plan", "default"):
                        continue
                    choices[value] = ACP_MODES[value]
                else:
                    choices[value] = item["name"]
        options[key] = (config["id"], selection(config["currentValue"], choices))
    return options


async def codex_models(rpc):
    catalog = {}
    cursor = None
    while True:
        page = await rpc.request("model/list", {"limit": 100, "cursor": cursor})
        for row in page["data"]:
            if not row.get("hidden"):
                catalog[row["model"]] = row
        cursor = page.get("nextCursor")
        if not cursor:
            return catalog


class Controls:
    def __init__(self):
        self.model = self.effort = self.window = None
        self.permission = "readOnly"
        self.options = {}
        self.usage = {}

    def codex_defaults(self, response):
        self.model = response.get("model")
        self.effort = response.get("reasoningEffort")

    def view(self, client, thread):
        editable = not thread.read_only
        if client.acp:
            return {"editable": editable, **{k: v for k, (_, v) in self.options.items()}}
        models = client.catalog
        model = self.model or next((key for key, row in models.items() if row["isDefault"]), None)
        config = models.get(model, {})
        efforts = {e["reasoningEffort"]: e["reasoningEffort"] for e in config.get("supportedReasoningEfforts", [])}
        permissions = PERMISSIONS if client.commands else {"readOnly": PERMISSIONS["readOnly"]}
        return {"editable": editable,
                "model": selection(model, {k: v["displayName"] for k, v in models.items()}),
                "effort": selection(self.effort or config.get("defaultReasoningEffort"), efforts),
                "permission": selection(self.permission, permissions),
                "context_window": self.window, "can_resume": bool(thread.items)}

    def turn_options(self, commands):
        params = {}
        if self.model:
            params["model"] = self.model
        if self.effort:
            params["effort"] = self.effort
        require(commands or self.permission == "readOnly", "PERMISSION_DENIED", "电脑未开启命令权限。")
        params["sandboxPolicy"] = {"type": self.permission}
        params["approvalPolicy"] = "on-request"
        params["approvalsReviewer"] = "user"
        return params

    def token_usage(self, used, capacity):
        self.usage = {"input_tokens": used, "context_window_tokens": capacity, "estimated": False}
