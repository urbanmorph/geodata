"""One district's pass 1, from cached page records to the output files: read the three tables, name the
talukas, match the villages, join DP seats to TP seats, check, and write dp_seats.csv, tp_villages.csv,
issues.csv and checks.json. read_order() does the reading and joining without touching files (tests use it)."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

from . import census, checks, tables
from .match import CLOSE, Matcher, assign, load_aliases
from .names import clean, seat_name_similarity, to_int
from .translit import translit

TP_NAME_OK = 0.75      # a main-table TP name this alike to Annexure-2's seat of that number confirms the number


def load_records(cache: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(cache.glob('page-*.json'))]


def lgd_villages(lgd_list: Path, district: str) -> list[dict]:
    import duckdb
    con = duckdb.connect()
    rows = con.execute(
        "SELECT village_code, village_name, subdistrict_name, village_category, village_census_2011_code "
        "FROM read_parquet(?) WHERE state_name ILIKE 'gujarat' AND district_name = ? ORDER BY village_code",
        [str(lgd_list), district]).fetchall()
    return [{'code': c, 'name': n, 'subdistrict': sd, 'category': (cat or '').capitalize(), 'census2011': c11 or ''}
            for c, n, sd, cat, c11 in rows]


def order_total(records: list[dict]) -> int | None:
    """Page 1's count of the district panchayat's seats ('કુલ બેઠકો'), when OCR read it as a number."""
    for rec in records[:2]:
        for t in rec['tables']:
            head = ' '.join(c['text'] for c in t['cells'] if c['r0'] <= 1)
            if 'કુલ' in head and 'બેઠક' in head:
                last = max(c['r0'] for c in t['cells'])
                cell = next((c for c in t['cells'] if c['r0'] == last and c['c0'] == 1), None)
                if cell and cell['digits'].strip():
                    return to_int(cell['digits'])
    return None


def _seat_vote(matcher: Matcher, texts: list[str]) -> str | None:
    """The sub-district most of a seat's villages match, district-wide (None when none match closely)."""
    votes = Counter()
    for text in texts:
        m = matcher.match(text, '')
        if m.score >= CLOSE and m.subdistrict:
            votes[m.subdistrict.replace(' City', '')] += 1
    return votes.most_common(1)[0][0] if votes else None


def split_blocks(seats: list[tuple[int, str | None]]) -> list[tuple[int, str | None]]:
    """Re-cut taluka blocks by village evidence. seats: (block, sub-district most of the seat's villages match,
    or None) in print order. A block whose seats run in one sub-district and then (for two seats or more) in
    another holds two talukas whose caption was missed: it is cut there. Returns (new block, sub-district)."""
    out: list[tuple[int, str | None]] = []
    new_block = -1
    i = 0
    while i < len(seats):
        j = i
        while j < len(seats) and seats[j][0] == seats[i][0]:
            j += 1
        sds = [sd for _, sd in seats[i:j]]
        known = [sd for sd in sds if sd]
        if known:                                   # fill gaps from the seat before (or after, at the start)
            filled, prev = [], known[0]
            for sd in sds:
                prev = sd or prev
                filled.append(prev)
            sds = filled
        runs: list[list] = []
        for sd in sds:
            if runs and runs[-1][0] == sd:
                runs[-1][1] += 1
            else:
                runs.append([sd, 1])
        changed = True
        while changed and len(runs) > 1:            # a lone odd seat joins its neighbours
            changed = False
            for k, (sd, n) in enumerate(runs):
                if n < 2:
                    runs[k][0] = runs[k - 1][0] if k else runs[k + 1][0]
                    merged = []
                    for r in runs:
                        if merged and merged[-1][0] == r[0]:
                            merged[-1][1] += r[1]
                        else:
                            merged.append(list(r))
                    runs, changed = merged, True
                    break
        for sd, n in runs:
            new_block += 1
            out += [(new_block, sd)] * n
        i = j
    return out


