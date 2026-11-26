"""From an Earth Engine export in the staging bucket to a checked download COG.
ROADMAP 3.2, 7.4.

Earth Engine writes a run's export as one GeoTIFF or, split by fileDimensions,
as several, under the run's prefix in GCS_STAGING_BUCKET. This module turns
those objects into the file a reader downloads, and proves at every hop that
nothing was lost, added, moved or resampled on the way:

  list_staged         what is under the run's prefix: Earth Engine's files and
                      nothing else, none of them empty or older than the export
  download            exactly the generations listed, checksummed, after a
                      check that the runner's disk can hold the whole job
  inspect_tiles       the files' geotransforms tile one pixel grid exactly: no
                      gap, no overlap, nothing off by part of a pixel
  merge               one plain GeoTIFF of that grid. Earth Engine's files are
                      only ever opened read-only
  verify_structure    the mosaic is the grid the run asked for
  blocks              the mosaic in 512 x 512 blocks, for the value checks a
                      layer makes of its own numbers (flood/qc.py)
  data_digest         the identity of the numbers, whatever the file layout
  write_download_cog  the published download, checked against its source
  delete_staged       remove exactly the generations that were collected

Completeness is proven by geometry, never by counting files or parsing their
names: Earth Engine's naming of split files is assumed, not observed, and a
count says nothing about whether the files fit together.

Nothing here deletes a staged object except delete_staged, and the pipeline
calls that only once the artefacts built from them are published (or the
run's prefix must be cleared for a new export). A check that fails leaves the
staged export where it is, so a fix to this code never costs a re-export.

Work files go under config.WORK, never under config.OUT: publish.py uploads
whatever is in OUT. write_download_cog refuses a destination there.

Layer-agnostic: an ExportSpec says what bands, type and no-data value a
layer's export has. The flood layer's is flood.run.EXPORT.

Standard library only at import, like publish.py: rasterio, rio-cogeo and numpy
are imported by the functions that need them, so code the light test tier
imports can name this module's types.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

#: One degree of longitude at the equator, in metres (WGS 84). Earth Engine
#: is assumed to turn `scale` metres into degrees with it in EPSG:4326, which
#: the pixel-size check below holds a real export to, within 1%.
METRES_PER_DEGREE = 111319.49079327357

#: How far a mosaic's pixel width may be from scale_m / METRES_PER_DEGREE. A
#: 10 m / 30 m mix-up is a factor of 3; Earth Engine's exact constant is not.
PIXEL_SIZE_TOLERANCE = 0.01

#: The side of the merged file's tiles, of the download COG's, and of the
#: blocks the value checks stream. A country export is about 11,900 x 11,700
#: pixels: 552 such blocks.
BLOCK = 512

#: A split file's offset from the grid origin, in pixels, must be this close
#: to a whole number. Origins are floating point; anything further off is a
#: file on a different grid.
OFFSET_TOLERANCE = 1e-6

#: An object created this long before its export started is still accepted:
#: clock skew between Earth Engine and Cloud Storage, not an older export.
CLOCK_SKEW = timedelta(seconds=60)

#: Disk the runner must have free beyond three times the staged bytes (the
#: downloaded files, the merged file and the download COG at once).
DISK_HEADROOM_BYTES = 2 * 1024**3


class StagingError(Exception):
    """A staged export cannot be collected as it is. Every problem found is in
    `problems`. The staged objects are left in place."""

    def __init__(self, problems: list[str] | str):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


class ExportInvalid(StagingError):
    """The export is complete, but it is not what the run asked for, or its
    numbers break an invariant they must hold. Never published, never
    patched up here: the staged objects are kept for a person to look at.
    `report` is the layer's QC report, when the value checks got that far."""

    def __init__(self, problems: list[str] | str, report=None):
        super().__init__(problems)
        self.report = report


# --- what an export should be ----------------------------------------------------


@dataclass(frozen=True)
class Band:
    name: str
    #: Written as the band's UNITS tag, in the merged file and the download.
    units: str


