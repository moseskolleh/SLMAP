"""A raster layer's download COG as raster PMTiles, every pixel the colour the
legend gives its value. ROADMAP 3.6.

The map draws a raster layer from pre-coloured 256 px PNG tiles, and the
Legend draws a gradient over the manifest's palette and domain. Nothing on
screen can show the two disagreeing, so this module makes disagreement
impossible by construction and then checks that it did:

  spec_for      what to render, read from the manifest entry the Legend reads:
                its palette, domain and unit, never values written here
  render        the tiles, coloured only by palettes.colour_array, the
                legend's own rule, with palettes.render_contract written into
                the archive's metadata, where publish.py compares it with the
                manifest before anything is uploaded
  verify_tiles  every tile read back from the finished archive and checked,
                and thousands of pixels re-derived by an independent scalar
                path, before anything moves to pipeline/out/

WHY NOT AN EXISTING TOOL. rio-pmtiles wants three or four bands of RGB(A)
input, so the field would be coloured before it is downsampled; it resamples
bilinearly into 512 px tiles from the source's own overviews, warps each tile
from a buffered window, and truncates bounds with int(). tippecanoe makes
vector tiles only. The pip `pmtiles` package writes and reads the archive, so
the PMTiles CLI is not needed either.

WHAT A PIXEL IS. EPSG:4326 to Web Mercator is separable — x depends only on
longitude, y only on latitude — so every tile pixel's footprint is an
axis-aligned rectangle on the source grid, computed here with numpy on the
global pixel grid, with no GDAL warper:

  - at the native zoom (the first whose pixels are no wider than the
    source's), a pixel is the source pixel under its centre: every opaque
    pixel is exactly one exported number, the number the download holds;
  - below it, a pixel is the area-weighted mean of the valid source pixels
    in its footprint, computed directly from full resolution at every zoom
    (never cascaded from the zoom above, which counts some source pixels
    once and others four times), and drawn only where those valid pixels
    cover at least config.OVERVIEW_MIN_VALID_FRACTION of the footprint.
    Any part of the footprint outside the raster counts as not valid;
  - a pixel's value depends only on its global position, never on which tile
    computes it, so tiles cannot have seams.

Colour is applied after averaging, in data space. The mean of two ramp
colours across a stop is a colour the ramp does not have, and averaging RGBA
next to no-data makes partial alpha, which the map's layer opacity blends
into colours that stand for no value. The colour of a mean has a stated
meaning; a mean of colours has none. Alpha is 0 or 255, and a transparent
pixel is (0, 0, 0, 0).

A value outside the legend's domain is refused (DomainError), never clamped:
a clamped pixel is drawn as a number it is not.

The tiles are a pure function of the download COG — the file readers get —
and the manifest legend. That is what lets a palette or domain change
re-render the published layer without a new export.

Standard library only at import, like staging.py: numpy, rasterio, mercantile
and pmtiles are imported by the functions that need them.
"""
from __future__ import annotations

import hashlib
import math
import os
import random
import sys
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import palettes  # noqa: E402
import pmtiles_meta  # noqa: E402
import publish  # noqa: E402
import staging  # noqa: E402

#: Tile side in pixels: MapView's raster sources ask for 256 px tiles.
TILE = 256

#: Web Mercator stops short of the poles. Sierra Leone is nowhere near either;
#: a bound beyond this means the bounds are not what they should be.
MAX_LAT = 85.05

#: The deepest zoom native_maxzoom will name: pixels of a few centimetres.
MAX_ZOOM = 24

#: A data bound within this fraction of a tile of a tile edge is on that edge.
#: Floating point cannot place a latitude more exactly than this, and a strip
#: that thin holds no tile pixel's centre and no measurable share of its
#: footprint, so the tile beyond it would be empty either way.
EDGE_TOLERANCE = 1e-9

#: Source rows per step of the overview sums. Bounds the float64 temporaries
#: (a country-wide window is about 12,000 columns) without changing any sum
#: beyond rounding.
CHUNK_ROWS = 2048

#: How far past either end of the domain a drawn value may fall, as a fraction
#: of its width, before it is refused: floating-point rounding of a mean whose
#: inputs were all inside, and nothing else.
POSITION_SLACK = 1e-9

#: A footprint covered exactly OVERVIEW_MIN_VALID_FRACTION is drawn, whatever
#: the last bits of the floating-point sums say.
COVERAGE_SLACK = 1e-9

#: How close to a rounding tie, a coverage threshold or a source pixel edge
#: verify_tiles lets the tile and its independent re-derivation disagree:
#: only there can two correct computations differ in the last bits.
TIE = 1e-9

#: Pixels verify_tiles re-derives by the scalar path, spread over all zooms.
SAMPLES = 5000

#: How each zoom's pixels are made, as the archive records it. The methods
#: page's Processing section (ROADMAP 3.8) owes readers both rules.
RESAMPLING = {
    "maxzoom": "nearest",
    "overviews": "area-weighted mean of valid source pixels",
}


class SpecError(ValueError):
    """The manifest does not say how to colour this layer's tiles."""


class DomainError(ValueError):
    """A value to be drawn lies outside the legend's domain. Raised rather
    than clamped: a clamped pixel shows a number it is not."""


class TilesInvalid(Exception):
    """A rendered archive failed its read-back. Every problem found is in
    `problems`. Nothing is moved to pipeline/out/."""

    def __init__(self, problems: list[str] | str):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


# --- what to render -------------------------------------------------------------


