"""Read-only cost presentation. None here is unknown, never a free request."""

from decimal import Decimal, ROUND_HALF_UP
import hashlib
import math
import re

from oea.budgets.measurement import count
from oea.storage.persistence import encode, now_ms, one


# Standard USD rates per million tokens: input, output, cache read, five-minute write.
# Exact model identifiers and sources are documented in docs/budgets/README.md.
PRICES = {
    "deepseek-flash": (.30, 1.2, .006, None),
    "deepseek-v4-flash": (.30, 1.2, .006, None),
    "deepseek-v4-pro": (1.32, 3.96, .044, None),
    "gpt-5.5": (5, 30, .50, None),
    "gpt-5.4": (2.5, 15, .25, None),
    "gpt-5.4-mini": (.75, 4.5, .075, None),
    "gpt-5.3-codex": (1.75, 14, .175, None),
    "gpt-5.2": (1.75, 14, .175, None),
    "gpt-5.1-codex": (1.25, 10, .125, None),
    **{f"claude-opus-{v}": (5, 25, .5, 6.25) for v in ("4-5", "4-6", "4-7", "4-8")},
    **{f"claude-sonnet-{v}": (3, 15, .30, 3.75) for v in ("4", "4-5", "4-6")},
    "claude-haiku-4-5": (1, 5, .1, 1.25),
}
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9./:_+-]{0,119}")
RATE_FIELDS = ("input", "output", "read", "write")


def fingerprint(*parts):
    return hashlib.sha256(encode(parts).encode()).hexdigest()


def account_key(provider, data):
    """Only portable account identifiers can link quota observations across devices."""
    response = data
    if isinstance(data.get("account"), dict):
        data = data["account"]
    for field in ("accountId", "account_id", "email"):
        value = data.get(field)
        if isinstance(value, str) and value.strip():
            key = value.strip()
            if field == "email":
                # Match the original Codex adapter's pseudonym.
                return hashlib.sha256(f"{provider}:{key.casefold()}".encode()).hexdigest()
            return fingerprint(provider, "account", key)
    if provider == "codex":
        # Email-less ChatGPT accounts may only have a user ID on account/read.
        # A workspace ID on its own identifies neither a user nor their limits.
        for source in (response, data):
            user = source.get("userId") or source.get("user_id")
            if isinstance(user, str) and user.strip():
                return fingerprint(provider, "user", user.strip())
    return ""


def billing_type(value):
    if not isinstance(value, str):
        return "unknown"
    key = value.strip().casefold().replace("-", "_")
    if key in ("api", "api_key", "apikey", "pay_as_you_go", "official_models_api", "official_docs_snapshot"):
        return "api"
    if key in ("subscription", "subscription_included", "chatgpt", "chatgptauthtokens", "chatgpt_auth_tokens", "claudeai"):
        return "subscription"
    return "unknown"


def claude_billing(data):
    if data.get("apiKeySource") in ("user", "project", "org", "apiKeyHelper", "environment", "env"):
        return "api"
    if data.get("subscriptionType"):
        return "subscription"
    return billing_type(data.get("billing") or data.get("billing_mode") or data.get("authMode") or data.get("auth_mode"))


def number(value):
    if type(value) in (int, float) and 0 <= value <= 1e10 and math.isfinite(value):
        return value


def price(model, custom):
    if model in custom:
        return custom[model]
    base = re.sub(r"-(?:20\d{2}-?\d{2}-?\d{2})$", "", model)
    if base in PRICES:
        return dict(currency="USD", **dict(zip(RATE_FIELDS, PRICES[base])))


def cost(row, prices, billing=None):
    model = row["model"]
    # A billed amount (including a waived charge) is not a subscription's API equivalent.
    equivalent = billing == "subscription" and row["amount_kind"] == "actual"
    if not equivalent and row["amount_micros"] is not None and (row["amount_kind"] in ("actual", "snapshot") or model not in prices):
        return row["amount_micros"], row["currency"], row["amount_kind"]
    rates = price(model, prices)
    incoming, outgoing, read, write = (row[k] for k in ("input_tokens", "output_tokens", "cache_read", "cache_write"))
    if rates and None not in (incoming, outgoing, read, write) and incoming >= read + write:
        amount = Decimal(0)
        for field, tokens in zip(RATE_FIELDS, (incoming - read - write, outgoing, read, write)):
            if tokens:
                if rates.get(field) is None:
                    return None, None, "unknown"
                amount += tokens * Decimal(str(rates[field]))
        return int(amount.to_integral_value(rounding=ROUND_HALF_UP)), rates["currency"], "custom" if model in prices else "catalog"
    return (None, None, "unknown") if equivalent else (
        row["amount_micros"], row["currency"], row["amount_kind"] or "unknown")


