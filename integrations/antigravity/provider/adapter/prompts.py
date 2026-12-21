from oea.plugins.providers.prompts import Prompt


def permission(request, method, params, changes, commands):
    if method == "session/request_permission":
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