@dataclass(frozen=True)
class ExportSpec:
    """What one layer's Earth Engine export holds: its bands in order, one
    data type and one no-data value for all of them, its CRS and the scale it
    was exported at."""

    bands: tuple[Band, ...]
    dtype: str = "float32"
    nodata: float = C.EXPORT_NODATA
    epsg: int = C.EPSG
    scale_m: float = C.EXPORT_SCALE_M

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(b.name for b in self.bands)

    @property
    def pixel_deg(self) -> float:
        return self.scale_m / METRES_PER_DEGREE


def _absent(descriptions) -> bool:
    return all(not d for d in descriptions)


# --- 1. what is staged -----------------------------------------------------------


@dataclass(frozen=True)
class StagedObject:
    """One object of an export, as it was listed. The generation is what every
    later read and delete is pinned to."""

    name: str
    generation: int
    size: int
    crc32c: str | None
    time_created: datetime | None

    @property
    def basename(self) -> str:
        return self.name.rsplit("/", 1)[-1]


def _uri(bucket, name: str) -> str:
    return f"gs://{bucket.name}/{name}"


def list_staged(bucket, run, op=None) -> list[StagedObject]:
    """The objects of `run`'s export, sorted by name. ROADMAP 3.2.

    Everything under run.prefix must be a file Earth Engine writes for it:
    `<object_stem>.tif`, or `<object_stem>-<10 digits>-<10 digits>.tif` per
    file of a split export, never both forms at once. Anything else under the
    prefix — an .aux.xml, a manual upload, an empty object — is an error that
    names it. If Earth Engine changed how it names files, the run must fail
    loudly, not see nothing and start another export.

    With `op`, the export's Earth Engine operation, an object created before
    the operation (less CLOCK_SKEW) is stale: left from an earlier export of
    the same name, not written by this one.

    The digits in a split file's name are not read: which is the row and
    which the column has never been observed. inspect_tiles places every file
    by its geotransform instead.

    An empty prefix gives [].
    """
    pattern = re.compile(re.escape(run.object_stem) + r"(-\d{10}-\d{10})?\.tif")
    objects, problems, forms = [], [], set()
    oldest = op.create_time - CLOCK_SKEW if op is not None else None

    for blob in bucket.list_blobs(prefix=run.prefix):
        uri = _uri(bucket, blob.name)
        m = pattern.fullmatch(blob.name)
        if m is None:
            problems.append(
                f"{uri} is not a file Earth Engine writes for {run.description}: expected "
                f"{run.object_stem}.tif or {run.object_stem}-<row>-<col>.tif. Remove it, or "
                f"teach list_staged Earth Engine's new naming"
            )
            continue
        if not blob.size:
            problems.append(f"{uri} is empty (0 bytes)")
            continue
        if oldest is not None and blob.time_created is not None and blob.time_created < oldest:
            problems.append(
                f"{uri} was created at {blob.time_created.isoformat()}, before export "
                f"{op.name} started at {op.create_time.isoformat()}: it is left from an "
                f"earlier export, not written by this one"
            )
            continue
        forms.add("split" if m.group(1) else "single")
        objects.append(StagedObject(
            name=blob.name,
            generation=int(blob.generation),
            size=int(blob.size),
            crc32c=blob.crc32c,
            time_created=blob.time_created,
        ))

    if len(forms) > 1:
        problems.append(
            f"gs://{bucket.name}/{run.prefix} holds both {run.object_stem}.tif and split "
            f"files: two exports were written under one name"
        )
    if problems:
        raise StagingError(problems)
    return sorted(objects, key=lambda o: o.name)


# --- 2. download -----------------------------------------------------------------


