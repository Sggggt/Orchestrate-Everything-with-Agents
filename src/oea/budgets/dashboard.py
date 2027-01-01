"""Shared usage views for the workbench, personal phones and authorized computers."""

import asyncio
import json
import time

from oea.budgets import history, metering
from oea.contracts.errors import RuntimeFault, require
from oea.peer.store import device
from oea.storage.persistence import encode, now_ms, one, rows


DAY = 86_400_000
REMOTE_REFRESH_SECONDS = 10
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read", "cache_write")


def period(now, days, offset):
    zone = offset * 60_000
    end = (now + zone) // DAY * DAY - zone + DAY
    return end - days * DAY, end


def preferences(db):
    return {r["name"]: json.loads(r["value_json"]) for r in rows(db, "SELECT * FROM usage_preferences")}


def summary_rows(records, prefs, start, step):
    groups = {}
    for row in records:
        model = row["model"] or ""
        provider = row["provider"]
        billing = row["billing"]
        legacy = provider == "hermes" and row["basis"] == "step" and row["imported"]
        if legacy and row["amount_kind"] == "actual" and row["amount_micros"] == 0:
            billing = "unknown"
            row = dict(row, amount_micros=None, currency=None, amount_kind=None)
        override = prefs.get("billing:" + provider, "auto")
        if override in ("force_api", "force_subscription"):
            billing = override.removeprefix("force_")
        elif billing == "unknown" and override != "auto":
            billing = override
        amount, currency, kind = metering.cost(row, prefs.get("prices", {}), billing)
        approximate = legacy or (provider == "hermes" and row["basis"] == "aggregate")
        bucket = -1 if approximate else (row["observed_at"] - start) // step if step else 0
        key = bucket, provider, model, billing, currency, kind, row["origin"]
        if key not in groups:
            groups[key] = dict(bucket=bucket, provider=provider, model=model, billing=billing,
                               currency=currency, kind=kind, origin=row["origin"], amount_micros=None, count=0)
        item = groups[key]
        if approximate:
            item["time_precision"] = "aggregate"
        item["count"] += 1
        if amount is not None:
            item["amount_micros"] = (item["amount_micros"] or 0) + amount
        for name in TOKEN_FIELDS:
            if row[name] is not None:
                item[name] = (item.get(name) or 0) + row[name]
            elif name in ("input_tokens", "output_tokens"):
                item["partial"] = True
    return list(groups.values())


def quota_rows(db, provider=None, account=None):
    result = []
    accounts = {}
    for row in rows(db, """SELECT * FROM provider_limits WHERE (? IS NULL OR provider=?)
                    ORDER BY instr(account, ':')>0,imported,measured_at DESC""", (provider, provider)):
        row["account"], _, bucket = row["account"].partition(":")
        if row["account"] == "imported":
            row["account"] = ""
        if account is not None and (row["account"] != account or bucket):
            continue
        row["windows"] = json.loads(row.pop("windows_json"))
        if bucket:
            for window in row["windows"]:
                window.update(limit_id=bucket, measured_at=row["measured_at"], imported=row["imported"])
        if row["account"]:
            key = row["provider"], row["account"]
            if key in accounts:
                accounts[key]["windows"].extend(row["windows"])
                continue
            accounts[key] = row
        result.append(row)
    return result


def provider_rows(db, start, end, project=None, conversation=None):
    filters, args = ["p.observed_at>=?", "p.observed_at<?"], [start, end]
    if project:
        filters.append("s.project_id=?")
        args.append(project)
    if conversation is not None:
        filters.append("p.conversation_id=?")
        args.append(conversation)
    filters.append("""NOT (p.basis='counter' AND EXISTS (
        SELECT 1 FROM usage_covered c JOIN provider_usage h ON h.provider=c.provider AND h.record_id=c.owner_record
        WHERE c.record_id=p.record_id AND h.thread_id=p.thread_id AND h.basis='response'
            AND (p.input_tokens IS NULL OR p.input_tokens=h.input_tokens)
            AND (p.output_tokens IS NULL OR p.output_tokens=h.output_tokens)))""")
    filters.append("""NOT (p.basis='session' AND EXISTS (
        SELECT 1 FROM provider_usage h WHERE h.provider=p.provider AND h.thread_id=p.thread_id
            AND h.basis IN ('step','call','aggregate')))""")
    return db.execute("""SELECT p.*,CASE WHEN p.conversation_id IS NULL AND p.imported=1 THEN 'external' ELSE 'conversation' END origin
            FROM provider_usage p LEFT JOIN provider_conversations c ON c.id=p.conversation_id
            LEFT JOIN sessions s ON s.id=c.session_id WHERE """ + " AND ".join(filters), args)


