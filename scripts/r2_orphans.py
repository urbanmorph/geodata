#!/usr/bin/env python3
"""
Report uploaded files in R2 that nothing points at, and D1 rows whose file is gone. Report only: it
never deletes or changes anything (R2 is listed, D1 only SELECTed).

    community/<id>/...           a Contribute or collect submission's file (submissions.r2_key), a published
                                 map's contributors.json (publications), or a baked file (catalog.json c_<id>,
                                 the served /catalog.json, or a release manifest)
    collect/<map>/photos/<p>.jpg a collect photo (collect_photos.r2_key)

An orphan is an object under those prefixes older than --min-age-days (default 7) that no row or catalog
entry names; its "why" says whether its submission id has no row at all (a save whose clean-up failed) or
only this file is unnamed (an older bake). A missing file is a row (or catalog link) whose object is not in
the listing. Other objects under collect/ are not checked.

Answers are cached in the work folder per UTC day (the listing page by page, the D1 answers whole): a run
that is stopped resumes its listing where it stopped, and a second run the same day asks nothing again.
--fresh drops the day's cache first.

Needs CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY (read-only listing), and wrangler
with D1 access (scripts/d1.py). Exit 0 with a summary whatever it finds; non-zero only when it could not
list or query.

Run it weekly (CI has no R2 S3 keys, so by hand; the ops dashboard's reminders can prompt it):
    python3 scripts/r2_orphans.py
    python3 scripts/r2_orphans.py --min-age-days 30 --out data/r2-orphans.json
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pipeline import BUCKET, log, read_json_gz, work_dir, write_json_gz  # noqa: E402

PREFIXES = ('community/', 'collect/')
SUBMISSION = re.compile(r'^community/([^/]+)/')
PHOTO = re.compile(r'^collect/[^/]+/photos/[^/]+$')
MIN_AGE_DAYS = 7
WORK = work_dir('r2_orphans', 'R2_ORPHANS_WORK')

# Read-only. Every column a row has a file under: a submission's upload, a publication's GeoJSON, a photo.
D1_QUERIES = {
    'submissions': 'SELECT id, r2_key, status, created_at FROM submissions',
    'publications': 'SELECT submission_id, r2_key FROM publications',
    'photos': 'SELECT id, r2_key, created_at FROM collect_photos',
}


# ── the listing and D1, cached ───────────────────────────────────────────────

def list_prefix(s3, prefix: str, cache: Path) -> list[dict]:
    """Every object under `prefix` as {key, size, last_modified (ISO)}. Saved after each page with the
    continuation token, so a stopped run resumes at the next page; a finished listing is read back."""
    state = read_json_gz(cache) if cache.exists() else {'objects': [], 'token': None, 'done': False}
    pages = 0
    while not state['done']:
        kw = {'ContinuationToken': state['token']} if state['token'] else {}
        page = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix, **kw)
        state['objects'] += [{'key': o['Key'], 'size': o['Size'], 'last_modified': o['LastModified'].isoformat()}
                             for o in page.get('Contents', [])]
        state['token'] = page.get('NextContinuationToken')
        state['done'] = not state['token']
        write_json_gz(cache, state)
        pages += 1
        if pages % 10 == 0 or state['done']:
            log(f'  {prefix}: {len(state["objects"]):,} objects listed')
    return state['objects']


def load_d1(query: Callable[[str], list[dict]], cache_dir: Path) -> dict[str, list[dict]]:
    """The rows of each D1_QUERIES table, each saved as it arrives."""
    out = {}
    for name, sql in D1_QUERIES.items():
        cache = cache_dir / f'd1_{name}.json.gz'
        if not cache.exists():
            write_json_gz(cache, query(sql))
        out[name] = read_json_gz(cache)
        log(f'  D1 {name}: {len(out[name]):,} rows')
    return out


# ── the comparison ───────────────────────────────────────────────────────────

@dataclass
class Report:
    orphans: list[dict] = field(default_factory=list)   # {key, size, last_modified, why}
    missing: list[dict] = field(default_factory=list)   # {table, id, key, created_at}
    young: int = 0                                      # unnamed objects too new to call orphans
    checked: int = 0                                    # objects under the checked prefixes


def compare(objects: list[dict], d1: dict[str, list[dict]], referenced: set[str], now: datetime,
            min_age_days: float = MIN_AGE_DAYS) -> Report:
    """Objects nothing names (older than `min_age_days`), and names with no object. `referenced`: every
    R2 key the catalogs and release manifests link to."""
    subs, pubs, photos = d1['submissions'], d1['publications'], d1['photos']
    sub_ids = {s['id'] for s in subs}
    published = {p['submission_id'] for p in pubs}
    named = ({s['r2_key'] for s in subs} | {p['r2_key'] for p in pubs} | {p['r2_key'] for p in photos}
             | {f'community/{sid}/contributors.json' for sid in published} | referenced)
    cutoff = now - timedelta(days=min_age_days)
    r = Report()
    for o in objects:
        key = o['key']
        sub = SUBMISSION.match(key)
        if not sub and not PHOTO.match(key):
            continue
        r.checked += 1
        if key in named:
            continue
        if datetime.fromisoformat(o['last_modified']) > cutoff:
            r.young += 1
            continue
        why = ('no photo row' if not sub
               else 'no submission row' if sub.group(1) not in sub_ids
               else 'not referenced (an older bake?)')
        r.orphans.append({'key': key, 'size': o['size'], 'last_modified': o['last_modified'], 'why': why})

    present = {o['key'] for o in objects}
    rows = ([('submissions', s['id'], s['r2_key'], s.get('created_at')) for s in subs]
            + [('publications', p['submission_id'], p['r2_key'], None) for p in pubs]
            + [('collect_photos', p['id'], p['r2_key'], p.get('created_at')) for p in photos]
            # a catalog or release link into the upload prefix (a baked community layer's files)
            + [('catalog', f'c_{m.group(1)}', k, None) for k in referenced if (m := SUBMISSION.match(k))])
    r.missing = [{'table': t, 'id': i, 'key': k, 'created_at': c} for t, i, k, c in sorted(rows, key=lambda x: x[:3])
                 if k not in present]
    r.orphans.sort(key=lambda o: o['key'])
    return r


# ── the command line ─────────────────────────────────────────────────────────

def referenced_keys(catalog_path: Path, live_catalog: str) -> set[str]:
    import r2_prune
    catalogs = [json.loads(catalog_path.read_text())]
    if live_catalog:
        catalogs.append(r2_prune.fetch_live_catalog(live_catalog))
    return r2_prune.current_keys(*catalogs) | r2_prune.pinned_keys(r2_prune.load_manifests())


def _mb(n: int) -> str:
    return f'{n / 1e6:,.1f} MB'


def print_report(r: Report, min_age_days: float) -> None:
    log(f'\n{len(r.orphans)} orphan(s) older than {min_age_days:g} days, {_mb(sum(o["size"] for o in r.orphans))}:')
    for o in r.orphans:
        log(f'  {o["key"]}  {o["size"]:,} B  {o["last_modified"]}  ({o["why"]})')
    log(f'\n{len(r.missing)} row(s) whose file is missing:')
    for m in r.missing:
        log(f'  {m["table"]} {m["id"]}: {m["key"]}' + (f'  (created {m["created_at"]})' if m['created_at'] else ''))
    by_why: dict[str, int] = {}
    for o in r.orphans:
        by_why[o['why']] = by_why.get(o['why'], 0) + 1
    log(f'\nsummary: {r.checked:,} objects checked; {len(r.orphans)} orphans '
        f'({", ".join(f"{n} {w}" for w, n in sorted(by_why.items())) or "none"}); {r.young} unnamed but younger '
        f'than {min_age_days:g} days; {len(r.missing)} missing files. Nothing was deleted.')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--min-age-days', type=float, default=MIN_AGE_DAYS)
    ap.add_argument('--catalog', default=str(HERE.parent / 'catalog.json'))
    ap.add_argument('--live-catalog', default='https://bharatlas.com/catalog.json',
                    help='also count what the served catalog links to ("" to skip)')
    ap.add_argument('--out', help='also write the report here as JSON')
    ap.add_argument('--fresh', action='store_true', help="drop today's cache and ask again")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)

    now = datetime.now(timezone.utc)
    cache = WORK / now.date().isoformat()
    if args.fresh and cache.exists():
        shutil.rmtree(cache)
    cache.mkdir(parents=True, exist_ok=True)
    log(f'cache: {cache}')
    try:
        import d1
        from pipeline import r2_client
        referenced = referenced_keys(Path(args.catalog), args.live_catalog)
        log(f'{len(referenced):,} keys linked from the catalogs and release manifests')
        s3 = r2_client()
        objects = [o for p in PREFIXES for o in list_prefix(s3, p, cache / f'list_{p.strip("/")}.json.gz')]
        rows = load_d1(d1.query, cache)
    except Exception as e:  # noqa: BLE001  any failure to list or query: say so, exit non-zero
        log(f'error: {type(e).__name__}: {e}')
        return 1
    r = compare(objects, rows, referenced, now, args.min_age_days)
    print_report(r, args.min_age_days)
    if args.out:
        Path(args.out).write_text(json.dumps({'as_of': now.isoformat(), 'min_age_days': args.min_age_days,
                                              'checked': r.checked, 'young': r.young, 'orphans': r.orphans,
                                              'missing': r.missing}, indent=1) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
