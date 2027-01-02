"""Run with a Python interpreter that has the MCP SDK installed."""

from mcp.server.fastmcp import FastMCP


server = FastMCP("text-count")


@server.tool()
def count_text(text: str) -> dict[str, int]:
    """Count Unicode code points (including whitespace) and Python splitlines."""
    return {"characters": len(text), "lines": len(text.splitlines())}


if __name__ == "__main__":
    server.run(transport="stdio")
