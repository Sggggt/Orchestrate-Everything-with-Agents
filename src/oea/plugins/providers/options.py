"""Shared option and usage projections for conversation plugins."""


def selection(value, choices, descriptions=None, elevated=()):
    items = []
    for key, name in choices.items():
        item = {"id": key, "name": name}
        if descriptions and key in descriptions:
            item["description"] = descriptions[key]
        if key in elevated:
            item["elevated"] = True
        items.append(item)
    return {"value": value, "choices": items}


class BaseControls:
    def __init__(self):
        self.usage = {}

    def token_usage(self, used, capacity):
        self.usage = {"input_tokens": used, "context_window_tokens": capacity, "estimated": False}