def pair_dps(a1: list, main: list) -> list[tuple]:
    """(Annexure-1 seat, its main-table seat or None): by name, best pairs first (a seat number read wrong, or a
    stray row at the top of the main table, would shift a pairing by number). A DP seat is named after one of
    its TP seats, so the main table's TP names count too (its DP name cell is sometimes unreadable)."""
    def alike(a, d) -> float:
        by_tp = max((seat_name_similarity(a.name, re.sub(r'[-\s]*[0-9૦-૯રપ]{1,2}$', '', tp.name)) for tp in d.tps),
                    default=0.0)
        return max(seat_name_similarity(a.name, d.name), by_tp - 0.05) + (0.1 if a.no == d.no else 0)

    scored = sorted(((alike(a, d), i, j) for i, a in enumerate(a1) for j, d in enumerate(main)), reverse=True)
    got: dict[int, int] = {}
    used: set[int] = set()
    for score, i, j in scored:
        if score < 0.6:
            break
        if i not in got and j not in used:
            got[i] = j
            used.add(j)
    return [(a, main[got[i]] if i in got else None) for i, a in enumerate(a1)]


def read_order(records: list[dict], lgd: list[dict], aliases: dict | None = None,
               annex2_items: list[tuple] | None = None) -> dict:
    """Everything pass 1 reads from one order, joined: {'dps', 'tps', 'matches', 'issues', ...}.
    annex2_items, when given, stand in for the order's own Annexure-2: (page, table index, table) from other
    documents (the older districts' taluka panchayat orders, see older.py)."""
    by_page = {r['page']: r for r in records}
    kinds = tables.classify(records)
    items = {k: [(p, ti, by_page[p]['tables'][ti]) for p, ti in v] for k, v in kinds.items()}
    if annex2_items is not None:
        items['annex2'] = annex2_items
    a1, i1 = tables.read_annex1(items['annex1'])
    main, im = tables.read_main(items['main'])
    tps, i2 = tables.read_annex2(items['annex2'])
    issues = [{'kind': 'table', **i} for i in i1 + im + i2]
    matcher = Matcher(lgd, aliases)

    # talukas: where each seat's villages lie (district-wide matches) re-cuts the blocks where a caption was
    # missed; a block's taluka is its caption when that agrees with (or there is no) village evidence
    votes = [_seat_vote(matcher, [v.text for v in s.villages]) for s in tps]
    recut = split_blocks([(s.block, sd) for s, sd in zip(tps, votes)])
    printed_block = [s.block for s in tps]
    first_of: dict[int, int] = {}
    fresh = False
    for i, (s, (nb, _)) in enumerate(zip(tps, recut)):
        if nb not in first_of:
            first_of[nb] = i
            fresh = i > 0 and printed_block[i - 1] == printed_block[i]   # cut out of a block: numbering restarts
            if fresh:
                issues.append({'kind': 'taluka', 'page': s.page, 'issue': f'seats from {s.no}-{s.name} on lie in '
                               f'{recut[i][1]}, not with the seats before them: a new taluka block, numbered from 1 '
                               '(inferred)'})
        if fresh:
            s.no = i - first_of[nb] + 1
            s.taluka_label = None
        s.block = nb
    block_sd: dict[int, str] = {}
    for nb, i in first_of.items():
        label, vote = tps[i].taluka_label, recut[i][1]
        sd, score = matcher.taluka(label) if label else ('', 0.0)
        if vote and (score < 0.75 or vote != sd and score < 0.9):
            if label:
                issues.append({'kind': 'taluka', 'page': tps[i].page,
                               'issue': f'taluka caption {label!r} ~ {sd} ({score:.2f}); its villages lie in {vote}'})
            sd = vote
        block_sd[nb] = sd

    rows = [(block_sd[s.block], v.text) for s in tps for v in s.villages]
    matches = assign(matcher, rows)

    # DP seats: Annexure-1 names the seat, its taluka and reservation; the main table lists its TP seats
    dps = []
    seats_of_sd: dict[str, list] = {}
    for s in tps:
        seats_of_sd.setdefault(block_sd[s.block], []).append(s)
    claimed: set[tuple] = set()
    pending = []                     # (dp, main-table TP row) not yet tied to an Annexure-2 seat
    pairs = pair_dps(a1, main)
    paired = {id(d) for _, d in pairs if d is not None}
    have = {a.no for a in a1}
    for d in main:                       # a main-table seat Annexure-1 lacks (a row OCR lost there)
        if id(d) not in paired and d.tps and d.no not in have and len(d.name) >= 2:
            pairs.append((tables.Annex1Row(d.no, d.name, d.taluka_label, '', d.sc_rank, d.st_rank, d.page), d))
            have.add(d.no)
            issues.append({'kind': 'join', 'page': d.page, 'issue': f'DP {d.no} {d.name}: from the main table only '
                           '(no Annexure-1 row read; reservation unknown)'})
    pairs.sort(key=lambda x: x[0].no)
    for a, d in pairs:
        sd, _ = matcher.taluka(a.taluka_label) if a.taluka_label else ('', 0.0)
        if d is None:
            issues.append({'kind': 'join', 'page': a.page, 'issue': f'DP {a.no} {a.name}: no main-table seat '
                           'of a like name'})
        elif d.no != a.no:
            issues.append({'kind': 'join', 'page': d.page, 'issue': f'DP {a.no} {a.name}: paired by name with '
                           f'main-table row {d.no} {d.name!r}'})
        if not sd and d is not None:
            sd, _ = matcher.taluka(d.taluka_label)
        dp = {'no': a.no, 'name': a.name, 'taluka_gu': a.taluka_label, 'taluka': sd,
              'reservation': a.reservation, 'sc_rank': a.sc_rank, 'st_rank': a.st_rank,
              'population': d.population if d else None, 'tps': [], 'page': d.page if d else a.page,
              'pages': sorted({a.page} | ({d.page} if d else set()))}
        dps.append(dp)
        for tp in (d.tps if d else []):
            by_no = {s.no: s for s in seats_of_sd.get(sd, [])}
            if tp.no in by_no and (sd, tp.no) not in claimed and \
                    seat_name_similarity(tp.name, by_no[tp.no].name) >= TP_NAME_OK:
                dp['tps'].append(((sd, tp.no), tp))         # number and name agree
                claimed.add((sd, tp.no))
            else:
                pending.append((dp, tp))
    left = []
    for dp, tp in pending:                                  # then by name, among the seats still free
        key = _tp_key(tp, dp['taluka'], seats_of_sd.get(dp['taluka'], []), claimed, issues, dp['no'], dp['page'])
        if key:
            dp['tps'].append((key, tp))
            claimed.add(key)
        else:
            left.append((dp, tp))
    for sd in dict.fromkeys(dp['taluka'] for dp, _ in left):  # last, by elimination within the taluka
        rows_left = [x for x in left if x[0]['taluka'] == sd]
        free = [s for s in seats_of_sd.get(sd, []) if (sd, s.no) not in claimed]
        if len(free) != len(rows_left) or len({id(dp) for dp, _ in rows_left}) != 1:
            continue                     # only when one DP seat is left wanting exactly the seats left over
        for (dp, tp), seat in zip(rows_left, free):
            dp['tps'].append(((sd, seat.no), tp))
            claimed.add((sd, seat.no))
            issues.append({'kind': 'join', 'page': dp['page'], 'issue': f"DP {dp['no']}: unreadable main table TP "
                           f"{tp.name!r} taken as TP {seat.no}-{seat.name}, by elimination in {sd} (inferred; "
                           'its population may belong to the other seat taken so)'})
    for dp in dps:
        dp['tps'].sort(key=lambda x: x[0][1])
    return {'kinds': kinds, 'annex1': a1, 'main': main, 'tps': tps, 'block_sd': block_sd, 'matches': matches,
            'dps': dps, 'issues': issues, 'order_total': order_total(records)}


