"""Map file and content searches to ripgrep on the project computer."""

from oea.contracts.errors import RuntimeFault, require
from oea.storage.persistence import encode


def command(program, kind, args):
    require(kind in ("grep", "glob") and isinstance(args.get("pattern"), str) and args["pattern"],
            "INVALID_REQUEST", "Supply a search pattern")
    path = args.get("path") or "."
    require(isinstance(path, str) and path != "-", "INVALID_PATH", "Choose a project path")
    argv = [program or "rg", "--no-config", "--color=never", "--no-follow", "--glob=!.git"]
    if kind == "glob":
        return [*argv, "--files", "--glob=" + args["pattern"], "--", path]
    mode = args.get("output_mode", "files_with_matches")
    require(mode in {"content", "files_with_matches", "count"}, "INVALID_REQUEST", "Invalid search mode")
    if mode == "content":
        argv.extend(["--no-heading", "--with-filename"])
        if args.get("-n", True):
            argv.append("--line-number")
        for key, flag in (("context", "-C"), ("-C", "-C"), ("-B", "-B"), ("-A", "-A")):
            if key in args:
                require(type(args[key]) is int and args[key] >= 0, "INVALID_REQUEST", "Invalid search context")
                argv.extend((flag, str(args[key])))
    else:
        argv.append("--count" if mode == "count" else "--files-with-matches")
    if args.get("-i"):
        argv.append("--ignore-case")
    if args.get("multiline"):
        argv.extend(["--multiline", "--multiline-dotall"])
    for key in ("type", "glob"):
        if args.get(key):
            require(isinstance(args[key], str), "INVALID_REQUEST", "Invalid file selector")
            argv.append("--" + key + "=" + args[key])
    # option=value also protects patterns that look like CLI switches.
    return [*argv, "--regexp=" + args["pattern"], "--", path]


async def search(call, program, kind, args, identity):
    offset, limit = args.get("offset", 0), args.get("head_limit", 0)
    require(all(type(n) is int and n >= 0 for n in (offset, limit)), "INVALID_REQUEST", "Invalid search range")
    argv = command(program, kind, args)
    page = await call("exec_command", {"argv": argv, "yield_time_ms": 25000}, encode([kind, identity]))
    parts, lines, index = [], 0, 0
    while True:
        if page.get("error"):
            error = page["error"]
            raise RuntimeFault(error["code"], error.get("safe_message") or error.get("message") or "Search failed")
        require(page["state"] in ("running", "starting", "exited"), "UNCERTAIN", "Check the original command")
        text = page["stdout"]
        parts.append(text)
        lines += text.count("\n")
        if page["state"] == "exited":
            require(not page.get("termination") and page["exit_code"] in (0, 1),
                    "COMMAND_FAILED", page["stderr"].strip() or f"Search exited with code {page['exit_code']}")
            ref = next(r for r in page["output_refs"] if r["stream"] == "stdout")
            if (limit and lines > offset + limit) or page["stdout_next_offset"] >= ref["saved_bytes"]:
                break
        index += 1
        page = await call("write_stdin", {"command_session_id": page["command_session_id"],
                          "stdout_offset": page["stdout_next_offset"], "yield_time_ms": 25000},
                          encode([kind, identity, index]))
    rows = "".join(parts).splitlines()
    end = offset + limit if limit else len(rows)
    more = len(rows) > end
    return {"text": "\n".join(rows[offset:end]), "truncated": more or bool(ref["truncated"]),
            "next_offset": end if more else None}
