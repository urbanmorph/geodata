#!/usr/bin/env python3
"""
Gujarat District Panchayat seats 2026, pass 1 (automatic OCR), from the State Election Commission's final
delimitation orders (https://sec.gujarat.gov.in/dp-delimination-2026.htm): one scanned Gujarati PDF a district.

Steps:
    python3 -u scripts/bake_gujarat_dp.py ocr     [districts...]   # render + OCR every page (cached per page)
    python3 -u scripts/bake_gujarat_dp.py census                    # Census 2011 PCA village populations (cached)
    python3 -u scripts/bake_gujarat_dp.py read    [districts...]   # tables -> seats -> LGD villages -> checks
    python3 -u scripts/bake_gujarat_dp.py draw    [districts...]   # seat polygons + PNG beside the order's map
    python3 -u scripts/bake_gujarat_dp.py report  [districts...]   # pass1/summary.csv: one line a district
    python3 -u scripts/bake_gujarat_dp.py all     [districts...]

    python3 -u scripts/bake_gujarat_dp.py reconcile    [districts...]   # pass 1 + pass 2 (+ pass 3) -> reconciled/
    python3 -u scripts/bake_gujarat_dp.py review-sheet [districts...]   # crops of review rows for the third look
    python3 -u scripts/bake_gujarat_dp.py review-sheet <district> --rows <row_id>,...   # crops of any rows
    python3 -u scripts/bake_gujarat_dp.py census-audit               # no Census 2011 figure in reconciled/ (both roots)
The release (seats layer, village table, notes, entry): scripts/bake_gujarat_dp_seats.py.
`reconcile` redoes only districts whose inputs (pass 1/2/3 files, review_log.csv lines, code) changed, so
re-running it after pass 3 adds polling/<district>/ plugs pass 3 in.

Inputs (data/gujarat_dp/raw, gitignored; GUJARAT_DP_DATA points elsewhere): <district>-dp-del-2026.pdf,
villages.parquet (LGD list). Outputs go to data/gujarat_dp/pass1/<district>/: dp_seats.csv, tp_villages.csv,
issues.csv, checks.json, dp_seats.geojson, dp_seats.png, order_map.png, compare.png; and pass1/summary.csv,
pass1/progress.json and pass1/run.log. Shared downloads (village polygons, Census tables) sit in pass1/_cache.

Idempotent and restartable: every page's OCR record is saved as it is made (cache/page-NNN.json) and skipped
on the next run; the read and draw steps rewrite the same files from the same inputs. `--max-minutes` stops the
OCR step cleanly between pages (default 600: a slow machine can take hours). The OCR records are also kept on
R2 (cache/gujarat_dp/..., ocr_backup): restored before the OCR step starts, saved about every 10 minutes and on
exit, a failure or SIGTERM included, so a run on another machine or after a lost disk continues. Without R2
credentials in the env the cache is local only. Page renders (page-NNN.png) stay local: pdftoppm remakes one in
seconds. Nothing else is uploaded.
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pipeline  # noqa: E402
from gujarat_dp import ocr  # noqa: E402

ROOT = HERE.parent
DATA = Path(os.environ.get('GUJARAT_DP_DATA', ROOT / 'data' / 'gujarat_dp'))   # set it to run from a worktree
RAW = DATA / 'raw'
PASS = DATA / 'pass1'
SHARED = PASS / '_cache'
LGD_LIST = RAW / 'villages.parquet'
POLYGONS_URL = 'https://data.bharatlas.com/admin/villages/LGD_Villages.487fa00b.parquet'
ORDERS_URL = 'https://sec.gujarat.gov.in/dp-delimination-2026.htm'

# order file slug -> LGD district name
DISTRICTS = {
    'amreli': 'Amreli', 'anand': 'Anand', 'aravalli': 'Arvalli', 'banaskantha': 'Banas Kantha',
    'bhavnagar': 'Bhavnagar', 'chhotaudepur': 'Chhotaudepur', 'dahod': 'Dahod', 'devbhumi_dwarka': 'Devbhumi Dwarka',
    'gandhinagar': 'Gandhinagar', 'kachchh': 'Kachchh', 'kheda': 'Kheda', 'mahesana': 'Mahesana',
    'mahisagar': 'Mahisagar', 'morbi': 'Morbi', 'narmada': 'Narmada', 'navsari': 'Navsari',
    'panchamahal': 'Panch Mahals', 'porbandar': 'Porbandar', 'sabarkantha': 'Sabar Kantha', 'surat': 'Surat',
    'surendranagar': 'Surendranagar', 'tapi': 'Tapi', 'vadodara': 'Vadodara', 'valsad': 'Valsad',
    'vav_tharad': 'Vav-Tharad',
}


def pdf_of(d: str) -> Path:
    return RAW / f'{d}-dp-del-2026.pdf'


def out_dir(d: str) -> Path:
    p = PASS / d
    p.mkdir(parents=True, exist_ok=True)
    return p


def log(*msg) -> None:
    """Unbuffered to stdout, and appended to pass1/run.log."""
    line = time.strftime('%H:%M:%S ') + ' '.join(map(str, msg))
    pipeline.log(line)
    PASS.mkdir(parents=True, exist_ok=True)
    with open(PASS / 'run.log', 'a') as f:
        f.write(line + '\n')


def progress(d: str, **fields) -> None:
    """pass1/progress.json: per district, what is done."""
    path = PASS / 'progress.json'
    data = json.loads(path.read_text()) if path.exists() else {}
    data.setdefault(d, {}).update(fields, updated=pipeline.now_iso())
    pipeline.write_json(path, data)


def _ocr_page(args: tuple) -> tuple:
    d, page = args
    t = time.monotonic()
    rec = ocr.cached_page(pdf_of(d), page, out_dir(d) / 'cache')
    return d, page, len(rec['tables']), round(time.monotonic() - t, 1)


OCR_RECORDS = 'page-*.json'   # what the OCR costs hours to make; the renders beside them are cheap to redo


def ocr_backup(prefix: str):
    """The OCR records under pass1/ kept on R2 at cache/<prefix>/ while a step runs (pipeline.cache_backup):
    restored on entry, saved every CHECKPOINT_EVERY_S and on exit, failure included. Local only without R2
    credentials in the env."""
    return pipeline.cache_backup(PASS, prefix, pattern=OCR_RECORDS)


def step_ocr(districts: list[str], max_minutes: float = 600, workers: int = 12) -> None:
    with ocr_backup('gujarat_dp/pass1'):
        _ocr(districts, max_minutes, workers)


def _ocr(districts: list[str], max_minutes: float, workers: int) -> None:
    deadline = pipeline.Deadline(max_minutes)
    jobs, totals, done = [], {}, {}
    for d in districts:
        n = ocr.page_count(pdf_of(d))
        totals[d] = n
        have = {int(p.stem[5:]) for p in (out_dir(d) / 'cache').glob('page-*.json') if ocr.is_current(p)}
        done[d] = len(have)
        jobs += [(d, p) for p in range(1, n + 1) if p not in have]
        progress(d, pages=n, pages_ocr=len(have))
    log(f'ocr: {len(jobs)} pages to read in {len(districts)} districts ({sum(done.values())} cached)')
    with ProcessPoolExecutor(workers) as ex:
        futs = {}
        for j in jobs:
            futs[ex.submit(_ocr_page, j)] = j
        for f in as_completed(futs):
            d, page, ntab, secs = f.result()
            done[d] += 1
            log(f'ocr {d} p{page}: {ntab} tables, {secs}s ({done[d]}/{totals[d]})')
            if done[d] == totals[d] or done[d] % 5 == 0:
                progress(d, pages_ocr=done[d])
            if deadline.left() < 0:
                log('ocr: time limit reached; finished pages are cached, the next run continues')
                for g in futs:
                    g.cancel()
                break
    for d in districts:
        progress(d, pages_ocr=done[d])


METHODS = ('exact', 'close', 'alias', 'weak', 'duplicate', 'other_taluka', 'unmatched')
REPORT_FIELDS = ['district', 'dp_found', 'dp_annexure1', 'dp_main_table', 'dp_order_total', 'tp_seats',
                 'tp_in_dp', 'villages', 'exact', 'close', 'alias', 'weak', 'duplicate', 'other_taluka', 'unmatched',
                 'tp_pop_compared', 'tp_pop_within_2pct', 'dp_pop_compared', 'dp_pop_within_2pct',
                 'rural_unassigned', 'urban_unassigned', 'urban_assigned', 'seats_drawn', 'shares_a_village',
                 'checks_failed']


def report_row(d: str) -> dict:
    """One line of pass1/summary.csv from a district's checks.json and progress."""
    c = json.loads((PASS / d / 'checks.json').read_text())
    s = c['summary']
    prog = json.loads((PASS / 'progress.json').read_text()).get(d, {}) if (PASS / 'progress.json').exists() else {}
    drawn = prog.get('draw', {})
    pt, pd = c.get('population_tp', {}), c.get('population_dp', {})
    u = c['unassigned']
    return {'district': d, 'dp_found': s['dp_seats'], 'dp_annexure1': s['dp_annexure1'],
            'dp_main_table': s['dp_main_table'], 'dp_order_total': s['order_total'], 'tp_seats': s['tp_seats'],
            'tp_in_dp': s['tp_in_main'], 'villages': s['villages'],
            **{k: s.get(k, 0) for k in METHODS},
            'tp_pop_compared': pt.get('compared', ''), 'tp_pop_within_2pct': pt.get('within', ''),
            'dp_pop_compared': pd.get('compared', ''), 'dp_pop_within_2pct': pd.get('within', ''),
            'rural_unassigned': len(u['rural_unassigned']), 'urban_unassigned': len(u['urban_unassigned']),
            'urban_assigned': len(u['urban_assigned']), 'seats_drawn': drawn.get('seats_drawn', ''),
            'shares_a_village': drawn.get('shares_a_village', ''), 'checks_failed': ' '.join(s['checks_failed'])}


