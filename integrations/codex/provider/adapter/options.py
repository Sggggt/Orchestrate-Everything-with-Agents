from pathlib import Path

from oea.contracts.errors import RuntimeFault, require
from oea.plugins.providers.options import BaseControls, selection


PERMISSIONS = {"readOnly": "只读", "workspaceWrite": "工作区写入", "dangerFullAccess": "完全访问"}
APPROVALS = {"user": "手动审批", "untrusted": "仅信任安全命令", "auto_review": "自动审核",
             "never": "不请求命令审批（超出沙箱范围将失败）"}
DESCRIPTIONS = {
    "readOnly": "只读沙箱，命令审批方式单独设置。",
    "workspaceWrite": "允许修改项目中的文件，MCP 工具按客户端规则确认。",
    "dangerFullAccess": "可读写项目外文件并访问网络。普通 MCP 工具调用自动允许，登录和填表仍需确认。",
}


async def codex_models(rpc, *, provider=None):
    catalog = {}
    cursor = None
    while True:
        params = {"limit": 100, "cursor": cursor}
        if provider is not None:
            params["modelProvider"] = provider
        page = await rpc.request("model/list", params)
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


class Controls(BaseControls):
    def __init__(self):
        self.model = self.effort = self.window = None
        self.permission = "readOnly"
        self.approval = "user"
        super().__init__()

    def codex_defaults(self, response):
        self.model = response.get("model")
        self.effort = response.get("reasoningEffort")

    def view(self, client, thread):
        editable = not thread.read_only
        models = client.catalog
        model = self.model or next((key for key, row in models.items() if row["isDefault"]), None)
        config = models.get(model, {})
        efforts = {e["reasoningEffort"]: e["reasoningEffort"] for e in config.get("supportedReasoningEfforts", [])}
        descriptions = {e["reasoningEffort"]: e.get("description", "") for e in config.get("supportedReasoningEfforts", [])}
        permissions = PERMISSIONS if client.commands else {"readOnly": PERMISSIONS["readOnly"]}
        approvals = APPROVALS if client.commands else {k: APPROVALS[k] for k in ("user", "untrusted")}
        return {"editable": editable,
                "notice": ("完全访问下自动允许普通 MCP 工具调用。表单、登录及其他确认仍需手动处理。"
                           if self.permission == "dangerFullAccess" and client.commands else ""),
                "model": selection(model, {k: v["displayName"] for k, v in models.items()}),
                "effort": selection(self.effort or config.get("defaultReasoningEffort"), efforts, descriptions),
                "permission": selection(self.permission, permissions, DESCRIPTIONS, ("dangerFullAccess",)),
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
