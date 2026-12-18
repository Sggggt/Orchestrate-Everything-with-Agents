"""Bounded presentation of public summaries and tool receipts for one instance."""

import json
from pathlib import Path

from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import encode, rows


def summary(identity, text, state, sequence, time=0):
    return {"role": "activity", "id": "summary." + identity, "kind": "reasoning", "title": "思考摘要",
            "text": text, "time": time, "state": state, "sequence": sequence}


def _tail(path: Path):
    try:
        with path.open("rb") as stream:
            end = stream.seek(0, 2)
            stream.seek(max(0, end - 8192))
            return ("…\n" if end > 8192 else "") + stream.read(8192).decode("utf-8", "replace")
    except FileNotFoundError:
        return ""


def _tool(host, row):
    name, identity = row["name"], row["id"]
    command = name in {"exec_command", "write_stdin"}
    state = {"intent": "running", "dispatched": "running", "needs_review": "unknown"}.get(row["state"], row["state"])
    parts = []
    if command:
        if row["command"]:
            parts.append(row["command"])
        elif row["argv"]:
            parts.append(" ".join(json.loads(row["argv"]))[:4096])
        code = row["exit_code"]
        output = [row["stdout"], row["stderr"]]
        # A yielded command may outlive its original tool receipt. Read the
        # original capture, never execute a command to reconstruct its output.
        if name == "exec_command" and (state == "running" or row["command_state"] == "running"):
            sessions = host.command_sessions
            try:
                record = sessions.load(identity, row["run_id"])
            except RuntimeFault as error:
                if error.code != "COMMAND_NOT_FOUND":
                    raise
                if row["command_state"] == "running":
                    state = "unknown"
            else:
                state, code = record["state"], record["exit_code"]
                if state == "exited":
                    state = "completed" if code == 0 and not record["termination"] else "failed"
                directory = sessions.directory(identity)
                output = [_tail(directory / (label + ".bin")) for label in ("stdout", "stderr")]
        parts.extend(value for value in output if value)
        if code is not None:
            parts.append(f"退出码 {code}")
    elif row["result_text"]:
        parts.append(row["result_text"])
    if row["error"]:
        parts.append(row["error"])
    if row["command_state"] == "unknown":
        state = "unknown"
    elif row["failed"]:
        state = "failed"
    return {"role": "activity", "id": identity, "kind": "command" if command else "tool",
            "title": name, "text": "\n".join(parts), "state": state, "time": row["created_at"]}


def activities(db, host, run_ids, *, since=0, before=None, action_ids=None):
    if not run_ids:
        return []
    # run_ids come from the scope-checked history page or subscription, never from the phone.
    where = "run_id IN (SELECT value FROM json_each(?)) AND created_at>=?"
    params = [encode(list(run_ids)), since]
    if before is not None:
        where += " AND created_at<?"
        params.append(before)
    if action_ids is not None:
        where += " AND id IN (SELECT value FROM json_each(?))"
        params.append(encode(list(action_ids)))
    tools = rows(db, f"""SELECT id,run_id,name,state,created_at,
        CASE WHEN name='exec_command' THEN substr(json_extract(input_json,'$.command'),1,4096) END AS command,
        CASE WHEN name='exec_command' THEN json_extract(input_json,'$.argv') END AS argv,
        json_extract(result_json,'$.isError') AS failed, json_extract(result_json,'$.state') AS command_state,
        json_extract(result_json,'$.exit_code') AS exit_code,
        substr(json_extract(result_json,'$.stdout'),-8192) AS stdout,
        substr(json_extract(result_json,'$.stderr'),-8192) AS stderr,
        substr(coalesce(json_extract(result_json,'$.text'),json_extract(result_json,'$.content[0].text')),1,2048) AS result_text,
        substr(coalesce(json_extract(error_json,'$.safe_message'),json_extract(result_json,'$.error.safe_message')),1,2048) AS error
        FROM actions WHERE {where} AND name!='model.complete' ORDER BY created_at DESC,rowid DESC LIMIT 256""", params)
    items = [_tool(host, row) for row in reversed(tools)]
    if action_ids is None:
        # Only explicitly public reasoning summaries. Never project continuation
        # data, signed/encrypted blocks, provider internals or model input.
        summaries = rows(db, f"""SELECT id,created_at,state,
            (SELECT group_concat(json_extract(d.value,'$.summary'),'') FROM
             json_each(a.result_json,'$.message.reasoning_details') d
             WHERE d.type='object' AND json_extract(d.value,'$.type')='reasoning.summary'
             AND json_type(d.value,'$.summary')='text') AS summary
            FROM actions a WHERE {where} AND name='model.complete'
            AND json_extract(input_json,'$.purpose')='model' AND result_json IS NOT NULL
            ORDER BY created_at DESC,rowid DESC LIMIT 256""", params)
        for row in summaries:
            if row["summary"]:
                items.append(summary(row["id"], row["summary"][:8192], row["state"], 0, row["created_at"]))
    return items
