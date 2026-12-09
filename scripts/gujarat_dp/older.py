"""The 9 Gujarat districts that polled in April 2026 on an older District Panchayat delimitation (2020 or 2015).

Their DP orders define each DP seat as a list of taluka panchayat (TP) seats; the villages of a TP seat come from
that taluka's own TP delimitation order (the 2020 order where the taluka was re-delimited in 2020, else the 2015
district bundle). This module names the sources, fetches them gently (cached, restartable, idempotent), and
lays the two kinds of order out in the folder shapes the 2026 pipeline already reads (pass2/<d>/raw_dp.txt and
raw_tp.txt), so reconcile.py runs on them unchanged. Data root: GUJARAT_DP_DATA (data/gujarat_dp/older).
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import names, tables

SEC = 'https://sec.gujarat.gov.in/'
USER_AGENT = 'bharatlas-build'
PAUSE_S = 4.0

# slug -> (LGD district name, DP order year, DP order file in older_orders/, 2026 rotation order slug)
DISTRICTS = {
    'ahmedabad': ('Ahmedabad', 2020, 'Ahmedabad-DP-2020.pdf', 'ahmedabad'),
    'bharuch': ('Bharuch', 2020, 'Bharuch-DP-2020.pdf', 'bharuch'),
    'gir_somnath': ('Gir Somnath', 2020, 'GirSomnath-DP-2020.pdf', 'girsomnath'),
    'patan': ('Patan', 2020, 'Patan-DP-2020.pdf', 'patan'),
    'rajkot': ('Rajkot', 2020, 'Rajkot-DP-2020.pdf', 'rajkot'),
    'botad': ('Botad', 2015, 'Botad-DP-2015.pdf', 'botad'),
    'dang': ('Dangs', 2015, 'Dang-DP-2015.pdf', 'dang'),
    'jamnagar': ('Jamnagar', 2015, 'Jamnagar-DP-2015.pdf', 'jamnagar'),
    'junagadh': ('Junagadh', 2015, 'Junaghad-DP-2015.pdf', 'junagadh'),
}

# TP delimitation orders (sec.gujarat.gov.in/images/...): 2020 single-taluka orders, 2015 district bundles. The
# index links Patan's bundle as Patan-TPS-20150.pdf, which redirects to an HTML page; Patan-TPS-2015.pdf is the file.
# district -> {2020 order file stem: the LGD sub-district it covers}
TP_2020 = {'ahmedabad': {'Daskroi': 'Daskroi', 'Sanand': 'Sanand'},
           'bharuch': {'Bharuch': 'Bharuch', 'Vagara': 'Vagra'},
           'gir_somnath': {'Girgadhda': 'Gir Gadhda', 'Kodinar': 'Kodinar', 'Una': 'Una'},
           'patan': {'Patan': 'Patan', 'Sarsvati': 'Saraswati'}, 'rajkot': {'Rajkot': 'Rajkot'}}
TP_2015 = {'ahmedabad': 'Ahmedabad-TPS-2015.pdf', 'bharuch': 'Bharuch-TPS-2015.pdf',
           'gir_somnath': 'Girsomnath-TPS-2015.pdf', 'patan': 'Patan-TPS-2015.pdf', 'rajkot': 'Rajkot-TPS-2015.pdf',
           'botad': 'Botad-TPS-2015.pdf', 'dang': 'Dang-TPS-2015.pdf', 'jamnagar': 'Jamnagar-TPS-2015.pdf',
           'junagadh': 'Junagadh-TPS-2015.pdf'}


def tp_sources() -> list[tuple[str, str, str]]:
    """(district slug, file name, URL) of every TP order to fetch, 2020 first."""
    out = [(d, f'{t}-TPS-2020.pdf', f'{SEC}images/{t}-TPS-2020.pdf') for d, ts in TP_2020.items() for t in ts]
    out += [(d, f, f'{SEC}images/{f}') for d, f in TP_2015.items()]
    return out


def is_pdf(path: Path) -> bool:
    with open(path, 'rb') as f:
        return f.read(5) == b'%PDF-'


def fetch(url: str, dest: Path, log, timeout: float = 120) -> str:
    """Save url to dest unless a PDF is already there. Returns 'cached', 'saved' or 'failed: ...'."""
    if dest.exists() and is_pdf(dest):
        return 'cached'
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + '.part')
    try:
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(part, 'wb') as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
    except (urllib.error.URLError, OSError) as e:
        part.unlink(missing_ok=True)
        return f'failed: {e}'
    if not is_pdf(part):
        part.unlink()
        return 'failed: not a PDF'
    part.replace(dest)
    log(f'  saved {dest.name} ({dest.stat().st_size:,} bytes)')
    return 'saved'


def fetch_all(raw: Path, log, extra: list[tuple[str, str, str]] = ()) -> dict:
    """Every TP order into raw/, a few seconds apart; progress in raw/fetch.json (re-run continues)."""
    state_path = raw / 'fetch.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    for d, name, url in [*tp_sources(), *extra]:
        got = fetch(url, raw / name, log)
        if got != 'cached':
            time.sleep(PAUSE_S)
        state[name] = {'district': d, 'url': url, 'status': got}
        log(f'{d}: {name} {got}')
        state_path.write_text(json.dumps(state, indent=1))
    return state


def sources(slug: str, data: Path) -> list[tuple[str, Path, str]]:
    """A district's PDFs in source order (index = page_id's source): (kind, path, LGD sub-district or '').
    kind: 'dp' (the DP order), 'tp2020' (one taluka's 2020 order), 'tp2015' (the district's 2015 bundle)."""
    dp = data.parent / 'older_orders' / DISTRICTS[slug][2]
    out = [('dp', dp, '')]
    out += [('tp2020', data / 'raw' / f'{t}-TPS-2020.pdf', sd) for t, sd in TP_2020.get(slug, {}).items()]
    out.append(('tp2015', data / 'raw' / TP_2015[slug], ''))
    return out


def ocr_all(slugs: list[str], data: Path, log, workers: int = 10, max_minutes: float = 120) -> None:
    """Every page of every source OCR'd once (pass1/<d>/cache/<source stem>/page-NNN.json, saved as made)."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from . import ocr
    t0 = time.monotonic()
    jobs = []
    for d in slugs:
        for _, pdf, _ in sources(d, data):
            cache = data / 'pass1' / d / 'cache' / pdf.stem
            have = {p.name for p in cache.glob('page-*.json') if ocr.is_current(p)}
            jobs += [(pdf, p, cache) for p in range(1, ocr.page_count(pdf) + 1) if f'page-{p:03d}.json' not in have]
    log(f'ocr: {len(jobs)} pages to read')
    done = 0
    with ProcessPoolExecutor(workers) as ex:
        futs = [ex.submit(ocr.cached_page, *j) for j in jobs]
        for f in as_completed(futs):
            f.result()
            done += 1
            if done % 10 == 0 or done == len(jobs):
                log(f'ocr: {done}/{len(jobs)} pages')
                (data / 'pass1').mkdir(parents=True, exist_ok=True)
                (data / 'pass1' / 'progress.json').write_text(json.dumps({'ocr_done': done, 'ocr_jobs': len(jobs)}))
            if time.monotonic() - t0 > max_minutes * 60:
                log('ocr: time limit; finished pages are cached, the next run continues')
                for g in futs:
                    g.cancel()
                break