@dataclass(frozen=True)
class RenderSpec:
    """Everything about a layer's tiles that is not its numbers."""

    layer_id: str
    #: The band drawn, found by its description.
    band: str
    #: Drawn value = stored value x scale. 100 draws a 0-1 fraction as a
    #: percentage; the download keeps the fraction.
    scale: float
    unit: str
    #: palettes.render_contract of the manifest's palette and domain.
    contract: dict
    rgb_stops: tuple[tuple[int, int, int], ...]
    minzoom: int
    maxzoom: int
    coverage_min: float
    #: The band of observation counts that makes a pixel valid, or None.
    count_band: str | None = "n_obs"
    min_count: int | None = C.MIN_VALID_OBSERVATIONS
    nodata: float = C.EXPORT_NODATA

    @property
    def domain(self) -> tuple[float, float]:
        lo, hi = self.contract["domain"]
        return lo, hi

    @property
    def zooms(self) -> range:
        return range(self.minzoom, self.maxzoom + 1)


def native_maxzoom(pixel_deg: float) -> int:
    """The smallest zoom whose tile pixels are no wider than the source's.

    For the 30 m export that is 13: its 18.9 m pixels show every exported
    pixel, where z12's 37.8 m would already be coarser than the data. A tile
    pixel's width in degrees of longitude is the same at every latitude, so
    the answer depends on the pixel size alone.
    """
    if not (isinstance(pixel_deg, int | float) and math.isfinite(pixel_deg) and pixel_deg > 0):
        raise ValueError(f"pixel size {pixel_deg!r} is not a positive number of degrees")
    for z in range(MAX_ZOOM + 1):
        if 360.0 / (TILE * 2**z) <= pixel_deg:
            return z
    raise ValueError(f"pixels of {pixel_deg!r} degrees are finer than zoom {MAX_ZOOM} shows")


def spec_for(
    manifest: dict,
    layer_id: str,
    pixel_deg: float,
    *,
    band: str = "frequency",
    scale: float = 100.0,
    count_band: str | None = "n_obs",
    min_count: int | None = C.MIN_VALID_OBSERVATIONS,
    doc: dict | None = None,
) -> RenderSpec:
    """How to render `layer_id`, from its manifest entry. ROADMAP 3.6.

    The palette, domain and unit are the manifest's — what Legend.tsx draws —
    never values written here. A raster layer without a palette or a domain
    is refused: the app's Legend would quietly fall back to `water` over
    [0, 1], and tiles rendered under any guess would not match it.

    `scale` 100 draws a 0-1 fraction as a percentage, so it is refused unless
    the unit says per cent and the domain lies within [0, 100]: anything
    else would multiply numbers that are not fractions. The keyword defaults
    are the flood layer's, the one raster layer the pipeline builds today.
    `doc` is the palettes file, data/palettes.json when None.
    """
    found = [l for l in manifest["layers"] if l["id"] == layer_id]
    if len(found) != 1:
        raise SpecError(f"the manifest has {len(found)} layers with id {layer_id!r}, not 1")
    layer = found[0]
    if layer.get("kind") != "raster":
        raise SpecError(f"{layer_id} is a {layer.get('kind')!r} layer, not a raster one")
    missing = [k for k in ("palette", "domain") if layer.get(k) is None]
    if missing:
        raise SpecError(
            f"{layer_id} has no {' or '.join(missing)} in the manifest. The Legend would "
            f"fall back to `water` over [0, 1]; tiles rendered under any guess would not "
            f"match it. Set both in data/manifest.json."
        )
    try:
        contract = palettes.render_contract(layer["palette"], layer["domain"], doc)
        rgb_stops = tuple(palettes.stops(layer["palette"], doc))
    except palettes.PaletteError as e:
        raise SpecError(f"{layer_id}: the manifest legend cannot be rendered: {e}") from e

    unit = layer.get("unit")
    if not isinstance(unit, str) or not unit:
        raise SpecError(f"{layer_id} has no unit; the Legend shows one beside the ramp")
    if not (isinstance(scale, int | float) and math.isfinite(scale) and scale > 0):
        raise SpecError(f"scale {scale!r} is not a positive number")
    lo, hi = contract["domain"]
    if scale == 100 and not (unit.startswith("%") and 0 <= min(lo, hi) <= max(lo, hi) <= 100):
        raise SpecError(
            f"{layer_id}: scale 100 draws a 0-1 fraction as a percentage, but the manifest "
            f"says unit {unit!r} over {[lo, hi]}. A percentage needs a unit starting '%' and "
            f"a domain within [0, 100]."
        )
    return RenderSpec(
        layer_id=layer_id,
        band=band,
        scale=float(scale),
        unit=unit,
        contract=contract,
        rgb_stops=rgb_stops,
        minzoom=C.TILE_MIN_ZOOM,
        maxzoom=max(C.TILE_MIN_ZOOM, native_maxzoom(pixel_deg)),
        coverage_min=C.OVERVIEW_MIN_VALID_FRACTION,
        count_band=count_band,
        min_count=min_count if count_band else None,
    )


# --- the global pixel grid ---------------------------------------------------------


def px(lon: float, z: int) -> float:
    """Global pixel x of a longitude at zoom z."""
    return (lon + 180.0) / 360.0 * TILE * 2**z


def py(lat: float, z: int) -> float:
    """Global pixel y of a latitude at zoom z (Web Mercator)."""
    return (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * TILE * 2**z


def lon_of(x: float, z: int) -> float:
    return x / (TILE * 2**z) * 360.0 - 180.0


def lat_of(y: float, z: int) -> float:
    return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / (TILE * 2**z)))))