def _tp_key(tp, sd: str, seats: list, claimed: set, issues: list, dp_no: int, page: int) -> tuple | None:
    """(taluka, TP no) of a main-table TP row: its printed number when Annexure-2's seat of that number has a
    like name, else the unclaimed seat of the taluka with the most alike name."""
    by_no = {s.no: s for s in seats}
    if tp.no in by_no and seat_name_similarity(tp.name, by_no[tp.no].name) >= TP_NAME_OK:
        return sd, tp.no
    best = max(((seat_name_similarity(tp.name, s.name), s) for s in seats if (sd, s.no) not in claimed),
               key=lambda x: x[0], default=(0.0, None))
    floor = 0.8 if tp.no in by_no else 0.65    # a number with no seat of a like name is likely misread
    if tp.no in by_no and seat_name_similarity(tp.name, by_no[tp.no].name) < 0.5:
        floor = 0.65
    if best[1] is not None and best[0] >= floor:
        if tp.no is not None:
            issues.append({'kind': 'join', 'page': page, 'issue': f'DP {dp_no}: main table TP {tp.no}-{tp.name} '
                           f'read as TP {best[1].no}-{best[1].name} by name'})
        return sd, best[1].no
    if tp.no is not None and (sd, tp.no) not in claimed:
        issues.append({'kind': 'join', 'page': page,
                       'issue': f'DP {dp_no}: main table TP {tp.no}-{tp.name} not like Annexure-2 '
                                f'{by_no[tp.no].name if tp.no in by_no else "(none)"}; number kept'})
        return sd, tp.no
    issues.append({'kind': 'join', 'page': page, 'issue': f'DP {dp_no}: main table TP {tp.name!r}: no number'})
    return None