# ---------------------------------------------------------------- pass A: a TP order's main table as Annexure-2

PREFIX = re.compile(r'^\s*[0-9૦-૯]{1,3}\s*[-–.]\s*')


def _total_rows(t: dict) -> set[int]:
    return {c['r0'] for c in t['cells'] if c['c0'] == 3 and tables.TOTAL.match(names.clean(c['text']))}


def as_annex2(t: dict) -> dict:
    """A TP order's main table (seat no | 'no-name' | village no | village | populations...) in the shape of a
    2026 Annexure-2 (seat no | seat name | village no | village): the first four columns, the seat name without
    its printed number, and no total (કુલ) rows."""
    totals = _total_rows(t)
    cells = []
    for c in t['cells']:
        if c['c0'] > 3 or c['r0'] in totals:
            continue
        c = {**c, 'c1': min(c['c1'], 3)}
        if c['c0'] == 1:
            c['text'] = PREFIX.sub('', c['text'])
        cells.append(c)
    return {**t, 'cols': t['cols'][:5], 'cells': cells}


def is_tp_main(t: dict) -> bool:
    """A TP order's main table (or a page of it): wide, and not the seat-count summary or a reservation list."""
    head = ' '.join(c['text'] for c in t['cells'] if c['r0'] <= 1)
    return len(t['cols']) - 1 >= 9 and len(t['rows']) > 2 and 'બેઠકો' not in head and 'ફાળવ' not in head


