#!/usr/bin/env python3
"""
Check a published point against the state its own row names, and fix it only when the fix is certain.

The published Latitude and Longitude columns always stay as published. Only the geometry changes: it is a
corrected point when, and only when, one of these fixes puts the point inside the stated state's LGD polygon
(tried in this order; the first that lands wins):

  fixed_dms    degrees-minutes(-seconds) text ("23 54.711", "74 41 25") read as decimal degrees (then swapped,
               if only the swap lands)
  fixed_swap   latitude and longitude swapped
  fixed_x10    a latitude that lost its tens digit place (Punjab 3.09 for 30.9)
  fixed_typo   a latitude ten degrees off (a one-digit typo: Delhi 38.59 for 28.59)

Every other point keeps its published place:
  ok             inside the stated state
  ok_coast       in no state polygon but within COAST_KM of the stated state (a coastal or river point)
  outside_state  inside another state (e.g. a station labelled Andhra Pradesh that lies in Telangana)
  outside_india  in no state polygon and not near the stated state
  no_point       the coordinates are not numbers, or lie far from India (|lat| > 40 or lon outside 60-100),
                 and no fix applies: no geometry

A fix is accepted at state level; whether it also lands in the stated district (a loose name match against LGD
districts) is recorded for the summary. State names are compared after normalising case, '&' and punctuation,
with aliases for renamed and merged states (STATE_ALIASES). An unknown state name stops the bake.
"""
from __future__ import annotations

import dataclasses
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

VALUES = ('ok', 'ok_coast', 'fixed_dms', 'fixed_swap', 'fixed_x10', 'fixed_typo', 'outside_state', 'outside_india',
          'no_point')
FIXED = tuple(v for v in VALUES if v.startswith('fixed_'))
COAST_KM = 5
KM_PER_DEGREE = 111.0
COLUMN = 'location_check'

_DNH_DD = 'dadra nagar haveli daman and diu'
# Normalised published name -> the normalised LGD state names a row with it may lie in. Andhra Pradesh is not
# widened to Telangana: a station labelled Andhra Pradesh in Telangana is outside_state, as published.
STATE_ALIASES: dict[str, tuple[str, ...]] = {
    'orissa': ('odisha',),
    'chandigarh ut': ('chandigarh',),
    'dadra and nagar haveli': (_DNH_DD,),
    'daman and diu': (_DNH_DD,),
    'dadra and nagar haveli and daman and diu': (_DNH_DD,),
    'andaman and nicobar islands': ('andaman and nicobar',),
    'pondicherry': ('puducherry',),
    'nct of delhi': ('delhi',),
    'uttaranchal': ('uttarakhand',),
    'jammu and kashmir': ('jammu and kashmir', 'ladakh'),        # Ladakh split from J&K in 2019
}
_NUMBER = re.compile(r'\d+(?:\.\d+)?')


class UnknownState(ValueError):
    """A row names a state that matches no LGD state and no alias."""


def norm(name: str | None) -> str:
    """Lower case, '&' as 'and', punctuation as spaces, spaces collapsed."""
    text = (name or '').lower().replace('&', ' and ')
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', text).split())


def state_keys(name: str | None) -> set[str]:
    n = norm(name)
    if n == norm('DADRA,NAGAR HAVELI,DAMAN & DIU'):
        return {_DNH_DD}
    return set(STATE_ALIASES.get(n, (n,)))


def parse_coord(text) -> tuple[float | None, bool]:
    """(decimal degrees, whether it was degrees-minutes(-seconds) text); (None, False) when neither."""
    if text is None:
        return None, False
    if isinstance(text, (int, float)):
        return float(text), False
    t = str(text).strip()
    try:
        return float(t), False
    except ValueError:
        pass
    parts = re.sub(r'[°º\'"′″:]', ' ', t).split()
    if 2 <= len(parts) <= 3 and all(_NUMBER.fullmatch(p) for p in parts):
        d, m, sec = (float(p) for p in (*parts, '0')[:3])
        if m < 60 and sec < 60:
            return d + m / 60 + sec / 3600, True
    return None, False


