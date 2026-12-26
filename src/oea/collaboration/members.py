"""Explicit external chat membership and durable non-instance recipients."""

from oea.catalog.service import need
from oea.collaboration import chat_threads
from oea.collaboration.external_agents import ExternalAgents
from oea.collaboration.wakes import acknowledge
from oea.contracts.errors import require
from oea.storage.persistence import event, new_id, now_ms, one, rows


def mention_summary(db, members, params):
    """Count only directed deliveries to the caller and keep bodies out of tool output."""
    recent = rows(db, f"""SELECT COUNT(*) OVER () AS total,m.project_id,m.session_id,m.board_id,m.position,
        substr(json_extract(m.source_json,'$.name'),1,80) AS sender
        FROM participant_deliveries d JOIN messages m ON m.id=d.message_id
        WHERE d.member_id IN ({members}) AND d.read_at IS NULL
        ORDER BY m.position DESC LIMIT 3""", params)
    if recent:
        count = recent[0]["total"]
        return {"count": count, "recent": [{k: v for k, v in item.items() if k != "total"} for item in recent]}


class Members:
    def __init__(self, host):
        self.host = host

    async def mentions(self, consumer, connection, product, thread):
        if not connection:
            return None
        # A resumed desktop thread uses exactly the same login as members.inbox.
        if thread:
            caller = await self.host.external_agents.native_caller("members.inbox", product, thread)
            if caller:
                consumer, connection = caller["consumer_id"], caller["connection_id"]
        return await self.host.store.call(lambda db: mention_summary(db, """
            SELECT e.id FROM chat_logins l JOIN external_members m USING(registration_no)
            JOIN external_members e ON e.registration_no=m.registration_no AND e.session_id=m.session_id
            JOIN sessions s ON s.id=m.session_id AND s.source='platform' AND s.archived<>2
            WHERE l.consumer_id=? AND l.connection_id=? AND m.is_alias=0 AND m.left_at IS NULL
              AND (l.bound_session IS NULL OR l.bound_session=m.session_id)""", (consumer, connection)))

    @staticmethod
    def scope(db, session_id, project_id):
        session = need(db, "sessions", session_id)
        require(session["project_id"] == project_id and session["source"] == "platform",
                "PERMISSION_DENIED", "Choose a platform chat in this project")
        return session

    @staticmethod
    def view(row):
        return {key: row[key] for key in ("id", "session_id", "name", "joined_at", "left_at", "registration_no")} | {
            "kind": "external", "can_notify": row["left_at"] is None, "can_assign": False}

    def page(self, db, session_id, project_id, cursor=0, limit=25):
        Members.scope(db, session_id, project_id)
        require(0 <= cursor < 2**63 and 1 <= limit <= 100, "INVALID_REQUEST", "Read a bounded member page")
        # Reserve the upper half of the safe integer range for remote rows.
        split = 1 << 51
        items = []
        if cursor < split:
            values = rows(db, """SELECT m.*,a.product_key AS provider,l.registration_no IS NOT NULL AS logged_in FROM external_members m
                           LEFT JOIN external_accounts a ON a.registration_no=m.registration_no
                           LEFT JOIN chat_logins l ON l.registration_no=m.registration_no
                               AND (l.bound_session IS NULL OR l.bound_session=m.session_id)
                           WHERE m.session_id=? AND m.is_alias=0 AND m.left_at IS NULL AND m.position>? ORDER BY m.position LIMIT ?""",
                          (session_id, cursor, limit + 1))
            items = [(row["position"], Members.view(row) | {"logged_in": bool(row["logged_in"]), "provider": row["provider"],
                      "status": "online" if row["logged_in"] else "offline"}) for row in values]
        if len(items) <= limit:
            for row in rows(db, """SELECT m.rowid AS pos,m.*,l.state FROM remote_session_members m
                                  LEFT JOIN remote_provider_links l ON l.remote_peer_id=m.peer_id AND l.remote_dir_token=m.remote_ref_id
                                  WHERE m.session_id=? AND m.left_at IS NULL AND m.rowid>? ORDER BY m.rowid LIMIT ?""",
                            (session_id, max(cursor-split, 0), limit+1-len(items))):
                online = self.host.peers.online(row["peer_id"]) and (
                    row["member_kind"] != "remote_provider" or row["state"] == "active")
                items.append((split+row["pos"], {"id": row["id"], "kind": row["member_kind"], "peer_id": row["peer_id"],
                    "session_id": session_id, "name": row["display_name"], "display_name": row["display_name"],
                    "joined_at": row["joined_at"], "left_at": None, "registration_no": None, "provider": row["product"],
                    "can_assign": False, "can_notify": True, "logged_in": online, "status": "online" if online else "offline"}))
        return {"items": [entry for _,entry in items[:limit]], "cursor": items[limit-1][0] if len(items)>limit else None}

    async def list(self, session_id: str, project_id: str, cursor: int = 0, limit: int = 25):
        """List joined external chat members; names grant no authority."""
        return await self.host.store.call(lambda db: self.page(db, session_id, project_id, cursor, limit))

    async def join(self, session_id: str, project_id: str):
        """Explicitly join this chat as the current external conversation; reconnects reuse its member."""
        def write(db):
            session = self.scope(db, session_id, project_id)
            require(not session["archived"], "SESSION_ARCHIVED", "Restore the chat before joining")
            account = self.host.external_agents.acquire(db, allow_register=True, session_id=session_id)
            member = self.join_account(db, account, session_id, project_id)
            if self.host.external_agents.product(ExternalAgents.actor()[2])[0] == account["product_key"]:
                chat_threads.bind(db, account, member_id=member["id"])
            return member
        result = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return result

    def join_account(self, db, account, session_id, project_id):
        number, name = account["registration_no"], account["name"]
        prior = one(db, "SELECT * FROM external_members WHERE session_id=? AND registration_no=? AND is_alias=0", (session_id, number))
        if prior and prior["left_at"] is None and prior["name"] == name:
            return self.view(prior)
        if prior:
            db.execute("UPDATE external_members SET name=?,left_at=NULL WHERE id=?", (name, prior["id"]))
            identity = prior["id"]
        else:
            identity = new_id("member")
            db.execute("INSERT INTO external_members(id,project_id,session_id,consumer_id,name,joined_at,registration_no) VALUES(?,?,?,?,?,?,?)",
                       (identity, project_id, session_id, new_id("identity"), name, now_ms(), number))
        event(db, "member.joined", project_id=project_id, session_id=session_id, data={"member_id": identity})
        return self.view(need(db, "external_members", identity))

    async def leave(self, session_id: str, project_id: str):
        """Leave this chat; stop new deliveries while retaining history and unread receipts."""
        def write(db):
            self.scope(db, session_id, project_id)
            account = ExternalAgents.logged_in(db, required=True, session_id=session_id)
            member = one(db, "SELECT * FROM external_members WHERE session_id=? AND registration_no=? AND is_alias=0", (session_id, account["registration_no"]))
            require(member is not None, "NOT_FOUND", "This conversation has not joined the chat")
            return self.leave_account(db, member)
        result = await self.host.store.call(write, transaction=True)
        self.host.notify()
        return result

    def leave_account(self, db, member):
        if member["left_at"] is None:
            managed = one(db, "SELECT owner FROM chat_threads WHERE member_id=? AND owner IS NOT NULL", (member["id"],))
            db.execute("UPDATE external_members SET left_at=? WHERE id=?", (now_ms(), member["id"]))
            if managed:
                chat_threads.release(db, "l.registration_no=?", (member["registration_no"],))
            event(db, "member.left", project_id=member["project_id"], session_id=member["session_id"],
                  data={"member_id": member["id"]})
        return self.view(need(db, "external_members", member["id"]))

    def own(self, db, session_id, project_id):
        self.scope(db, session_id, project_id)
        account = ExternalAgents.logged_in(db, required=True, session_id=session_id)
        member = one(db, "SELECT * FROM external_members WHERE session_id=? AND registration_no=? AND is_alias=0", (session_id, account["registration_no"]))
        require(member is not None, "EXTERNAL_MEMBER_REQUIRED", "Explicitly join this chat first")
        return member

    async def inbox(self, session_id: str, project_id: str, after: int | None = None, limit: int = 25):
        """Read this external conversation's directed messages; reading does not mark them read."""
        require(after is None or 0 <= after < 2**63, "INVALID_REQUEST", "Use a saved message position")
        require(1 <= limit <= 100, "INVALID_REQUEST", "Read a bounded inbox page")
        def read(db):
            member = self.own(db, session_id, project_id)
            position = member["read_position"] if after is None else after
            values = rows(db, "SELECT DISTINCT m.* FROM messages m JOIN participant_deliveries d ON d.message_id=m.id JOIN external_members e ON e.id=d.member_id WHERE e.registration_no=? AND e.session_id=? AND m.session_id=? AND m.position>? AND (?=0 OR d.read_at IS NULL) ORDER BY m.position LIMIT ?",
                          (member["registration_no"], session_id, session_id, position, int(after is None), limit + 1))
            return {"member_id": member["id"], "items": [self.host.messages.receipt(db, row) for row in values[:limit]],
                    "cursor": values[limit - 1]["position"] if len(values) > limit else None,
                    "next_position": values[min(limit, len(values)) - 1]["position"] if values else position,
                    "read_position": member["read_position"]}
        return await self.host.store.call(read, transaction="read")

    async def mark_read(self, session_id: str, project_id: str, position: int):
        """Acknowledge this member's delivered message position without claiming work completion."""
        require(0 <= position < 2**63, "INVALID_REQUEST", "Use a delivered message position")
        def write(db):
            member = self.own(db, session_id, project_id)
            require(position == 0 or one(db, "SELECT 1 FROM participant_deliveries d JOIN messages m ON m.id=d.message_id JOIN external_members e ON e.id=d.member_id WHERE e.registration_no=? AND m.session_id=? AND m.position=?",
                    (member["registration_no"], session_id, position)), "INVALID_REQUEST", "Position is not a delivery to this member")
            db.execute("UPDATE external_members SET read_position=MAX(read_position,?) WHERE id=?", (position, member["id"]))
            changed = acknowledge(db, member, position=position)
            event(db, "member.read", project_id=project_id, session_id=session_id, data={"member_id": member["id"], "position": position})
            return {"member_id": member["id"], "position": max(position, member["read_position"])}, changed
        result, changed = await self.host.store.call(write, transaction=True)
        self.host.providers.acknowledge(changed)
        self.host.peers.chat.changed(session_id)
        self.host.notify()
        return result
