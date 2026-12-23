"""FAO/IIASA GAEZ v5 rasters: which files, what their values mean, and a cached India clip of each.

Files are Cloud-Optimised GeoTIFFs in a public bucket (no login). Only the India window is read. Each clip is saved as
soon as it arrives, under a name that carries the source file's md5, so a stopped run continues where it stopped, a
second run downloads nothing, and a file FAO replaces is clipped again.

Values (GAEZ v5 Model Documentation, Module V, and each dataset's record in FAO's data catalogue):
    RES05-SXX, RES05-SXX30AS   suitability index 0..10000, "all land in grid cell" (5 arc-minutes, 30 arc-seconds).
                               SI = (90 VS + 70 S + 50 MS + 30 mS + 15 vmS) / 0.9 over the shares of the cell that are
                               very suitable, suitable, moderately, marginally and very marginally suitable.
    RES05-SX2                  share 0..10000 of the cell that is very suitable, suitable or moderately suitable:
                               land that can give 40% or more of the crop's maximum attainable yield.
    RES05-YXX                  average attainable yield of the best suitability class in the cell, kg/ha dry weight.
                               5 arc-minutes only: FAO publishes no such file at 30 arc-seconds.
    -9                         no data (sea and foreign water).
    -1                         only in the 30 arc-second irrigated files, and not in FAO's documentation: the cells
                               without cropland in GAEZ's own land cover (checked against LR-LCC class 2: cropland is
                               0% in all of them), which FAO says it does not rate for irrigation at 1 km.
"""
from __future__ import annotations

import base64
import os
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402
from grid_zones import Grid  # noqa: E402
from pipeline import log  # noqa: E402

BUCKET = 'fao-gismgr-gaez-v5-data'
STORAGE = 'https://storage.googleapis.com'
PERIOD = 'HP0120'                # climate 2001-2020
NODATA, NO_CROPLAND = -9, -1
WATER = {'rainfed': 'HRLM', 'irrigated': 'HILM'}       # both with high inputs

INDEX_5, SUITABLE_5, YIELD_5, INDEX_30 = 'RES05-SXX', 'RES05-SX2', 'RES05-YXX', 'RES05-SXX30AS'
# India and its islands, on the cell edges of both grids (68-98 E, 6-38 N)
WEST, NORTH, EAST, SOUTH = 68, 38, 98, 6
GRID_5 = Grid(WEST, NORTH, 1 / 12, (NORTH - SOUTH) * 12, (EAST - WEST) * 12)
GRID_30 = Grid(WEST, NORTH, 1 / 120, (NORTH - SOUTH) * 120, (EAST - WEST) * 120)
MAX_VALUE = {INDEX_5: 10000, SUITABLE_5: 10000, INDEX_30: 10000, YIELD_5: 40000}
GDAL_ENV = {'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR', 'GDAL_HTTP_TIMEOUT': '120', 'GDAL_HTTP_MAX_RETRY': '3',
            'GDAL_HTTP_RETRY_DELAY': '5', 'CPL_VSIL_CURL_ALLOWED_EXTENSIONS': '.tif'}


def grid_of(variable: str) -> Grid:
    return GRID_30 if variable.endswith('30AS') else GRID_5


def object_name(variable: str, crop: str, water: str) -> str:
    """The file's path in the bucket. `crop` is a GAEZ code, `water` a key of WATER."""
    return (f'DATA/GAEZ-V5/MAPSET/{variable}/GAEZ-V5.{variable}.{PERIOD}.AGERA5.HIST.{crop}.{WATER[water]}.tif')


def list_objects(variable: str) -> dict[str, dict]:
    """{object name: {md5, bytes, updated}} of the variable's 2001-2020 files, as the bucket lists them now."""
    out: dict[str, dict] = {}
    token = None
    while True:
        q = {'prefix': f'DATA/GAEZ-V5/MAPSET/{variable}/GAEZ-V5.{variable}.{PERIOD}.AGERA5.HIST.',
             'fields': 'items(name,md5Hash,size,updated),nextPageToken', **({'pageToken': token} if token else {})}
        page = pipeline.get_json(f'{STORAGE}/storage/v1/b/{BUCKET}/o?{urllib.parse.urlencode(q)}')
        for i in page.get('items', []):
            if i['name'].endswith('.tif'):
                out[i['name']] = {'md5': i['md5Hash'], 'bytes': int(i['size']), 'updated': i['updated']}
        token = page.get('nextPageToken')
        if not token:
            return out


