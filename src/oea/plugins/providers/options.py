"""Project a provider's own session choices onto the paired mobile composer."""

from pathlib import Path

from oea.contracts.errors import RuntimeFault, require


PERMISSIONS = {"readOnly": "只读", "workspaceWrite": "工作区写入", "dangerFullAccess": "完全访问"}
APPROVALS = {"user": "手动审批", "untrusted": "仅信任安全命令", "auto_review": "自动审核",
             "never": "不请求审批（超出沙箱范围将失败）"}
ACP_MODES = {"default": "逐次确认", "plan": "计划", "accept-edits": "允许编辑", "auto": "自动"}
ACP_OPTIONS = {"model": "model", "thought_level": "effort",
               "reasoning_effort": "effort", "mode": "permission", "context_window": "window"}


def selection(value, choices):
    return {"value": value, "choices": [{"id": key, "name": name} for key, name in choices.items()]}


def acp_options(result, commands):
    options = {}
    for config in result.get("configOptions") or []:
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
    modes = result.get("modes")
    if modes and "permission" not in options:
        choices = {m["id"]: ACP_MODES[m["id"]] for m in modes.get("availableModes", [])
                   if m["id"] in ACP_MODES and (commands or m["id"] in ("plan", "default"))}
        options["permission"] = (None, selection(modes["currentModeId"], choices))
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


async def codex_skills(rpc, directory):
    """Resolve enabled skills at the provider. The phone never supplies a file path."""
    try:
        response = await rpc.request("skills/list", {"cwds": [str(directory)]})
    except RuntimeFault as fault:
        if fault.code == "PROVIDER_UNSUPPORTED":
            return {}
        raise
    skills = {}
    for entry in response["data"]:
        if Path(entry["cwd"]) == directory:
            for skill in entry["skills"]:
                if skill["enabled"]:
                    skills.setdefault("$" + skill["name"], skill)
    return skills


class Controls:
    def __init__(self):
        self.model = self.effort = self.window = None
        self.permission = "readOnly"
        self.approval = "user"
        self.commands = []
        self.notice = ""
        self.options = {}
        self.usage = {}

    def codex_defaults(self, response):
        self.model = response.get("model")
        self.effort = response.get("reasoningEffort")

    def view(self, client, thread):
        editable = not thread.read_only
        if client.chunked_messages:
            return {"editable": editable, "commands": self.commands, "notice": self.notice,
                    **{k: v for k, (_, v) in self.options.items()}}
        models = client.catalog
        model = self.model or next((key for key, row in models.items() if row["isDefault"]), None)
        config = models.get(model, {})
        efforts = {e["reasoningEffort"]: e["reasoningEffort"] for e in config.get("supportedReasoningEfforts", [])}
        permissions = PERMISSIONS if client.commands else {"readOnly": PERMISSIONS["readOnly"]}
        approvals = APPROVALS if client.commands else {k: APPROVALS[k] for k in ("user", "untrusted")}
        return {"editable": editable,
                "model": selection(model, {k: v["displayName"] for k, v in models.items()}),
                "effort": selection(self.effort or config.get("defaultReasoningEffort"), efforts),
                "permission": selection(self.permission, permissions),
                "approval": selection(self.approval, approvals),
                "commands": [{"id": name, "name": (skill.get("shortDescription") or skill["description"])[:256]}
                             for name, skill in client.skills.items()],
                "context_window": self.window, "can_resume": bool(thread.items)}

    def turn_options(self, commands):
        params = {}
        if self.model:
            params["model"] = self.model
        if self.effort:
            params["effort"] = self.effort
        require(commands or self.permission == "readOnly", "PERMISSION_DENIED", "电脑未开启命令权限。")
        params["sandboxPolicy"] = {"type": self.permission}
        require(commands or self.approval in ("user", "untrusted"), "PERMISSION_DENIED", "电脑未开启命令权限。")
        params["approvalPolicy"] = self.approval if self.approval in ("untrusted", "never") else "on-request"
        params["approvalsReviewer"] = "auto_review" if self.approval == "auto_review" else "user"
        params["summary"] = "auto"
        return params

    def token_usage(self, used, capacity):
        self.usage = {"input_tokens": used, "context_window_tokens": capacity, "estimated": False}
