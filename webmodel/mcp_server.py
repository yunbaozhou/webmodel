"""Backward-compatible entry: MCP over stdio. Prefer `webmodel serve --stdio`."""
from .server import build_mcp

if __name__ == "__main__":
    build_mcp(stdio=True).run("stdio")