def tile_range(bounds, z: int) -> tuple[range, range]:
    """The columns and rows of the zoom-z tiles that `bounds` (west, south,
    east, north, in degrees) overlaps: from floor(px(west) / 256) to
    ceil(px(east) / 256) - 1, and the same in y. A bound on a tile edge adds
    no tile beyond it, which is MapLibre's rule as well as mercantile's.
    """
    west, south, east, north = bounds
    if not (-180.0 <= west < east <= 180.0):
        raise ValueError(
            f"bounds {tuple(bounds)} do not run west to east inside [-180, 180]; a raster "
            f"crossing the antimeridian is not supported"
        )
    if not (-MAX_LAT < south < north < MAX_LAT):
        raise ValueError(f"bounds {tuple(bounds)} are not south to north inside +/-{MAX_LAT}")
    return (
        range(math.floor(px(west, z) / TILE + EDGE_TOLERANCE),
              math.ceil(px(east, z) / TILE - EDGE_TOLERANCE)),
        range(math.floor(py(north, z) / TILE + EDGE_TOLERANCE),
              math.ceil(py(south, z) / TILE - EDGE_TOLERANCE)),
    )


def expected_tiles(bounds, zooms) -> dict[int, list[tuple[int, int]]]:
    """Every tile the archive must hold, by zoom: all that the data bounds
    touch, transparent ones included. The app's pmtiles library returns no
    data for a missing tile, and what MapLibre then draws from a parent tile
    is untested; a present transparent tile has defined behaviour."""
    out = {}
    for z in zooms:
        xs, ys = tile_range(bounds, z)
        out[z] = [(x, y) for x in xs for y in ys]
    return out


# --- the source -------------------------------------------------------------------


def grid_bounds(west: float, north: float, a: float, e: float, width: int,
                height: int) -> tuple[float, float, float, float]:
    """(west, south, east, north) of a north-up grid of width x height pixels."""
    return west, north + e * height, west + a * width, north


@dataclass
class Source:
    """A layer's field on its own pixel grid: `values` (float32, 0 wherever
    not valid, so a sum needs no mask) and `valid`, with the grid's origin and
    pixel size. North-up: `e` is negative."""

    values: object
    valid: object
    west: float
    north: float
    a: float
    e: float

    @property
    def height(self) -> int:
        return self.values.shape[0]

    @property
    def width(self) -> int:
        return self.values.shape[1]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return grid_bounds(self.west, self.north, self.a, self.e, self.width, self.height)

    @classmethod
    def from_arrays(cls, values, valid, *, west: float, north: float, a: float,
                    e: float | None = None) -> Source:
        import numpy as np

        valid = np.asarray(valid, dtype=bool)
        values = np.where(valid, np.asarray(values, dtype=np.float32), np.float32(0))
        return cls(values, valid, west, north, a, -a if e is None else e)


def _band_index(src, name: str) -> int:
    matches = [i for i, d in zip(src.indexes, src.descriptions, strict=True) if d == name]
    if len(matches) != 1:
        raise SpecError(
            f"{Path(src.name).name} has {len(matches)} bands described {name!r} "
            f"(descriptions {src.descriptions}); which band to draw cannot be known"
        )
    return matches[0]


def _grid(src) -> tuple[float, float, float, float]:
    """(west, north, a, e) of an EPSG:4326 north-up file, refused otherwise:
    the pixel footprints below are exact only on such a grid."""
    t = src.transform
    if src.crs is None or src.crs.to_epsg() != C.EPSG:
        raise SpecError(f"{Path(src.name).name} is in {src.crs}, not EPSG:{C.EPSG}")
    if t.b != 0 or t.d != 0 or not t.a > 0 or not t.e < 0:
        raise SpecError(f"{Path(src.name).name} is not a north-up grid: {tuple(t)[:6]}")
    return t.c, t.f, t.a, t.e


def _out_of_domain(values, spec: RenderSpec):
    """(positions, bad mask) of drawn values: (value x scale - lo) / (hi -
    lo), palettes.position's arithmetic exactly, before its clamp."""
    import numpy as np

    lo, hi = spec.domain
    t = (np.asarray(values, dtype=np.float64) * spec.scale - lo) / (hi - lo)
    bad = ~np.isfinite(t) | (t < -POSITION_SLACK) | (t > 1.0 + POSITION_SLACK)
    return t, bad


def _domain_error(where: str, count: int, values, spec: RenderSpec) -> DomainError:
    import numpy as np

    v = np.asarray(values, dtype=np.float64) * spec.scale
    finite = v[np.isfinite(v)]
    extremes = (f"from {finite.min():g} to {finite.max():g}" if finite.size
                else "none of them finite")
    return DomainError(
        f"{count:,} {where} lie outside the legend's domain {list(spec.domain)} "
        f"{spec.unit!r} ({extremes}, x{spec.scale:g}). Refused, not clamped: a clamped pixel "
        f"is drawn as a number it is not. Widen the manifest domain or fix the data."
    )