def download(bucket, objs: list[StagedObject], dest: Path) -> list[Path]:
    """Download `objs` into `dest` and return the local files, in order.

    Each object is read at the generation it was listed at, with Cloud
    Storage's CRC32C checked by the client. An export rewritten between the
    listing and the download fails the precondition rather than handing over
    a mixture of two exports; the next tick lists again. Each file is written
    as <name>.part and renamed only once complete and the size it was listed
    at, so a file in `dest` without the suffix is always whole; if any file
    fails, those already downloaded are removed too.

    Before any byte moves, `dest` must have room for the files three times
    over plus DISK_HEADROOM_BYTES: the downloads, the merged file and the
    download COG all exist at once. Running out half way through a country
    export would fail with a far less useful message.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    total = sum(o.size for o in objs)
    need = 3 * total + DISK_HEADROOM_BYTES
    free = shutil.disk_usage(dest).free
    if free < need:
        raise StagingError(
            f"{dest} has {free:,} bytes free; collecting {len(objs)} staged file(s) of "
            f"{total:,} bytes needs {need:,} (three times the files, plus "
            f"{DISK_HEADROOM_BYTES:,})"
        )

    paths: list[Path] = []
    try:
        for o in objs:
            final = dest / o.basename
            part = final.with_name(final.name + ".part")
            try:
                bucket.blob(o.name).download_to_filename(
                    str(part), if_generation_match=o.generation, checksum="crc32c")
            except BaseException as e:
                part.unlink(missing_ok=True)
                if getattr(e, "code", None) == 412:
                    raise StagingError(
                        f"{_uri(bucket, o.name)} was rewritten after it was listed at "
                        f"generation {o.generation}: an export is writing this run's "
                        f"files. Nothing was collected; the next tick lists them again"
                    ) from e
                raise
            got = part.stat().st_size
            if got != o.size:
                part.unlink()
                raise StagingError(
                    f"{_uri(bucket, o.name)} downloaded as {got:,} bytes, but was listed "
                    f"at {o.size:,}"
                )
            os.replace(part, final)
            paths.append(final)
    except BaseException:
        # All or nothing: half a collection must never be merged later as if
        # it were one.
        for p in paths:
            p.unlink(missing_ok=True)
        raise
    return paths


# --- 3. do the files tile one grid? ---------------------------------------------


@dataclass(frozen=True)
class FileWindow:
    """Where one staged file sits in the mosaic, in whole pixels."""

    path: Path
    row_off: int
    col_off: int
    height: int
    width: int


@dataclass(frozen=True)
class Grid:
    """The mosaic the staged files tile: CRS, pixel size, the north-west
    corner, size in pixels, and every file's window in it."""

    crs: str
    a: float  # pixel width, degrees
    e: float  # pixel height, degrees, negative: north-up
    c0: float  # west edge
    f0: float  # north edge
    width: int
    height: int
    windows: tuple[FileWindow, ...] = field(repr=False)

    @property
    def transform(self):
        from rasterio.transform import Affine

        return Affine(self.a, 0.0, self.c0, 0.0, self.e, self.f0)


def _band_problems(name: str, count: int, dtypes, nodatavals, spec: ExportSpec) -> list[str]:
    out = []
    if count != len(spec.bands):
        out.append(f"{name} has {count} band(s), not {len(spec.bands)} ({', '.join(spec.names)})")
    wrong = sorted({d for d in dtypes if d != spec.dtype})
    if wrong:
        out.append(f"{name} has {'/'.join(wrong)} band(s), not {spec.dtype}")
    if any(v is None or v != spec.nodata for v in nodatavals):
        out.append(
            f"{name} has no-data {list(nodatavals)}, not {spec.nodata} on every band: "
            f"masked pixels would read as numbers"
        )
    return out


def _description_problems(name: str, descriptions, spec: ExportSpec) -> list[str]:
    if _absent(descriptions) or tuple(descriptions) == spec.names:
        return []
    return [
        f"{name} has bands {tuple(descriptions)}, not {spec.names}: a band order this code "
        f"does not know"
    ]