def _on_globe(lon: float, lat: float) -> bool:
    return -180 <= lon <= 180 and -90 <= lat <= 90


# A point outside this box is no place in or near India (owner, 12 Dec 2026): when no fix places it, it gets no
# geometry (a row publishing one number as both latitude and longitude lands near the pole).
NEAR_INDIA = {'lat': 40.0, 'lon': (60.0, 100.0)}


def _near_india(lon: float, lat: float) -> bool:
    return abs(lat) <= NEAR_INDIA['lat'] and NEAR_INDIA['lon'][0] <= lon <= NEAR_INDIA['lon'][1]


def _same_district(stated: str | None, found: str | None) -> bool:
    a, b = norm(stated).replace(' ', ''), norm(found).replace(' ', '')
    return bool(a) and bool(b) and (a[:5] == b[:5] or a in b or b in a)


class Places:
    """LGD state (and district) polygons for point lookups."""

    def __init__(self, states: Iterable[tuple[str, object]], districts: Iterable[tuple[str, str, object]] = ()):
        import shapely
        self.states = [(norm(n) if norm(n) != norm('DADRA,NAGAR HAVELI,DAMAN & DIU') else _DNH_DD, g)
                       for n, g in states]
        self.districts = [(d, g) for _, d, g in districts]
        self._st = shapely.STRtree([g for _, g in self.states])
        self._dt = shapely.STRtree([g for _, g in self.districts]) if self.districts else None
        self.names = {n for n, _ in self.states}

    @classmethod
    def from_parquet(cls, states: Path, districts: Path | None = None) -> Places:
        import duckdb
        from shapely import wkb
        con = duckdb.connect()
        con.execute('INSTALL spatial; LOAD spatial;')
        st = [(n, wkb.loads(bytes(g))) for n, g in con.execute(
            f"SELECT STNAME, ST_AsWKB(geometry) FROM read_parquet('{states}') WHERE geometry IS NOT NULL").fetchall()]
        dt = [] if districts is None else [(s, d, wkb.loads(bytes(g))) for d, s, g in con.execute(
            f"SELECT dtname, stname, ST_AsWKB(geometry) FROM read_parquet('{districts}') "
            "WHERE geometry IS NOT NULL").fetchall()]
        return cls(st, dt)

    def state_at(self, lon: float, lat: float) -> str | None:
        import shapely
        hits = self._st.query(shapely.Point(lon, lat), 'intersects')
        return self.states[hits[0]][0] if len(hits) else None

    def district_at(self, lon: float, lat: float) -> str | None:
        import shapely
        if self._dt is None:
            return None
        hits = self._dt.query(shapely.Point(lon, lat), 'intersects')
        return self.districts[hits[0]][0] if len(hits) else None

    def near(self, lon: float, lat: float, keys: set[str], km: float) -> bool:
        import shapely
        p = shapely.Point(lon, lat)
        return any(n in keys and g.distance(p) * KM_PER_DEGREE <= km for n, g in self.states)


@dataclasses.dataclass(frozen=True)
class Located:
    status: str
    lon: float | None
    lat: float | None
    district_match: bool | None = None


def check(lat_text, lon_text, state: str | None, district: str | None, places: Places) -> Located:
    """One row's location_check and the point its geometry takes."""
    want = state_keys(state) & places.names
    if not want:
        raise UnknownState(f'state {state!r} matches no LGD state: add it to STATE_ALIASES')
    lat, lat_dms = parse_coord(lat_text)
    lon, lon_dms = parse_coord(lon_text)
    if lat is None or lon is None:
        return Located('no_point', None, None)

    def found(status: str, x: float, y: float) -> Located:
        return Located(status, x, y, _same_district(district, places.district_at(x, y)))

    if lat_dms or lon_dms:
        tries = [('fixed_dms', lon, lat), ('fixed_dms', lat, lon)]
    else:
        if _on_globe(lon, lat):
            at = places.state_at(lon, lat)
            if at in want:
                return found('ok', lon, lat)
            if at is None and places.near(lon, lat, want, COAST_KM):
                return found('ok_coast', lon, lat)
        tries = [('fixed_swap', lat, lon), ('fixed_x10', lon, lat * 10), ('fixed_typo', lon, lat - 10),
                 ('fixed_typo', lon, lat + 10)]
    for status, x, y in tries:
        if _on_globe(x, y) and places.state_at(x, y) in want:
            return found(status, x, y)
    if lat_dms or lon_dms or not _near_india(lon, lat):
        return Located('no_point', None, None)
    return Located('outside_state' if places.state_at(lon, lat) else 'outside_india', lon, lat)