def load_source(cog_path: Path, spec: RenderSpec) -> Source:
    """The drawn band of `cog_path` and its validity mask, in memory.

    Valid is: not the no-data value, and at least spec.min_count
    observations in spec.count_band. The export's own masking makes the
    second redundant; it is applied again so that a mask lost upstream can
    never paint a thinly observed pixel. The count band is read a strip at a
    time and never held whole: a country export is 555 MB a band.

    Every valid value is checked against the legend's domain before a single
    tile is drawn, and a value that is NaN or infinite is refused with it.
    """
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    with rasterio.open(cog_path) as src:
        west, north, a, e = _grid(src)
        bi = _band_index(src, spec.band)
        ci = _band_index(src, spec.count_band) if spec.count_band else None
        if src.nodatavals[bi - 1] != spec.nodata:
            raise SpecError(
                f"{Path(cog_path).name}'s {spec.band} band has no-data "
                f"{src.nodatavals[bi - 1]!r}, not {spec.nodata!r}"
            )
        values = np.empty((src.height, src.width), dtype=np.float32)
        valid = np.empty((src.height, src.width), dtype=bool)
        bad_count, bad_values = 0, []
        for r0 in range(0, src.height, staging.BLOCK):
            window = Window(0, r0, src.width, min(staging.BLOCK, src.height - r0))
            f = src.read(bi, window=window)
            ok = f != spec.nodata
            if ci is not None:
                ok &= src.read(ci, window=window) >= spec.min_count
            _, bad = _out_of_domain(f[ok], spec)
            if bad.any():
                bad_count += int(bad.sum())
                bad_values.append(f[ok][bad])
            values[r0:r0 + window.height] = np.where(ok, f, np.float32(0))
            valid[r0:r0 + window.height] = ok
    if bad_count:
        raise _domain_error(f"valid pixels of {Path(cog_path).name}", bad_count,
                            np.concatenate(bad_values), spec)
    return Source(values, valid, west, north, a, e)


# --- pixels ---------------------------------------------------------------------


@dataclass
class Pixels:
    """A block of tile pixels: the value drawn (the mean of the valid source
    pixels), the share of each footprint they cover, and whether it is drawn."""

    mean: object  # float64
    coverage: object  # float64
    opaque: object  # bool


def _overlaps(edges, k0: int, k1: int):
    """(len(edges) - 1, k1 - k0): the length of overlap of each destination
    interval [edges[i], edges[i + 1]] with each source pixel [k, k + 1], in
    source pixels."""
    import numpy as np

    k = np.arange(k0, k1, dtype=np.float64)
    lo = np.maximum(edges[:-1, None], k[None, :])
    hi = np.minimum(edges[1:, None], k[None, :] + 1.0)
    return np.clip(hi - lo, 0.0, None)


def _edges(source: Source, z: int, px0: int, py0: int, width: int, height: int, offset: float):
    """Source column and row coordinates of global pixel positions px0 +
    offset ... and py0 + offset ...: edges with offset 0 and n + 1 points,
    centres with offset 0.5 and n points."""
    import numpy as np

    world = TILE * 2**z
    gx = np.arange(width + (offset == 0), dtype=np.float64) + px0 + offset
    gy = np.arange(height + (offset == 0), dtype=np.float64) + py0 + offset
    lon = gx / world * 360.0 - 180.0
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1.0 - 2.0 * gy / world))))
    return (lon - source.west) / source.a, (lat - source.north) / source.e


def _nearest(source: Source, z: int, px0: int, py0: int, width: int, height: int) -> Pixels:
    import numpy as np

    cols, rows = _edges(source, z, px0, py0, width, height, 0.5)
    c, r = np.floor(cols), np.floor(rows)
    in_c = (c >= 0) & (c < source.width)
    in_r = (r >= 0) & (r < source.height)
    ci = np.clip(c, 0, source.width - 1).astype(np.intp)
    ri = np.clip(r, 0, source.height - 1).astype(np.intp)
    opaque = source.valid[np.ix_(ri, ci)] & in_r[:, None] & in_c[None, :]
    mean = np.where(opaque, source.values[np.ix_(ri, ci)].astype(np.float64), 0.0)
    return Pixels(mean, opaque.astype(np.float64), opaque)


def _area_mean(source: Source, spec: RenderSpec, z: int, px0: int, py0: int, width: int,
               height: int, chunk_rows: int) -> Pixels:
    import numpy as np

    cx, ry = _edges(source, z, px0, py0, width, height, 0.0)
    area = np.outer(np.diff(ry), np.diff(cx))
    num = np.zeros((height, width))
    den = np.zeros((height, width))
    k0, k1 = max(0, math.floor(cx[0])), min(source.width, math.ceil(cx[-1]))
    r0, r1 = max(0, math.floor(ry[0])), min(source.height, math.ceil(ry[-1]))
    if k1 > k0 and r1 > r0:
        wc_t = _overlaps(cx, k0, k1).T
        for s in range(r0, r1, chunk_rows):
            t = min(s + chunk_rows, r1)
            wr = _overlaps(ry, s, t)
            num += wr @ (source.values[s:t, k0:k1].astype(np.float64) @ wc_t)
            den += wr @ (source.valid[s:t, k0:k1].astype(np.float64) @ wc_t)
    coverage = den / area
    opaque = (den > 0) & (coverage >= spec.coverage_min - COVERAGE_SLACK)
    mean = np.divide(num, den, out=np.zeros_like(num), where=den > 0)
    return Pixels(mean, coverage, opaque)


def block_pixels(source: Source, spec: RenderSpec, z: int, px0: int, py0: int,
                 width: int = TILE, height: int = TILE, *,
                 chunk_rows: int = CHUNK_ROWS) -> Pixels:
    """The pixels of zoom z from global pixel (px0, py0), width x height of
    them. A pixel's value depends on its global position alone, so a tile is
    just a 256 x 256 block, and any two blocks agree where they overlap."""
    if z == spec.maxzoom:
        return _nearest(source, z, px0, py0, width, height)
    return _area_mean(source, spec, z, px0, py0, width, height, chunk_rows)