def seat_totals(t: dict) -> list[int]:
    """The TP seat totals of a TP order's main table (column 5 of its કુલ rows), top to bottom."""
    out = []
    for r in sorted(_total_rows(t)):
        cell = next((c for c in t['cells'] if c['r0'] == r and c['c0'] == 4), None)
        n = names.to_int(cell['digits'] or cell['text']) if cell else None
        if n is not None:
            out.append(n)
    return out


def page_id(source: int, page: int) -> int:
    """A page number unique across a district's PDFs (source 0 = the DP order)."""
    return source * 1000 + page


def source_page(pid: int) -> tuple[int, int]:
    return divmod(pid, 1000)


def pages_to_drop(votes: list[tuple[int, str | None]], superseded: set[str]) -> set[int]:
    """Pages of a 2015 bundle that hold the order of a taluka re-delimited in 2020. votes: (page, the
    sub-district most of the page's villages match, or None), in page order; a page with no evidence goes
    with the page before it (an order's text pages follow its table pages)."""
    out, cur = set(), None
    for page, sd in votes:
        cur = sd or cur
        if cur in superseded:
            out.add(page)
    return out


def _records(cache: Path, source: int) -> list[dict]:
    recs = [json.loads(p.read_text()) for p in sorted(cache.glob('page-*.json'))]
    return [{**r, 'page': page_id(source, r['page'])} for r in recs]


def _page_vote(matcher, items: list[tuple]) -> str | None:
    """The sub-district most of a page's villages match closely (None when none do)."""
    from collections import Counter

    from .match import CLOSE
    votes = Counter()
    for _, _, t in items:
        for c in t['cells']:
            if c['c0'] == 3 and c['text'].strip():
                m = matcher.match(c['text'], '')
                if m.score >= CLOSE and m.subdistrict:
                    votes[m.subdistrict.replace(' City', '')] += 1
    return votes.most_common(1)[0][0] if votes else None


def tp_items(slug: str, data: Path, matcher) -> tuple[list[tuple], dict]:
    """The TP orders' main tables as Annexure-2 items, in source order; the 2015 bundle's pages for talukas
    with a 2020 order dropped. Returns (items, info: dropped pages and each source's TP seat totals)."""
    srcs = sources(slug, data)
    superseded = {sd for kind, _, sd in srcs if kind == 'tp2020'}
    items, info = [], {'dropped_pages': [], 'totals': {}}
    for k, (kind, pdf, _) in enumerate(srcs):
        if kind == 'dp':
            continue
        by_page = {}
        for rec in _records(data / 'pass1' / slug / 'cache' / pdf.stem, k):
            by_page[rec['page']] = [(rec['page'], ti, as_annex2(t)) for ti, t in enumerate(rec['tables'])
                                    if is_tp_main(t)]
            info['totals'][rec['page']] = [n for t in rec['tables'] if is_tp_main(t) for n in seat_totals(t)]
        drop = set()
        if kind == 'tp2015' and superseded:
            drop = pages_to_drop([(p, _page_vote(matcher, by_page[p])) for p in sorted(by_page)], superseded)
            info['dropped_pages'] += sorted(drop)
        items += [it for p in sorted(by_page) if p not in drop for it in by_page[p]]
    return items, info


# ---------------------------------------------------------------- a TP seat the DP order splits between DP seats

SPLIT_FIELDS = ['district', 'row_id', 'dp_no', 'page', 'evidence']


