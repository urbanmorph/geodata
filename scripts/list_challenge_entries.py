#!/usr/bin/env python3
"""List what came in through the forms on /challenge (challenge_entries in D1), newest first, for the owner to read.

The site sends no email, so look here. Add what you accept to web/challenge.json by hand, without the sender's
name for a problem, then set its status. Reads with the deploy token in web/.dev.vars (never printed).

    python3 scripts/list_challenge_entries.py              # status 'new'
    python3 scripts/list_challenge_entries.py --all
    python3 scripts/list_challenge_entries.py --set prb_abc123defg listed   # see STATUSES
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from list_layer_requests import d1

STATUSES = ('new', 'listed', 'declined')


def table(rows: list[dict]) -> str:
    """The entries as plain lines (the owner's own terminal: the contact is shown here, nowhere else)."""
    if not rows:
        return 'Nothing waiting.'
    out = []
    for r in rows:
        who = ', '.join(x for x in (r['name'], r['org'], r['contact']) if x)
        out.append(f"{r['id']}  {r['created_at'][:16]}  [{r['status']}] {r['kind']}  {who}")
        for k, v in json.loads(r['details']).items():
            if v and v is not True:   # the boxes that must be ticked say nothing new
                out.append(f"    {k}: {', '.join(v) if isinstance(v, list) else v}")
    return '\n'.join(out)


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--set', nargs=2, metavar=('ID', 'STATUS'))
    a = ap.parse_args(argv)
    if a.set:
        rid, status = a.set
        if status not in STATUSES or not re.fullmatch(r'(prb|sol|nte)_[A-Za-z0-9_-]{10}', rid):
            sys.exit(f'usage: --set prb_<10 chars> {"|".join(STATUSES)}')
        d1(f"UPDATE challenge_entries SET status = '{status}' WHERE id = '{rid}'")
    where = '' if a.all else "WHERE status = 'new'"
    print(table(d1(f'SELECT * FROM challenge_entries {where} ORDER BY created_at DESC LIMIT 200')))


if __name__ == '__main__':
    main(sys.argv[1:])