def tile_pixels(source: Source, spec: RenderSpec, z: int, x: int, y: int, *,
                chunk_rows: int = CHUNK_ROWS) -> Pixels:
    return block_pixels(source, spec, z, x * TILE, y * TILE, chunk_rows=chunk_rows)


def colourise(pixels: Pixels, spec: RenderSpec):
    """(h, w, 4) uint8 RGBA: an opaque pixel is palettes.colour_array of its
    position along the legend, alpha 255; every other pixel is (0, 0, 0, 0).

    The position is palettes.position's arithmetic; a position more than
    POSITION_SLACK outside [0, 1] raises DomainError, and only that rounding
    slack is clipped."""
    import numpy as np

    opaque = pixels.opaque
    rgba = np.zeros(opaque.shape + (4,), dtype=np.uint8)
    t, bad = _out_of_domain(pixels.mean[opaque], spec)
    if bad.any():
        raise _domain_error("tile pixels", int(bad.sum()), pixels.mean[opaque][bad], spec)
    rgba[opaque, :3] = palettes.colour_array(spec.rgb_stops, np.clip(t, 0.0, 1.0))
    rgba[opaque, 3] = 255
    return rgba


def encode_png(rgba) -> bytes:
    """A lossless RGBA PNG, written by GDAL: no Pillow, and no tIME chunk, so
    the same pixels always give the same bytes."""
    import numpy as np
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    h, w, _ = rgba.shape
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)  # a tile has no CRS of its own
        with MemoryFile() as mem:
            with mem.open(driver="PNG", width=w, height=h, count=4, dtype="uint8") as dst:
                dst.write(np.moveaxis(rgba, -1, 0))
            return mem.read()


def decode_png(data: bytes):
    """(bands, rows, cols) of a PNG, as GDAL reads it."""
    from rasterio.errors import NotGeoreferencedWarning
    from rasterio.io import MemoryFile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with MemoryFile(data) as mem, mem.open() as src:
            if src.driver != "PNG":
                raise ValueError(f"a {src.driver} image, not a PNG")
            return src.read()


# --- the archive ----------------------------------------------------------------


@dataclass(frozen=True)
class TileMeta:
    """What ties a render to its run, written into the archive's `slmap`
    block beside the render contract. publish.py reads period (to name the
    download) and source_sha256 (to match the download's)."""

    period: str
    params_hash: str
    #: staging.data_digest of the COG rendered: SLMAP_SOURCE_SHA256.
    source_sha256: str
    packager: str
    #: 'held: <reasons>' or 'cleared', as the download's SLMAP_GATE.
    gate: str
    #: The Earth Engine operation, or None once Earth Engine forgets it.
    ee_operation: str | None
    git_sha: str
    attribution: str

    def __post_init__(self):
        # The same patterns publish.py holds the archive to, so a run fails
        # here, before minutes of rendering, not at the publish check.
        if not publish._SHA256.fullmatch(self.source_sha256):
            raise ValueError(f"source_sha256 {self.source_sha256!r} is not a lower-case sha256")
        if not publish._PERIOD.fullmatch(self.period):
            raise ValueError(f"period {self.period!r} cannot name a download")


def attribution(credit: str, citation: str | None) -> str:
    """The archive's attribution: the data credit, then how to cite the
    layer, or that it cannot be cited yet."""
    return f"{credit}; {citation}" if citation else f"{credit}; unvalidated - see methods"


@dataclass(frozen=True)
class RenderReport:
    tiles_per_zoom: dict[int, int]
    #: sha256 of every tile's PNG bytes, by PMTiles tile id.
    tile_sha256: dict[int, str]
    bytes: int


def e7_bounds(bounds) -> tuple[int, int, int, int]:
    """The data bounds in the header's 1e-7 degree units, rounded outward."""
    west, south, east, north = bounds
    return (math.floor(west * 1e7), math.floor(south * 1e7),
            math.ceil(east * 1e7), math.ceil(north * 1e7))


def centre(bounds) -> tuple[float, float]:
    """config.CENTER, where the app opens, if the data cover it; otherwise
    (a Freetown canary) the middle of the data."""
    west, south, east, north = bounds
    lon, lat = C.CENTER
    if west <= lon <= east and south <= lat <= north:
        return lon, lat
    return (west + east) / 2, (south + north) / 2


def masking(spec: RenderSpec) -> dict:
    """What made a pixel transparent, as the archive records it."""
    return {
        "nodata": spec.nodata,
        "min_valid_observations": spec.min_count,
        "overview_min_valid_fraction": spec.coverage_min,
    }


def metadata(spec: RenderSpec, meta: TileMeta) -> dict:
    """The archive's JSON metadata. `slmap.render` is what publish.py checks
    against the manifest legend before upload."""
    return {
        "name": spec.layer_id,
        "attribution": meta.attribution,
        "type": "overlay",
        "format": "png",
        "tileSize": TILE,
        "slmap": {
            "layer_id": spec.layer_id,
            "period": meta.period,
            "params_hash": meta.params_hash,
            "source_sha256": meta.source_sha256,
            "packager": meta.packager,
            "gate": meta.gate,
            "ee_operation": meta.ee_operation,
            "git_sha": meta.git_sha,
            "render": spec.contract,
            "unit": spec.unit,
            "scale": spec.scale,
            "band": spec.band,
            "masking": masking(spec),
            "resampling": RESAMPLING,
        },
    }