def apply_splits(bb: dict, splits: list[dict]) -> int:
    """A DP order that splits one TP seat between two DP seats (Dang: Ahwa TP 3 and 11) gives each part's
    population, not its villages: splits.csv names the DP seat of each printed village of such a seat (worked
    out from the populations, and logged as inferred). Sets the backbone rows' DP seat; returns rows changed."""
    by_id = {s['row_id']: s for s in splits}
    n = 0
    for r in bb['rows']:
        s = by_id.get(r['id'])
        if not s:
            continue
        dp = bb['dps'][int(s['dp_no'])]
        r.update(dp_no=dp['dp_no'], dp_name_gu=dp['name_gu'], dp_name_latin=dp['name_latin'], tp_join='split')
        n += 1
    return n


def split_backbone(splits: list[dict]):
    """reconcile.backbone with splits.csv applied (reconcile.py itself is left as it is)."""
    from . import reconcile
    original = getattr(reconcile.backbone, 'original', reconcile.backbone)

    def backbone(p2: Path) -> dict:
        bb = original(p2)
        apply_splits(bb, [s for s in splits if s['district'] == p2.name])
        return bb
    backbone.original = original
    return backbone


def flat_cache(slug: str, data: Path) -> int:
    """pass1/<d>/cache/page-<page id>.json (+ .png link): every source's pages under their district-wide ids,
    where reconcile's review sheet looks for the page a row's crop is cut from."""
    cache = data / 'pass1' / slug / 'cache'
    n = 0
    for k, (_, pdf, _) in enumerate(sources(slug, data)):
        for rec in _records(cache / pdf.stem, k):
            pid = rec['page']
            src = cache / pdf.stem / f'page-{source_page(pid)[1]:03d}.png'
            rec_path = cache / f'page-{pid:03d}.json'
            if not rec_path.exists():
                rec_path.write_text(json.dumps(rec, ensure_ascii=False))
            png = cache / f'page-{pid:03d}.png'
            if not png.exists():
                png.symlink_to(src.relative_to(cache))
            n += 1
    return n


def read_district(slug: str, data: Path, lgd_list: Path, census_dir: Path, log) -> dict:
    """Pass A for one district: the DP order's main table and schedule (as in 2026) joined to the TP orders'
    seats and villages; writes pass1/<d>/dp_seats.csv, tp_villages.csv, issues.csv, checks.json."""
    from . import census, run
    from .match import Matcher, load_aliases
    district = DISTRICTS[slug][0]
    out = data / 'pass1' / slug
    flat_cache(slug, data)
    lgd = run.lgd_villages(lgd_list, district)
    aliases = load_aliases(district=district)
    items, info = tp_items(slug, data, Matcher(lgd, aliases))
    dp_pdf = sources(slug, data)[0][1]
    r = run.read_order(_records(out / 'cache' / dp_pdf.stem, 0), lgd, aliases, annex2_items=items)
    vrows = run.village_rows(r)
    chk = run.run_checks(r, lgd, vrows, census.populations(census_dir))
    run._write_csv(out / 'dp_seats.csv', run.dp_rows(r), run.DP_FIELDS)
    run._write_csv(out / 'tp_villages.csv', vrows, run.VILLAGE_FIELDS)
    run._write_csv(out / 'issues.csv', run.issue_rows(r, vrows, chk), run.ISSUE_FIELDS)
    summary = run.summarise(r, vrows, chk)
    summary['dropped_2015_pages'] = info['dropped_pages']
    (out / 'checks.json').write_text(json.dumps({'summary': summary, **chk, 'tp_totals_by_page': info['totals']},
                                                ensure_ascii=False, indent=1, default=str))
    log(f'pass A {slug}: ' + json.dumps({k: v for k, v in summary.items() if k != 'checks_ok'}, ensure_ascii=False))
    return summary


# ---------------------------------------------------------------- extra checks

def _row(kind: str, no: int, source: str, a=('', ''), b=('', '')) -> dict:
    return {'kind': kind, 'dp_no': no, 'source': source, 'order': a[0], 'other': b[0],
            'taluka_order': a[1], 'taluka_other': b[1]}