def ledger(db, start, end, project, instance=None):
    criteria = "r.instance_id=? AND i.project_id=?" if instance else "u.created_at>=? AND u.created_at<?"
    args = [instance, project] if instance else [start, end]
    if project and not instance:
        criteria += " AND i.project_id=?"
        args.append(project)
    return db.execute("""SELECT u.created_at observed_at, 'oea' provider, 'oea' origin, 'api' billing,
        coalesce(json_extract(a.input_json,'$.model.model'),
            json_extract(r.config_json,'$.model.model'),'') model,
        u.input_tokens, u.output_tokens, u.cached_input_tokens cache_read,
        json_extract(m.normalized_json,'$.cache_write') cache_write, m.cost_micros amount_micros,
        json_extract(m.price_json,'$.currency') currency,
        CASE WHEN m.cost_micros IS NOT NULL THEN 'snapshot' END amount_kind
        FROM usage u JOIN runs r ON r.id=u.run_id JOIN instances i ON i.id=r.instance_id
        JOIN sessions s ON s.id=i.session_id LEFT JOIN usage_measurements m ON m.usage_id=u.id
        LEFT JOIN actions a ON a.id=u.action_id
        WHERE u.kind='model' AND u.state='settled' AND s.source IN ('platform','workflow')
            AND """ + criteria, args)