def render(cog_path: Path, dst: Path, spec: RenderSpec, meta: TileMeta, *,
           chunk_rows: int = CHUNK_ROWS) -> RenderReport:
    """Render `cog_path` into a PMTiles archive at `dst`. ROADMAP 3.6.

    Every tile the data bounds touch, at every zoom from spec.minzoom to
    spec.maxzoom, transparent ones included, written in tile-id order so the
    archive is clustered. 256 px RGBA PNG, uncompressed by PMTiles (PNG is
    compressed already); gzip directories and metadata.

    The archive is built beside `dst` and moved there only when complete. It
    is not checked here: call verify_tiles, which reads it back, before
    moving it anywhere publish.py will see it. `dst` may not be under
    config.OUT for that reason.
    """
    import rasterio
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer

    dst = Path(dst)
    if dst.resolve().is_relative_to(C.OUT.resolve()):
        raise ValueError(
            f"{dst} is under {C.OUT}, which publish.py uploads. Render in config.WORK and "
            f"move the archive once verify_tiles has passed"
        )
    source = load_source(cog_path, spec)
    native = max(spec.minzoom, native_maxzoom(source.a))
    if native != spec.maxzoom:
        raise SpecError(
            f"{Path(cog_path).name} has {source.a!r} degree pixels, native at zoom {native}; "
            f"the spec was made for zoom {spec.maxzoom}"
        )
    bounds = source.bounds
    west, south, east, north = e7_bounds(bounds)
    lon, lat = centre(bounds)
    header = {
        "tile_type": TileType.PNG,
        "tile_compression": Compression.NONE,
        "internal_compression": Compression.GZIP,
        "min_zoom": spec.minzoom,
        "max_zoom": spec.maxzoom,
        "min_lon_e7": west,
        "min_lat_e7": south,
        "max_lon_e7": east,
        "max_lat_e7": north,
        "center_zoom": spec.minzoom,
        "center_lon_e7": round(lon * 1e7),
        "center_lat_e7": round(lat * 1e7),
    }

    per_zoom: dict[int, int] = {}
    shas: dict[int, str] = {}
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    try:
        # One GDAL environment for every PNG: opening one per tile costs more
        # than encoding it.
        with rasterio.Env(), part.open("wb") as f:
            writer = Writer(f)
            for z, tiles in expected_tiles(bounds, spec.zooms).items():
                for tid, x, y in sorted((zxy_to_tileid(z, x, y), x, y) for x, y in tiles):
                    pixels = tile_pixels(source, spec, z, x, y, chunk_rows=chunk_rows)
                    png = encode_png(colourise(pixels, spec))
                    writer.write_tile(tid, png)
                    shas[tid] = hashlib.sha256(png).hexdigest()
                per_zoom[z] = len(tiles)
            writer.finalize(header, metadata(spec, meta))
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return RenderReport(per_zoom, shas, dst.stat().st_size)


# --- the read-back ----------------------------------------------------------------


@dataclass
class Arrays:
    """The source as read for the scalar re-derivation: the drawn band and
    the count band as stored, with the grid."""

    f: object
    n: object | None
    west: float
    north: float
    a: float
    e: float

    @property
    def height(self) -> int:
        return self.f.shape[0]

    @property
    def width(self) -> int:
        return self.f.shape[1]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return grid_bounds(self.west, self.north, self.a, self.e, self.width, self.height)

    def is_valid(self, spec: RenderSpec, r: int, c: int) -> bool:
        v = float(self.f[r, c])
        return v != spec.nodata and (self.n is None or float(self.n[r, c]) >= spec.min_count)


def read_arrays(cog_path: Path, spec: RenderSpec) -> Arrays:
    import rasterio

    with rasterio.open(cog_path) as src:
        west, north, a, e = _grid(src)
        f = src.read(_band_index(src, spec.band))
        n = src.read(_band_index(src, spec.count_band)) if spec.count_band else None
    return Arrays(f, n, west, north, a, e)


def reference_pixel(arr: Arrays, spec: RenderSpec, z: int, x: int, y: int, i: int,
                    j: int) -> list[tuple[float, float | None]]:
    """Pixel (i, j) of tile z/x/y re-derived one source pixel at a time, as
    [(coverage, mean)], by a path that shares nothing with the vectorised
    one but the source grid: mercantile's Web Mercator tile bounds and its
    inverse projection, explicit overlaps in Python loops, math.fsum.

    At the native zoom the pixel is the source pixel under its centre. A
    centre within TIE of a source pixel edge could fairly be either
    neighbour, so each is returned.
    """
    import mercantile

    b = mercantile.xy_bounds(x, y, z)
    sx, sy = (b.right - b.left) / TILE, (b.top - b.bottom) / TILE

    def grid(fx: float, fy: float) -> tuple[float, float]:
        ll = mercantile.lnglat(b.left + fx * sx, b.top - fy * sy)
        return (ll.lng - arr.west) / arr.a, (ll.lat - arr.north) / arr.e

    if z == spec.maxzoom:
        cf, rf = grid(i + 0.5, j + 0.5)

        def near(v: float) -> list[int]:
            k = round(v)
            return [k - 1, k] if abs(v - k) <= TIE else [math.floor(v)]

        out = []
        for r in near(rf):
            for c in near(cf):
                if 0 <= r < arr.height and 0 <= c < arr.width and arr.is_valid(spec, r, c):
                    out.append((1.0, float(arr.f[r, c])))
                else:
                    out.append((0.0, None))
        return out

    c_lo, r_lo = grid(i, j)
    c_hi, r_hi = grid(i + 1, j + 1)
    weights, weighted = [], []
    for r in range(max(0, math.floor(r_lo)), min(arr.height, math.ceil(r_hi))):
        over_r = min(r + 1, r_hi) - max(r, r_lo)
        if over_r <= 0:
            continue
        for c in range(max(0, math.floor(c_lo)), min(arr.width, math.ceil(c_hi))):
            over_c = min(c + 1, c_hi) - max(c, c_lo)
            if over_c > 0 and arr.is_valid(spec, r, c):
                w = over_r * over_c
                weights.append(w)
                weighted.append(w * float(arr.f[r, c]))
    den = math.fsum(weights)
    coverage = den / ((c_hi - c_lo) * (r_hi - r_lo))
    return [(coverage, math.fsum(weighted) / den if den > 0 else None)]