def compare_seats(order: dict[int, tuple[str, str]], other: dict[int, tuple[str, str]], source: str) -> list[dict]:
    """DP seats {no: (name, taluka)} of the older order against another list (the 2026 rotation order, the
    polling lists): seats missing or extra, names that differ (a spelling variant is reported as such)."""
    out = []
    for no in sorted(set(order) | set(other)):
        if no not in other:
            out.append(_row('missing', no, source, order[no]))
        elif no not in order:
            out.append(_row('extra', no, source, b=other[no]))
        else:
            (a, ta), (b, tb) = order[no], other[no]
            kinds = []
            if a != b:
                kinds.append('name_variant' if names.seat_name_similarity(a, b) >= 0.85 else 'name_differs')
            if tb and ta != tb and names.seat_name_similarity(ta, tb) < 0.85:
                kinds.append('taluka_differs')
            if kinds:
                out.append(_row(';'.join(kinds), no, source, order[no], other[no]))
    return out


def parse_rot2026(text: str) -> dict[int, dict]:
    """pass2/<d>/rot2026.txt: the 2026 rotation order's schedule, {seat no: {name, taluka, reservation}}."""
    out = {}
    for ln in text.splitlines():
        ln = re.sub(r'\s*#.*$', '', ln).strip()
        if not ln:
            continue
        f = [x.strip() for x in ln.split('|')]
        if len(f) >= 7 and names.to_int(f[2]) is not None:
            out[names.to_int(f[2])] = {'name': f[3], 'taluka': f[1], 'reservation': f[6]}
    return out


def _csv(path: Path) -> list[dict]:
    import csv
    if not path.exists():
        return []
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _write(path: Path, rows: list[dict], fields: list[str]) -> None:
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


SEAT_CHECK_FIELDS = ['kind', 'dp_no', 'source', 'order', 'other', 'taluka_order', 'taluka_other']
URBAN_FIELDS = ['id', 'dp_no', 'taluka_latin', 'tp_no', 'village_gu', 'final_code', 'final_name', 'status',
                'evidence']


POLL_TP_FIELDS = ['lgd_code', 'village', 'order_dp', 'order_tp', 'order_tp_name', 'polling_dp', 'polling_tp',
                  'polling_tp_name']


def polling_tp_agreement(rows: list[dict], poll_rows: list[dict]) -> dict:
    """The 2026 polling-station lists against the older order's seats, village by village (LGD code): the same
    TP seat number (the TP delimitation in use in 2026) and DP seat? Villages split between seats are left out."""
    from collections import defaultdict
    seats = defaultdict(set)
    for r in rows:
        if r.get('final_code') and r.get('status') in ('confirmed', 'probable'):
            seats[r['final_code']].add((names.to_int(r['dp_no']), names.to_int(r['tp_no']), r['tp_name_gu']))
    out = {'compared': 0, 'agree': 0, 'dp_agree': 0, 'differ': []}
    for p in poll_rows:
        s = seats.get(p.get('lgd_code', ''))
        pdp, ptp = names.to_int(p.get('dp_no')), names.to_int(p.get('tp_no'))
        if not s or len(s) != 1 or ptp is None:
            continue
        dp, tp, tp_name = next(iter(s))
        out['compared'] += 1
        out['agree'] += tp == ptp
        out['dp_agree'] += dp == pdp
        if tp != ptp or dp != pdp:
            out['differ'].append({'lgd_code': p['lgd_code'], 'village': p.get('village_name', ''), 'order_dp': dp,
                                  'order_tp': tp, 'order_tp_name': tp_name, 'polling_dp': pdp, 'polling_tp': ptp,
                                  'polling_tp_name': p.get('tp_name', '')})
    return out


