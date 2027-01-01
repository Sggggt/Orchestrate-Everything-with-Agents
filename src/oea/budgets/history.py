"""Opt-in, incremental readers for native clients. Never retain conversation text."""

from contextlib import closing
from datetime import datetime
import io
import json
import os
from pathlib import Path
import sqlite3

import zstandard

from oea.budgets.metering import MODEL, account_key, billing_type, claude_billing, fingerprint, limit_id, number, sample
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


def codex_identity(data, state):
    account = account_key("codex", data)
    if account and account != state.get("account"):
        state.update(account=account, billing="unknown")
    mode = data.get("billing") or data.get("billing_mode") or data.get("auth_mode") or data.get("authMode")
    if mode:
        billing = billing_type(mode)
        if billing != state.get("billing") and not account:
            state.pop("account", None)
        state["billing"] = billing
        return billing
    elif data.get("plan_type") not in (None, "", "unknown"):
        state["billing"] = "subscription"


def codex(item, state, stamp):
    kind = item.get("type")
    payload = item.get("payload") or (item if kind == "token_usage_record" else {})
    mode = None
    if kind == "session_meta":
        state["id"] = payload.get("id")
        state["fork"] = bool(payload.get("forked_from_id"))
        state.pop("account", None)
        state.pop("billing", None)
        state.pop("total", None)
    if (kind in ("session_meta", "turn_context", "token_usage_record")
            or payload.get("type") in ("token_count", "token_usage_record")):
        mode = codex_identity(payload, state)
    if kind == "turn_context":
        model = payload.get("model")
        state["model"] = model if isinstance(model, str) and MODEL.fullmatch(model) else ""
    if kind in ("token_usage_record", "event_msg") and (
            kind == "token_usage_record" or payload.get("type") == "token_usage_record"):
        thread = payload.get("thread_id") or state.get("id")
        if not isinstance(payload.get("response_id"), str) or not payload["response_id"]:
            return None, None
        # An exact cumulative endpoint links a response to the last-token
        # interval reported by App Server or token_count. A later response
        # alone provides no evidence about earlier intervals.
        cumulative = payload.get("thread_token_usage") or payload.get("total_token_usage") or {}
        total = count(cumulative.get("total_tokens"))
        return sample("codex", thread, [thread, payload["response_id"]], stamp, payload.get("model") or state.get("model"),
                      state.get("billing"), payload.get("usage"), basis="response",
                      covered=fingerprint("codex", [thread, total]) if total else None), None
    if kind != "event_msg" or payload.get("type") != "token_count":
        return None, None
    # A stale plan on a quota snapshot cannot reclassify an explicit API call.
    quota = {} if mode == "api" else payload.get("rate_limits") or {}
    windows = {k: dict(usedPercent=v.get("used_percent"), windowDurationMins=v.get("window_minutes"),
                       resetsAt=v.get("resets_at")) for k, v in quota.items()
               if k in ("primary", "secondary") and isinstance(v, dict)}
    codex_identity(quota, state)
    if windows:
        windows["limitId"] = quota.get("limit_id", quota.get("limitId"))
        if state.get("billing") == "api":
            windows = {}
    info = payload.get("info") or {}
    total = count((info.get("total_token_usage") or {}).get("total_tokens"))
    thread = state.get("id")
    if not thread or state.get("fork") or not total or total <= state.get("total", 0):
        return None, windows
    state["total"] = total
    response = payload.get("response_id") or info.get("response_id")
    if isinstance(response, str) and response:
        return sample("codex", thread, [thread, response], stamp, state.get("model"), state.get("billing"),
                      info.get("last_token_usage"), basis="response", covered=fingerprint("codex", [thread, total])), windows
    return sample("codex", thread, [thread, total], stamp, state.get("model"), state.get("billing"),
                  info.get("last_token_usage"), basis="counter"), windows


def parse(provider, item, state, stamp):
    if provider == "codex":
        return codex(item, state, stamp)
    if provider == "claude-code" and item.get("type") == "assistant":
        msg = item.get("message") or {}
        return sample(provider, item.get("sessionId"), msg.get("id"), stamp, msg.get("model"),
                      claude_billing(item), msg.get("usage")), None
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


def hermes_cost(data):
    status = str(data.get("cost_status") or "").casefold()
    source = str(data.get("cost_source") or "").casefold()
    billing = billing_type(data.get("billing_mode"))
    actual = number(data.get("actual_cost_usd"))
    estimate = number(data.get("estimated_cost_usd"))
    if status == "included":
        billing = "subscription"
    # Both amounts default to 0 in Hermes. Only positive charges or
    # explicit settlement evidence establish an actual amount.
    settled = status in ("actual", "billed", "charged", "free", "reported") or (
        not status and source in ("provider_reported", "invoice", "actual"))
    if actual is not None and (actual > 0 or settled):
        return ("api" if billing == "unknown" else billing), actual, True
    if estimate or status in ("estimate", "estimated"):
        return billing, estimate, False
    return billing, None, False


