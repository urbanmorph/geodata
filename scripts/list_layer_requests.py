#!/usr/bin/env python3
"""List the messages from the site (layer_requests in D1), newest first, for the owner to reply to.

Four kinds: a new layer (free: check an open source allows any use), support for layers (Rs 1,000 a layer for
a year; once paid, credit it with scripts/set_supported_by.py), a grant or partnership (all three from the form
on /docs), or a problem with a layer (its About panel or the MCP tool layer_feedback: the layer, an optional
point and an optional email). The site sends no
email; the ops dashboard lists what waits. Reply by email, then set the status ('answered' when nothing else
applies). Reads with the deploy token in web/.dev.vars (never printed).

    python3 scripts/list_layer_requests.py              # status 'new'
    python3 scripts/list_layer_requests.py --all
    python3 scripts/list_layer_requests.py --set req_abc123defg answered   # see STATUSES
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / 'web'
STATUSES = ('new', 'answered', 'feasible', 'not_feasible', 'paid', 'published')
SUPPORT_COST = 1000   # Rs a layer for a year (shared/requested-by.mjs SUPPORT_COST)
DB = 'geodata-submissions'
SITE = 'https://bharatlas.com'


def table(rows: list[dict]) -> str:
    """The requests as plain lines (the owner's own terminal: the email is shown here, nowhere else)."""
    if not rows:
        return 'No requests.'
    out = []
    for r in rows:
        kind = r.get('kind') or 'new'
        if kind == 'problem':   # the email is optional on a problem report, and there is no credit
            out.append(f"{r['id']}  {r['created_at'][:16]}  [{r['status']}] problem  {r['email'] or '(no email)'}")
            layer = r.get('layer_id') or ''
            out.append(f"    layer: {layer}  via {r.get('channel') or 'web'}")
            if r.get('lat') is not None and r.get('lng') is not None:
                at = f"{r['lat']},{r['lng']}"
                out.append(f"    point: {at}  {SITE}/view/{layer}?at={at}")
            out.append(f"    what: {r['what']}")
            continue
        who = (f"  organisation: {r['credit_name']}" if kind == 'grant' else
               f"  credit: {r['credit_name']}" if r['credit_name'] else '  (anonymous)')
        out.append(f"{r['id']}  {r['created_at'][:16]}  [{r['status']}] {kind}  {r['email'] or '(email deleted)'}{who}")
        layers = (r.get('support_layer') or '').split()
        if layers:
            out.append(f"    layers: {', '.join(layers)} (Rs {len(layers) * SUPPORT_COST:,} for a year)")
        if r['what']:
            out.append(f"    what: {r['what']}")
        for k in ('place', 'source', 'query'):
            if r.get(k):
                out.append(f'    {k}: {r[k]}')
        if r.get('use_for'):
            out.append(f"    use: {r['use_for']}")
        if r.get('came_from'):
            out.append(f"    came from: the {r['came_from']} page")
    return '\n'.join(out)


def d1(sql: str) -> list[dict]:
    env_file = WEB / '.dev.vars'
    env = dict(line.split('=', 1) for line in env_file.read_text().splitlines() if '=' in line and not line.startswith('#'))
    proc = subprocess.run(['npx', 'wrangler', 'd1', 'execute', DB, '--remote', '--json', '--command', sql],
                          cwd=WEB, capture_output=True, text=True, timeout=120,
                          env={**os.environ, **{k.strip(): v.strip() for k, v in env.items()}})
    if proc.returncode:
        sys.exit(proc.stderr.strip() or proc.stdout.strip())
    return json.loads(proc.stdout)[0]['results']


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--set', nargs=2, metavar=('ID', 'STATUS'))
    a = ap.parse_args(argv)
    if a.set:
        rid, status = a.set
        if status not in STATUSES or not re.fullmatch(r'req_[A-Za-z0-9_-]{10}', rid):
            sys.exit(f'usage: --set req_<10 chars> {"|".join(STATUSES)}')
        d1(f"UPDATE layer_requests SET status = '{status}' WHERE id = '{rid}'")
    where = '' if a.all else "WHERE status = 'new'"
    print(table(d1(f'SELECT * FROM layer_requests {where} ORDER BY created_at DESC LIMIT 200')))


if __name__ == '__main__':
    main(sys.argv[1:])