def inspect_tiles(paths: Iterable[Path], spec: ExportSpec) -> Grid:
    """Prove that `paths` tile one pixel grid exactly, and return it.

    Every file must be in the spec's CRS, north-up, with the spec's bands,
    type and no-data; all must share one pixel size, and band descriptions
    must be the same in all of them or absent from all of them. Each file's
    offset from the north-west-most origin must be a whole number of pixels.
    The distinct column offsets then cut the mosaic into columns, and every
    file in a column must be exactly as wide as the gap to the next offset
    (the last reaching the edge); the same for rows; and every row-column cell
    must hold exactly one file. That is a proof of no gap and no overlap,
    whatever the files are named and however many there are.

    Every problem is collected before StagingError is raised. The placement
    checks run only once every file is on a common pixel size, because before
    that its offsets mean nothing.
    """
    import rasterio

    paths = [Path(p) for p in paths]
    if not paths:
        raise StagingError("there are no staged files to merge")

    problems: list[str] = []
    files = []
    for p in paths:
        try:
            with rasterio.open(p) as src:
                files.append((p, src.crs, src.transform, src.width, src.height, src.count,
                              src.dtypes, src.nodatavals, src.descriptions))
        except rasterio.errors.RasterioIOError as e:
            problems.append(f"{p.name} cannot be read as a GeoTIFF: {e}")

    for p, crs, t, _w, _h, count, dtypes, nodatavals, descriptions in files:
        if crs is None or crs.to_epsg() != spec.epsg:
            problems.append(f"{p.name} is in {crs}, not EPSG:{spec.epsg}")
        if t.b != 0 or t.d != 0:
            problems.append(f"{p.name} is rotated or sheared: {tuple(t)[:6]}")
        if not t.a > 0 or not t.e < 0:
            problems.append(f"{p.name} is not north-up: pixel size ({t.a}, {t.e})")
        problems += _band_problems(p.name, count, dtypes, nodatavals, spec)
        problems += _description_problems(p.name, descriptions, spec)

    sizes = sorted({(f[2].a, f[2].e) for f in files})
    if len(sizes) > 1:
        problems.append(
            "the files do not share one pixel size: "
            + ", ".join(f"{f[0].name} {(f[2].a, f[2].e)}" for f in files)
        )
    described = {tuple(f[8]) for f in files if not _absent(f[8])}
    if len(described) > 1 or (described and any(_absent(f[8]) for f in files)):
        problems.append("band descriptions differ between the files")
    if problems:
        raise StagingError(problems)

    [(a, e)] = sizes
    c0 = min(f[2].c for f in files)
    f0 = max(f[2].f for f in files)
    placed = []
    for p, _crs, t, w, h, *_ in files:
        col, row = (t.c - c0) / a, (t.f - f0) / e
        if abs(col - round(col)) > OFFSET_TOLERANCE or abs(row - round(row)) > OFFSET_TOLERANCE:
            problems.append(
                f"{p.name} is off the mosaic's pixel grid: it starts {col:.6f} columns and "
                f"{row:.6f} rows from the origin, not a whole number of pixels"
            )
            continue
        placed.append(FileWindow(p, round(row), round(col), h, w))
    if problems:
        raise StagingError(problems)

    width = _partition(placed, "col_off", "width", "column", problems)
    height = _partition(placed, "row_off", "height", "row", problems)
    cells = Counter((w.row_off, w.col_off) for w in placed)
    rows = sorted({w.row_off for w in placed})
    cols = sorted({w.col_off for w in placed})
    for r in rows:
        for c in cols:
            if cells[(r, c)] == 0:
                problems.append(
                    f"gap: no file covers the cell at row {r}, column {c} of the mosaic"
                )
            elif cells[(r, c)] > 1:
                names = [w.path.name for w in placed if (w.row_off, w.col_off) == (r, c)]
                problems.append(f"overlap: {len(names)} files start at row {r}, column {c}: "
                                f"{', '.join(names)}")
    if problems:
        raise StagingError(problems)

    return Grid(
        crs=f"EPSG:{spec.epsg}", a=a, e=e, c0=c0, f0=f0, width=width, height=height,
        windows=tuple(sorted(placed, key=lambda w: (w.row_off, w.col_off))),
    )


def _partition(placed: list[FileWindow], off: str, size: str, axis: str,
               problems: list[str]) -> int:
    """Check that every file along one axis is exactly as long as the gap to
    the next offset, and return the mosaic's length along it."""
    offsets = sorted({getattr(w, off) for w in placed})
    total = 0
    for i, o in enumerate(offsets):
        here = [w for w in placed if getattr(w, off) == o]
        lengths = sorted({getattr(w, size) for w in here})
        if i + 1 < len(offsets):
            gap = offsets[i + 1] - o
            for w in here:
                n = getattr(w, size)
                if n != gap:
                    kind = "overlap" if n > gap else "gap"
                    problems.append(
                        f"{kind}: {w.path.name} is {n} pixels in {size}, but the next "
                        f"{axis} of files starts {gap} pixels after it"
                    )
        elif len(lengths) > 1:
            problems.append(
                f"the last {axis} of files does not end at one edge: {size}s {lengths}"
            )
        else:
            total = o + lengths[0]
    return total


# --- 4. merge --------------------------------------------------------------------


