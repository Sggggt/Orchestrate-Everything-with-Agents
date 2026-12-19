from oea.plugins.providers.options import BaseControls, selection


ACP_MODES = {"default": "逐次确认", "plan": "计划", "accept-edits": "允许编辑", "auto": "自动"}
ACP_OPTIONS = {"model": "model", "thought_level": "effort",
               "reasoning_effort": "effort", "mode": "permission", "context_window": "window"}


DESCRIPTIONS = {
    "default": "遵循电脑端的权限设置。",
    "plan": "先规划，再执行。",
    "auto": "自动允许编辑和常规命令。",
    "accept-edits": "自动允许工作区文件编辑。",
}


def permissions(current, choices):
    return selection(current, choices, DESCRIPTIONS, ("auto", "accept-edits"))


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
        project = permissions if key == "permission" else selection
        options[key] = (config["id"], project(config["currentValue"], choices))
    modes = result.get("modes")
    if modes and "permission" not in options:
        choices = {m["id"]: ACP_MODES[m["id"]] for m in modes.get("availableModes", [])
                   if m["id"] in ACP_MODES and (commands or m["id"] in ("plan", "default"))}
        options["permission"] = (None, permissions(modes["currentModeId"], choices))
    return options


class Controls(BaseControls):
    def __init__(self):
        super().__init__()
        self.commands = []
        self.notice = ""
        self.options = {}

    def view(self, client, thread):
        return {"editable": not thread.read_only, "commands": self.commands, "notice": self.notice,
                **{k: v for k, (_, v) in self.options.items()}}