def md5_tag(md5: str) -> str:
    """The bucket's base64 md5 as 8 hex digits, for a file name."""
    return base64.b64decode(md5).hex()[:8]


def clip_path(folder: Path, name: str, md5: str) -> Path:
    return folder / f'{Path(name).stem}.{md5_tag(md5)}.tif'


def check_clip(variable: str, a: np.ndarray, nodata: float | None) -> None:
    """Stop on a clip whose shape or values are not what the documentation says."""
    g = grid_of(variable)
    if a.shape != (g.rows, g.cols):
        raise ValueError(f'{variable}: clip is {a.shape}, expected {(g.rows, g.cols)}')
    if nodata != NODATA:
        raise ValueError(f'{variable}: no-data value is {nodata}, expected {NODATA}')
    allowed = (NODATA, NO_CROPLAND) if variable == INDEX_30 else (NODATA,)
    odd = np.unique(a[(a < 0) & ~np.isin(a, allowed)])
    if len(odd) or not np.isfinite(a).all() or a.max() > MAX_VALUE[variable]:
        raise ValueError(f'{variable}: unexpected values {odd[:5].tolist()}, max {a.max()}')
    if (a == NODATA).mean() > 0.6:
        raise ValueError(f'{variable}: {100 * (a == NODATA).mean():.0f}% of the window has no data')


def fetch_clip(folder: Path, name: str, md5: str) -> Path:
    """The India window of one file, read over HTTP and saved (atomically) unless already cached."""
    dest = clip_path(folder, name, md5)
    if dest.exists():
        return dest
    import rasterio
    from rasterio.windows import from_bounds
    variable = name.split('/')[3]

    def read() -> None:
        with rasterio.Env(**GDAL_ENV), rasterio.open(f'/vsicurl/{STORAGE}/{BUCKET}/{name}') as src:
            window = from_bounds(WEST, SOUTH, EAST, NORTH, src.transform).round_offsets().round_lengths()
            a = src.read(1, window=window)
            check_clip(variable, a, src.nodata)
            profile = {**src.profile, 'driver': 'GTiff', 'height': a.shape[0], 'width': a.shape[1],
                       'transform': src.window_transform(window), 'compress': 'deflate', 'tiled': True,
                       'blockxsize': 256, 'blockysize': 256}
        with pipeline.atomic_output(dest) as part, rasterio.open(part, 'w', **profile) as out:
            out.write(a, 1)
    pipeline.with_retries(read)
    return dest


def load(path: Path) -> np.ndarray:
    import rasterio
    with rasterio.open(path) as src:
        return src.read(1)


def fetch_all(folder: Path, wanted: list[tuple[str, str, str]], minutes: float, workers: int = 6) -> dict[str, dict]:
    """Clip every (variable, crop, water) in `wanted`; {object name: {md5, bytes, updated, clip}}. Stops with
    pipeline.OutOfTime at the time limit: what was clipped stays, a re-run continues."""
    deadline = pipeline.Deadline(minutes)
    folder.mkdir(parents=True, exist_ok=True)
    listed: dict[str, dict] = {}
    for v in dict.fromkeys(v for v, _, _ in wanted):
        listed.update(list_objects(v))
    names = [object_name(*w) for w in wanted]
    missing = [n for n in names if n not in listed]
    if missing:
        raise SystemExit(f'not in the bucket: {missing}')

    def one(name: str) -> tuple[str, bool]:
        had = clip_path(folder, name, listed[name]['md5']).exists()
        if not had:
            deadline.check(f'clipping {name}')
        fetch_clip(folder, name, listed[name]['md5'])
        return name, had

    done = 0
    stopped: pipeline.OutOfTime | None = None
    with ThreadPoolExecutor(workers) as pool:
        for f in as_completed([pool.submit(one, n) for n in names]):
            try:
                name, had = f.result()
            except pipeline.OutOfTime as e:
                stopped = e
                continue
            done += 1
            if not had or done == len(names):
                log(f'  {done}/{len(names)} {"cached" if had else "clipped"} {name.rsplit("/", 1)[1]}')
    if stopped:
        raise stopped
    return {n: {**listed[n], 'clip': os.path.basename(clip_path(folder, n, listed[n]['md5']))} for n in names}