def summary(results: Iterable[Located]) -> dict:
    rs = list(results)
    counts = Counter(r.status for r in rs)
    fixed = [r for r in rs if r.status in FIXED]
    return {'counts': {v: counts.get(v, 0) for v in VALUES}, 'fixed': len(fixed),
            'fixed_in_stated_district': sum(1 for r in fixed if r.district_match)}


def note(s: dict, lat_col: str, lon_col: str) -> str:
    """The layer note's sentence on location_check: the counts, and that the published columns stay."""
    c = s['counts']
    counts = ', '.join(f'{v} {c[v]:,}' for v in VALUES if c.get(v))
    out = (f'Each point has a location_check, tested against LGD state boundaries: {counts}. A point is fixed '
           f'only when the fix lands inside the state its row names (degrees-minutes text read as degrees, '
           f'latitude and longitude swapped, a latitude missing its tens, or a latitude ten degrees off); the map '
           f'and downloads use the fixed point, and the {lat_col} and {lon_col} columns keep the published values.')
    if s['fixed']:
        out += f' {s["fixed_in_stated_district"]:,} of the {s["fixed"]:,} fixed points also land in the stated district.'
    meaning = {'ok_coast': f'ok_coast is in no state polygon but within {COAST_KM} km of the stated state',
               'outside_state': 'outside_state points lie in another state and stay where published',
               'outside_india': 'outside_india points lie outside India and stay where published',
               'no_point': 'no_point rows have no usable coordinates (not numbers, or far from India) and no point'}
    said = [text for v, text in meaning.items() if c.get(v)]
    return out + (' ' + '; '.join(said) + '.' if said else '')


def load_places(catalog_path: Path, work: Path | None = None) -> Places:
    """Places from the catalog's lgd_states and lgd_districts parquet, each fetched once into the work folder
    under its content-versioned name (a new version of either is fetched anew)."""
    import json

    import bake_formats
    import pipeline
    work = work or pipeline.work_dir('location_fix', 'LOCATION_FIX_WORK')
    catalog = json.loads(catalog_path.read_text())
    paths = []
    for layer in ('lgd_states', 'lgd_districts'):
        name = bake_formats.layer_url(catalog, layer, 'parquet').rsplit('/', 1)[-1]
        paths.append(bake_formats.fetch_layer_file(catalog_path, layer, 'parquet', work / name))
    return Places.from_parquet(*paths)


def locate_records(recs: list[dict], places: Places, lat_col: str, lon_col: str, state_col: str,
                   district_col: str | None) -> dict:
    """Give each record its location_check and checked point (`__x`, `__y`), its published columns untouched.
    Returns summary() with outside_state_pairs: {"<stated state> -> <LGD state found>": count}."""
    results, pairs = [], Counter()
    for r in recs:
        got = check(r.get(lat_col), r.get(lon_col), r.get(state_col), r.get(district_col) if district_col else None,
                    places)
        r[COLUMN], r['__x'], r['__y'] = got.status, got.lon, got.lat
        if got.status == 'outside_state':
            pairs[f'{r.get(state_col)} -> {places.state_at(got.lon, got.lat)}'] += 1
        results.append(got)
    return {**summary(results), 'outside_state_pairs': dict(pairs.most_common())}
