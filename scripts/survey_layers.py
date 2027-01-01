"""What the three layers checked against official documents share: planned transmission lines, industrial areas and
major mining leases. Each starts from a map the government shows (collected by ramSeraph, CC0), is looked up in the
official reports, and says in new columns what they say. None of them carries a person's name, number or address."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pipeline
from pipeline import log

COLLECTED = {'name': 'ramSeraph (DataMeet)', 'url': 'https://github.com/ramSeraph/indianopenmaps'}
CHECKED = '2027-01-01T00:00:00+00:00'      # the day the three layers were last compared with the documents
EMAIL = r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}'
MOBILE = r'(^|[^0-9.])(\+?91[- ]?|0)?[6-9][0-9]{9}([^0-9.]|$)'
LANDLINE = r'(^|[^0-9.])(91|0[0-9]{2,4})[- ][0-9]{2,4}[- ]?[0-9]{6,8}([^0-9.]|$)'
A_PERSON = r'(?i)\b(managing partner|proprietor|prop\s*[:.]|rep\.? by|[swd]/o)'      # words that come beside a person's name


def read_csv(path: Path) -> list[dict]:
    with open(path, newline='') as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with pipeline.atomic_output(path) as tmp, open(tmp, 'w', newline='') as f:
        w = csv.DictWriter(f, columns, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def columns_of(con, table: str) -> list[str]:
    return [r[0] for r in con.execute(f'DESCRIBE {table}').fetchall()]


def refuse_personal(con, table: str) -> None:
    """Stop when a text column still holds an email address, a phone number or words that go with a person's name."""
    looks = ' OR '.join(f"""regexp_matches("{{0}}", '{p}')""" for p in (EMAIL, MOBILE, LANDLINE, A_PERSON))
    for name, kind, *_ in con.execute(f'DESCRIBE {table}').fetchall():
        if kind != 'VARCHAR':
            continue
        n = con.execute(f"SELECT count(*) FROM {table} WHERE {looks.replace('{0}', name)}").fetchone()[0]
        if n:
            raise SystemExit(f'{table}.{name}: {n} values look like a person or a way to reach one')


def tables(pdf: Path) -> list[tuple[int, list[str]]]:
    """(page, cells) for every table row of a PDF."""
    import pdfplumber
    with pdfplumber.open(pdf) as doc:
        return [(n, [tidy(x) for x in row]) for n, page in enumerate(doc.pages, 1)
                for table in page.extract_tables() for row in table]


def tidy(text: str | None) -> str:
    return re.sub(r'\s+', ' ', text or '').strip()


def publish(con, table: str, spec: pipeline.LayerSpec, tile_fields: list[str], summary: dict, work: Path,
            max_zoom: int) -> dict:
    """Every format of `table` (its shape in `geometry`), and the summary."""
    import bake_formats
    refuse_personal(con, table)
    spec.out_dir.mkdir(parents=True, exist_ok=True)
    path = pipeline.layer_paths(spec.out_dir, spec.basename, spec.exts)
    joined = work / 'joined.parquet'
    con.execute(f"COPY {table} TO '{joined}' (FORMAT PARQUET)")
    n, prop_cols = pipeline.rebake_flatten_bbox(joined, path['parquet'], con=con)
    files = bake_formats.write_all_formats(con, path, spec.id, prop_cols, tile_fields, keep_all=True, max_zoom=max_zoom)
    summary = {'rows': n, **summary, **files}
    pipeline.write_json(spec.summary, summary)
    log(json.dumps({k: v for k, v in summary.items() if k not in ('sizes', 'names')}, indent=1, ensure_ascii=False))
    return summary


def register(spec: pipeline.LayerSpec, notes, colours: dict, version: str) -> None:
    """Patch the catalog and the manifest, then the files the filter, search and map list read."""
    from populate_refresh import refresh_block
    from populate_source_check import override

    def entry(s: dict, prev: dict, r2_public: str) -> dict:
        e = {'id': spec.id, 'level': spec.level_key, 'source': spec.source, 'rows': s['rows'],
             **pipeline.format_blocks(spec.exts, s['names'], s['sizes'], f'{r2_public}/{spec.r2_prefix}'),
             'licence': spec.licence, 'attribution': {'primary': dict(spec.attribution), 'publisher': dict(COLLECTED)},
             'category': spec.category, 'provenance': 'curated', 'notes': notes(s), 'tags': list(spec.tags),
             'choropleth': colours, 'fetched_at': s['pulled_at'],
             'source_check': {**override(spec.id), 'checked_at': s['pulled_at'], 'changed_at': None}}
        e['refresh'] = refresh_block(e, prev, s['pulled_at'])
        return e
    spec.register(entry, lambda s, _r2: spec.manifest_row(s, notes(s), version={'source_version': version}))
    index(spec.id)


def index(layer_id: str) -> None:
    import bake_filter_stats
    import bake_name_index
    import bake_place_index
    catalog = json.loads(pipeline.CATALOG_PATH.read_text())
    layer = next(x for x in catalog['layers'] if x['id'] == layer_id)
    if not bake_filter_stats.bake_layer(layer, read=pipeline.local_copy(layer['parquet']['url'])):
        raise SystemExit('no filter counts: see the line above')
    bake_name_index.main(['bake', '--layers', layer_id])
    bake_place_index.bake_extents(catalog)


def words(name: str | None) -> str:
    """A company's name without its former name, its brackets and its Pvt Ltd."""
    s = re.sub(r'\[?\(?\s*(formerly|earlier|erstwhile|previously).*', '', (name or '').lower(), flags=re.S)
    s = re.sub(r'\([^)]*\)', ' ', s)
    s = re.sub(r'\b(private|pvt|limited|ltd|m/s|the|india|llp)\b', ' ', s)
    return ' '.join(re.findall(r'[a-z0-9]+', s))