def village_rows(r: dict) -> list[dict]:
    """tp_villages.csv rows, in print order."""
    dp_of = {key: d['no'] for d in r['dps'] for key, _ in d['tps']}
    out, it = [], iter(r['matches'])
    for s in r['tps']:
        sd = r['block_sd'][s.block]
        for pos, v in enumerate(s.villages, 1):
            m = next(it)
            out.append({'taluka': sd, 'tp_no': s.no, 'tp_name': s.name, 'dp_no': dp_of.get((sd, s.no), ''),
                        'order_position': pos, 'printed_no': v.printed_no if v.printed_no is not None else '',
                        'village_gu': clean(v.text), 'village_latin': m.latin, 'part': m.part, 'wards': m.wards,
                        'lgd_code': m.lgd_code, 'lgd_name': m.lgd_name, 'lgd_subdistrict': m.subdistrict,
                        'score': m.score, 'method': m.method, 'page': v.page})
    return out


def dp_rows(r: dict) -> list[dict]:
    out = []
    for d in r['dps']:
        tps = d['tps']
        tp_sum = sum(tp.population or 0 for _, tp in tps) if tps and all(tp.population for _, tp in tps) else ''
        out.append({'dp_no': d['no'], 'dp_name': d['name'], 'dp_name_latin': translit(d['name']),
                    'taluka': d['taluka'], 'taluka_gu': d['taluka_gu'], 'reservation': d['reservation'],
                    'sc_rank': d['sc_rank'] or '', 'st_rank': d['st_rank'] or '',
                    'tp_seats': ';'.join(str(k[1]) for k, _ in tps),
                    'tp_names': ';'.join(tp.name for _, tp in tps),
                    'tp_populations': ';'.join(f'{k[1]}:{tp.population or ""}' for k, tp in tps),
                    'population': d['population'] or '', 'population_tp_sum': tp_sum,
                    'pages': ';'.join(map(str, d['pages']))})
    return out