def district_checks(slug: str, data: Path, lgd_list: Path) -> dict:
    """The extra checks of one older district (needs pass B, and reconciled/<d>/villages.csv for now-urban):
    DP seat names and counts of the older order against the 2026 rotation order and the polling lists, the
    reservation each seat takes from the 2026 order, and the villages LGD now files as urban."""
    from collections import Counter

    from . import reconcile, run
    p2, out = data / 'pass2' / slug, data / 'reconciled' / slug
    raw = reconcile.parse_raw_dp((p2 / 'raw_dp.txt').read_text(encoding='utf-8'))
    order = {d['dp_no']: (d['name_gu'], d['taluka_gu']) for d in raw['dps']}
    rot = parse_rot2026((p2 / 'rot2026.txt').read_text(encoding='utf-8')) if (p2 / 'rot2026.txt').exists() else {}
    poll_rows = _csv(reconcile.polling_dir(data, slug) / 'village_seat.csv')
    by_dp = {}
    for r in poll_rows:
        if names.to_int(r.get('dp_no')) is not None and r.get('dp_name'):
            by_dp.setdefault(names.to_int(r['dp_no']), Counter())[r['dp_name']] += 1
    poll = {no: (c.most_common(1)[0][0], '') for no, c in by_dp.items()}
    diffs = compare_seats(order, {k: (v['name'], v['taluka']) for k, v in rot.items()}, 'rotation_2026')
    diffs += [d for d in compare_seats(order, poll, 'polling') if d['kind'] != 'missing']
    _write(out / 'seat_checks.csv', diffs, SEAT_CHECK_FIELDS)
    lgd = {v['code']: v for v in run.lgd_villages(lgd_list, DISTRICTS[slug][0])}
    rows = _csv(out / 'villages.csv')
    urban = [{**r, 'evidence': why} for r, why in now_urban(rows, lgd)]
    _write(out / 'now_urban.csv', urban, URBAN_FIELDS)
    tp_cmp = polling_tp_agreement(rows, poll_rows)
    _write(out / 'polling_tp_check.csv', tp_cmp['differ'], POLL_TP_FIELDS)
    from . import census
    pops = census.populations(data / 'pass1' / '_cache' / 'census')
    c11 = {code: pops[v['census2011']] for code, v in lgd.items() if v['census2011'] in pops}
    vpop = village_population_check(rows, printed_village_populations((p2 / 'raw_tp.txt').read_text(encoding='utf-8')),
                                    c11)
    _write(out / 'village_pop_check.csv', vpop['off'], POP_FIELDS)
    return {'dp_order': len(order), 'dp_rotation_2026': len(rot), 'dp_polling': len(poll),
            'polling_tp_compared': tp_cmp['compared'], 'polling_tp_agree': tp_cmp['agree'],
            'polling_dp_agree': tp_cmp['dp_agree'], 'village_pop_compared': vpop['compared'],
            'village_pop_within_2pct': vpop['within'],
            'annex1_rows': raw['annex1_rows'], 'seat_differences': Counter(d['kind'] for d in diffs),
            'reservation_2026': Counter(v['reservation'] for v in rot.values()), 'now_urban': len(urban)}


# names.reservation's wording -> the labels the 25 districts' seats carry (pass 2's builder)
LABELS = {'Scheduled Caste': 'SC', 'Scheduled Caste (woman)': 'SC (Women)', 'Scheduled Tribe': 'ST',
          'Scheduled Tribe (woman)': 'ST (Women)', 'SEBC': 'SEBC', 'SEBC (woman)': 'SEBC (Women)',
          'General (woman)': 'General (Women)', 'Unreserved': 'Unreserved (General)'}


def reservation_label(text: str) -> str:
    """A printed reservation as the 25 districts label it ('' when unreadable)."""
    return LABELS.get(names.reservation(text), '')


def order_map(slug: str, data: Path) -> Path:
    """reconciled/<d>/order_map.png before reconcile draws (it looks for a 2026 order these districts lack): the
    DP order's own map page (pass B's done.json map_page), or a note that the order prints none."""
    from . import draw
    out = data / 'reconciled' / slug / 'order_map.png'
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    done = data / 'pass2' / slug / 'done.json'
    page = names.to_int(str(json.loads(done.read_text()).get('map_page') or '')) if done.exists() else None
    if page:
        draw.order_map(sources(slug, data)[0][1], page, out)
    else:
        import subprocess
        subprocess.run(['magick', '-size', '1000x1400', 'xc:white', '-fill', 'black', '-pointsize', '28',
                        '-font', '/System/Library/Fonts/Supplemental/Arial.ttf', '-annotate', '+40+80',
                        f'{DISTRICTS[slug][2]}: the order prints no map', str(out)], check=True, timeout=60)
    return out


