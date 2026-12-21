"""Bind OEA's existing MCP tools to the exact native ACP conversation."""
import sys
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError
from oea.interfaces.client import PlatformClient
from oea.interfaces.mcp import create_server


class SessionClient(PlatformClient):
    async def call(self, operation, params=None, **options):
        # Read once per operation. The worker removes the binding on close.
        try:
            tid = Path(sys.argv[2]).read_text(encoding="utf-8")
        except OSError:
            raise ToolError("This OEA conversation is no longer connected.") from None
        if not tid or len(tid) > 256 or not tid.isprintable():
            raise ToolError("No native OEA conversation is attached.")
        options.update(agent_name=sys.argv[1], provider_thread_id=tid)
        return await super().call(operation, params, **options)


if __name__ == "__main__":
    # Managed packages live under <data>/plugins/packages/<digest>/adapter.
    package = Path(__file__).resolve().parents[1]
    if package.parent.name != "packages" or package.parent.parent.name != "plugins":
        raise SystemExit("Install the OEA provider before launching its session tools.")
    host = package.parents[2]
    create_server(client_factory=lambda: SessionClient.from_data_dir(host)).run(transport="stdio")
