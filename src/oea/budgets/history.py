"""Opt-in, incremental readers for native clients. Never retain conversation text."""

from contextlib import closing
from datetime import datetime
import io
import json
import os
from pathlib import Path
import sqlite3

import zstandard

from oea.budgets.metering import MODEL, fingerprint, sample
from oea.budgets.measurement import count

TOOLS = ("codex", "claude-code", "antigravity", "deepseek-harness", "hermes")
MAX_LINE = 8 << 20


def timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value).timestamp()
        except (ValueError, OSError, OverflowError):
            return
    if type(value) in (int, float) and 0 < value < 10**14:
        return int(value * 1000 if value < 10**11 else value)


def codex(item, state, stamp):
    payload = item.get("payload") or {}
    kind = item.get("type")
    if kind == "session_meta":
        state["id"] = payload.get("id")
        state["fork"] = bool(payload.get("forked_from_id"))
    if kind == "turn_context":
        model = payload.get("model")
        state["model"] = model if isinstance(model, str) and MODEL.fullmatch(model) else ""
    if kind in ("token_usage_record", "event_msg") and (
            kind == "token_usage_record" or payload.get("type") == "token_usage_record"):
        thread = payload.get("thread_id") or state.get("id")
        if not payload.get("response_id"):
            return None, None
        state["responses"] = True
        return sample("codex", thread, [thread, payload["response_id"]], stamp, payload.get("model"),
                      state.get("billing"), payload.get("usage"), basis="response"), None
    if kind != "event_msg" or payload.get("type") != "token_count":
        return None, None
    quota = payload.get("rate_limits") or {}
    windows = {k: dict(usedPercent=v.get("used_percent"), windowDurationMins=v.get("window_minutes"),
                       resetsAt=v.get("resets_at")) for k, v in quota.items()
               if k in ("primary", "secondary") and isinstance(v, dict)}
    if quota.get("plan_type"):
        state["billing"] = "subscription"
    info = payload.get("info") or {}
    total = count((info.get("total_token_usage") or {}).get("total_tokens"))
    thread = state.get("id")
    if not thread or state.get("responses") or state.get("fork") or not total or total <= state.get("total", 0):
        return None, windows
    state["total"] = total
    return sample("codex", thread, [thread, total], stamp, state.get("model"), state.get("billing"),
                  info.get("last_token_usage"), basis="counter"), windows


def parse(provider, item, state, stamp):
    if provider == "codex":
        return codex(item, state, stamp)
    if provider == "claude-code" and item.get("type") == "assistant":
        msg = item.get("message") or {}
        return sample(provider, item.get("sessionId"), msg.get("id"), stamp, msg.get("model"),
                      item.get("billing"), msg.get("usage")), None
    if provider == "deepseek-harness":
        data = item.get("data") or {}
        if item.get("type") in ("session/start", "session/header", "header"):
            state["id"] = data.get("sessionId") or data.get("id") or state["id"]
            state["fork"] = data.get("fork") is not None or bool(data.get("parentSessionId"))
        if item.get("type") == "assistant/message" and count(item.get("seq")) is not None:
            raw = data.get("usage") or {}
            source = (data.get("message") or {}).get("source") or {}
            model = data.get("model") or source.get("model") or source.get("modelId")
            if isinstance(model, dict):
                model = model.get("id")
            key = data.get("requestId") or source.get("responseId")
            if not key and state.get("fork"):
                return None, None
            read, write = raw.get("cacheReadTokens", 0), raw.get("cacheWriteTokens", 0)
            usage = dict(input_tokens=raw["inputTokens"] + read + write, output_tokens=raw["outputTokens"],
                         cached_input_tokens=read, cache_write_tokens=write)
            return sample(provider, state["id"], key or [state["id"], item["seq"]], stamp, model, "api", usage), None
    return None, None