def finish_geojson(slug: str, data: Path) -> int:
    """reconciled/<d>/dp_seats.geojson after reconcile: name the older order as the source and give each seat
    its 2026 reservation (the 2026 rotation order) beside the older order's own (reservation_order)."""
    path = data / 'reconciled' / slug / 'dp_seats.geojson'
    rot_path = data / 'pass2' / slug / 'rot2026.txt'
    if not path.exists() or not rot_path.exists():
        return 0
    rot = parse_rot2026(rot_path.read_text(encoding='utf-8'))
    gj = json.loads(path.read_text())
    _, year, pdf, rslug = DISTRICTS[slug]
    gj['name'] = f'{slug}_dp_seats_2026'
    gj['source'] = (f'State Election Commission, Gujarat: District Panchayat delimitation order {year} ({pdf}), kept '
                    f'for 2026 by the 2026 rotation order ({rslug}-dp-2026.pdf); villages from the taluka '
                    'panchayat delimitation orders')
    n = 0
    for f in gj['features']:
        p = f['properties']
        r = rot.get(p['dp_no'])
        p.setdefault('reservation_order', p.get('reservation', ''))
        p['reservation_2026_gu'] = r['reservation'] if r else ''
        p['reservation'] = reservation_label(r['reservation']) if r else ''
        n += bool(r)
    path.write_text(json.dumps(gj, ensure_ascii=False))
    return n


def printed_village_populations(raw_tp: str) -> dict[str, int]:
    """pass2/<d>/raw_tp.txt -> {row id 'taluka_latin:tp_no:village_order_no': the population pass B wrote after the
    village as '# <n>'} (the TP order prints each village's population; pass B kept it as a comment)."""
    out, tal, tp, k = {}, '', 0, 0
    for ln in raw_tp.splitlines():
        if not ln.strip():
            continue
        if ln.startswith('#TALUKA'):
            tal = ln[len('#TALUKA'):].split('|')[1].strip()
        elif ln.startswith('#'):
            continue
        elif ln.startswith('@'):
            tp, k = names.to_int(ln[1:].split('|')[0]), 0
        else:
            k += 1
            m = re.match(r'\s*([0-9૦-૯,]+)', ln.split('#', 1)[1]) if '#' in ln else None
            n = names.to_int(m.group(1).replace(',', '')) if m else None
            if n is not None:
                out[f'{tal}:{tp}:{k}'] = n
    return out


POP_FIELDS = ['id', 'dp_no', 'village_gu', 'final_code', 'final_name', 'status', 'printed', 'census_diff_pct']


def village_population_check(rows: list[dict], printed: dict[str, int], census: dict[str, int],
                             tol: float = 0.02) -> dict:
    """Each whole village's printed population against Census 2011 for its final code (the order's figures are
    Census 2011): a mismatch beyond tol is a signal of a wrong code. Parts and shared codes are left out.
    The Census figure itself is not returned (only the difference)."""
    from collections import Counter
    uses = Counter(r['final_code'] for r in rows if r.get('final_code'))
    out = {'compared': 0, 'within': 0, 'off': []}
    for r in rows:
        code, p = r.get('final_code'), printed.get(r['id'])
        if not code or p is None or code not in census or uses[code] > 1 or str(r.get('part')) == 'True':
            continue
        out['compared'] += 1
        c = census[code]
        diff = (p - c) / c if c else (0.0 if p == 0 else 1.0)
        if abs(diff) <= tol:
            out['within'] += 1
        else:
            out['off'].append({**{f: r.get(f, '') for f in POP_FIELDS}, 'printed': p,
                               'census_diff_pct': round(diff * 100, 1)})
    return out


LOG_FIELDS = ['district', 'row_id', 'page', 'crop', 'reading_gu', 'decision_code', 'decision_name', 'status',
              'shared_ok', 'note', 'geometry']


