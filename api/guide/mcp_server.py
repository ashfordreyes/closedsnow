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
def select_radar_station(station: str, product: tools.RadarProduct | None = None) -> tools.MapAction:
    """Load a NEXRAD radar site on the map by its four-letter id, for example KLWX, optionally showing a product. The page ignores an unknown id. This only asks."""
    return tools.select_radar_station(station, product)


@server.tool
def select_nearest_radar_station(resort: tools.Resort, product: tools.RadarProduct | None = None) -> tools.MapAction:
    """Load the NEXRAD radar site closest to a resort, optionally showing a product (reflectivity is dBZ). The page picks the site. This only asks."""
    return tools.select_nearest_radar_station(resort, product)


@server.tool
def set_basemap(basemap: tools.Basemap) -> tools.MapAction:
    """Change the map's basemap: standard, nasa, satellite, roads, or goes (GOES infrared satellite). The page applies it; this only asks."""
    return tools.set_basemap(basemap)


@server.tool
def set_radar_product(product: tools.RadarProduct) -> tools.MapAction:
    """Change the product of the radar site already loaded: reflectivity (dBZ), velocity, spectrum_width, differential_reflectivity, correlation_coefficient. This only asks."""
    return tools.set_radar_product(product)


@server.tool
def set_radar_elevation(degrees: float) -> tools.MapAction:
    """Show the radar sweep nearest this elevation angle (0 to 20 degrees) for the product on screen. This only asks."""
    return tools.set_radar_elevation(degrees)


@server.tool
def set_radar_opacity(value: float) -> tools.MapAction:
    """Set the radar layer's opacity, 0 (clear) to 1 (solid). This only asks."""
    return tools.set_radar_opacity(value)


if __name__ == "__main__":
    server.run()