def step_report(names: list[str]) -> None:
    import csv
    rows = [report_row(d) for d in names if (PASS / d / 'checks.json').exists()]
    with open(PASS / 'summary.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=REPORT_FIELDS)
        w.writeheader()
        w.writerows(rows)
    log(f'report: pass1/summary.csv, {len(rows)} districts')


def main(argv: list[str]) -> None:
    argv, minutes = pipeline.take_max_minutes(argv, 600)
    rows = None
    if '--rows' in argv:                       # review-sheet: crop these rows (logged or not)
        k = argv.index('--rows')
        rows = argv[k + 1].split(',')
        argv = argv[:k] + argv[k + 2:]
    if not argv:
        sys.exit(__doc__)
    step, names = argv[0], argv[1:]
    if step.startswith('older-') or step in ('reconcile', 'review-sheet') and names and set(names) <= set(OLDER):
        return older_main(step, names or list(OLDER), minutes, rows)
    names = names or list(DISTRICTS)
    unknown = [n for n in names if n not in DISTRICTS]
    if unknown:
        sys.exit(f'unknown districts: {unknown}')
    if step in ('ocr', 'all'):
        step_ocr(names, minutes)
    if step in ('census', 'all'):
        from gujarat_dp import census
        census.fetch_all(SHARED / 'census', log)
    if step in ('read', 'all'):
        from gujarat_dp import run
        for d in names:
            run.read_district(d, DISTRICTS[d], ctx())
    if step in ('draw', 'all'):
        from gujarat_dp import run
        for d in names:
            run.draw_district(d, DISTRICTS[d], ctx())
    if step in ('report', 'all'):
        step_report(names)
    if step == 'reconcile':
        from gujarat_dp import reconcile
        reconcile.run({d: DISTRICTS[d] for d in names}, reconcile_ctx(), minutes)
    if step == 'census-audit':               # no Census figure in reconciled/ (both roots when run on the main one)
        from gujarat_dp import audit
        found = [x for root in (DATA, DATA / 'older') if (root / 'reconciled').exists() for x in audit.audit_root(root)]
        for f, why in found:
            print(f'{f}: {why}', flush=True)
        print(f'census audit: {len(found)} findings', flush=True)
        if found:
            sys.exit(1)
    if step == 'review-sheet':
        from gujarat_dp import reconcile
        for d in names:
            for img in reconcile.review_sheet(d, reconcile_ctx(), ids=rows):
                print(img, flush=True)


RECONCILED = DATA / 'reconciled'


def reconcile_log(*msg) -> None:
    """Unbuffered to stdout, and appended to reconciled/run.log."""
    line = time.strftime('%H:%M:%S ') + ' '.join(map(str, msg))
    print(line, flush=True)
    RECONCILED.mkdir(parents=True, exist_ok=True)
    with open(RECONCILED / 'run.log', 'a') as f:
        f.write(line + '\n')


def reconcile_ctx() -> dict:
    """Pass 1 + pass 2 (+ pass 3 where present) -> reconciled/. Polygons are cut once from the national file,
    downloaded once into data/gujarat_dp/cache."""
    from gujarat_dp import run
    cache = DATA / 'cache'
    polys = run.ensure_polygons({'shared': cache, 'polygons_url': POLYGONS_URL})
    return {'data': DATA, 'out': RECONCILED, 'lgd_list': LGD_LIST, 'polygons': polys, 'census': SHARED / 'census',
            'log': reconcile_log}


def ctx() -> dict:
    return {'pass': PASS, 'raw': RAW, 'shared': SHARED, 'lgd_list': LGD_LIST, 'polygons_url': POLYGONS_URL,
            'pdf_of': pdf_of, 'out_dir': out_dir, 'log': log, 'progress': progress}


OLDER_HELP = """The 9 districts on an older DP delimitation (2020 / 2015 orders; see gujarat_dp/older.py), with
GUJARAT_DP_DATA=data/gujarat_dp/older:
    python3 -u scripts/bake_gujarat_dp.py older-fetch                  # TP orders into raw/ (gently, cached)
    python3 -u scripts/bake_gujarat_dp.py older-ocr   [districts...]   # pass A OCR of every page (cached)
    python3 -u scripts/bake_gujarat_dp.py older-read  [districts...]   # pass A tables -> pass1/<d>/
    python3 -u scripts/bake_gujarat_dp.py older-checks [districts...]  # seat lists, now-urban villages
    python3 -u scripts/bake_gujarat_dp.py older-merge  [districts...]  # third-look files + now-urban -> log
    python3 -u scripts/bake_gujarat_dp.py reconcile    <districts...>  # as for the 25 (pass 2 = pass B)
    python3 -u scripts/bake_gujarat_dp.py review-sheet <district> [--rows ...]
"""


def older_main(step: str, names: list[str], minutes: float, rows: list[str] | None) -> None:
    from gujarat_dp import older
    unknown = [n for n in names if n not in OLDER]
    if unknown:
        sys.exit(f'unknown older districts: {unknown}\n{OLDER_HELP}')
    if step == 'older-fetch':
        older.fetch_all(RAW, reconcile_log)
    elif step == 'older-ocr':
        with ocr_backup('gujarat_dp/older/pass1'):
            older.ocr_all(names, DATA, reconcile_log, max_minutes=minutes)
    elif step == 'older-read':
        for d in names:
            older.read_district(d, DATA, LGD_LIST, SHARED / 'census', reconcile_log)
    elif step == 'older-merge':
        older.merge_logs(names, DATA, reconcile_log)
    elif step == 'older-checks':
        older.run_checks(names, DATA, LGD_LIST, reconcile_log)
    elif step == 'reconcile':
        from gujarat_dp import reconcile
        for d in names:
            older.order_map(d, DATA)
        # splits.csv: TP seats the DP order splits between DP seats (an input of each district's digest)
        reconcile.run({d: OLDER[d] for d in names}, {**reconcile_ctx(), 'splits': DATA / 'splits.csv'}, minutes)
        for d in names:
            reconcile_log(f'{d}: 2026 reservation on {older.finish_geojson(d, DATA)} seats')
        older.run_checks(names, DATA, LGD_LIST, reconcile_log)
    elif step == 'review-sheet':
        from gujarat_dp import reconcile
        for d in names:
            for img in reconcile.review_sheet(d, reconcile_ctx(), ids=rows):
                print(img, flush=True)
    else:
        sys.exit(OLDER_HELP)


def _older_names() -> dict[str, str]:
    from gujarat_dp import older
    return {d: v[0] for d, v in older.DISTRICTS.items()}


OLDER = _older_names()

if __name__ == '__main__':
    main(sys.argv[1:])