def windows(data):
    result = []
    for key, item in data.items():
        if not isinstance(item, dict):
            continue
        used = number(item.get("usedPercent"))
        duration = count(item.get("windowDurationMins"))
        reset = count(item.get("resetsAt"))
        if used is None or used > 100 or not duration or duration > 525600:
            continue
        result.append(dict(minutes=duration, remaining=round(100 - used, 2),
                           reset_at=reset * 1000 if reset and reset < 1e11 else None,
                           name=key if key not in ("primary", "secondary") and MODEL.fullmatch(key) else ""))
    return result[:24]


def limit_id(provider, data):
    """Codex's single-bucket view and the named codex bucket share a slot."""
    if provider != "codex":
        return ""
    key = data.get("limitId")
    if key in (None, "", "codex"):
        return ""
    if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,119}", key):
        return key


def limits(db, provider, account, data, timestamp, *, imported=False):
    values = windows(data) if isinstance(data, dict) else []
    if not values:
        return
    bucket = limit_id(provider, data)
    if bucket is None:
        return
    # Account fingerprints are hex. Suffix only secondary meters so existing
    # snapshots stay valid and a live reading supersedes just its own meter.
    slot = account or ("imported" if imported else "")
    if bucket:
        slot += ":" + bucket
    elif not account and imported:
        # Older imports used the same empty key as anonymous live readings.
        db.execute("DELETE FROM provider_limits WHERE provider=? AND account='' AND imported=1", (provider,))
    db.execute("""INSERT INTO provider_limits VALUES(?,?,?,?,?)
        ON CONFLICT(provider,account) DO UPDATE SET measured_at=excluded.measured_at,windows_json=excluded.windows_json,imported=excluded.imported
        WHERE excluded.imported<provider_limits.imported OR
              (excluded.imported=provider_limits.imported AND excluded.measured_at>=provider_limits.measured_at)""",
        (provider, slot, timestamp, encode(values), int(imported)))


def sample(provider, thread, record, timestamp, model, billing, usage, *, amount=None, actual=False,
           currency="USD", basis="step", covered=None):
    if not isinstance(thread, str) or not thread or not record or len(thread) > 512 or not isinstance(usage, dict):
        return
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        model = ""
    billing = billing_type(billing)
    amount = number(amount)
    if not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency):
        amount = None
    incoming = count(usage.get("input_tokens", usage.get("inputTokens")))
    outgoing = count(usage.get("output_tokens", usage.get("outputTokens")))
    if provider == "claude-code":
        read = count(usage.get("cache_read_input_tokens", usage.get("cacheReadInputTokens")))
        write = count(usage.get("cache_creation_input_tokens", usage.get("cacheCreationInputTokens")))
        if incoming is not None and read is not None and write is not None:
            incoming += read + write
    else:
        read = count(usage.get("cached_input_tokens", usage.get("cachedInputTokens", usage.get("prompt_cache_hit_tokens"))))
        write = count(usage.get("cache_write_tokens", usage.get("cache_write_input_tokens",
                      usage.get("cacheWriteInputTokens", 0))))
    if incoming is None and outgoing is None and amount is None:
        return
    if any(n is not None and n > 10**15 for n in (incoming, outgoing, read, write)):
        return
    return (provider, fingerprint(provider, record), thread, timestamp, model, billing, incoming, outgoing,
            read, write, round(amount * 1e6) if amount is not None else None,
            currency if amount is not None else None, ("actual" if actual else "estimate") if amount is not None else None,
            basis, covered)


