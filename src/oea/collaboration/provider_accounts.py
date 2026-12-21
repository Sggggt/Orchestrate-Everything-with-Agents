"""Group account choices shared by the desktop and paired conversation views."""

from oea.contracts.errors import require
from oea.storage.persistence import event, now_ms, one, rows


def accounts(db, spec, limited, number=None):
    # A restricted pairing may only administer identities local to this project.
    return rows(db, """SELECT a.*, l.registration_no IS NOT NULL AS occupied,
        EXISTS (SELECT 1 FROM external_members m WHERE m.registration_no=a.registration_no
            AND m.is_alias=0 AND m.left_at IS NULL AND m.session_id<>:session) AS elsewhere
        FROM external_accounts a LEFT JOIN external_account_logins l USING(registration_no)
        WHERE a.product_key=:product AND a.deleted_at IS NULL
        AND (:number IS NULL OR a.registration_no=:number)
        AND (NOT :limited OR (
            (a.created_project=:project OR EXISTS (SELECT 1 FROM external_members m
                WHERE m.registration_no=a.registration_no AND m.is_alias=0 AND m.project_id=:project))
            AND (a.created_project IS NULL OR a.created_project=:project)
            AND NOT EXISTS (SELECT 1 FROM external_members m
                WHERE m.registration_no=a.registration_no AND m.is_alias=0 AND m.project_id<>:project)))
        ORDER BY a.registration_no""", {"session": spec.session_id, "project": spec.project_id,
                                        "product": spec.provider, "number": number, "limited": limited})


def account(db, spec, limited):
    matches = accounts(db, spec, limited, spec.registration_no)
    require(matches, "NOT_FOUND", "账号已删除或不可用，请刷新账号列表。")
    return matches[0]


def free(db, spec, limited):
    entry = account(db, spec, limited)
    require(not entry["occupied"] and not entry["elsewhere"], "ACCOUNT_IN_USE",
            "该账号正在使用或已加入其他群聊，请选择其他账号。")
    return entry


def choices(db, spec, limited):
    current = None
    if spec.thread_id:
        require(one(db, """SELECT 1 FROM provider_conversations c JOIN projects p ON p.folder=c.folder
                WHERE c.session_id=? AND c.provider=? AND c.thread_id=? AND p.id=?""",
                (spec.session_id, spec.provider, spec.thread_id, spec.project_id)),
                "NOT_FOUND", "当前群聊没有这条对话记录。")
        current = one(db, """SELECT t.registration_no,m.session_id FROM chat_threads t
            JOIN external_members m ON m.id=t.member_id WHERE t.provider=? AND t.thread_id=?
            ORDER BY m.session_id=? DESC LIMIT 1""", (spec.provider, spec.thread_id, spec.session_id))
    # Registrations are Host-wide. A conversation list is scoped to one group.
    bindings = {}
    for binding in rows(db, """SELECT t.registration_no,m.session_id,p.name AS project,s.name AS chat
            FROM chat_threads t JOIN external_members m ON m.id=t.member_id
            JOIN projects p ON p.id=m.project_id JOIN sessions s ON s.id=m.session_id
            WHERE t.provider=? AND s.source='platform' AND s.archived<>2
            AND (NOT ? OR m.project_id=?) ORDER BY m.session_id=? DESC,m.position""",
            (spec.provider, limited, spec.project_id, spec.session_id)):
        bindings.setdefault(binding["registration_no"], binding)
    result = []
    for entry in accounts(db, spec, limited):
        number = entry["registration_no"]
        same = bool(current and current["session_id"] == spec.session_id and current["registration_no"] == number)
        binding = bindings.get(number)
        location = None
        reason = ""
        if not same:
            if entry["occupied"]:
                if not binding:
                    reason = "external"
                elif binding["session_id"] == spec.session_id:
                    reason = "this_chat"
                else:
                    reason = "other_login"
                    location = {"project": binding["project"], "chat": binding["chat"]}
            elif entry["elsewhere"]:
                reason = "other_chat"
            elif current:
                reason = "bound"
        result.append({"registration_no": number, "name": entry["name"], "current": same,
                       "available": not reason, "reason": reason, "occupied": bool(entry["occupied"]),
                       "location": location})
    return {"items": result}


def manage(host, db, op, spec, limited, product):
    if op == "provider.account_create":
        entry = host.external_agents.create(db, spec.provider, product)
        db.execute("UPDATE external_accounts SET created_project=? WHERE registration_no=?",
                   (spec.project_id, entry["registration_no"]))
    else:
        entry = account(db, spec, limited)
    number = entry["registration_no"]
    if op == "provider.account_delete":
        require(not entry["occupied"], "ACCOUNT_IN_USE", "账号正在使用，请先退出登录。")
        require(not one(db, """SELECT 1 FROM input_requests
            WHERE recipient_registration_no=? AND state='pending' LIMIT 1""", (number,)),
            "ACCOUNT_IN_USE", "请先处理发给这个账号的待回复请求。")
        for member in rows(db, """SELECT * FROM external_members
                WHERE registration_no=? AND is_alias=0 AND left_at IS NULL""", (number,)):
            host.members.leave_account(db, member)
        db.execute("UPDATE external_accounts SET deleted_at=? WHERE registration_no=?", (now_ms(), number))
    else:
        name = host.redact(spec.name.strip())
        require(name and name.isprintable() and len(name) <= 80, "INVALID_REQUEST", "请输入有效的账号名称。")
        db.execute("UPDATE external_accounts SET name=? WHERE registration_no=?", (name, number))
        db.execute("UPDATE external_members SET name=? WHERE registration_no=? AND is_alias=0", (name, number))
    event(db, "member.account_changed", project_id=spec.project_id, session_id=spec.session_id,
          data={"registration_no": number})
    return {"registration_no": number}
