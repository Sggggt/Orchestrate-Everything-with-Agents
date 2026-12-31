"""Private Agent Provider v2 worker. Only this process imports the installed adapter."""

import asyncio
import importlib.util
import json
import os
import secrets
from pathlib import Path
import sys

# Run with isolated Python. Resolve the SDK from this installation, never the project.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from oea.contracts.errors import RuntimeFault
from oea.storage.persistence import encode


def write(packet):
    sys.stdout.buffer.write((encode(packet) + "\n").encode())
    sys.stdout.buffer.flush()


async def emit(event):
    write({"method": "event", "params": event})


async def dispatch(plugin, packet):
    try:
        plugin.commands = packet["params"].pop("_commands")
        plugin.projected_commands = packet["params"].pop("_projected_commands", False)
        plugin.managed_write = packet["params"].pop("_managed_write", False)
        result = await plugin.handle(packet["method"], packet["params"])
        write({"id": packet["id"], "result": result})
    except RuntimeFault as error:
        write({"id": packet["id"], "error": {"code": error.code, "message": error.safe_message}})
    except Exception:
        # Never serialize an adapter traceback, command line or credentials.
        write({"id": packet["id"], "error": {"code": "PROVIDER_ERROR", "message": "会话插件处理请求失败。"}})


async def serve():
    path = Path(sys.argv[1])
    spec = importlib.util.spec_from_file_location("oea_provider", path, submodule_search_locations=[str(path.parent)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    first = json.loads(sys.stdin.buffer.readline())
    protocol = first["params"].pop("protocol")
    if first["method"] != "initialize" or protocol not in (1, 2):
        return
    settings = first["params"]
    build = settings.pop("workspace_build", None)
    settings["directory"] = Path(settings["directory"])
    plugin = module.Provider(**settings, emit=emit)
    plugin.projected = bool(os.environ.get("OEA_PROJECTED_PROVIDER"))
    if build:
        plugin.workspace_build = build
    replies = {}

    async def workspace_call(method, **params):
        identity = secrets.token_hex(16)
        replies[identity] = future = asyncio.get_running_loop().create_future()
        try:
            write({"method": "workspace", "id": identity, "params": dict(params, action=method)})
            return await future
        finally:
            replies.pop(identity, None)

    if plugin.projected:
        plugin.workspace_call = workspace_call
    write({"id": first["id"], "result": {"protocol": protocol}})
    pending = set()
    try:
        while line := await asyncio.to_thread(sys.stdin.buffer.readline):
            packet = json.loads(line)
            if "method" not in packet:
                reply = replies.get(packet.get("id"))
                if reply and not reply.done():
                    if "error" in packet:
                        reply.set_exception(RuntimeFault(packet["error"], "Workspace action unavailable"))
                    else:
                        reply.set_result(packet["result"])
                continue
            task = asyncio.create_task(dispatch(plugin, packet))
            pending.add(task)
            task.add_done_callback(pending.discard)
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await plugin.close()


if __name__ == "__main__":
    asyncio.run(serve())
