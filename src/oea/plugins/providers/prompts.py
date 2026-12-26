"""One active client request owns its response choices and form fields."""

import math
from dataclasses import dataclass, field

from oea.contracts.errors import require


@dataclass
class Prompt:
    request: str | int
    prompt: str
    yes: dict
    no: dict
    session: dict | None = None
    questions: list = field(default_factory=list)
    properties: dict = field(default_factory=dict)
    business_input: bool = False

    def view(self, token):
        return {"id": token, "prompt": self.prompt, "questions": self.questions,
                "session": self.session is not None, **({"business_input": True} if self.business_input else {})}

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
