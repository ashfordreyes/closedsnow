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


@server.tool
def show_resort(resort: tools.Resort) -> tools.MapAction:
    """Move the dashboard map to a resort. The page applies it; this only asks."""
    return tools.show_resort(resort)


@server.tool
def set_map_layer(layer: tools.MapLayer, on: bool) -> tools.MapAction:
    """Turn a map overlay on or off: snow-squall, composite (radar mosaic), warnings, watches, outlook, mesoscale-discussions, cape, state-lines. The page applies it; this only asks."""
    return tools.set_map_layer(layer, on)


@server.tool
def select_radar_station(station: str) -> tools.MapAction:
    """Load a NEXRAD radar site on the map by its four-letter id, for example KLWX. The page ignores an unknown id. This only asks."""
    return tools.select_radar_station(station)


if __name__ == "__main__":
    server.run()
