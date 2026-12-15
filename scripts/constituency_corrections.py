"""Corrections to the LGD Assembly and Lok Sabha constituency layers, as plain row edits.

The LGD layers (as mirrored by yashveeeeeeer/india-geodata) are kept as published, except where an
official roster or a newer delimitation shows them out of date. Each correction says what it does
and why; the geometry steps (replacing a state's polygons, merging a seat split into pieces) are in
bake_lgd_constituencies.py.

A row is a dict of the layer's columns plus:
  is_seat  False for shapes that are not a constituency (seat number 0: sea, creeks, the Rann of Kutch,
           areas outside Indian administration, district outlines)
  source   where the row's shape and name come from
  note     what was corrected, if anything
"""
from __future__ import annotations

LGD = 'LGD, via yashveeeeeeer/india-geodata'
STATE_SPELLING = {'ORISSA': 'ODISHA', 'UTTARKHAND': 'UTTARAKHAND'}
TELANGANA = {'st_name': 'TELANGANA', 'st_code': '36', 'State_LGD': 36}
# Andhra Pradesh before 2014: Assembly seats 1-119 are Telangana's (1 Sirpur .. 119 Bhadrachalam),
# 120-294 are today's Andhra Pradesh 1-175 (120 Ichchapuram .. 294 Kuppam); its Lok Sabha seats 18-42
# are today's 1-25. Checked against ECI's rosters for the 2023 Telangana and 2024 Andhra Pradesh polls.
AP_TG_SPLIT_AC = 119
AP_TG_SPLIT_PC = 17


def base_row(row: dict) -> dict:
    """An LGD row as published, with its flags: a seat unless it has no number or name."""
    name = (row.get('ac_name') if 'ac_no' in row else row.get('pc_name')) or ''
    number = row.get('ac_no') if 'ac_no' in row else row.get('pc_no')
    st = STATE_SPELLING.get(row['st_name'], row['st_name'])
    return {**row, 'st_name': st, 'is_seat': bool(number) and bool(name.strip()), 'source': LGD,
            'note': f"state name spelt {row['st_name']} in the source" if st != row['st_name'] else ''}


def ac_id(st_code: str, ac_no: int) -> str:
    return f'{int(st_code):02d}{ac_no:03d}'


def pc_id(st_code: str, pc_no: int) -> int:
    return int(f'{int(st_code):02d}{pc_no:02d}')


def split_andhra_assembly(row: dict) -> dict:
    """Undivided Andhra Pradesh's Assembly seats to today's Telangana and Andhra Pradesh numbering."""
    if row['st_name'] != 'ANDHRA PRADESH' or not row['is_seat']:
        return row
    no = row['ac_no']
    if no <= AP_TG_SPLIT_AC:
        return {**row, **TELANGANA, 'AC_ID': ac_id('36', no),
                'pc_id': pc_id('36', row['pc_no']) if row.get('pc_no') else row.get('pc_id'),
                'note': 'Telangana seat, listed under Andhra Pradesh in the source (pre-2014 state)'}
    new_pc = row['pc_no'] - AP_TG_SPLIT_PC if (row.get('pc_no') or 0) > AP_TG_SPLIT_PC else row.get('pc_no')
    return {**row, 'ac_no': no - AP_TG_SPLIT_AC, 'AC_ID': ac_id(row['st_code'], no - AP_TG_SPLIT_AC),
            'pc_no': new_pc, 'pc_id': pc_id(row['st_code'], new_pc) if new_pc else row.get('pc_id'),
            'note': f'renumbered from {no} (pre-2014 undivided numbering) to today\'s Andhra Pradesh number'}


def renumber_andhra_parliament(row: dict) -> dict:
    if row['st_name'] != 'ANDHRA PRADESH' or (row.get('pc_no') or 0) <= AP_TG_SPLIT_PC:
        return row
    new = row['pc_no'] - AP_TG_SPLIT_PC
    return {**row, 'pc_no': new, 'pc_id': pc_id(row['st_code'], new),
            'note': f"renumbered from {row['pc_no']} (pre-2014 undivided numbering)"}


# (state, seat number) -> (name ECI gives, why). The shape is right; the source repeats a neighbour's name.
AC_NAMES = {('TAMIL NADU', 70): ('Gingee', 'named "Vandavasi (SC)" in the source, the name of seat 69; '
                                           'ECI\'s seat 70 is Gingee and the shape is Gingee\'s')}
# Shapes that stand for several seats the source does not split (no open source splits them yet).
COVERS = {('GUJARAT', 44): 'this shape also covers Ahmedabad city seats 45 to 56, which the source does not split',
          ('GUJARAT', 159): 'this shape also covers Surat city seats 160 to 167, which the source does not split'}
# The Union Territory of Dadra and Nagar Haveli and Daman and Diu (merged 2020); ECI's 2024 seat numbers.
DNH_DD = 'DADRA AND NAGAR HAVELI AND DAMAN AND DIU'
DNH_DD_PC = {'DAMAN & DIU': 1, 'DADRA & NAGAR HAVELI': 2}


def name_fixes(row: dict) -> dict:
    key = (row['st_name'], row.get('ac_no'))
    if key in AC_NAMES:
        name, why = AC_NAMES[key]
        return {**row, 'ac_name': name, 'note': why}
    if key in COVERS:
        return {**row, 'note': COVERS[key]}
    return row


def merged_union_territory(row: dict) -> dict:
    if row['st_name'] not in DNH_DD_PC:
        return row
    no = DNH_DD_PC[row['st_name']]
    return {**row, 'st_name': DNH_DD, 'pc_no': no, 'pc_id': pc_id(row['st_code'], no),
            'note': f"listed as the separate Union Territory {row['st_name']} in the source (merged in 2020)"}


def correct_assembly_row(row: dict) -> dict:
    return name_fixes(split_andhra_assembly(base_row(row)))


def correct_parliament_row(row: dict) -> dict:
    return merged_union_territory(renumber_andhra_parliament(base_row(row)))