def run_checks(r: dict, lgd: list[dict], vrows: list[dict], pops: dict[str, int]) -> dict:
    annex2 = {(r['block_sd'][s.block], s.no) for s in r['tps']}
    dp_tps = {d['no']: [k for k, _ in d['tps']] for d in r['dps']}
    by_taluka: dict[str, list[int]] = {}
    for s in r['tps']:
        by_taluka.setdefault(r['block_sd'][s.block] or f'block {s.block}', []).append(s.no)
    seat_rows = [{'lgd_code': v['lgd_code'], 'seat': f"{v['taluka']}-{v['tp_no']}", 'part': v['part']}
                 for v in vrows]
    dp_seat_rows = [{'lgd_code': v['lgd_code'], 'seat': str(v['dp_no']), 'part': v['part']} for v in vrows]
    c11 = {v['code']: v['census2011'] for v in lgd}
    pop_by_code = {code: pops[c11[code]] for code in c11 if c11[code] in pops}
    tp_pop = {(r['block_sd'][s.block], s.no): None for s in r['tps']}
    for d in r['dps']:
        for k, tp in d['tps']:
            tp_pop[k] = tp.population
    tps = []
    for s in r['tps']:
        k = (r['block_sd'][s.block], s.no)
        vs = [(v['lgd_code'], v['part']) for v in vrows if (v['taluka'], v['tp_no']) == k]
        tps.append({'seat': f'{k[0]}-{k[1]}', 'printed': tp_pop.get(k), 'villages': vs})
    dp_arith = []
    for d in r['dps']:
        tp_sum = sum(tp.population or 0 for _, tp in d['tps'])
        if d['population'] and tp_sum and tp_sum != d['population']:
            dp_arith.append((d['no'], d['population'], tp_sum))
    dps_for_pop = []
    for d in r['dps']:
        keys = {k for k, _ in d['tps']}
        vs = [(v['lgd_code'], v['part']) for v in vrows if (v['taluka'], v['tp_no']) in keys]
        dps_for_pop.append({'seat': f"DP {d['no']}", 'printed': d['population'], 'villages': vs})
    assigned = {v['lgd_code'] for v in vrows if v['lgd_code']}
    return {
        'tp_in_one_dp': checks.tp_in_one_dp(annex2, dp_tps),
        'dp_count': checks.dp_count(len([d for d in r['dps'] if d['tps']]), len(r['annex1']), r['order_total']),
        'tp_numbering': checks.tp_numbering(by_taluka),
        'village_once_tp': checks.village_once(seat_rows),
        'village_once_dp': checks.village_once(dp_seat_rows),
        'population_tp': checks.population(tps, pop_by_code) if pops else {'note': 'no census table'},
        'population_dp': checks.population(dps_for_pop, pop_by_code) if pops else {'note': 'no census table'},
        'dp_population_equals_sum_of_tp': {'ok': not dp_arith, 'mismatches': dp_arith},
        'unassigned': checks.unassigned(lgd, assigned),
        'census_source': census.LICENCE_NOTE,
    }


