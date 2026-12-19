"""Display projections for native client item streams and recovered turns."""


# Bound each activity preview, so a command's output cannot crowd out all chat history.
PREVIEW = 16384
TRUNCATED = "\n…（仅显示部分输出）"


def clip(text):
    return text if len(text) <= PREVIEW else text[:PREVIEW - len(TRUNCATED)] + TRUNCATED


def joined(*parts):
    return "\n".join(part for part in parts if part)


def activity(key, kind, title, text="", state="running", when=None):
    return {"id": "activity:" + key, "role": "activity", "kind": kind,
            "title": title[:256], "text": clip(text), "state": state, "time": when, "sequence": 1}


def plan_text(entries):
    markers = {"pending": "○", "in_progress": "◉", "inProgress": "◉", "completed": "✓"}
    return joined(*(markers.get(e.get("status"), "•") + " " + (e.get("step") or e.get("content") or "")
                    for e in entries))