def acceptable(candidates: list[tuple[float, float | None]], spec: RenderSpec) -> set[tuple]:
    """The RGBA values a correct tile may hold for a pixel re-derived as
    `candidates`: its colour by palettes.colour_at, or a neighbouring one
    only within TIE of a rounding tie or a stop; transparent, or opaque, only
    within TIE of the coverage threshold."""
    lo, hi = spec.domain
    out = set()
    for coverage, mean in candidates:
        drawn = {coverage >= spec.coverage_min - COVERAGE_SLACK}
        if abs(coverage - spec.coverage_min) <= TIE:
            drawn = {True, False}
        if False in drawn or mean is None:
            out.add((0, 0, 0, 0))
        if True in drawn and mean is not None:
            t = (mean * spec.scale - lo) / (hi - lo)
            for u in (t - TIE, t, t + TIE):
                out.add((*palettes.colour_at(spec.rgb_stops, u), 255))
    return out


def _samples(tiles: dict[int, list[tuple[int, int]]], bounds, count: int,
             seed: int) -> dict[tuple[int, int, int], list[tuple[int, int]]]:
    """`count` tile pixels spread evenly over the zooms, by tile: four in five
    at random points inside the data bounds, where the values are, and the
    rest anywhere in the archive, where transparency is checked too."""
    rng = random.Random(seed)
    west, south, east, north = bounds
    out: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
    for z, zt in tiles.items():
        here = set(zt)
        for k in range(math.ceil(count / len(tiles))):
            if k % 5:
                gx = px(rng.uniform(west, east), z)
                gy = py(rng.uniform(south, north), z)
                x, i = divmod(int(gx), TILE)
                y, j = divmod(int(gy), TILE)
                if (x, y) not in here:
                    continue  # within EDGE_TOLERANCE of an edge; no tile there
            else:
                x, y = rng.choice(zt)
                i, j = rng.randrange(TILE), rng.randrange(TILE)
            out[(z, x, y)].append((i, j))
    return out


@dataclass
class Verified:
    tiles: int
    opaque_pixels: int
    samples: int


class _Problems:
    """Problems by kind, each kind counted in full and quoted a few times."""

    QUOTE = 5

    def __init__(self):
        self.counts: Counter = Counter()
        self.quotes: dict[str, list[str]] = defaultdict(list)

    def add(self, kind: str, text: str):
        self.counts[kind] += 1
        if len(self.quotes[kind]) < self.QUOTE:
            self.quotes[kind].append(text)

    def lines(self) -> list[str]:
        out = []
        for kind, n in self.counts.items():
            more = f" (and {n - self.QUOTE} more)" if n > self.QUOTE else ""
            out.append(f"{kind}: {'; '.join(self.quotes[kind])}{more}")
        return out


