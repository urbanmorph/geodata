#!/usr/bin/env python3
"""
The name index behind the search box on every map page: one file per layer on R2, read in small pieces.

scripts/layer_search.json says, per layer, which column names a place (`name`), which others find it too
(`also`: codes, other spellings), what to show under it (`context`; '@district' looks the district up from the
place's position) and a word to put before a bare number (`label`: "Ward 12"). A layer whose features carry no
name says {"none": why}. A list in place of a column means the first of them that has a value.

The file: entries sorted by search key, cut into gzipped blocks of about BLOCK_BYTES, then a gzipped directory
(the first key and the size of each block). The page reads the directory, finds the block its search falls in and
reads that one with a range request (web/src/name-index.ts), so a search costs two small reads whether the layer
has 24 places or 50 lakh. An entry is [key, kind, name, context, w, s] for a point, [..., w, s, e, n] for a
shape, and may end with the other name or code it was found by. kind: 0 the whole name, 1 a later word of it,
2 another name or code. {"pieces": true} marks a layer that draws one thing in parts (a road, a forest).

The key is name_key (shared/name_key_cases.json). A later word shared by over COMMON_WORD places of a layer
("nagar") is left out: it finds nothing in particular. The data decides that, not a list of words.

web/public/api-data/name-index/<id>.json (committed) names the file, its directory and the parquet it was baked
from (and the district file, when it looks districts up);
web/tests/name-index-fresh.test.ts fails when a layer has no line in layer_search.json or a stale index.

Run (R2 creds in the env for upload):
    python3 -u scripts/bake_name_index.py bake [--upload] [--layers id ...] [--minutes 300]   # missing or stale
    python3 -u scripts/bake_name_index.py upload
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from bake_filter_stats import CATALOG, source_of  # noqa: E402
from pipeline import log  # noqa: E402

SPEC = HERE / 'layer_search.json'
MANIFESTS = HERE.parent / 'web' / 'public' / 'api-data' / 'name-index'
WORK = pipeline.work_dir('name_index', 'NAME_INDEX_WORK')
R2_PREFIX = 'name-index'
VERSION = 2
BLOCK_BYTES = 64 * 1024
COMMON_WORD = 1000
MAX_NAME = 90
MAX_LATER_WORDS = 7
DISTRICT = '@district'


def q(col: str) -> str:
    return '"' + col.replace('"', '""') + '"'


def key_sql(expr: str) -> str:
    """build_wards_derived.name_key in SQL (DuckDB's regexes have no back-references: a letter at a time)."""
    out = f"replace(replace(regexp_replace(lower({expr}), '[^a-z0-9]+', '', 'g'), 'ee', 'i'), 'oo', 'u')"
    for ch in 'abcdefghijklmnopqrstuvwxyz':
        out = f"regexp_replace({out}, '{ch}{ch}+', '{ch}', 'g')"
    return out


def value_sql(col: str | list[str]) -> str:
    """A column (or the first of several with a value) as trimmed text; 12.0 reads 12; '' and NULL are none."""
    parts = [f"nullif(regexp_replace(regexp_replace(trim({q(c)}::VARCHAR), '\\s+', ' ', 'g'), '^(\\d+)\\.0$', '\\1'), '')"
             for c in ([col] if isinstance(col, str) else col)]
    return f"coalesce({', '.join(parts)})" if len(parts) > 1 else parts[0]


def columns_of(spec: dict) -> list[str]:
    out: list[str] = []
    for c in [spec['name'], *spec.get('also', []), *spec.get('context', [])]:
        out += [x for x in ([c] if isinstance(c, str) else c) if x != DISTRICT]
    return list(dict.fromkeys(out))


def load(con, source: str, spec: dict, districts: str | None) -> None:
    """Table `places`: one row per name in one place, its context, extent and other names."""
    context = [c for c in spec.get('context', []) if c != DISTRICT]
    also = spec.get('also', [])
    label = spec.get('label')
    name = value_sql(spec['name'])
    if label:  # "Ward 12", but "Ward 12" as published stays as it is
        name = f"CASE WHEN lower({name}) LIKE lower('{label}%') THEN {name} ELSE '{label} ' || {name} END"
    ctx = f"concat_ws(', ', {', '.join(value_sql(c) for c in context)})" if context else "''"
    others = f"[{', '.join(value_sql(c) for c in also)}]" if also else '[]::VARCHAR[]'
    con.execute(f"""CREATE OR REPLACE TABLE raw AS SELECT * FROM (
        SELECT {name} AS name, {ctx} AS context, {others} AS others,
               xmin::DOUBLE AS w, ymin::DOUBLE AS s, xmax::DOUBLE AS e, ymax::DOUBLE AS n
        FROM read_parquet('{source.replace("'", "''")}')) WHERE name IS NOT NULL AND w IS NOT NULL AND isfinite(w)""")
    if DISTRICT in spec.get('context', []):
        con.execute(f"""CREATE OR REPLACE TABLE raw AS
            WITH pts AS (SELECT DISTINCT round((w + e) / 2, 3) x, round((s + n) / 2, 3) y FROM raw),
            d AS (SELECT dtname, stname, geometry AS g FROM read_parquet('{districts}')),
            hit AS (SELECT x, y, any_value(dtname || ', ' || stname) place FROM pts
                    JOIN d ON ST_Contains(d.g, ST_Point(x, y)) GROUP BY x, y)
            SELECT raw.name, concat_ws(', ', nullif(raw.context, ''), hit.place) AS context, others, w, s, e, n
            FROM raw LEFT JOIN hit ON hit.x = round((w + e) / 2, 3) AND hit.y = round((s + n) / 2, 3)""")
    # One name may be many places ("Primary School, Kupwara"), so rows are one entry only when their other names and
    # codes agree and they lie together (about 2 km). `pieces`: a road or forest is drawn in parts, which are one
    # entry across the place `context` names, or a degree or so when there is none.
    if spec.get('pieces'):
        also_key, cell = "''", "CASE WHEN context = '' THEN floor((raw.{0} + raw.{1}) / 2) END"
    else:
        also_key, cell = "list_sort(others)::VARCHAR", 'floor((raw.{0} + raw.{1}) * 25)'
    con.execute(f"""CREATE OR REPLACE TABLE places AS SELECT row_number() OVER () id, * EXCLUDE (cx, cy, ck) FROM (
        SELECT left(name, {MAX_NAME}) AS nm, left(context, {MAX_NAME}) AS cx_, {also_key} AS ck,
               {cell.format('w', 'e')} AS cx, {cell.format('s', 'n')} AS cy,
               list_distinct(flatten(list(others))) AS others, min(w) AS w, min(s) AS s, max(e) AS e, max(n) AS n
        FROM raw GROUP BY nm, cx_, ck, cx, cy)""")
    con.execute('ALTER TABLE places RENAME nm TO name; ALTER TABLE places RENAME cx_ TO context')


def entries(con):
    """[key, kind, name, context, box..., via?], sorted by key, whole names first."""
    con.execute(f"""CREATE OR REPLACE TABLE keys AS
        WITH w AS (SELECT id, regexp_extract_all(lower(name), '[a-z0-9]+') ws FROM places),
        later AS (SELECT id, unnest(range(2, least(len(ws), {MAX_LATER_WORDS}) + 1)) i, ws FROM w),
        cut AS (SELECT id, ws[i] AS word, array_to_string(ws[i:], ' ') AS tail FROM later
                WHERE length(ws[i]) >= 3 OR regexp_matches(ws[i], '^[0-9]+$')),
        common AS (SELECT word FROM cut WHERE NOT regexp_matches(word, '^[0-9]+$') GROUP BY word HAVING count(*) > {COMMON_WORD}),
        k AS (SELECT id, 0 kind, name AS src, NULL AS via FROM places
              UNION ALL SELECT id, 1, tail, NULL FROM cut WHERE tail != word OR word NOT IN (FROM common)
              UNION ALL SELECT id, 2, o, o FROM (SELECT id, unnest(others) o FROM places))
        SELECT id, {key_sql('src')} AS key, min(kind) kind, any_value(left(via, {MAX_NAME})) via
        FROM k WHERE src IS NOT NULL GROUP BY 1, 2""")
    cur = con.execute("""SELECT key, kind, name, context, round(w, 4), round(s, 4), round(e, 4), round(n, 4), via
        FROM keys JOIN places USING (id) WHERE length(key) >= 2 OR regexp_matches(key, '^[0-9]$')
        ORDER BY key, kind, name, context, w, s""")
    while rows := cur.fetchmany(50_000):
        for key, kind, name, context, w, s, e, n, via in rows:
            box = [w, s] if w == e and s == n else [w, s, e, n]
            yield [key, kind, name, context, *box, *([via] if kind == 2 and via and via != name else [])]


def pack(rows, out: Path) -> dict:
    """Write blocks then the directory; {'bytes', 'dir': [start, end), 'entries', 'blocks'}."""
    keys: list[str] = []
    sizes: list[int] = []
    count, block, size, first = 0, [], 0, ''
    with out.open('wb') as f:
        def flush():
            nonlocal block, size
            if block:
                data = gzip.compress(('[' + ',\n'.join(block) + ']').encode(), 9, mtime=0)
                f.write(data)
                keys.append(first)
                sizes.append(len(data))
                block, size = [], 0
        for r in rows:
            line = json.dumps(r, ensure_ascii=False, separators=(',', ':'))
            if size + len(line) > BLOCK_BYTES:
                flush()
            if not block:
                first = r[0]
            block.append(line)
            size += len(line)
            count += 1
        flush()
        start = f.tell()
        f.write(gzip.compress(json.dumps({'keys': keys, 'sizes': sizes}, separators=(',', ':')).encode(), 9, mtime=0))
        end = f.tell()
    return {'bytes': end, 'dir': [start, end], 'entries': count, 'blocks': len(keys)}


def is_fresh(layer: dict, spec: dict, districts: dict, manifests: Path = MANIFESTS) -> bool:
    try:
        m = json.loads((manifests / f"{layer['id']}.json").read_text())
    except (OSError, ValueError):
        return False
    return m.get('version') == VERSION and m.get('parquet') == source_of(layer) and m.get('search') == spec \
        and m.get('districts') == (districts if DISTRICT in spec.get('context', []) else None)


def district_file(districts: dict) -> str:
    """The published district boundaries, downloaded once."""
    url = districts['url']
    dest = WORK / 'src' / url.rsplit('/', 1)[1]
    pipeline.download(url, dest)
    return str(dest)


def bake_layer(layer: dict, spec: dict, districts: str | None) -> dict:
    con = pipeline.make_con(temp_dir=WORK / 'tmp', memory_limit='24GB')
    url = str(pipeline.local_copy(layer['parquet']['url']) or layer['parquet']['url'])
    if url.startswith('http'):
        con.execute('INSTALL httpfs; LOAD httpfs; SET http_retries = 8; SET http_retry_wait_ms = 2000; '
                    'SET http_timeout = 120;')
    load(con, url, spec, districts)
    part = WORK / 'out' / f"{layer['id']}.part.idx"
    part.parent.mkdir(parents=True, exist_ok=True)
    info = pack(entries(con), part)
    places = con.execute('SELECT count(*) FROM places').fetchone()[0]
    con.close()
    name = f"{layer['id']}.{pipeline.file_md5(part)[:8]}.idx"
    part.replace(WORK / 'out' / name)
    return {'version': VERSION, 'name': name, 'url': f'{pipeline.R2_PUBLIC}/{R2_PREFIX}/{name}', **info, 'places': places,
            'search': spec, 'parquet': source_of(layer)}


def bake(only: list[str] | None, minutes: float, also_upload: bool = False) -> int:
    catalog, specs = json.loads(CATALOG.read_text()), json.loads(SPEC.read_text())
    district_layer = source_of(next(x for x in catalog['layers'] if x['id'] == 'lgd_districts'))
    todo = [x for x in catalog['layers'] if (x.get('parquet') or {}).get('url') and (not only or x['id'] in only)
            and x['id'] in specs and 'none' not in specs[x['id']] and not is_fresh(x, specs[x['id']], district_layer)]
    todo.sort(key=lambda x: x.get('rows') or 0)
    deadline, failed = pipeline.Deadline(minutes), []
    log(f'{len(todo)} layer(s) to index')
    districts = s3 = None
    for i, layer in enumerate(todo, 1):
        lid, spec = layer['id'], specs[layer['id']]
        try:
            deadline.check(lid)
        except pipeline.OutOfTime as e:
            log(f'STOPPED: {e}; {len(todo) - i + 1} left, re-run to continue')
            return 3
        try:
            if DISTRICT in spec.get('context', []):
                districts = districts or district_file(district_layer)
            m = bake_layer(layer, spec, districts)
            if DISTRICT in spec.get('context', []):
                m['districts'] = district_layer
            name = m.pop('name')
            if also_upload:  # on R2 before the page is told of it, and kept if a later layer fails
                s3 = s3 or pipeline.r2_client()
                pipeline.r2_upload_retrying(s3, WORK / 'out' / name, f'{R2_PREFIX}/{name}')
        except Exception as e:  # one layer's failure never stops the rest; it is retried by the next run
            log(f'[{i}/{len(todo)}] {lid}: FAILED {e.__class__.__name__}: {str(e)[:300]}')
            failed.append(lid)
            continue
        MANIFESTS.mkdir(parents=True, exist_ok=True)
        pipeline.write_json(MANIFESTS / f'{lid}.json', m)
        log(f"[{i}/{len(todo)}] {lid}: {m['places']:,} places, {m['entries']:,} entries, {m['blocks']:,} blocks, "
            f"{m['bytes'] / 1e6:,.2f} MB (directory {(m['dir'][1] - m['dir'][0]) / 1e3:,.1f} KB)")
    if failed:
        log(f'{len(failed)} failed: {", ".join(failed)}')
    return 1 if failed else 0


def upload() -> int:
    """Every index a manifest names, skipping what R2 already holds. One missing here and there is reported, and
    the rest still go up."""
    from botocore.exceptions import ClientError
    s3, missing = pipeline.r2_client(), []
    paths = sorted(MANIFESTS.glob('*.json'))
    for i, p in enumerate(paths, 1):
        name = json.loads(p.read_text())['url'].rsplit('/', 1)[1]
        local, key = WORK / 'out' / name, f'{R2_PREFIX}/{name}'
        if local.exists():
            pipeline.r2_upload_retrying(s3, local, key)
        else:
            try:
                s3.head_object(Bucket=pipeline.BUCKET, Key=key)
            except ClientError:
                missing.append(p.stem)
        if i % 25 == 0 or i == len(paths):
            log(f'{i}/{len(paths)} checked')
    if missing:
        log(f'NOT on R2 or this machine: {", ".join(missing)}. Delete their manifests and bake them again.')
    return 1 if missing else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['bake', 'upload'])
    ap.add_argument('--layers', nargs='+')
    ap.add_argument('--minutes', type=float, default=300)
    ap.add_argument('--upload', action='store_true', help='bake: put each index on R2 as soon as it is made')
    a = ap.parse_args(argv)
    return bake(a.layers, a.minutes, a.upload) if a.step == 'bake' else upload()


if __name__ == '__main__':
    sys.exit(main())