def save(db, values, *, imported=False, conversation=None, origins=None):
    if not values:
        return
    provider, key, thread, stamp, *fields, basis, covered = values
    if imported:
        if origins is None:
            origins = {}
        if thread not in origins:
            origins[thread] = one(db, """SELECT
                (SELECT id FROM provider_conversations WHERE provider=? AND thread_id=? AND managed=1
                    GROUP BY thread_id HAVING count(*)=1) AS conversation_id""", (provider, thread))
        conversation = origins[thread]["conversation_id"]
    if imported and provider == "claude-code" and one(db,
            "SELECT 1 FROM usage_covered WHERE record_id=?", (key,)):
        return
    row = (provider, key, thread, conversation, stamp, *fields, int(imported), basis, now_ms())
    if imported and provider == "hermes":
        if covered:
            db.execute("""DELETE FROM provider_usage WHERE provider='hermes' AND imported=1
                          AND basis='step' AND record_id=?""", (covered,))
        # A corrected snapshot replaces the base and its recorded deltas.
        # Suffixes are native call counts under a fixed-length hashed key.
        if ":" not in key:
            db.execute("""DELETE FROM provider_usage WHERE provider='hermes' AND imported=1
                          AND record_id GLOB ?""", (key + ":*",))
        db.execute("INSERT OR REPLACE INTO provider_usage VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
        return
    db.execute("""INSERT INTO provider_usage VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(provider,record_id) DO UPDATE SET
          conversation_id=coalesce(provider_usage.conversation_id,excluded.conversation_id),
          imported=min(provider_usage.imported,excluded.imported),
          model=coalesce(nullif(excluded.model,''),provider_usage.model),
          billing=CASE WHEN excluded.imported=1 AND provider_usage.imported=0 AND provider_usage.billing!='unknown'
              THEN provider_usage.billing ELSE coalesce(nullif(excluded.billing,'unknown'),provider_usage.billing) END,
          input_tokens=coalesce(excluded.input_tokens,provider_usage.input_tokens),
          output_tokens=coalesce(excluded.output_tokens,provider_usage.output_tokens),
          cache_read=coalesce(excluded.cache_read,provider_usage.cache_read),
          cache_write=coalesce(excluded.cache_write,provider_usage.cache_write),
          amount_micros=coalesce(excluded.amount_micros,provider_usage.amount_micros),
          currency=coalesce(excluded.currency,provider_usage.currency),
          amount_kind=coalesce(excluded.amount_kind,provider_usage.amount_kind)""",
        row)
    if provider == "codex" and covered:
        db.execute("INSERT OR REPLACE INTO usage_covered VALUES(?,?,?)", (covered, provider, key))
        if fields[1] == "unknown":
            db.execute("""UPDATE provider_usage SET billing=coalesce(
                (SELECT billing FROM provider_usage WHERE provider='codex' AND record_id=?), billing)
                WHERE provider='codex' AND record_id=? AND billing='unknown'""", (covered, key))
    elif provider == "codex" and basis == "counter" and fields[1] != "unknown":
        db.execute("""UPDATE provider_usage SET billing=? WHERE provider='codex' AND record_id=(
            SELECT owner_record FROM usage_covered WHERE record_id=?) AND billing='unknown'""", (fields[1], key))


def capture(db, provider, packet, project, worker):
    """Accept only metric fields. Never persist raw adapter notifications or account names."""
    now = now_ms()
    if packet.get("limits"):
        identity = packet.get("account")
        account = identity if isinstance(identity, str) and re.fullmatch("[a-f0-9]{64}", identity) else ""
        limits(db, provider, account, packet["limits"], now)
    thread = packet.get("thread_id")
    if not isinstance(thread, str) or not thread or not packet.get("record"):
        return
    route = one(db, """SELECT c.id FROM provider_conversations c JOIN chat_threads t
        ON t.session_id=c.session_id AND t.provider=c.provider AND t.folder=c.folder AND t.thread_id=c.thread_id
        JOIN sessions s ON s.id=c.session_id WHERE s.project_id=? AND t.worker IS ? AND t.provider=? AND t.thread_id=?""",
        (project, worker, provider, thread))
    if not route and not one(db, """SELECT 1 FROM hosted_provider_projections WHERE owner_peer_id=?
            AND dir_token=? AND local_project_id IS NULL AND provider=? AND thread_id=? AND state='active'""",
            (project, worker, provider, thread)):
        return
    value = sample(provider, thread, packet["record"], now, packet.get("model"), packet.get("billing"),
                   packet.get("usage"), amount=packet.get("amount"), currency=packet.get("currency", "USD"),
                   basis="counter" if provider == "codex" else "step" if provider == "claude-code" else "session")
    if not value:
        return
    save(db, value, conversation=route["id"] if route else None)
    if provider == "claude-code":
        for message_id in packet.get("covered") or ():
            key = fingerprint(provider, message_id)
            if key != value[1]:
                db.execute("DELETE FROM provider_usage WHERE provider=? AND record_id=? AND imported=1",
                           (provider, key))
                db.execute("INSERT OR IGNORE INTO usage_covered VALUES(?,?,?)", (key, provider, value[1]))