class UsageCenter:
    def __init__(self, host):
        self.host, self.store = host, host.store
        self.updated, self.notices, self.cache = {}, {}, {}
        self.scans = {}
        self.remote_forced_at = -REMOTE_REFRESH_SECONDS
        host.registry.register("usage.summary", self.summary, read_only=True)
        host.registry.register("usage.settings", self.settings, read_only=True)
        host.registry.register("usage.configure", self.configure)

    async def capture(self, packet):
        await self.store.call(lambda db: metering.capture(db, packet["provider"], packet,
                              packet["project_id"], packet["worker"]), transaction=True)

    @staticmethod
    def instance(db, project_id, instance_id):
        items = summary_rows(ledger(db, None, None, project_id, instance_id), preferences(db), 0, 0)
        return {"items": items, "limits": []}

    def conversation(self, db, route, limited, account=None):
        prefs = preferences(db)
        records = provider_rows(db, 0, now_ms() + 1, conversation=route["conversation_id"])
        items = summary_rows(records, prefs, 0, 0)
        api = any(r["billing"] == "api" for r in items)
        # A session with no confirmed Codex identity cannot claim an old
        # anonymous reading (or the only known account on this computer).
        # Match the exact slot. Other meters may apply to another model or tool.
        provider = route["provider"]
        quotas = [] if limited or api or (provider == "codex" and not account) else quota_rows(db, provider, account)
        return {"items": items, "limits": quotas if len(quotas) == 1 else []}

    async def settings(self):
        def read(db):
            prefs = preferences(db)
            tools = [{"provider": p, "enabled": prefs.get("history:" + p, False),
                      "billing": prefs.get("billing:" + p, "auto"), "notice": self.notices.get(p)}
                     for p in history.TOOLS if p in self.host.providers.registry]
            peers = rows(db, """SELECT p.peer_id,p.display_name,u.peer_id IS NOT NULL shared
                FROM peers p LEFT JOIN usage_peers u USING(peer_id) WHERE p.kind='desktop' AND p.state='active'""")
            return {"tools": tools, "peers": peers, "prices": prefs.get("prices", {}),
                    "catalog": {m: metering.price(m, {}) for m in metering.PRICES}}
        return await self.store.call(read)

    async def configure(self, provider: str | None = None, enabled: bool | None = None,
                        peer_id: str | None = None, shared: bool | None = None,
                        model: str | None = None, rates: dict | None = None, billing: str | None = None):
        """Change one device grant, one tool's local history settings or one display price."""
        require(sum(x is not None for x in (provider, peer_id, model)) == 1, "INVALID_REQUEST", "Choose one setting")
        def write(db):
            def pref(name, value):
                db.execute("INSERT OR REPLACE INTO usage_preferences VALUES(?,?)", (name, encode(value)))
            if peer_id is not None:
                require(shared is not None and device(db, peer_id)["kind"] == "desktop",
                        "INVALID_REQUEST", "Choose a connected computer")
                if shared:
                    db.execute("INSERT OR IGNORE INTO usage_peers VALUES(?)", (peer_id,))
                else:
                    db.execute("DELETE FROM usage_peers WHERE peer_id=?", (peer_id,))
            elif provider is not None:
                require(provider in history.TOOLS and provider in self.host.providers.registry
                        and (enabled is not None or billing is not None), "INVALID_REQUEST", "Choose an enabled provider")
                if billing is not None:
                    require(billing in ("auto", "api", "subscription", "force_api", "force_subscription"),
                            "INVALID_REQUEST", "Unknown billing type")
                    pref("billing:" + provider, billing)
                if enabled is not None:
                    pref("history:" + provider, enabled)
                    if not enabled:
                        db.execute("DELETE FROM provider_usage WHERE provider=? AND imported=1", (provider,))
                        db.execute("DELETE FROM provider_limits WHERE provider=? AND imported=1", (provider,))
                        db.execute("DELETE FROM usage_files WHERE provider=?", (provider,))
            else:
                require(metering.MODEL.fullmatch(model), "INVALID_REQUEST", "Use the exact model name")
                prices = preferences(db).get("prices", {})
                if rates is None:
                    prices.pop(model, None)
                else:
                    currency = rates.get("currency", "USD")
                    require(isinstance(currency, str) and len(currency) == 3 and currency.isascii()
                            and currency.isalpha() and not rates.keys() - {"currency", *metering.RATE_FIELDS}
                            and all(metering.number(rates.get(k)) is not None for k in ("input", "output"))
                            and all(metering.number(rates[k]) is not None for k in metering.RATE_FIELDS if k in rates),
                            "INVALID_REQUEST", "Invalid model prices")
                    prices[model] = dict(rates, currency=currency.upper())
                pref("prices", prices)
        await self.store.call(write, transaction=True)
        if provider:
            self.updated.pop(provider, None)
            self.notices.pop(provider, None)
        if peer_id:
            await self.host.peers.publish()
        return await self.settings()

    async def refresh(self, provider, force):
        if provider in self.scans:
            return await asyncio.shield(self.scans[provider])
        if not force and time.monotonic() - self.updated.get(provider, -100) < 60:
            return
        async def read():
            cursors = await self.store.call(lambda db: {r["source"]: json.loads(r["cursor_json"]) for r in
                rows(db, "SELECT * FROM usage_files WHERE provider=?", (provider,))})
            stream = history.scan(provider, cursors, now_ms() - 91 * DAY)
            self.notices.pop(provider, None)
            while batch := await asyncio.to_thread(next, stream, None):
                source, state, values, latest, error = batch
                def save(db):
                    if not preferences(db).get("history:" + provider) or provider not in self.host.providers.registry:
                        return False
                    origins = {}
                    for value in values:
                        metering.save(db, value, imported=True, origins=origins)
                    for (account, _), (stamp, windows) in (latest or {}).items():
                        metering.limits(db, provider, account, windows, stamp, imported=True)
                    if state is not None:
                        db.execute("INSERT OR REPLACE INTO usage_files VALUES(?,?,?)", (provider, source, encode(state)))
                    return True
                if not await self.store.call(save, transaction=True):
                    return
                if error:
                    self.notices[provider] = error
            self.updated[provider] = time.monotonic()
        scan = self.scans[provider] = asyncio.create_task(read())
        scan.add_done_callback(lambda done: self.scans.pop(provider, None))
        await asyncio.shield(scan)

    async def close(self):
        scans = tuple(self.scans.values())
        for task in scans:
            task.cancel()
        if scans:
            await asyncio.gather(*scans, return_exceptions=True)

    async def refresh_sources(self, tools, force=False):
        await asyncio.gather(*(self.refresh(p, force) for p in history.TOOLS
            if p in self.host.providers.registry and tools.get("history:" + p)))

    def local(self, db, days, offset, project=None):
        now = now_ms()
        start, end = period(now, days, offset)
        step = DAY if days > 1 else DAY//24
        prefs = preferences(db)
        items = summary_rows(ledger(db, start, now+1, project), prefs, start, step)
        items.extend(summary_rows(provider_rows(db, start, now+1, project), prefs, start, step))
        return {"items": items, "limits": [] if project else quota_rows(db), "updated_at": now,
                "period_start": start, "period_end": end,
                "notices": {} if project else dict(self.notices)}

    @staticmethod
    def validate(days, offset):
        require(type(days) is int and days in (1, 7, 30, 90) and type(offset) is int and -840 <= offset <= 840,
                "INVALID_REQUEST", "Invalid time range")

    async def shared(self, peer_id, params):
        refresh = params.get("refresh", False)
        require(set(params) - {"refresh"} == {"days", "offset"} and type(refresh) is bool,
                "INVALID_REQUEST", "Invalid usage query")
        days, offset = params["days"], params["offset"]
        self.validate(days, offset)
        def authorize(db):
            require(device(db, peer_id)["kind"] == "desktop" and
                    one(db, "SELECT 1 FROM usage_peers WHERE peer_id=?", (peer_id,)),
                    "PERMISSION_DENIED", "Usage is private")
        def read(db):
            authorize(db)
            return self.local(db, days, offset)
        def choices(db):
            authorize(db)
            return preferences(db)
        tools = await self.store.call(choices)
        # One cooldown per receiving host, shared by all requesting peers.
        now = time.monotonic()
        force = refresh and now - self.remote_forced_at >= REMOTE_REFRESH_SECONDS
        if force:
            self.remote_forced_at = now
        await self.refresh_sources(tools, force)
        return await self.store.call(read)

    async def remote(self, peer_id, connection, days, offset, refresh=False):
        params = {"days": days, "offset": offset}
        if refresh:
            params["refresh"] = True
        try:
            async with asyncio.timeout(8):
                result = await connection.call("usage.read", params)
        except (RuntimeFault, TimeoutError, OSError) as exc:
            if isinstance(exc, RuntimeFault) and exc.code in ("PERMISSION_DENIED", "NOT_FOUND"):
                self.forget(peer_id)
            return None
        if self.host.peers.connections.get(peer_id) is not connection or not getattr(connection, "shares_usage", False):
            return None
        if not isinstance(result, dict) or type(result.get("updated_at")) is not int:
            return None
        start, end = period(result["updated_at"], days, offset)
        if result.get("period_start", start) != start or result.get("period_end", end) != end:
            return None
        self.cache[peer_id] = ((days, offset, start, end), result)
        return result

    def forget(self, peer_id):
        self.cache.pop(peer_id, None)

    async def summary(self, days: int = 7, offset: int = 0, refresh: bool = False, project_id: str | None = None):
        """Usage grouped by execution device, time, source, billing type and model. Offset is minutes east of UTC."""
        self.validate(days, offset)
        peers = self.host.peers
        linked = {} if project_id else {k: c for k, c in peers.connections.items() if getattr(c, "shares_usage", False)}
        if project_id is None:
            tools = await self.store.call(preferences)
            await self.refresh_sources(tools, refresh)
        results = await asyncio.gather(*(self.remote(k, c, days, offset, refresh) for k, c in linked.items()))
        def collect(db):
            data = [dict(self.local(db, days, offset, project_id), id="local", name="", online=True)]
            data[0]["logos"] = {key: f"/api/ui/conversation/logo/{key}?revision={entry.revision}"
                                for key, entry in self.host.providers.registry.items() if entry.spec.logo}
            if not project_id:
                received = dict(zip(linked, results))
                expected = (days, offset, data[0]["period_start"], data[0]["period_end"])
                for peer in rows(db, "SELECT peer_id,display_name FROM peers WHERE kind='desktop' AND state='active'"):
                    key = peer["peer_id"]
                    current = received.get(key)
                    cached_period, saved = self.cache.get(key, (None, None))
                    if cached_period == expected:
                        data.append(dict(saved, id=key, name=peer["display_name"], online=current is not None))
            return {"devices": data, "days": days, "offset": offset}
        return await self.store.call(collect)