def _write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    part = path.with_suffix(path.suffix + '.part')
    with open(part, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    part.replace(path)


VILLAGE_FIELDS = ['taluka', 'tp_no', 'tp_name', 'dp_no', 'order_position', 'printed_no', 'village_gu',
                  'village_latin', 'part', 'wards', 'lgd_code', 'lgd_name', 'lgd_subdistrict', 'score', 'method',
                  'page']
DP_FIELDS = ['dp_no', 'dp_name', 'dp_name_latin', 'taluka', 'taluka_gu', 'reservation', 'sc_rank', 'st_rank',
             'tp_seats', 'tp_names', 'tp_populations', 'population', 'population_tp_sum', 'pages']
ISSUE_FIELDS = ['kind', 'page', 'where', 'issue']


def issue_rows(r: dict, vrows: list[dict], chk: dict) -> list[dict]:
    out = [{'kind': i['kind'], 'page': i.get('page', ''), 'where': '', 'issue': i['issue']} for i in r['issues']]
    for v in vrows:
        if v['method'] in ('weak', 'unmatched', 'duplicate', 'other_taluka') or (v['score'] < CLOSE and v['method'] != 'alias'):
            out.append({'kind': 'village', 'page': v['page'], 'where': f"{v['taluka']} TP {v['tp_no']}",
                        'issue': f"{v['village_gu']} ({v['village_latin']}) -> {v['lgd_name'] or '?'} "
                                 f"{v['score']} {v['method']}"})
    for name, c in chk.items():
        if isinstance(c, dict) and c.get('ok') is False:
            detail = {k: v for k, v in c.items() if k != 'ok'}
            out.append({'kind': 'check', 'page': '', 'where': name, 'issue': json.dumps(detail, ensure_ascii=False)[:2000]})
    return out


def read_district(slug: str, district: str, ctx: dict) -> dict:
    out = ctx['out_dir'](slug)
    records = load_records(out / 'cache')
    lgd = lgd_villages(ctx['lgd_list'], district)
    r = read_order(records, lgd, load_aliases(district=district))
    vrows = village_rows(r)
    chk = run_checks(r, lgd, vrows, census.populations(ctx['shared'] / 'census'))
    _write_csv(out / 'dp_seats.csv', dp_rows(r), DP_FIELDS)
    _write_csv(out / 'tp_villages.csv', vrows, VILLAGE_FIELDS)
    _write_csv(out / 'issues.csv', issue_rows(r, vrows, chk), ISSUE_FIELDS)
    summary = summarise(r, vrows, chk)
    (out / 'checks.json').write_text(json.dumps({'summary': summary, **chk}, ensure_ascii=False, indent=1,
                                                default=str))
    ctx['log'](f'read {slug}: ' + json.dumps(summary, ensure_ascii=False))
    ctx['progress'](slug, read=summary)
    return summary


def summarise(r: dict, vrows: list[dict], chk: dict) -> dict:
    methods = Counter(v['method'] for v in vrows)
    return {'dp_seats': len(r['dps']), 'dp_annexure1': len(r['annex1']), 'dp_main_table': len(r['main']),
            'order_total': r['order_total'], 'tp_seats': len(r['tps']),
            'tp_in_main': sum(len(d['tps']) for d in r['dps']), 'villages': len(vrows), **dict(methods),
            'checks_ok': [k for k, c in chk.items() if isinstance(c, dict) and c.get('ok') is True],
            'checks_failed': [k for k, c in chk.items() if isinstance(c, dict) and c.get('ok') is False]}


def ensure_polygons(ctx: dict) -> Path:
    """Gujarat's LGD village polygons, cut once from the national file (downloaded once, resumable)."""
    out = ctx['shared'] / 'gujarat_villages.parquet'
    if out.exists():
        return out
    import duckdb
    import pipeline
    full = ctx['shared'] / Path(ctx['polygons_url']).name
    pipeline.download(ctx['polygons_url'], full)
    part = out.with_suffix('.parquet.part')
    duckdb.connect().execute(
        "COPY (SELECT vil_lgd, lgd_name, vilname11, vilcode11, dist_lgd, dist_lgd_now, dtname, dtname_now, sdtname, "
        f"subdt_lgd, lgd_status, geometry FROM read_parquet('{full}') WHERE stcode11 = '24' OR state_lgd = 24) "
        f"TO '{part}' (FORMAT parquet)")
    part.replace(out)
    return out


def _read_csv(path: Path) -> list[dict]:
    with open(path) as f:
        return list(csv.DictReader(f))


def draw_district(slug: str, district: str, ctx: dict) -> dict:
    """dp_seats.geojson, dp_seats.png, the order's own map (order_map.png) and both side by side (compare.png)."""
    from . import draw, ocr
    out = ctx['out_dir'](slug)
    polys = ensure_polygons(ctx)
    vrows = _read_csv(out / 'tp_villages.csv')
    dps = [{**d, 'dp_no': int(d['dp_no'])} for d in _read_csv(out / 'dp_seats.csv')]
    feats = draw.seat_features(polys, vrows, dps)
    (out / 'dp_seats.geojson').write_text(json.dumps({'type': 'FeatureCollection', 'features': feats},
                                                     ensure_ascii=False))
    labels = {f['properties']['dp_no']: (f['properties']['label_x'], f['properties']['label_y']) for f in feats}
    outline = draw.district_outline(polys, [district])
    draw.to_png(draw.svg(feats, f'{district}: DP seats from LGD villages (pass 1, OCR)', labels, outline),
                out / 'dp_seats.png')
    pdf = ctx['pdf_of'](slug)
    draw.order_map(pdf, ocr.page_count(pdf), out / 'order_map.png')
    draw.side_by_side(out / 'dp_seats.png', out / 'order_map.png', out / 'compare.png')
    summary = {'seats_drawn': len(feats), 'dp_seats': len(dps),
               'shares_a_village': sum(f['properties']['shares_a_village'] for f in feats),
               'villages_without_polygon': sum(f['properties']['villages_without_polygon'] for f in feats)}
    ctx['log'](f'draw {slug}: ' + json.dumps(summary))
    ctx['progress'](slug, draw=summary)
    return summary