def hermes(path, since):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        schema = list(db.execute("PRAGMA table_info(session_model_usage)"))
        fields = {r[1] for r in schema}
        keys = [r[1] for r in schema if r[5]] or ["session_id", "model", "billing_provider", "task"]
        if not fields:
            raise ValueError("Unsupported history version")
        cols = [k for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
                            "estimated_cost_usd", "actual_cost_usd", "billing_provider", "task", "billing_base_url") if k in fields]
        query = """SELECT s.started_at,u.model,u.session_id,{} FROM session_model_usage u
                   JOIN sessions s ON s.id=u.session_id WHERE s.started_at>=?""".format(",".join("u."+k for k in cols))
        for row in db.execute(query, (since / 1000,)):
            data = dict(row)
            actual = data.get("actual_cost_usd")
            data["cached_input_tokens"] = data.get("cache_read_tokens")
            stamp = timestamp(row["started_at"])
            if stamp:
                yield sample("hermes", row["session_id"], [data.get(k) for k in keys],
                             stamp, row["model"], "api" if actual is not None else "unknown", data,
                             amount=actual if actual is not None else data.get("estimated_cost_usd"), actual=actual is not None)


def sources(provider):
    def root(variable, fallback):
        return Path(os.environ.get(variable) or Path.home()/fallback).expanduser()
    if provider == "hermes":
        yield root("HERMES_HOME", ".hermes")/"state.db"
        return
    if provider == "codex":
        base = root("CODEX_HOME", ".codex")
        folders = [base/"sessions", base/"archived_sessions"]
    elif provider == "claude-code":
        folders = [root("CLAUDE_CONFIG_DIR", ".claude")/"projects"]
    else:
        folders = [root("DSH_HOME", ".dsh")/"sessions"]
    for base in folders:
        if not base.is_dir() or not base.is_absolute():
            continue
        for folder, dirs, names in base.walk():
            dirs[:] = [d for d in dirs if not (folder/d).is_junction()]
            for name in names:
                if name.endswith((".jsonl", ".jsonl.zst", ".jsonl.zstd")):
                    path = folder/name
                    if not path.is_symlink() and path.is_file():
                        yield path


def scan(provider, cursors, since):
    """Yield bounded batches; commits include the offset of the last complete line."""
    if provider == "antigravity":
        yield None, None, [], None, "live_only"
        return
    seen = False
    for path in sources(provider):
        try:
            stat = path.stat()
            if not path.is_absolute() or path.is_symlink() or not path.is_file():
                continue
            seen = True
            if stat.st_mtime * 1000 < since and provider != "hermes":
                continue
            source = fingerprint(str(path))
            state = cursors.get(source, {})
            if provider == "hermes":
                values = list(hermes(path, since))
                yield source, {}, values, None, None
                continue
            tag = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
            if state.get("tag") == tag:
                continue
            packed = path.suffix != ".jsonl"
            old = state.get("tag", [-1, 0])
            if packed or tag[0] != old[0] or stat.st_size <= old[1]:
                state = {"id": path.name.split(".jsonl")[0], "offset": 0}
            batch, latest, error = [], None, None
            with path.open("rb") as stream:
                if packed:
                    reader = io.BufferedReader(zstandard.ZstdDecompressor().stream_reader(stream))
                else:
                    reader = stream
                    reader.seek(state.get("offset", 0))
                while line := reader.readline(MAX_LINE):
                    if not line.endswith(b"\n"):
                        if len(line) < MAX_LINE:
                            break
                        while line and not line.endswith(b"\n"):
                            line = reader.readline(MAX_LINE)
                        error = "partial"
                        continue
                    if not packed:
                        state["offset"] = reader.tell()
                    try:
                        item = json.loads(line)
                        stamp = timestamp(item.get("timestamp", item.get("time")))
                        value, windows = parse(provider, item, state, stamp)
                        if windows and stamp and (not latest or latest[0] < stamp):
                            latest = stamp, windows
                            if state.get("billing") == "subscription":
                                batch = [(*v[:5], "subscription", *v[6:]) if v[5] == "unknown" else v for v in batch]
                        if value and stamp and stamp >= since:
                            batch.append(value)
                        if len(batch) >= 500:
                            yield source, None, batch, latest, error
                            batch, latest = [], None
                    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
                        error = "partial"
            state["tag"] = tag
            yield source, state, batch, latest, error
        except (OSError, sqlite3.Error, ValueError, zstandard.ZstdError):
            yield None, None, [], None, "unavailable"
    if not seen:
        yield None, None, [], None, "no_history"
