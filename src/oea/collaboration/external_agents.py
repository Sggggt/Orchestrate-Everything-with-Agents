"""Persistent communication accounts; exclusive login is not resource admission."""

import hashlib

from oea.contracts.errors import require
from oea.interfaces.registry import operation_context
from oea.storage.persistence import encode, event, now_ms, one, rows


def product_identity(name, consumer_id=None):
    name = (name or "External Agent").strip()
    folded = name.casefold()
    for token, product in (("antigravity", "Antigravity"), ("codex", "Codex"), ("claude-code", "Claude Code"), ("claude code", "Claude Code")):
        if token in folded:
            return product.casefold(), product
    if folded in {"leader", "controller", "external", "external agent", "user"}:
        return ("legacy:" + consumer_id if consumer_id else "external agent"), "External Agent"
    return folded, name[:80]


class ExternalAgents:
    def __init__(self, host):
        self.host = host

    @staticmethod
    def actor():
        caller = operation_context.get() or {}
        consumer = caller.get("consumer_id")
        require(not caller.get("user_initiated") and isinstance(consumer, str) and 0 < len(consumer) <= 128,
                "EXTERNAL_IDENTITY_REQUIRED", "Use this external Agent's stable consumer identity")
        require(not caller.get("correlation_id") or isinstance(caller.get("connection_id"), str) and 0 < len(caller["connection_id"]) <= 128, "EXTERNAL_CONNECTION_REQUIRED", "Use the current SDK/MCP connection metadata")
        return consumer, caller.get("connection_id") or "sdk:" + consumer, caller.get("agent_name")

    @staticmethod
    def view(db, account, consumer=None, connection=None):
        login = one(db, "SELECT consumer_id,connection_id FROM external_account_logins WHERE registration_no=?", (account["registration_no"],))
        return {key: account[key] for key in ("registration_no", "product", "name", "created_at")} | {
            "occupied": login is not None,
            "same_agent": bool(login and login["consumer_id"] == consumer),
            "is_current": bool(login and login["consumer_id"] == consumer and login["connection_id"] == connection)}

    @staticmethod
    def create(db, key, product):
        db.execute("INSERT INTO external_accounts(product_key,product,name,created_at) VALUES(?,?,?,?)", (key, product, product, now_ms()))
        return one(db, "SELECT * FROM external_accounts WHERE registration_no=last_insert_rowid()")

    @staticmethod
    def logged_in(db, *, required=False):
        consumer, connection, _ = ExternalAgents.actor()
        account = one(db, "SELECT a.* FROM external_accounts a JOIN external_account_logins l USING(registration_no) WHERE l.consumer_id=? AND l.connection_id=?", (consumer, connection))
        require(account is not None or not required, "EXTERNAL_LOGIN_REQUIRED", "Log in with an existing registration number before using this identity")
        return account

    @staticmethod
    def claim(db, account, consumer, connection):
        owner = one(db, "SELECT * FROM external_account_logins WHERE registration_no=?", (account["registration_no"],))
        require(owner is None or owner["consumer_id"] == consumer, "ACCOUNT_IN_USE", "This registration number is occupied by another external Agent",
                details={"registration_no": account["registration_no"]})
        db.execute("DELETE FROM external_account_logins WHERE consumer_id=?", (consumer,))
        db.execute("INSERT INTO external_account_logins(registration_no,consumer_id,connection_id,logged_in_at) VALUES(?,?,?,?) "
                   "ON CONFLICT(registration_no) DO UPDATE SET consumer_id=excluded.consumer_id,connection_id=excluded.connection_id,logged_in_at=excluded.logged_in_at",
                   (account["registration_no"], consumer, connection, now_ms()))
        db.execute("INSERT INTO external_account_aliases(consumer_id,registration_no) VALUES(?,?) ON CONFLICT(consumer_id) DO UPDATE SET registration_no=excluded.registration_no", (consumer, account["registration_no"]))
        return account

    def acquire(self, db, *, allow_register):
        consumer, connection, name = ExternalAgents.actor()
        current = ExternalAgents.logged_in(db)
        if current:
            return current
        other_connection = one(db, "SELECT 1 FROM external_account_logins WHERE consumer_id=?", (consumer,))
        require(other_connection is None, "ACCOUNT_IN_USE", "This conversation has another login connection; explicitly log in again to replace it")
        key, product = product_identity(self.host.redact(name) if name else None)
        previous = one(db, "SELECT a.* FROM external_account_aliases x JOIN external_accounts a USING(registration_no) LEFT JOIN external_account_logins l USING(registration_no) WHERE x.consumer_id=? AND l.registration_no IS NULL", (consumer,))
        account = previous or one(db, "SELECT a.* FROM external_accounts a LEFT JOIN external_account_logins l USING(registration_no) WHERE a.product_key=? AND l.registration_no IS NULL ORDER BY a.registration_no LIMIT 1", (key,))
        require(account is not None or allow_register, "EXTERNAL_LOGIN_REQUIRED", "No reusable account is available; register a new number only when existing numbers are occupied")
        if account is None:
            account = ExternalAgents.create(db, key, product)
        return ExternalAgents.claim(db, account, consumer, connection)

    async def open(self):
        # These are Host connection facts, not external process/task termination.
        await self.host.store.call(lambda db: db.execute("DELETE FROM external_account_logins"), transaction=True)

    async def list(self, product: str | None = None, cursor: int = 0, limit: int = 25):
        """Find existing registration numbers first; occupied numbers require another identity."""
        require(0 <= cursor < 2**63 and 1 <= limit <= 100, "INVALID_REQUEST", "Read a bounded account page")
        caller = operation_context.get() or {}
        selected = product or caller.get("agent_name")
        key = product_identity(selected)[0] if selected else None
        consumer, connection = caller.get("consumer_id"), caller.get("connection_id") or "sdk:" + str(caller.get("consumer_id"))
        def read(db):
            values = rows(db, "SELECT * FROM external_accounts WHERE registration_no>? AND (? IS NULL OR product_key=?) ORDER BY registration_no LIMIT ?", (cursor, key, key, limit + 1))
            return {"items": [self.view(db, row, consumer, connection) for row in values[:limit]], "cursor": values[limit - 1]["registration_no"] if len(values) > limit else None}
        return await self.host.store.call(read)

    async def login(self, registration_no: int | None = None):
        """Reuse this Agent's current/free account; an explicit occupied number returns ACCOUNT_IN_USE."""
        consumer, connection, _ = self.actor()
        require(registration_no is None or registration_no > 0, "INVALID_REQUEST", "Use a positive registration number")
        def write(db):
            if registration_no is None:
                account = self.acquire(db, allow_register=False)
            else:
                account = one(db, "SELECT * FROM external_accounts WHERE registration_no=?", (registration_no,))
                require(account is not None, "NOT_FOUND", "External account is not registered")
                self.claim(db, account, consumer, connection)
            event(db, "external_agent.logged_in", data={"registration_no": account["registration_no"]})
            return self.view(db, account, consumer, connection)
        return await self.host.store.call(write, transaction=True)

    async def register(self, idempotency_key: str):
        """Register and log in only after reusable numbers are occupied; retain the original key."""
        consumer, connection, name = self.actor()
        require(0 < len(idempotency_key) <= 128, "INVALID_REQUEST", "Use a stable registration intent key")
        key, product = product_identity(self.host.redact(name) if name else None)
        fingerprint = hashlib.sha256(encode({"product": key}).encode()).hexdigest()
        def write(db):
            prior = one(db, "SELECT * FROM external_account_intents WHERE consumer_id=? AND idempotency_key=?", (consumer, idempotency_key))
            if prior:
                require(prior["input_hash"] == fingerprint, "IDEMPOTENCY_CONFLICT", "Registration key has another product")
                account = one(db, "SELECT * FROM external_accounts WHERE registration_no=?", (prior["registration_no"],))
                return self.view(db, account, consumer, connection) | {"reused": True}
            account = self.logged_in(db)
            if account is None:
                account = self.create(db, key, product)
                self.claim(db, account, consumer, connection)
            db.execute("INSERT INTO external_account_intents VALUES(?,?,?,?)", (consumer, idempotency_key, fingerprint, account["registration_no"]))
            event(db, "external_agent.registered", data={"registration_no": account["registration_no"]})
            return self.view(db, account, consumer, connection) | {"reused": False}
        return await self.host.store.call(write, transaction=True)

    async def logout(self):
        """Release this login without leaving any chat or cancelling external work."""
        consumer, connection, _ = self.actor()
        def write(db):
            db.execute("DELETE FROM external_account_logins WHERE consumer_id=? AND connection_id=?", (consumer, connection))
            return {"logged_out": True}
        return await self.host.store.call(write, transaction=True)

    async def disconnect(self):
        """Release logins of this closing SDK/MCP connection, never a replacement connection."""
        _, connection, _ = self.actor()
        def write(db):
            db.execute("DELETE FROM external_account_logins WHERE connection_id=?", (connection,))
            return {"disconnected": True}
        return await self.host.store.call(write, transaction=True)
