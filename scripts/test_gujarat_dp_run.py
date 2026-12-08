"""Joining one order's tables: taluka blocks re-cut by where their villages lie, and the Porbandar pilot
reproduced from its OCR records (scripts/gujarat_dp/fixtures) against the hand-checked transcription.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_gujarat_dp_run.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gujarat_dp import run  # noqa: E402


def test_a_block_whose_seats_move_to_another_taluka_is_split_there():
    seats = [(0, 'A'), (0, 'A'), (0, None), (0, 'A'), (0, 'B'), (0, 'B'), (0, None), (1, 'C'), (1, 'C')]
    assert run.split_blocks(seats) == [(0, 'A'), (0, 'A'), (0, 'A'), (0, 'A'), (1, 'B'), (1, 'B'), (1, 'B'),
                                       (2, 'C'), (2, 'C')]


def test_one_odd_seat_does_not_split_a_block():
    seats = [(0, 'A'), (0, 'A'), (0, 'B'), (0, 'A'), (0, 'A')]
    assert run.split_blocks(seats) == [(0, 'A')] * 5


def test_a_block_with_no_evidence_keeps_none():
    assert run.split_blocks([(0, None), (0, None)]) == [(0, None), (0, None)]


FIX = Path(__file__).resolve().parent / 'gujarat_dp' / 'fixtures'


def porbandar(aliases: dict | None):
    import csv
    import gzip
    import json
    import runpy
    with gzip.open(FIX / 'porbandar_ocr_records.json.gz', 'rt') as f:
        records = json.load(f)
    with open(FIX / 'porbandar_lgd_villages.csv') as f:
        lgd = list(csv.DictReader(f))
    r = run.read_order(records, lgd, aliases)
    truth = runpy.run_path(str(FIX / 'porbandar_transcribed.py.txt'))
    with open(FIX / 'porbandar_matches.csv') as f:
        hand: dict[tuple, set] = {}
        for x in csv.DictReader(f):
            hand.setdefault((x['taluka'], int(x['tp_no'])), set()).add(x['lgd_code'])
    return r, run.village_rows(r), truth, hand


def test_porbandar_seat_structure_matches_the_hand_transcription():
    r, _, truth, _ = porbandar({})
    want = {no: (taluka, sorted(tps), res) for no, _name, taluka, res, tps in truth['DP']}
    got = {d['no']: (d['taluka'], sorted(k[1] for k, _ in d['tps']), d['reservation']) for d in r['dps']}
    assert got == want
    tp_want = {(t, no) for t, seats in truth['TP'].items() for no in seats}
    assert {(r['block_sd'][s.block], s.no) for s in r['tps']} == tp_want


def test_porbandar_villages_match_the_hand_checked_codes():
    for aliases, floor in (({}, 0.97), (None, 0.99)):
        from gujarat_dp.match import load_aliases
        _, rows, _, hand = porbandar(load_aliases(district='Porbandar') if aliases is None else aliases)
        agree = sum(v['lgd_code'] in hand.get((v['taluka'], v['tp_no']), ()) for v in rows)
        assert agree / len(rows) >= floor, (aliases is None, agree, len(rows))
        found = {(v['taluka'], v['tp_no'], v['lgd_code']) for v in rows}
        missing = [(k, c) for k, codes in hand.items() for c in codes if (k[0], k[1], c) not in found]
        assert len(missing) <= 0.03 * len(rows)


def test_annexure1_seats_pair_with_main_table_seats_by_name_not_position():
    from gujarat_dp.tables import Annex1Row, DPRow
    a1 = [Annex1Row(1, 'આધોઇ', 'ભચાઉ', 'SEBC', None, None, 15),
          Annex1Row(2, 'ભદ્રેશ્વર', 'મુંદરા', 'Unreserved', None, None, 15)]
    main = [DPRow(1, '૨', '', 2), DPRow(2, 'આધોઇ', 'ભચાઉ', 2), DPRow(3, 'ભદ્રેશ્વર', 'મુંદરા', 3)]
    pairs = run.pair_dps(a1, main)
    assert [(a.no, d.name if d else None) for a, d in pairs] == [(1, 'આધોઇ'), (2, 'ભદ્રેશ્વર')]


def test_a_dp_seat_whose_name_cell_is_garbled_pairs_through_the_tp_seat_it_is_named_after():
    from gujarat_dp.tables import Annex1Row, DPRow, TPRow
    a1 = [Annex1Row(1, 'આછવણી', 'ખેરગામ', 'SEBC', None, None, 9),
          Annex1Row(2, 'અમલસાડ', 'ગણદેવી', 'SEBC', None, None, 9)]
    main = [DPRow(1, 'એ', '', 2, tps=[TPRow(1, 'આછવણી-૧', 1, None), TPRow(4, 'ડેબરપાડા', 1, None)]),
            DPRow(2, 'કી', '', 2, tps=[TPRow(2, 'અમલસાડ', 1, None), TPRow(1, 'અજરાઇ', 1, None)])]
    assert [d.no for _, d in run.pair_dps(a1, main)] == [1, 2]
