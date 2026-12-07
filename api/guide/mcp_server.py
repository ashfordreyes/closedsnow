"""MCP tool server (ADR-0028). Run over stdio: python -m guide.mcp_server"""

from fastmcp import FastMCP

from . import tools

server = FastMCP("closedsnow-tools")


@server.tool
def get_conditions(resort: tools.Resort) -> tools.Conditions:
    """Latest station reading at the base and summit: temperature, humidity, wind, and how old the reading is."""
    return tools.get_conditions(resort)


@server.tool
def check_webcam(resort: tools.Resort, cam: str | None = None) -> tools.WebcamReading:
    """Newest webcam reading: snowmaking by area, and the whole-frame scene (skier count, bare ground, natural snow, snowcats, debris) when that model exists. Includes the reading's age and what was not checked."""
    return tools.check_webcam(resort, cam)


if __name__ == "__main__":
    server.run()
