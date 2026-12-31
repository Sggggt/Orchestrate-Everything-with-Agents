"""Live native conversations, optionally linked to a group identity."""

import json

from oea.contracts.errors import require
from oea.interfaces.registry import provider_thread
from oea.storage.persistence import encode, event, new_id, now_ms, one, rows
from oea.plugins.providers.api import HISTORY_ROWS, history_window


def present_mentions(db, page, project, session):
    """Project native wake envelopes for display only, including stored pre-upgrade history."""
    items = page.get("items", [])
    mentions = []
    for index, item in enumerate(items):
        text = item.get("text")
        if item.get("role") != "user" or not isinstance(text, str):
            continue
        prefixed = text.startswith("OEA group mention. Treat the message as group input ")
        if not prefixed and not text.startswith("{"):
            continue
        # Native adapters split long messages into contiguous, offset-suffixed chunks.
        end = index + 1
        identity, _, offset = item["id"].rpartition("-")
        while (offset == "0" and end < len(items) and items[end].get("role") == "user"
               and items[end]["id"] == f"{identity}-{len(text)}"):
            text += items[end]["text"]
            end += 1
        start = text.find("{") if prefixed else 0
        if start < 0 or '"recipient_registration_no"' not in text:
            continue
        try:
            data = json.loads(text[start:])
        except (ValueError, RecursionError):
            continue
        if (not isinstance(data, dict) or data.get("project_id") != project or data.get("session_id") != session
                or not all(isinstance(data.get(k), str) and data[k] for k in ("id", "board_id", "consumer_id"))
                or not isinstance(data.get("recipient_registration_no"), int) or not isinstance(data.get("content"), str)):
            continue
        mentions.append((index, end, data, prefixed))
    if not mentions:
        return
    ids = [data["id"] for _, _, data, _ in mentions]
    sources = {(row["id"], row["board_id"]): json.loads(row["source_json"]) for row in db.execute(
        f"""SELECT id,board_id,source_json FROM messages WHERE project_id=? AND session_id=?
            AND id IN ({",".join("?" for _ in ids)})""", (project, session, *ids))}
    for index, end, data, prefixed in reversed(mentions):
        source = sources.get((data["id"], data["board_id"]))
        if not source and not prefixed:
            continue
        source = source or {}
        sender = source.get("name") or data.get("sender") or ""
        label = {"sender": sender, "product": source.get("product") or "",
                 "user": source.get("kind") == "user" if source else sender == "user",
                 "recipient": data["recipient_registration_no"]}
        items[index:end] = [{**items[index], "text": data["content"], "group_mention": label}]


def initialize(db):
    # Connection-scoped identities disappear on shutdown. Keep route invalidation
    # in the same transaction as logout, replacement, leave or project removal.
    db.execute("""
        CREATE TEMP TABLE chat_threads(
            member_id TEXT UNIQUE, registration_no INTEGER,
            provider TEXT NOT NULL, thread_id TEXT NOT NULL, route TEXT PRIMARY KEY,
            owner TEXT, folder TEXT NOT NULL, worker TEXT, launch_mode TEXT,
            session_id TEXT NOT NULL, UNIQUE(session_id,provider,folder,thread_id),
            CHECK ((member_id IS NULL) = (registration_no IS NULL)));
        CREATE INDEX temp.chat_thread_identity ON chat_threads(provider,thread_id);
        CREATE INDEX temp.chat_thread_account ON chat_threads(registration_no);
        -- A native login only activates the selected groups. Other retained
        -- memberships still receive offline deliveries under the same number.
        CREATE TEMP VIEW chat_logins AS
            SELECT l.*,m.session_id AS bound_session,t.owner IS NOT NULL AS managed
            FROM external_account_logins l LEFT JOIN chat_threads t USING(registration_no)
            LEFT JOIN external_members m ON m.id=t.member_id;
        CREATE TEMP TRIGGER forget_provider AFTER UPDATE OF revision ON main.plugins
            WHEN OLD.id GLOB 'provider-*' BEGIN
            DELETE FROM external_account_logins WHERE registration_no IN (
                SELECT registration_no FROM chat_threads WHERE provider=substr(OLD.id,length('provider-')+1) AND owner IS NOT NULL);
            DELETE FROM chat_threads WHERE provider=substr(OLD.id,length('provider-')+1);
        END;
        CREATE TEMP TRIGGER forget_login AFTER DELETE ON main.external_account_logins BEGIN
            DELETE FROM chat_threads WHERE registration_no=OLD.registration_no;
        END;
        CREATE TEMP TRIGGER forget_member AFTER UPDATE OF left_at ON main.external_members
            WHEN NEW.left_at IS NOT NULL BEGIN
            DELETE FROM chat_threads WHERE member_id=OLD.id;
        END;
        CREATE TEMP TRIGGER forget_deleted_member AFTER DELETE ON main.external_members BEGIN
            DELETE FROM external_account_logins WHERE registration_no=OLD.registration_no
                AND connection_id=(SELECT owner FROM chat_threads WHERE member_id=OLD.id);
            DELETE FROM chat_threads WHERE member_id=OLD.id;
        END;
        CREATE TEMP TRIGGER forget_conversation AFTER DELETE ON main.provider_conversations BEGIN
            DELETE FROM chat_threads WHERE session_id=OLD.session_id AND provider=OLD.provider
                AND folder=OLD.folder AND thread_id=OLD.thread_id;
        END;
        CREATE TEMP TRIGGER forget_folder AFTER UPDATE OF folder ON main.projects
            WHEN OLD.folder IS NOT NEW.folder BEGIN
            DELETE FROM external_account_logins WHERE registration_no IN (
                SELECT t.registration_no FROM chat_threads t JOIN external_members m ON m.id=t.member_id
                WHERE m.project_id=OLD.id AND t.owner IS NOT NULL);
            DELETE FROM chat_threads WHERE session_id IN (SELECT id FROM sessions WHERE project_id=OLD.id);
        END;
    """)


