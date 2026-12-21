"""District boundaries: a bounding box plus, when known, its polygon (GeoJSON MultiPolygon coordinates)."""


def _in_ring(lon: float, lat: float, ring: list) -> bool:
    inside = False
    previous = ring[-1]
    for current in ring:
        (x1, y1), (x2, y2) = current[:2], previous[:2]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


def area_contains(area: dict, lat: float | None, lon: float | None) -> bool:
    """Whether a point is in the district. Without a polygon only the bounding box is checked."""
    if lat is None or lon is None:
        return False
    if not (area["south"] <= lat <= area["north"] and area["west"] <= lon <= area["east"]):
        return False
    polygons = area.get("polygon")
    if not polygons:
        return True
    return any(
        _in_ring(lon, lat, polygon[0]) and not any(_in_ring(lon, lat, hole) for hole in polygon[1:])
        for polygon in polygons
    )
