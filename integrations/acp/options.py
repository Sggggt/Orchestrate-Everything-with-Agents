"""Expose only the choices the peer actually returned."""
from oea.plugins.providers.options import BaseControls, selection

FIELDS = {"model": "model", "reasoning_effort": "effort", "thought_level": "effort",
          "edit_approval_policy": "permission"}
EDITS = {"ask": "每次确认", "workspace_session": "允许工作区编辑", "session": "允许本会话编辑"}


def acp_options(result, commands):
    available = {}
    for row in result.get("configOptions") or ():
        key = FIELDS.get(row["id"])
        if not key or row["type"] != "select":
            continue
        choices = {}
        for group in row["options"]:
            for item in group.get("options", [group]):
                value = item["value"]
                if key == "permission":
                    if value not in EDITS or not commands and value != "ask":
                        continue
                    choices[value] = EDITS[value]
                elif isinstance(value, str) and len(value) <= 256:
                    choices[value] = item["name"]
        if choices:
            available[key] = (row["id"], selection(row["currentValue"], choices,
                elevated=("session", "workspace_session") if key == "permission" else ()))
    return available


class Controls(BaseControls):
    def __init__(self):
        super().__init__()
        self.commands = []
        self.options = {}

    def view(self, client, thread):
        return {"editable": client.commands and thread.loaded and not thread.running,
                "commands": self.commands, "notice": "" if client.commands else "电脑未授权命令执行，仅可读取历史。",
                **{key: setting for key, (_, setting) in self.options.items()}}