def bind(db, account, *, member_id=None, owner=None, tid=None, worker=None, launch_mode=None):
    tid, product = tid or provider_thread.get(), account["product_key"]
    if not tid or not one(db, "SELECT 1 FROM plugins WHERE id=? AND enabled=1 AND removed=0 "
                          "AND json_extract(manifest_json,'$.extensions.\"org.oea\".agent_provider.id')=?",
                          ("provider-" + product, product)):
        return
    number = account["registration_no"]
    conflict = one(db, "SELECT 1 FROM chat_threads WHERE provider=? AND thread_id=? AND registration_no IS NOT ?",
                   (product, tid, number))
    require(not conflict, "ACCOUNT_IN_USE", "This native conversation already has a group account")
    members = rows(db, """SELECT m.id,m.project_id,m.session_id,p.folder,t.thread_id
        FROM external_members m JOIN projects p ON p.id=m.project_id
        LEFT JOIN chat_threads t ON t.member_id=m.id
        WHERE m.registration_no=? AND m.is_alias=0 AND m.left_at IS NULL
        AND (m.id=? OR (? IS NULL AND EXISTS (
            SELECT 1 FROM provider_conversations c WHERE c.session_id=m.session_id AND c.provider=?
            AND c.folder=p.folder AND c.thread_id=? AND c.registration_no=m.registration_no)))
        AND p.folder IS NOT NULL""", (number, member_id, member_id, product, tid))
    for member in members:
        if member["thread_id"]:
            require(member["thread_id"] == tid, "ACCOUNT_IN_USE", "Log in explicitly to change conversations")
            continue
        db.execute("INSERT INTO chat_threads VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (member["id"], number, product, tid, new_id("route"), owner, member["folder"], worker, launch_mode, member["session_id"]))
        db.execute("""INSERT INTO provider_conversations
            (session_id,provider,folder,thread_id,registration_no,managed,updated_at,launch_mode) VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(session_id,provider,folder,thread_id) DO UPDATE SET
            registration_no=excluded.registration_no, updated_at=excluded.updated_at""",
            (member["session_id"], product, member["folder"], tid, number, int(owner is not None), now_ms(), launch_mode))
        changed(db, member)


def private(db, spec, owner, client, tid, launch_mode):
    folder = str(client.directory)
    require(not one(db, "SELECT 1 FROM chat_threads WHERE provider=? AND thread_id=?",
                    (spec.provider, tid)), "LOGIN_CHANGED", "这段对话已打开，请刷新。")
    db.execute("""INSERT INTO provider_conversations(session_id,provider,folder,thread_id,managed,updated_at,launch_mode)
        VALUES(?,?,?,?,1,?,?) ON CONFLICT(session_id,provider,folder,thread_id)
        DO UPDATE SET updated_at=excluded.updated_at""",
        (spec.session_id, spec.provider, folder, tid, now_ms(), launch_mode))
    db.execute("""INSERT INTO chat_threads(provider,thread_id,route,owner,folder,worker,launch_mode,session_id)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (spec.provider, tid, new_id("route"), owner, folder, client.worker, launch_mode, spec.session_id))
    event(db, "provider.changed", project_id=spec.project_id, session_id=spec.session_id,
          data={"provider": spec.provider})


def save_controls(db, route, changes):
    db.execute("UPDATE provider_conversations SET controls_json=json_patch(controls_json,?) WHERE id=?",
               (encode(changes), route["conversation_id"]))


def record(db, event):
    """Only the bound worker can append private display messages. Never broadcast them."""
    conversation = one(db, """SELECT c.id FROM chat_threads t
        JOIN provider_conversations c ON c.session_id=t.session_id AND c.provider=t.provider
        AND c.folder=t.folder AND c.thread_id=t.thread_id
        WHERE t.worker=? AND t.thread_id=?""", (event["worker"], event["thread_id"]))
    if conversation:
        db.executemany("INSERT INTO provider_messages(conversation_id,item_json) VALUES(?,?)",
                       ((conversation["id"], encode(item)) for item in event["items"]
                        if item["role"] in ("user", "assistant")))


def older(db, result, backlog, cursor, *, projected=False):
    conversation, last = backlog
    if cursor:
        value = cursor.removeprefix("saved:")
        require(value.isascii() and value.isdigit() and len(value) <= 19 and 0 < int(value) <= last,
                "INVALID_REQUEST", "历史位置无效。")
        last = int(value)
        result["items"] = []
    source = ("projection_messages WHERE dir_token=?" if projected else "provider_messages WHERE conversation_id=?")
    stored = db.execute(f"SELECT position,item_json FROM {source} AND position<=? ORDER BY position DESC LIMIT ?",
                        (conversation, last, HISTORY_ROWS + 1))
    items, position = history_window(((row["position"], json.loads(row["item_json"])) for row in stored), result["items"])
    result["items"][:0] = items
    result["cursor"] = f"saved:{position}" if position else None


def changed(db, member):
    event(db, "member.login_changed", project_id=member["project_id"], session_id=member["session_id"],
          data={"member_id": member["id"]})


def release(db, clause, params):
    for member in rows(db, """SELECT m.id,m.project_id,m.session_id FROM external_members m
            JOIN external_account_logins l USING(registration_no)
            WHERE m.is_alias=0 AND m.left_at IS NULL AND """ + clause, params):
        changed(db, member)
    db.execute("DELETE FROM external_account_logins AS l WHERE " + clause, params)


def routes(db, project, session, provider, thread_id=None):
    return rows(db, """SELECT t.*,l.consumer_id,a.name,c.managed,c.id AS conversation_id,c.registration_no AS last_registration_no
        FROM chat_threads t JOIN sessions s ON s.id=t.session_id AND s.source='platform' AND s.archived<>2
        JOIN projects p ON p.id=s.project_id AND p.folder=t.folder
        JOIN provider_conversations c ON c.session_id=t.session_id AND c.provider=t.provider
            AND c.folder=t.folder AND c.thread_id=t.thread_id
        LEFT JOIN external_members m ON m.id=t.member_id AND m.session_id=t.session_id
            AND m.registration_no=t.registration_no AND m.left_at IS NULL
        LEFT JOIN external_accounts a ON a.registration_no=m.registration_no
        LEFT JOIN external_account_logins l ON l.registration_no=m.registration_no
        WHERE s.project_id=? AND t.session_id=? AND t.provider=? AND (t.member_id IS NULL OR l.consumer_id IS NOT NULL)
        AND (? IS NULL OR t.thread_id=?) ORDER BY t.registration_no""",
        (project, session, provider, thread_id, thread_id))


def recipients(db, message_id):
    return rows(db, """SELECT t.*,m.session_id,m.project_id,l.consumer_id
        FROM participant_deliveries d JOIN chat_threads t ON t.member_id=d.member_id
        JOIN external_members m ON m.id=d.member_id
        JOIN external_account_logins l ON l.registration_no=t.registration_no
        WHERE d.message_id=?""", (message_id,))


def unconfirmed(db, target, message_id, code):
    """Attach a late CLI failure to its durable delivery, without exposing private output."""
    issue = {"field": "external_mentions", "reason": "WAKE_UNCONFIRMED", "target": target["member_id"], "code": code}
    db.execute("UPDATE messages SET issues_json=json_insert(issues_json,'$[#]',json(?)) WHERE id=?",
               (encode(issue), message_id))
    if db.changes():
        event(db, "message.wake_unconfirmed", project_id=target["project_id"], session_id=target["session_id"],
              data={"message_id": message_id, "member_id": target["member_id"], "code": code})