def verify_tiles(dst: Path, spec: RenderSpec, report: RenderReport, cog_path: Path,
                 seed: int = 0, *, samples: int = SAMPLES) -> Verified:
    """Read the archive at `dst` back and check all of it. ROADMAP 3.6.

    Runs in the real job, before anything moves to pipeline/out/. Raises
    TilesInvalid listing every problem:

      - the file is no larger than config.MAX_ARTEFACT_BYTES;
      - the header, read with pmtiles_meta (the reader publish.py uses):
        PNG tiles, uncompressed; gzip directories and metadata; clustered;
        the spec's zooms; the COG's bounds, outward to 1e-7 degree;
      - the `slmap` metadata block: this spec's render contract, unit,
        scale, band and masking, and the digest of the COG's numbers;
      - the tiles, read with the pmtiles package: exactly the expected set,
        each once, each hashing to what render wrote — the Writer
        deduplicates tiles by Python's hash(), and this read-back is what
        makes that safe, so it must never be skipped for speed;
      - every tile decodes as 4 x 256 x 256 uint8, alpha is 0 or 255, a
        transparent pixel is (0, 0, 0, 0), and every opaque colour is one
        palettes.ramp_colours says the legend's ramp has;
      - `samples` pixels, seeded, re-derived by reference_pixel and matched
        within the tolerances acceptable() states.
    """
    import numpy as np
    from pmtiles.reader import MmapSource, all_tiles
    from pmtiles.tile import zxy_to_tileid

    dst = Path(dst)
    problems = _Problems()
    size = dst.stat().st_size
    if size > C.MAX_ARTEFACT_BYTES:
        problems.add("size", f"{size:,} bytes, over config.MAX_ARTEFACT_BYTES "
                             f"({C.MAX_ARTEFACT_BYTES:,})")
    if size != report.bytes:
        problems.add("size", f"{size:,} bytes, but render wrote {report.bytes:,}")

    arr = read_arrays(cog_path, spec)
    bounds = arr.bounds
    tiles = expected_tiles(bounds, spec.zooms)
    expected = {(z, x, y) for z, zt in tiles.items() for x, y in zt}

    try:
        h = pmtiles_meta.read_header(dst)
        meta = pmtiles_meta.read_metadata(dst, h)
    except pmtiles_meta.PMTilesError as e:
        raise TilesInvalid(f"{dst.name} cannot be read as PMTiles: {e}") from e
    lon, lat = centre(bounds)
    want = {
        "tile_type": pmtiles_meta.TILE_PNG,
        "tile_compression": pmtiles_meta.COMPRESSION_NONE,
        "internal_compression": pmtiles_meta.COMPRESSION_GZIP,
        "clustered": True,
        "min_zoom": spec.minzoom,
        "max_zoom": spec.maxzoom,
        "bounds": e7_bounds(bounds),
        "center": (spec.minzoom, round(lon * 1e7), round(lat * 1e7)),
        "addressed_tiles_count": len(expected),
    }
    got = {
        "tile_type": h.tile_type,
        "tile_compression": h.tile_compression,
        "internal_compression": h.internal_compression,
        "clustered": h.clustered,
        "min_zoom": h.min_zoom,
        "max_zoom": h.max_zoom,
        "bounds": (h.min_lon_e7, h.min_lat_e7, h.max_lon_e7, h.max_lat_e7),
        "center": (h.center_zoom, h.center_lon_e7, h.center_lat_e7),
        "addressed_tiles_count": h.addressed_tiles_count,
    }
    for k in want:
        if got[k] != want[k]:
            problems.add("header", f"{k} is {got[k]!r}, not {want[k]!r}")

    block = meta.get("slmap") if isinstance(meta.get("slmap"), dict) else {}
    expected_block = {
        "layer_id": spec.layer_id,
        "render": spec.contract,
        "unit": spec.unit,
        "scale": spec.scale,
        "band": spec.band,
        "masking": masking(spec),
        "resampling": RESAMPLING,
        "source_sha256": staging.data_digest(cog_path),
    }
    for k, v in expected_block.items():
        if block.get(k) != v:
            problems.add("metadata", f"slmap.{k} is {block.get(k)!r}, not {v!r}")
    if meta.get("format") != "png" or meta.get("tileSize") != TILE:
        problems.add("metadata", f"format {meta.get('format')!r} and tileSize "
                                 f"{meta.get('tileSize')!r}, not 'png' and {TILE}")
    if report.tiles_per_zoom != {z: len(zt) for z, zt in tiles.items()}:
        problems.add("report", f"render counted {report.tiles_per_zoom} tiles by zoom; the "
                               f"bounds give {({z: len(zt) for z, zt in tiles.items()})}")

    ramp = np.array(sorted(r << 16 | g << 8 | b
                           for r, g, b in palettes.ramp_colours(list(spec.rgb_stops))))
    sampled = _samples(tiles, bounds, samples, seed)
    seen: set[tuple[int, int, int]] = set()
    opaque_total = compared = 0
    with dst.open("rb") as f:
        for (z, x, y), data in all_tiles(MmapSource(f)):
            name = f"{z}/{x}/{y}"
            if (z, x, y) in seen:
                problems.add("tiles", f"{name} is addressed twice")
                continue
            seen.add((z, x, y))
            if (z, x, y) not in expected:
                problems.add("tiles", f"{name} is outside the data bounds")
                continue
            if hashlib.sha256(data).hexdigest() != report.tile_sha256.get(zxy_to_tileid(z, x, y)):
                problems.add("tile bytes", f"{name} is not the bytes render wrote")
            try:
                img = decode_png(data)
            except Exception as e:
                problems.add("tile decode", f"{name} does not decode: {e}")
                continue
            if img.shape != (4, TILE, TILE) or img.dtype != np.uint8:
                problems.add("tile shape", f"{name} is {img.shape} {img.dtype}")
                continue
            alpha = img[3]
            opaque = alpha == 255
            opaque_total += int(opaque.sum())
            if not np.isin(alpha, (0, 255)).all():
                problems.add("alpha", f"{name} has partial alpha, values "
                                      f"{sorted(set(np.unique(alpha)) - {0, 255})[:5]}")
            if img[:3, alpha == 0].any():
                problems.add("transparent", f"{name} has transparent pixels with colour")
            rgb = img[:3, opaque].astype(np.int64)
            codes = rgb[0] << 16 | rgb[1] << 8 | rgb[2]
            off = ~np.isin(codes, ramp)
            if off.any():
                c = int(codes[off][0])
                problems.add("off the ramp", f"{name} has {int(off.sum())} pixels in colours "
                                             f"the legend's ramp never shows, e.g. "
                                             f"#{c:06x}")
            for i, j in sampled.get((z, x, y), ()):
                pixel = tuple(int(v) for v in img[:, j, i])
                compared += 1
                ok = acceptable(reference_pixel(arr, spec, z, x, y, i, j), spec)
                if pixel not in ok:
                    problems.add("re-derived", f"{name} pixel ({i}, {j}) is {pixel}; the "
                                               f"scalar path gives {sorted(ok)}")
    for z, x, y in sorted(expected - seen):
        problems.add("missing", f"{z}/{x}/{y} is not in the archive")
    if problems.counts:
        raise TilesInvalid([f"{dst.name}: {p}" for p in problems.lines()])
    return Verified(tiles=len(seen), opaque_pixels=opaque_total, samples=compared)