def merge(grid: Grid, dst: Path, spec: ExportSpec, *, keep_sources: bool = False) -> Path:
    """Write `grid`'s files into one GeoTIFF at `dst`, and return it.

    A plain tiled GeoTIFF, not a COG, so it stays writable: 512 px tiles,
    DEFLATE with the floating-point predictor, BigTIFF if it might need it.
    Its bands are named and carry UNITS tags from the spec, whether or not
    Earth Engine named them (inspect_tiles has refused names that disagree).

    Each file's pixels are copied into its whole-pixel window. Not
    rasterio.merge: it places files by bounds computed in floating point and
    drops band descriptions. A single unsplit file goes through the same path,
    so Earth Engine's own COG is only ever opened read-only — opening a COG
    for update and writing into it rewrites tiles behind its overviews — and
    its overviews, made by whatever resampling Earth Engine chose, are left
    behind.

    The mosaic is written in strips of whole 512-row tiles, so every tile is
    written once. Once it is complete the downloaded files are deleted, unless
    `keep_sources`.
    """
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    profile = {
        "driver": "GTiff",
        "width": grid.width,
        "height": grid.height,
        "count": len(spec.bands),
        "dtype": spec.dtype,
        "crs": grid.crs,
        "transform": grid.transform,
        "nodata": spec.nodata,
        "tiled": True,
        "blockxsize": BLOCK,
        "blockysize": BLOCK,
        "compress": "DEFLATE",
        "predictor": 3,
        "BIGTIFF": "IF_SAFER",
    }
    try:
        with ExitStack() as stack:
            # Mode "r", and nothing else, ever: see the docstring.
            sources = [(w, stack.enter_context(rasterio.open(w.path, "r")))
                       for w in grid.windows]
            out = stack.enter_context(rasterio.open(part, "w", **profile))
            for r0 in range(0, grid.height, BLOCK):
                h = min(BLOCK, grid.height - r0)
                strip = np.full((len(spec.bands), h, grid.width), spec.nodata, dtype=spec.dtype)
                for w, src in sources:
                    top, bottom = max(r0, w.row_off), min(r0 + h, w.row_off + w.height)
                    if top < bottom:
                        strip[:, top - r0:bottom - r0, w.col_off:w.col_off + w.width] = src.read(
                            window=Window(0, top - w.row_off, w.width, bottom - top))
                out.write(strip, window=Window(0, r0, grid.width, h))
            for i, band in enumerate(spec.bands, start=1):
                out.set_band_description(i, band.name)
                out.update_tags(i, UNITS=band.units)
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if not keep_sources:
        for w in grid.windows:
            w.path.unlink(missing_ok=True)
    return dst


# --- 5. is it the grid the run asked for? ---------------------------------------


def structure_problems(path: Path, *, bbox, spec: ExportSpec) -> list[str]:
    """Everything about `path`'s grid and bands that differs from what a run
    over `bbox` exported at spec.scale_m should have produced.

    North-up square pixels within PIXEL_SIZE_TOLERANCE of scale_m in degrees,
    which catches a 10 m / 30 m mix-up; bounds covering `bbox` to within one
    pixel on every side (Earth Engine may pad an export by a pixel, so more
    is fine); the spec's band count, type and no-data; and band
    descriptions, where there are any, in the spec's order.
    """
    import rasterio

    path = Path(path)
    name = path.name
    with rasterio.open(path) as src:
        crs, t = src.crs, src.transform
        count, dtypes, nodatavals = src.count, src.dtypes, src.nodatavals
        descriptions, width, height = src.descriptions, src.width, src.height

    problems = []
    if crs is None or crs.to_epsg() != spec.epsg:
        problems.append(f"{name} is in {crs}, not EPSG:{spec.epsg}")
    if t.b != 0 or t.d != 0 or not t.a > 0 or not t.e < 0:
        problems.append(f"{name} is not north-up: its transform is {tuple(t)[:6]}")
    else:
        if not math.isclose(t.a, -t.e, rel_tol=OFFSET_TOLERANCE):
            problems.append(f"{name} has pixels {t.a} wide and {-t.e} tall, not square")
        want = spec.pixel_deg
        if abs(t.a / want - 1) > PIXEL_SIZE_TOLERANCE:
            problems.append(
                f"{name} has pixels {t.a:.9f} degrees wide, {t.a * METRES_PER_DEGREE:.1f} m at "
                f"the equator; the run exported at {spec.scale_m} m ({want:.9f} degrees)"
            )
        west, north = t.c, t.f
        east, south = west + width * t.a, north + height * t.e
        bw, bs, be, bn = bbox
        short = [side for side, gap in (("west", west - bw), ("south", south - bs),
                                        ("east", be - east), ("north", bn - north))
                 if gap > t.a]
        if short:
            problems.append(
                f"{name} covers ({west:.6f}, {south:.6f}, {east:.6f}, {north:.6f}), more than a "
                f"pixel short of the run's bbox {tuple(bbox)} on the {', '.join(short)}"
            )
    problems += _band_problems(name, count, dtypes, nodatavals, spec)
    problems += _description_problems(name, descriptions, spec)
    return problems


