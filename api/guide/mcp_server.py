"""MCP tool server (ADR-0028). Run over stdio: python -m guide.mcp_server"""

from fastmcp import FastMCP

from . import tools

server = FastMCP("closedsnow-tools")


@server.tool
def get_conditions(resort: tools.Resort) -> tools.Conditions:
    """Latest station reading at the base and summit: temperature, humidity, wind, and how old the reading is."""
    return tools.get_conditions(resort)


if __name__ == "__main__":
    server.run()
