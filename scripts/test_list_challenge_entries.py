"""The owner's list of what came in through the challenge forms.

Run: PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/test_list_challenge_entries.py -q
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import list_challenge_entries as lc  # noqa: E402

ROW = {'id': 'prb_abcdefghij', 'created_at': '2027-01-04T09:00:00Z', 'kind': 'problem', 'status': 'new',
       'name': 'Asha', 'org': 'Example CSO', 'contact': '98000 00000',
       'details': json.dumps({'need': 'A map', 'tell': 'Ponds', 'have': ['A survey', 'Photos'], 'place': '', 'ok': True})}


def test_each_entry_shows_who_sent_it_and_every_answer_given():
    out = lc.table([ROW])
    for words in ('prb_abcdefghij', '[new] problem', 'Asha', 'Example CSO', '98000 00000',
                  'need: A map', 'have: A survey, Photos'):
        assert words in out
    assert 'place:' not in out and 'ok:' not in out


def test_an_empty_list_says_so():
    assert lc.table([]) == 'Nothing waiting.'


def test_only_a_real_reference_and_status_reach_the_database(monkeypatch):
    ran = []
    monkeypatch.setattr(lc, 'd1', lambda sql: ran.append(sql) or [])
    lc.main(['--set', 'sol_abc-EF_123', 'listed'])
    assert "status = 'listed' WHERE id = 'sol_abc-EF_123'" in ran[0]
    for bad in (['sol_abcdefghij', 'lost'], ["x' OR 1=1", 'listed']):
        with pytest.raises(SystemExit):
            lc.main(['--set', *bad])
    assert len(ran) == 2