def hermes_increment(value, calls, previous, snapshots):
    """Split only monotonic, comparable observations of the same native row."""
    provider, key, thread, stamp, model, billing, incoming, outgoing, read, write, amount, currency, kind, _, _ = value
    counts = [incoming, outgoing, read, write, amount]
    before = previous.get(key)
    snapshots[key] = [calls, stamp, billing, kind, counts]
    if before == snapshots[key]:
        return None
    if not before:
        return value
    prior_calls, prior_stamp, prior_billing, prior_kind, prior_counts = before
    if calls <= prior_calls or stamp <= prior_stamp or billing != prior_billing or kind != prior_kind:
        return value
    differences = []
    for old, new in zip(prior_counts, counts):
        if old is None and new is None:
            differences.append(None)
        elif old is None or new is None or old > new:
            return value
        else:
            differences.append(new - old)
    basis = "call" if calls == prior_calls + 1 else "aggregate"
    return (provider, f"{key}:{calls}", thread, stamp, model, billing, *differences, currency, kind, basis, None)


def hermes(path, since, previous=None, snapshots=None):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        schema = list(db.execute("PRAGMA table_info(session_model_usage)"))
        fields = {r[1] for r in schema}
        if not fields:
            raise ValueError("Unsupported history version")
        identity = ("session_id", "model", "billing_provider", "billing_base_url", "billing_mode", "task")
        keys = [r[1] for r in sorted(schema, key=lambda r: r[5]) if r[5]] or list(identity)
        old_keys = [r[1] for r in schema if r[5]] or ["session_id", "model", "billing_provider", "task"]
        old_fields = {"session_id", "model", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
                      "estimated_cost_usd", "actual_cost_usd", "billing_provider", "task", "billing_base_url"}
        cols = (old_fields | set(keys) | {"billing_mode", "cost_status", "cost_source", "api_call_count",
                                         "first_seen", "last_seen", "called_at"}) & fields
        select = ['u."' + name.replace('"', '""') + '"' for name in sorted(cols)]
        dates = ["u." + name for name in ("called_at", "last_seen", "first_seen") if name in fields]
        if any(r[1] == "ended_at" for r in db.execute("PRAGMA table_info(sessions)")):
            dates.append("s.ended_at")
        dates.append("s.started_at")
        latest = "coalesce(" + ",".join(dates) + ")" if len(dates) > 1 else dates[0]
        query = f"""SELECT {latest} usage_time,{','.join(select)} FROM session_model_usage u
                    JOIN sessions s ON s.id=u.session_id WHERE {latest}>=?"""
        for row in db.execute(query, (since / 1000,)):
            data = dict(row)
            billing, amount, actual = hermes_cost(data)
            data["cached_input_tokens"] = data.get("cache_read_tokens")
            stamp = timestamp(row["usage_time"])
            if stamp and stamp >= since:
                exact = data.get("called_at") or (
                    (data.get("first_seen") or data.get("last_seen")) and (
                        data.get("api_call_count") == 1 or data.get("first_seen") == data.get("last_seen")))
                legacy = [data.get(k) if k in old_fields else None for k in old_keys]
                record = [data.get(k) for k in keys]
                value = sample("hermes", row["session_id"], record, stamp, row["model"], billing, data,
                               amount=amount, actual=actual, basis="call" if exact else "aggregate",
                               covered=fingerprint("hermes", legacy) if legacy != record else None)
                calls = count(data.get("api_call_count"))
                if value and calls and data.get("last_seen") and snapshots is not None:
                    value = hermes_increment(value, calls, previous, snapshots)
                if value:
                    yield value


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
            tag = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
            if provider == "hermes":
                wal = path.with_name(path.name + "-wal")
                try:
                    log = wal.stat()
                    tag.extend([log.st_ino, log.st_size, log.st_mtime_ns])
                except FileNotFoundError:
                    pass
                if state.get("tag") == tag:
                    continue
                snapshots = {}
                values = list(hermes(path, since, state.get("snapshots", {}), snapshots))
                yield source, {"tag": tag, "snapshots": snapshots}, values, None, None
                continue
            # Revisit pre-fix files once, including records skipped after a
            # response, even if their byte offset has not changed.
            if provider == "codex" and not state.get("intervals"):
                state = {}
            if state.get("tag") == tag:
                continue
            packed = path.suffix != ".jsonl"
            old = state.get("tag", [-1, 0])
            if packed or tag[0] != old[0] or stat.st_size <= old[1]:
                state = {"id": path.name.split(".jsonl")[0], "offset": 0}
            batch, latest, error = [], {}, None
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
                        if windows and stamp:
                            account = state.get("account", "")
                            key = account, limit_id(provider, windows)
                            if key not in latest or latest[key][0] <= stamp:
                                latest[key] = stamp, windows
                        if value and stamp and stamp >= since:
                            batch.append(value)
                        if len(batch) >= 500:
                            yield source, None, batch, latest, error
                            batch, latest = [], {}
                    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
                        error = "partial"
            state["tag"] = tag
            if provider == "codex":
                state["intervals"] = True
            yield source, state, batch, latest, error
        except (OSError, sqlite3.Error, ValueError, zstandard.ZstdError):
            yield None, None, [], None, "unavailable"
    if not seen:
        yield None, None, [], None, "no_history"