def verify_structure(path: Path, *, bbox, spec: ExportSpec) -> None:
    """Raise ExportInvalid listing every structure_problems() of `path`."""
    problems = structure_problems(path, bbox=bbox, spec=spec)
    if problems:
        raise ExportInvalid(problems)


def blocks(path: Path, size: int = BLOCK) -> Iterator[tuple[int, int, object]]:
    """(row offset, column offset, every band as one (count, h, w) array) for
    each size x size block of `path`, row by row: what the value checks
    stream, so a country export is never in memory whole."""
    import rasterio
    from rasterio.windows import Window

    with rasterio.open(path) as src:
        for r0 in range(0, src.height, size):
            for c0 in range(0, src.width, size):
                window = Window(c0, r0, min(size, src.width - c0), min(size, src.height - r0))
                yield r0, c0, src.read(window=window)


# --- 6. the identity of the numbers ----------------------------------------------


def data_digest(path: Path) -> str:
    """sha256 of what `path` says, independent of how the file is laid out.
    ROADMAP 3.6, 7.4.

    A canonical header — EPSG code, the six geotransform coefficients as
    repr() (exact), width, height, band count, data types and no-data
    values — then every band in turn, row-major, as little-endian values of
    its type, read in strips. Tiling, compression, overviews and tags do not
    change it; a moved origin or a single changed pixel does.

    It is SLMAP_SOURCE_SHA256: the download COG carries it, the tiles record
    the digest of the file they were rendered from, and publish.py refuses
    the pair if they differ.
    """
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    with rasterio.open(path) as src:
        header = {
            "epsg": src.crs.to_epsg() if src.crs else None,
            "transform": [repr(float(v)) for v in tuple(src.transform)[:6]],
            "width": src.width,
            "height": src.height,
            "count": src.count,
            "dtypes": list(src.dtypes),
            "nodata": [repr(v) for v in src.nodatavals],
        }
        h = hashlib.sha256(json.dumps(header, sort_keys=True, separators=(",", ":")).encode())
        for b in range(1, src.count + 1):
            for r0 in range(0, src.height, BLOCK):
                strip = src.read(b, window=Window(0, r0, src.width, min(BLOCK, src.height - r0)))
                h.update(np.ascontiguousarray(strip, dtype=strip.dtype.newbyteorder("<")))
    return h.hexdigest()


# --- 7. the download -----------------------------------------------------------------


def _inside(path: Path, root: Path) -> bool:
    return Path(path).resolve().is_relative_to(Path(root).resolve())


