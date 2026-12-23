"""Just enough geometry to place a point in a district, with the standard
library only, so the gazetteer builds anywhere Python does.

Coordinates are plain degrees. Sierra Leone spans three degrees near the
equator, so nothing here is far enough apart for the curvature to matter.
"""
import math

#: Kilometres in a degree of latitude, and of longitude at 8.5 degrees north.
KM_PER_DEG_LAT = 110.6
KM_PER_DEG_LNG = 110.1

Point = tuple[float, float]


def polygons(geom: dict) -> list[list[list[Point]]]:
    """The polygons of a Polygon or MultiPolygon, each a list of rings."""
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    raise ValueError(f"not a polygon: {geom['type']}")


def distance_km(a: Point, b: Point) -> float:
    return math.hypot((a[0] - b[0]) * KM_PER_DEG_LNG, (a[1] - b[1]) * KM_PER_DEG_LAT)


def _signed_area(ring: list[Point]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:], strict=False)) / 2


def _crossings(rings: list[list[Point]], y: float) -> list[float]:
    """Where a horizontal line at `y` crosses the edges, in order of x."""
    xs = []
    for ring in rings:
        for (x0, y0), (x1, y1) in zip(ring, ring[1:], strict=False):
            if (y0 > y) != (y1 > y):
                xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    return sorted(xs)


def representative_point(geom: dict) -> Point:
    """A point certain to be inside, as near the middle as is simple to find:
    the centroid of the largest polygon, or, when that falls in a hole or
    outside a curved shape, the middle of the widest stretch level with it."""
    rings = max(polygons(geom), key=lambda p: abs(_signed_area(p[0])))
    outer = rings[0]
    area = _signed_area(outer)
    if area == 0:
        raise ValueError("a polygon with no area has no inside")
    cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(outer, outer[1:], strict=False):
        cross = x0 * y1 - x1 * y0
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    cx, cy = cx / (6 * area), cy / (6 * area)

    xs = _crossings(rings, cy)
    spans = list(zip(xs[::2], xs[1::2], strict=False))
    if any(a <= cx <= b for a, b in spans):
        return cx, cy
    a, b = max(spans, key=lambda s: s[1] - s[0])
    return (a + b) / 2, cy


class Locator:
    """Which unit a point is in.

    Every edge is filed under the narrow bands of latitude it passes through,
    so a lookup reads the few dozen edges level with the point instead of all
    forty thousand. That turns placing nine thousand points in pure Python
    from minutes into under a second.
    """

    BAND = 0.01

    def __init__(self, features: list[dict], key: str = "pcode"):
        self._units: list[tuple[str, dict[int, list[tuple[Point, Point]]]]] = []
        for f in features:
            bands: dict[int, list[tuple[Point, Point]]] = {}
            for poly in polygons(f["geometry"]):
                for ring in poly:
                    for a, b in zip(ring, ring[1:], strict=False):
                        lo, hi = sorted((a[1], b[1]))
                        for band in range(self._band(lo), self._band(hi) + 1):
                            bands.setdefault(band, []).append((tuple(a[:2]), tuple(b[:2])))
            self._units.append((f["properties"][key], bands))

    def _band(self, y: float) -> int:
        return math.floor(y / self.BAND)

    def find(self, p: Point) -> str | None:
        """The unit whose polygon holds the point, by counting how many edges
        lie to its east. None when it is in no unit."""
        x, y = p
        band = self._band(y)
        for code, bands in self._units:
            inside = False
            for (x0, y0), (x1, y1) in bands.get(band, ()):
                if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                    inside = not inside
            if inside:
                return code
        return None

    def nearest(self, p: Point, within_km: float) -> str | None:
        """The unit with the closest edge, if it is within `within_km`. For a
        village mapped a few metres off the coastline."""
        reach = math.ceil(within_km / KM_PER_DEG_LAT / self.BAND)
        band = self._band(p[1])
        best: tuple[float, str] | None = None
        for code, bands in self._units:
            for b in range(band - reach, band + reach + 1):
                for a, c in bands.get(b, ()):
                    d = self._to_edge(p, a, c)
                    if d <= within_km and (best is None or (d, code) < best):
                        best = (d, code)
        return best[1] if best else None

    @staticmethod
    def _to_edge(p: Point, a: Point, b: Point) -> float:
        px, py = p[0] * KM_PER_DEG_LNG, p[1] * KM_PER_DEG_LAT
        ax, ay = a[0] * KM_PER_DEG_LNG, a[1] * KM_PER_DEG_LAT
        dx, dy = b[0] * KM_PER_DEG_LNG - ax, b[1] * KM_PER_DEG_LAT - ay
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 == 0 else ((px - ax) * dx + (py - ay) * dy) / length2
        t = min(1.0, max(0.0, t))
        return math.hypot(px - ax - t * dx, py - ay - t * dy)
