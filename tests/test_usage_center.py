"""Local synthetic histories and native meter reconciliation."""

from importlib import import_module
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from oea.budgets import dashboard, history, metering
from oea.contracts.errors import RuntimeFault
from oea.plugins.providers.catalog import INTEGRATIONS
from oea.runtime.host import Host
from oea.storage.persistence import now_ms


class UsageCenterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(self.root / "cli"),
                                                 "HERMES_HOME": str(self.root),
                                                 "CLAUDE_CONFIG_DIR": str(self.root / "client")}))
        self.host = await self.enterAsyncContext(Host(self.root / "host"))
        self.call = self.host.registry.call

    async def summary(self):
        page = await self.call("usage.summary", {"refresh": True})
        local, = page["devices"]
        return local

    async def test_incremental_snapshot_partial_line_archive_and_revoke(self):
        file = self.root / "cli" / "sessions" / "test.jsonl"
        file.parent.mkdir(parents=True)
        def write(total):
            return json.dumps({"type": "event_msg", "timestamp": now_ms(), "payload": {
                "type": "token_count", "info": {"total_token_usage": {"total_tokens": total},
                "last_token_usage": {"input_tokens": 80, "cached_input_tokens": 40, "output_tokens": 20}},
                "rate_limits": {"plan_type": "plus", "primary": {"used_percent": 68, "window_minutes": 300}}}})
        file.write_text(json.dumps({"type": "session_meta", "payload": {"id": "thread"}}) + "\n" +
                        json.dumps({"type": "turn_context", "payload": {"model": "gpt-5.4"}}) + "\n" +
                        write(100) + "\n" + write(100) + "\n" + write(200), encoding="utf-8")
        self.assertEqual((await self.summary())["items"], [])
        await self.call("usage.configure", {"provider": "codex", "enabled": True})
        first = await self.summary()
        self.assertEqual(first["items"][0]["amount_micros"], 410)
        self.assertEqual(first["limits"][0]["windows"][0]["remaining"], 32)
        with file.open("a", encoding="utf-8") as stream:
            stream.write("\n")
        self.assertEqual((await self.summary())["items"][0]["count"], 2)
        archive = file.parent.parent / "archived_sessions"
        archive.mkdir()
        file.rename(archive/file.name)
        await self.call("usage.configure", {"model": "gpt-5.4", "rates": {"input": 2, "read": .5, "output": 5}})
        await self.call("usage.configure", {"provider": "codex", "billing": "api"})
        row, = (await self.summary())["items"]
        self.assertEqual((row["amount_micros"], row["billing"], row["count"]), (400, "subscription", 2))
        await self.call("usage.configure", {"provider": "codex", "enabled": False})
        cleared = await self.summary()
        self.assertFalse(cleared["limits"] or cleared["items"])

    async def test_usage_omits_body_and_duplicate_fragments(self):
        file = self.root / "client" / "projects" / "conversation.jsonl"
        file.parent.mkdir(parents=True)
        record = {"timestamp": now_ms(), "sessionId": "chat", "type": "assistant",
                  "message": {"id": "m", "model": "custom", "content": "synthetic-body",
                              "usage": {"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 2,
                                        "cache_creation_input_tokens": 1}}}
        file.write_text((json.dumps(record) + "\n") * 3, encoding="utf-8")
        await self.call("usage.configure", {"provider": "claude-code", "enabled": True})
        result = await self.summary()
        self.assertNotIn("synthetic-body", str(result))
        row, = result["items"]
        self.assertEqual((row["input_tokens"], row["output_tokens"], row["count"]), (8, 2, 1))
        self.assertIsNone(row["amount_micros"])
        self.assertFalse((await self.call("usage.summary", {"project_id": "other"}))["devices"][0]["items"])

    async def test_unsupported_prices_and_foreign_devices(self):
        with self.assertRaises(RuntimeFault):
            await self.call("usage.configure", {"model": "model", "rates": {"input": -1, "output": 0}})
        with self.assertRaises(RuntimeFault):
            await self.host.usage.shared("other", {"days": 7, "offset": 0})
        with self.assertRaises(RuntimeFault):
            await self.call("usage.summary", {"days": 1000})
        self.assertIsNone(metering.price("unrecognized-gpt-5.4", {}))

    async def test_codex_mixed_history_replays_by_interval_and_response(self):
        file = self.root / "cli" / "sessions" / "thread.jsonl"
        file.parent.mkdir(parents=True)
        stamp = now_ms() - 1000

        def append(*payloads):
            with file.open("a", encoding="utf-8") as out:
                for payload in payloads:
                    out.write(json.dumps(dict(timestamp=stamp, type="event_msg", payload=payload)) + "\n")

        def report(tokens):
            return dict(input_tokens=tokens, cached_input_tokens=tokens // 2, output_tokens=10)

        def counter(total, tokens):
            return dict(type="token_count", info=dict(total_token_usage=dict(total_tokens=total),
                                                      last_token_usage=report(tokens)))

        response = dict(type="token_usage_record", thread_id="thread", response_id="r", model="gpt-5.4",
                        usage=report(120), thread_token_usage=dict(total_tokens=220))
        file.write_text(json.dumps(dict(type="session_meta", payload={"id": "thread"})) + "\n", encoding="utf-8")
        append(counter(90, 80), response, response)
        await self.call("usage.configure", {"provider": "codex", "enabled": True})

        async def totals():
            items = (await self.summary())["items"]
            return tuple(sum(item[field] for item in items) for field in
                         ("input_tokens", "output_tokens", "cache_read", "count"))

        self.assertEqual(await totals(), (200, 20, 100, 2))
        append(counter(220, 120), counter(270, 40))
        self.assertEqual(await totals(), (240, 30, 120, 3))
        append(dict(response, response_id="r2", usage=report(40), thread_token_usage=dict(total_tokens=270)))
        self.assertEqual(await totals(), (240, 30, 120, 3))
        # A response without a cumulative endpoint cannot cover unrelated history.
        append(dict(response, response_id="r3", usage=report(40), thread_token_usage=None))
        self.assertEqual(await totals(), (280, 40, 140, 4))
        append(dict(counter(370, 40), response_id="r3"))
        self.assertEqual(await totals(), (280, 40, 140, 4))

    async def test_hermes_snapshot_repair_cost_evidence_and_time_precision(self):
        self.enterContext(patch.dict(self.host.providers.registry, {"hermes": self.host.providers.registry["codex"]}))
        stamp = now_ms() // 1000 - 60
        db = sqlite3.connect(self.root / "state.db")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE sessions(id PRIMARY KEY, started_at REAL);
            CREATE TABLE session_model_usage(
              session_id TEXT, model TEXT, billing_provider TEXT, billing_base_url TEXT, billing_mode TEXT,
              task TEXT, api_call_count INTEGER, input_tokens INTEGER, output_tokens INTEGER,
              cache_read_tokens INTEGER, cache_write_tokens INTEGER, estimated_cost_usd REAL DEFAULT 0,
              actual_cost_usd REAL DEFAULT 0, cost_status TEXT, cost_source TEXT, first_seen REAL, last_seen REAL,
              PRIMARY KEY(session_id,model,billing_provider,billing_base_url,billing_mode,task));
        """)
        db.execute("INSERT INTO sessions VALUES('chat',?)", (stamp-3*86400,))
        db.executemany("INSERT INTO session_model_usage VALUES('chat','synthetic','tool','',?,'main',?,?,2,2,1,?,?,?,?,?,?)", [
            ("api", 1, 10, .01, 0, "estimated", "provider_models_api", stamp, stamp),
            ("subscription_included", 2, 20, 0, 0, "included", "none", stamp-86400, stamp),
            ("unknown", 1, 30, 0, 0, "unknown", "none", stamp, stamp),
            ("api_key", 1, 40, 0, 0, "actual", "invoice", stamp, stamp),
            ("official_models_api", 1, 50, .1, .02, "actual", "invoice", stamp, stamp),
        ])
        db.commit()
        old = metering.sample("hermes", "chat", ["chat", "synthetic", "tool", "", None, "main"],
                              stamp*1000, "synthetic", "api", {"input_tokens": 1}, amount=0, actual=True)
        await self.host.store.call(lambda db: metering.save(db, old, imported=True), transaction=True)
        unrepaired, = (await self.summary())["items"]
        self.assertEqual((unrepaired["billing"], unrepaired["kind"], unrepaired["time_precision"]),
                         ("unknown", "unknown", "aggregate"))
        await self.call("usage.configure", {"provider": "hermes", "enabled": True})
        page = await self.summary()
        rows = {r["kind"]: r for r in page["items"] if r["billing"] == "api"}
        self.assertEqual(sum(r["input_tokens"] for r in page["items"]), 150)
        self.assertEqual(sum(r["cache_read"] for r in page["items"]), 10)
        self.assertEqual(sum(r["cache_write"] for r in page["items"]), 5)
        self.assertEqual((rows["estimate"]["amount_micros"], rows["estimate"]["count"]), (10000, 1))
        self.assertEqual((rows["actual"]["amount_micros"], rows["actual"]["count"]), (20000, 2))
        self.assertEqual(rows["actual"]["bucket"], (stamp*1000-page["period_start"]) // dashboard.DAY)
        sub, = (r for r in page["items"] if r["billing"] == "subscription")
        self.assertEqual((sub["bucket"], sub["time_precision"], sub["amount_micros"]), (-1, "aggregate", None))
        unknown, = (r for r in page["items"] if r["billing"] == "unknown")
        self.assertIsNone(unknown["amount_micros"])
        db.execute("UPDATE session_model_usage SET actual_cost_usd=0,cost_status='unknown',cost_source='none',"
                   "estimated_cost_usd=0,input_tokens=70 WHERE input_tokens=50")
        db.commit()
        updated = (await self.summary())["items"]
        self.assertEqual(sum(r["input_tokens"] for r in updated), 170)
        self.assertEqual([r["amount_micros"] for r in updated if r["kind"] == "actual"], [0])

    async def test_account_windows_and_billing_switches(self):
        stamp = now_ms() - 1000
        file = self.root / "cli" / "sessions" / "accounts.jsonl"
        file.parent.mkdir(parents=True)
        payloads = [
            dict(type="token_count", rate_limits=dict(account_id=identity, plan_type="plus",
                 primary=dict(used_percent=used, window_minutes=300)),
                 info=dict(total_token_usage=dict(total_tokens=total), last_token_usage=dict(
                     input_tokens=80, cached_input_tokens=40, output_tokens=20)))
            for total, identity, used in ((100, "first", 30), (200, "second", 50))
        ]
        payloads.append(dict(type="token_usage_record", response_id="r", usage=dict(
            input_tokens=10, cached_input_tokens=0, output_tokens=1), auth_mode="apiKey", model="gpt-5.4"))
        records = [dict(type="session_meta", payload=dict(id="chat")),
                   dict(type="turn_context", payload=dict(model="gpt-5.4"))]
        records.extend(dict(type="event_msg", timestamp=stamp, payload=item) for item in payloads)
        file.write_text("".join(json.dumps(x) + "\n" for x in records), encoding="utf-8")
        first = metering.account_key("codex", {"accountId": "first"})
        second = metering.account_key("codex", {"account_id": "second"})
        await self.host.store.call(lambda db: metering.limits(db, "codex", first, {
            "primary": dict(usedPercent=60, windowDurationMins=300)}, stamp-1), transaction=True)
        await self.call("usage.configure", {"provider": "codex", "enabled": True})
        page = await self.summary()
        self.assertEqual({r["account"]: r["windows"][0]["remaining"] for r in page["limits"]},
                         {first: 40, second: 50})
        self.assertNotIn("second", str(page["limits"]))
        for imported in (True, False):
            await self.host.store.call(lambda db: metering.limits(db, "codex", "", {
                "primary": dict(usedPercent=70, windowDurationMins=300)}, stamp, imported=imported), transaction=True)
        unknown = [r for r in (await self.summary())["limits"] if not r["account"]]
        self.assertEqual([r["imported"] for r in unknown], [0, 1])
        self.assertEqual({r["billing"]: r["amount_micros"] for r in page["items"]}, {"subscription": 820, "api": 40})
        for mode, expected in (("force_subscription", {"subscription"}), ("force_api", {"api"}),
                               ("auto", {"subscription", "api"})):
            await self.call("usage.configure", {"provider": "codex", "billing": mode})
            self.assertEqual({r["billing"] for r in (await self.summary())["items"]}, expected)

    async def test_codex_chat_never_inherits_unidentified_or_other_account_limits(self):
        identity = metering.account_key("codex", {"userId": "one", "account": {"type": "chatgpt", "email": None}})
        self.assertEqual(identity, metering.account_key("codex", {"user_id": "one"}))
        self.assertNotEqual(identity, metering.account_key("codex", {"userId": "two"}))
        self.assertFalse(metering.account_key("codex", {"workspaceRouting": {"chatgptAccountId": "shared"}}))
        self.assertEqual(metering.account_key("codex", {"email": "test@example.org"}),
                         metering.account_key("codex", {"userId": "one", "account": {"email": "Test@Example.org"}}))
        route = dict(conversation_id="chat", provider="codex")

        async def report(account, used, bucket=None):
            await self.host.usage.capture(dict(project_id="p", worker=None, provider="codex", account=account,
                limits=dict(limitId=bucket, primary=dict(usedPercent=used, windowDurationMins=10080))))

        async def chat(account, limited=False):
            return (await self.host.store.call(lambda db: self.host.usage.conversation(db, route, limited, account)))["limits"]

        await report(identity, 25)
        self.assertFalse(await chat(None))
        await report("", 30)
        await report(identity, 40, "codex")
        await report(identity, 90, "codex_other")
        await report(identity, 50, "codex")
        await report(identity, 99, "invalid/name")
        page = await self.summary()
        self.assertEqual(page["items"], [])
        self.assertEqual(len(page["limits"]), 2)
        known, = [row for row in page["limits"] if row["account"]]
        self.assertEqual(known["account"], identity)
        self.assertEqual([(w.get("limit_id"), w["remaining"]) for w in known["windows"]],
                         [(None, 50), ("codex_other", 10)])
        for account in (None, "", metering.account_key("codex", {"userId": "two"})):
            self.assertFalse(await chat(account))
        self.assertFalse(await chat(identity, limited=True))
        current, = await chat(identity)
        self.assertEqual([w["remaining"] for w in current["windows"]], [50])

    async def test_codex_history_and_live_meters_do_not_replace_one_another_or_charge_twice(self):
        file = self.root / "cli" / "sessions" / "limits.jsonl"
        file.parent.mkdir(parents=True)
        account = metering.account_key("codex", {"accountId": "example"})
        records = [dict(type="session_meta", payload=dict(id="thread", account_id="example", auth_mode="chatgpt")),
                   dict(type="turn_context", payload=dict(model="gpt-5.4"))]
        for bucket, used in (("codex", 10), ("other", 15), ("other", 45)):
            records.append(dict(type="event_msg", timestamp=now_ms()-100, payload=dict(type="token_count",
                rate_limits=dict(limit_id=bucket, primary=dict(used_percent=used, window_minutes=300)),
                info=dict(total_token_usage=dict(total_tokens=100),
                          last_token_usage=dict(input_tokens=80, cached_input_tokens=40, output_tokens=20)))))
        records.append(dict(type="event_msg", timestamp=now_ms()-50, payload=dict(type="token_count", auth_mode="apiKey",
            rate_limits=dict(plan_type="plus", primary=dict(used_percent=99, window_minutes=300)),
            info=dict(total_token_usage=dict(total_tokens=111),
                      last_token_usage=dict(input_tokens=10, cached_input_tokens=0, output_tokens=1)))))
        file.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
        await self.call("usage.configure", {"provider": "codex", "enabled": True})
        first = await self.summary()
        imported, = first["limits"]
        self.assertEqual([w["remaining"] for w in imported["windows"]], [90, 55])
        self.assertEqual({r["billing"]: (r["count"], r["amount_micros"]) for r in first["items"]},
                         {"subscription": (1, 410), "api": (1, 40)})
        await self.host.usage.capture(dict(project_id="p", worker=None, provider="codex", account=account,
            limits=dict(limitId="other", primary=dict(usedPercent=75, windowDurationMins=300))))
        page = await self.summary()
        self.assertEqual(page["items"], first["items"])
        current, = page["limits"]
        self.assertEqual([w["remaining"] for w in current["windows"]], [90, 25])
        await self.call("usage.configure", {"provider": "codex", "enabled": False})
        cleared = await self.summary()
        self.assertFalse(cleared["items"])
        live, = cleared["limits"]
        self.assertEqual([(w["limit_id"], w["remaining"]) for w in live["windows"]], [("other", 25)])

    async def test_hermes_single_increment_preserves_yesterdays_observed_amount(self):
        self.enterContext(patch.dict(self.host.providers.registry, {"hermes": self.host.providers.registry["codex"]}))
        today = dashboard.period(now_ms(), 1, 0)[0] / 1000
        db = sqlite3.connect(self.root / "state.db")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE sessions(id PRIMARY KEY, started_at REAL);
            CREATE TABLE session_model_usage(
              session_id TEXT PRIMARY KEY, model TEXT, billing_mode TEXT, api_call_count INTEGER,
              input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
              actual_cost_usd REAL, cost_status TEXT, first_seen REAL, last_seen REAL);
        """)
        db.execute("INSERT INTO sessions VALUES('s',?)", (today-86400,))
        db.execute("INSERT INTO session_model_usage VALUES('s','synthetic','api',1,100,20,30,1,.01,'actual',?,?)",
                   (today-2, today-2))
        db.commit()
        await self.call("usage.configure", {"provider": "hermes", "enabled": True})
        original, = (await self.summary())["items"]
        db.execute("""UPDATE session_model_usage SET api_call_count=2,input_tokens=180,output_tokens=25,
                      cache_read_tokens=50,cache_write_tokens=4,actual_cost_usd=.013,last_seen=?""", (today,))
        db.commit()
        previous, current = sorted((await self.summary())["items"], key=lambda r: r["bucket"])
        self.assertEqual(previous, original)
        self.assertEqual([current[k] for k in ("input_tokens", "output_tokens", "cache_read", "cache_write",
                                               "amount_micros", "bucket")], [80, 5, 20, 3, 3000, 6])
        self.assertEqual((await self.call("usage.summary", {"days": 1}))["devices"][0]["items"][0]["input_tokens"], 80)
        db.execute("UPDATE session_model_usage SET input_tokens=170")
        db.commit()
        corrected, = (await self.summary())["items"]
        self.assertEqual((corrected["input_tokens"], corrected["time_precision"]), (170, "aggregate"))

    async def test_currency_rates_and_recorded_charges_are_independent(self):
        def insert(db):
            for record, actual, currency in (("i", True, "USD"), ("j", False, "GBP")):
                metering.save(db, metering.sample("hermes", "chat", record, now_ms(), "priced", "api",
                    dict(input_tokens=10, cached_input_tokens=6, cache_write_tokens=1, output_tokens=2),
                    amount=.05, actual=actual, currency=currency))
        await self.host.store.call(insert, transaction=True)
        for rate, expected in ((1, 25), (2, 28)):
            await self.call("usage.configure", {"model": "priced", "rates": dict(currency="EUR", input=rate,
                                                                                read=1, write=2, output=7)})
            self.assertEqual({r["currency"]: r["amount_micros"] for r in (await self.summary())["items"]},
                             {"EUR": expected, "USD": 50000})
        await self.call("usage.configure", {"model": "priced"})
        self.assertEqual({r["currency"]: r["kind"] for r in (await self.summary())["items"]},
                         {"GBP": "estimate", "USD": "actual"})

    async def test_adapter_account_changes_do_not_reuse_the_previous_window(self):
        def adapter(name):
            module = import_module(f"{INTEGRATIONS.name}.{name}.provider.provider")
            return module.Provider(project="p", provider=name, directory=self.root, executable=(), emit=AsyncMock())

        codex = adapter("codex")
        await codex.receive(dict(method="account/updated", params=dict(authMode="chatgpt", accountId="first")))
        self.assertEqual(codex.account, metering.account_key("codex", {"account_id": "first"}))
        await codex.receive(dict(method="account/updated", params=dict(authMode="apiKey")))
        self.assertEqual((codex.account, codex.billing), ("", "api"))
        await codex.receive(dict(method="account/updated", params=dict(authMode="chatgpt")))
        self.assertEqual((codex.account, codex.billing), ("", "subscription"))
        self.assertNotIn("first", str(codex.emit.await_args_list))

        claude = adapter("claude-code")
        claude.thread = SimpleNamespace(id="t", running=True)
        claude.account, claude.billing, claude.limits = "", "unknown", {}
        await claude.receive(dict(type="rate_limit_event", rate_limit_info=dict(
            accountId="first", rateLimitType="five_hour", utilization=.5)))
        self.assertEqual((claude.billing, set(claude.limits)), ("subscription", {"300"}))
        await claude.receive(dict(type="system", subtype="init", session_id="t", apiKeySource="env"))
        self.assertEqual((claude.billing, claude.limits, claude.account), ("api", {}, ""))
        await claude.receive(dict(type="rate_limit_event", rate_limit_info=dict(
            accountId="second", rateLimitType="seven_day", utilization=.6)))
        self.assertEqual((claude.billing, set(claude.limits)), ("subscription", {"10080"}))
        self.assertNotIn("second", str(claude.emit.await_args_list))

    async def test_remote_period_expiry_and_shared_force_cooldown(self):
        def allow(db):
            for key in ("a", "b"):
                db.execute("""INSERT INTO peers(peer_id,kind,display_name,inbound_token_digest,state,created_at)
                              VALUES(?,'desktop',?,?,'active',?)""", (key, key, bytes(32), now_ms()))
                db.execute("INSERT INTO usage_peers VALUES(?)", (key,))
        await self.host.store.call(allow, transaction=True)
        usage = self.host.usage
        args = {"days": 1, "offset": 480, "refresh": True}
        before = dashboard.period(now_ms(), 1, 480)[1] - 1
        snapshot = dict(updated_at=before, items=[{"input_tokens": 7}], limits=[])
        link = SimpleNamespace(call=AsyncMock(return_value=snapshot), shares_usage=True)
        with patch("oea.budgets.dashboard.now_ms", return_value=before) as now:
            with patch.dict(self.host.peers.connections, {"a": link}):
                local, peer = (await self.call("usage.summary", args))["devices"]
                link.call.assert_awaited_once_with("usage.read", args)
                self.assertEqual((local["id"], peer["id"], peer["online"]), ("local", "a", True))
            self.assertFalse((await self.call("usage.summary", args))["devices"][1]["online"])
            self.assertEqual(len((await self.call("usage.summary", dict(args, offset=0)))["devices"]), 1)
            now.return_value = before + 1
            self.assertEqual(len((await self.call("usage.summary", args))["devices"]), 1)
        await self.call("usage.configure", {"provider": "codex", "enabled": True})
        with patch.object(history, "scan", wraps=history.scan) as scan:
            await usage.shared("a", dict(args, refresh=False))
            await usage.shared("a", args)
            await usage.shared("b", args)
            self.assertEqual(scan.call_count, 2)
            usage.remote_forced_at -= dashboard.REMOTE_REFRESH_SECONDS
            await usage.shared("b", args)
            self.assertEqual(scan.call_count, 3)
        with self.assertRaises(RuntimeFault):
            await usage.shared("a", dict(args, refresh="false"))