def new_log_lines(log: list[dict], lines: list[dict]) -> list[dict]:
    """Lines not already in the review log (same district, row, decision, status, geometry and note): the log is
    append-only, so merging a third-look file twice adds nothing."""
    def key(x: dict) -> tuple:
        return tuple((x.get(f) or '').strip() for f in ('district', 'row_id', 'decision_code', 'status', 'geometry',
                                                        'note'))
    have = {key(x) for x in log}
    out = []
    for x in lines:
        if key(x) not in have:
            have.add(key(x))
            out.append({f: x.get(f, '') for f in LOG_FIELDS})
    return out


def urban_log_lines(slug: str, urban: list[dict], log: list[dict]) -> list[dict]:
    """Review-log lines for villages now urban: the row keeps its code and status, and is not drawn
    (geometry=none). A row the third look decided otherwise since is left alone."""
    last = {x['row_id']: x for x in log if x['district'] == slug}
    out = []
    for r in urban:
        x = last.get(r['id'])
        if x and (x.get('decision_code') != r['final_code'] or x.get('geometry') == 'none'):
            continue
        out.append({'district': slug, 'row_id': r['id'], 'page': (x or {}).get('page', ''), 'crop': '',
                    'reading_gu': r['village_gu'], 'decision_code': r['final_code'], 'decision_name': r['final_name'],
                    'status': r['status'], 'shared_ok': (x or {}).get('shared_ok', ''),
                    'note': f"now_urban: {r['evidence']}; kept in the seat list, not drawn"
                            + (f"; {x['note']}" if x else ''), 'geometry': 'none'})
    return out


def merge_logs(slugs: list[str], data: Path, log) -> int:
    """Third-look files (reconciled/<d>_third_look.csv) and now-urban lines appended to reconciled/review_log.csv."""
    path = data / 'reconciled' / 'review_log.csv'
    have = _csv(path)
    add = []
    for d in slugs:
        add += new_log_lines(have + add, _csv(data / 'reconciled' / f'{d}_third_look.csv'))
    for d in slugs:
        urban = _csv(data / 'reconciled' / d / 'now_urban.csv')
        add += new_log_lines(have + add, urban_log_lines(d, urban, have + add))
    if add:
        import csv
        new = not path.exists()
        with open(path, 'a', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
            if new:
                w.writeheader()
            w.writerows(add)
    log(f'review log: {len(add)} lines added')
    return len(add)


def run_checks(slugs: list[str], data: Path, lgd_list: Path, log) -> None:
    path = data / 'reconciled' / 'older_checks.json'
    res = json.loads(path.read_text()) if path.exists() else {}
    for d in slugs:
        if not (data / 'pass2' / d / 'raw_dp.txt').exists():
            log(f'checks {d}: no pass B yet')
            continue
        res[d] = district_checks(d, data, lgd_list)
        log(f'checks {d}: ' + json.dumps(res[d], ensure_ascii=False))
    (data / 'reconciled').mkdir(parents=True, exist_ok=True)
    (data / 'reconciled' / 'older_checks.json').write_text(json.dumps(res, ensure_ascii=False, indent=1))


# the sub-districts LGD keeps for a city's area (a municipal corporation); '<x> City' ones too
CITY_SUBDISTRICTS = {'Asarva', 'Ghatlodiya', 'Maninagar', 'Sabarmati', 'Vatva', 'Vejalpur',
                     'Rajkot East', 'Rajkot South', 'Rajkot West'}


def now_urban(rows: list[dict], lgd: dict[str, dict]) -> list[tuple[dict, str]]:
    """Rows of an older seat list whose village LGD now files as urban: category Urban, or under a city's
    sub-district (inferred). Returns (row, evidence)."""
    out = []
    for r in rows:
        v = lgd.get(r.get('final_code') or '')
        if not v:
            continue
        sd = v.get('subdistrict', '')
        if v.get('category', '').lower() == 'urban':
            out.append((r, f'LGD village_category Urban (sub-district {sd})'))
        elif sd in CITY_SUBDISTRICTS or sd.endswith(' City'):
            out.append((r, f"LGD files it under the city sub-district {sd} (category {v.get('category')}); "
                           'inferred urban'))
    return out