def write_download_cog(src: Path, dst: Path, tags: dict[str, str]) -> Path:
    """The download a reader gets: `src` as a cloud-optimized GeoTIFF at
    `dst`, carrying `tags`. ROADMAP 7.4.

    rio-cogeo's deflate profile with the floating-point predictor, 512 px
    blocks, BigTIFF if it might need it. The values are copied exactly,
    in the source's CRS and grid: web_optimized=False, because True
    reprojects. Overviews are NEAREST: an averaged observation count is not a
    count, and someone reading a zoomed-out view must never see a number that
    was not exported. Band descriptions and band tags (UNITS) come from
    `src`; `tags` are set at translation, because GDAL refuses to edit a
    finished COG in place.

    Then, before `dst` exists: rio-cogeo's strict validation passes with no
    warning; data_digest is the source's; CRS, transform, no-data, band
    descriptions, band tags and every one of `tags` read back as written.
    Any failure raises StagingError and leaves nothing at `dst`.

    `dst` may not be under config.OUT, which publish.py uploads: the download
    is built in config.WORK and moved there only once the tiles made from it
    have passed their checks too.
    """
    import rasterio
    from rio_cogeo.cogeo import cog_translate, cog_validate
    from rio_cogeo.profiles import cog_profiles

    src, dst = Path(src), Path(dst)
    if _inside(dst, C.OUT):
        raise StagingError(
            f"{dst} is under {C.OUT}, which publish.py uploads. Build the download in "
            f"config.WORK and move it once everything built from it has been checked"
        )
    not_text = sorted(k for k, v in tags.items() if not isinstance(v, str))
    if not_text:
        raise TypeError(f"tags must be text, and {not_text} are not")

    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    profile = cog_profiles.get("deflate")
    profile.update(predictor=3, blockxsize=BLOCK, blockysize=BLOCK, BIGTIFF="IF_SAFER")
    try:
        cog_translate(
            src, part, profile,
            overview_resampling="nearest",
            web_optimized=False,
            forward_band_tags=True,
            additional_cog_metadata=tags,
            quiet=True,
        )
        problems = []
        valid, errors, warnings = cog_validate(part, strict=True, quiet=True)
        if not valid or errors or warnings:
            problems.append(f"not a valid COG: {'; '.join(errors + warnings) or 'no reason given'}")
        with rasterio.open(src) as a, rasterio.open(part) as b:
            for what, x, y in (
                ("CRS", a.crs, b.crs),
                ("transform", tuple(a.transform), tuple(b.transform)),
                ("size", (a.width, a.height), (b.width, b.height)),
                ("no-data", a.nodatavals, b.nodatavals),
                ("band descriptions", a.descriptions, b.descriptions),
                ("band tags", [a.tags(i) for i in a.indexes], [b.tags(i) for i in b.indexes]),
            ):
                if x != y:
                    problems.append(f"its {what} is {y}, the source's {x}")
            written = b.tags()
        wrong = sorted(k for k, v in tags.items() if written.get(k) != v)
        if wrong:
            problems.append(f"tags {wrong} did not read back as written")
        if not problems:
            want, got = data_digest(src), data_digest(part)
            if got != want:
                problems.append(
                    f"its numbers have digest {got}, the source's {want}: the translation "
                    f"changed data"
                )
        if problems:
            raise StagingError([f"download COG {dst.name}: {p}" for p in problems])
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return dst


# --- 8. delete, only once published ------------------------------------------------


@dataclass
class Deleted:
    """What delete_staged did, object by object."""

    deleted: list[str] = field(default_factory=list)
    #: Already gone: an earlier finalize, or the bucket's lifecycle rule.
    gone: list[str] = field(default_factory=list)
    #: Rewritten since it was collected, by a newer export; left alone.
    kept: list[str] = field(default_factory=list)


def delete_staged(bucket, objs: Iterable[StagedObject | tuple[str, int]]) -> Deleted:
    """Delete exactly the generations of `objs` that were collected. ROADMAP 3.2.

    The pipeline calls this only after the artefacts built from them are
    published (finalize), on a run already published (DONE's sweep), or to
    clear the prefix for a new export when none is running — never after a
    failed check, so a fix never needs a re-export.

    Each delete is conditional on the generation: an object a newer export
    has written under the same name is kept, with a warning, because it is
    not what was collected. One already gone is fine, so finalizing twice is
    harmless. `objs` are StagedObjects or (name, generation) pairs, as the
    handoff between jobs records them.
    """
    report = Deleted()
    for o in objs:
        name, generation = (o.name, o.generation) if isinstance(o, StagedObject) else o
        try:
            bucket.blob(name).delete(if_generation_match=int(generation))
        except Exception as e:
            code = getattr(e, "code", None)
            if code == 404:
                report.gone.append(name)
            elif code == 412:
                report.kept.append(name)
                print(
                    f"WARNING: kept {_uri(bucket, name)}: it is no longer generation "
                    f"{generation}, the one collected; a newer export wrote it",
                    file=sys.stderr,
                )
            else:
                raise
        else:
            report.deleted.append(name)
    return report
