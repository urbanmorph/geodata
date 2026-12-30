#!/usr/bin/env python3
"""Curator moderation for catalog submissions — the human review gate.

Every submission (from the /submit form, from collect, or via the MCP) now lands
as status='pending' and is invisible in the public catalog until a maintainer
approves it here. Nothing is auto-approved.

    python3 scripts/moderate_submission.py                 # list pending submissions
    python3 scripts/moderate_submission.py list            # (same)
    python3 scripts/moderate_submission.py accept <id>     # make it live (status=accepted)
    python3 scripts/moderate_submission.py reject <id> [reason]  # hide it (status=rejected)
    python3 scripts/moderate_submission.py hide <id>       # move a rejected submission's file to a random address
    python3 scripts/moderate_submission.py show <id>       # full row for one submission
    python3 scripts/moderate_submission.py check           # every submission missing its file or token

`accept` refuses a submission that is not complete: its file must be in R2 at
the recorded size and its admin token must exist (June 2026: an orphan without
a token went live; Oct 2026: an orphan had no file at all). R2 checks use the
R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY / CLOUDFLARE_ACCOUNT_ID env (source
web/.dev.vars), as the bake scripts do.

`reject` also takes the file off any address someone may know. The bucket is public, so a file
is private only while its key is secret: uploads since 29 Dec 2026 get a random folder, older
ones (and any that were live) are moved to one. Nothing is deleted but the old copy.

After `accept`, promote it to curated parity with:
    python3 scripts/bake_community.py <id>

Auth: needs a wrangler that can reach the shared D1 (geodata-submissions), either
via `wrangler login` (oauth with D1) or a D1-scoped CLOUDFLARE_API_TOKEN. If the
env's CLOUDFLARE_API_TOKEN is R2-only it's dropped on a retry (same trick as
bake_community.py), so oauth can handle D1.
"""
import functools
import json
import os
import re
import secrets
import subprocess  # noqa: F401  (tests swap subprocess.run; d1 runs wrangler through it)
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from d1 import D1Error, esc, wrangler_bin  # noqa: E402,F401  (wrangler_bin: probed once per process)
import d1 as _d1  # noqa: E402


def d1(sql: str) -> list[dict]:
    """Rows of `sql` on the remote D1 (scripts/d1.py: timeouts, pinned wrangler@4)."""
    try:
        return _d1.query(sql, 'remote')
    except D1Error as e:
        sys.exit(str(e))


@functools.cache
def _s3():
    from pipeline import r2_client
    return r2_client()


def r2_size(key: str) -> int | None:
    """Size of the stored object, or None if it is not in R2."""
    from pipeline import BUCKET, r2_missing
    s3 = _s3()
    try:
        return int(s3.head_object(Bucket=BUCKET, Key=key)['ContentLength'])
    except s3.exceptions.ClientError as e:
        if r2_missing(e):
            return None
        raise


def integrity_problems(row: dict, stored_size: int | None, admin_tokens: int) -> list[str]:
    """What stops a submission from being complete (empty list: complete)."""
    problems = []
    if stored_size is None:
        problems.append(f"file missing in R2 ({row['r2_key']})")
    elif stored_size != row['bytes']:
        problems.append(f"file in R2 is {stored_size} bytes, expected {row['bytes']}")
    if admin_tokens == 0:
        problems.append('no admin token, so the owner cannot manage it')
    return problems


def admin_token_counts(ids: list[str] | None = None) -> dict[str, int]:
    """Admin tokens per submission, in one query."""
    where = f" AND submission_id IN ({', '.join(repr(esc(i)) for i in ids)})" if ids else ''
    rows = d1(f"SELECT submission_id, COUNT(*) n FROM submission_tokens WHERE permission='admin'{where} GROUP BY submission_id")
    return {r['submission_id']: r['n'] for r in rows}


def problems_for(row: dict, tokens: dict[str, int]) -> list[str]:
    return integrity_problems(row, r2_size(row['r2_key']), tokens.get(row['id'], 0))


def list_pending() -> None:
    # came_from: the upload's own, or that of the collect map it was published from
    rows = d1("SELECT id, name, category, feature_count, is_original, source_url, bytes, r2_key, "
              "substr(COALESCE(created_at,''),1,10) day, COALESCE(came_from, "
              "(SELECT c.came_from FROM collections c WHERE c.id = submissions.collection_id)) came_from "
              "FROM submissions WHERE status='pending' ORDER BY created_at DESC")
    if not rows:
        print('No pending submissions. 🎉')
        return
    print(f'{len(rows)} pending submission(s) awaiting review:\n')
    tokens = admin_token_counts([r['id'] for r in rows])
    for r in rows:
        print(f"  {r['id']}  {(r.get('name') or '(no name)')[:44]}")
        print(f"      {r.get('feature_count')} features · {r.get('category')} · {r.get('day')} · "
              f"{(r.get('source_url') or '')[:50]}")
        if r.get('came_from'):
            print(f"      came from: the {r['came_from']} page")
        for p in problems_for(r, tokens):
            print(f'      ✗ {p}: cannot be accepted')
    print('\nAccept:  python3 scripts/moderate_submission.py accept <id>')
    print('Reject:  python3 scripts/moderate_submission.py reject <id>')


def show(sub_id: str) -> None:
    rows = d1(f"SELECT id, status, name, description, category, license, attribution, feature_count, "
              f"is_original, source_url, data_year, contact_email, r2_key, substr(COALESCE(created_at,''),1,19) created "
              f"FROM submissions WHERE id='{esc(sub_id)}'")
    if not rows:
        sys.exit(f'submission {sub_id!r} not found')
    for k, v in rows[0].items():
        print(f'  {k}: {v}')


# community/<id>/<random>/<file>: a key nobody outside the database knows (secretName, web/functions/lib/submit-helpers.ts)
SECRET_KEY = re.compile(r'^community/[^/]+/[\w-]{22}/[^/]+$')


def linked_keys() -> set[str]:
    """Every stored file that catalog.json or a dated release names."""
    import r2_prune
    catalog = json.loads((Path(__file__).resolve().parent.parent / 'catalog.json').read_text())
    return r2_prune.current_keys(catalog) | r2_prune.pinned_keys(r2_prune.load_manifests())


def _move(s3, old: str, new: str) -> None:
    """Copy `old` to `new`, and stop if the copy is not whole. The old file stays: the caller deletes it."""
    from pipeline import BUCKET
    size = r2_size(old)
    s3.copy_object(Bucket=BUCKET, Key=new, CopySource={'Bucket': BUCKET, 'Key': old})
    if r2_size(new) != size:
        s3.delete_object(Bucket=BUCKET, Key=new)
        sys.exit(f'{old} was not moved: its copy is not whole. Nothing was changed; try again.')


def hide_file(row: dict) -> str | None:
    """Give a rejected submission's file a random address; returns the new key, or None when it has no file.

    Order: copy, then the row, then the old copy goes, so a run stopped part way never loses the file. A copy it
    leaves behind is listed by r2_orphans.py. A file that the site or a release links to
    is refused: a published link never breaks (scripts/r2_prune.py)."""
    from pipeline import BUCKET
    sub_id, old = row['id'], row['r2_key']
    if row['status'] != 'rejected':
        sys.exit(f"{sub_id} is {row['status']}, not rejected: its file was not moved")
    if r2_size(old) is None:
        print(f'  No file is stored for {sub_id}, so there is nothing to hide.')
        return None
    s3 = _s3()
    folder = f'community/{sub_id}/{secrets.token_urlsafe(16)}'
    moves = {old: f"{folder}/{old.rsplit('/', 1)[1]}"}
    credits = f"{old.rsplit('/', 1)[0]}/contributors.json"   # a published collect map's second file
    if r2_size(credits) is not None:
        moves[credits] = f'{folder}/contributors.json'
    if linked := sorted(linked_keys() & set(moves)):
        sys.exit(f"{', '.join(linked)} was not moved: the site or a dated release links to it.")
    for src, dst in moves.items():
        _move(s3, src, dst)
    new = moves[old]
    changed = d1(f"UPDATE submissions SET r2_key='{esc(new)}' WHERE id='{esc(sub_id)}' AND r2_key='{esc(old)}' "
                 "AND status='rejected' RETURNING id")
    if not changed:
        for dst in moves.values():
            s3.delete_object(Bucket=BUCKET, Key=dst)
        sys.exit(f"{sub_id}'s file was not moved: its row changed while this ran. Look again, then run hide.")
    d1(f"UPDATE publications SET r2_key='{esc(new)}' WHERE submission_id='{esc(sub_id)}'")
    for src in moves:
        try:
            s3.delete_object(Bucket=BUCKET, Key=src)
        except Exception as e:
            sys.exit(f'The copy is safe, but {src} could not be deleted and still opens. Delete it by hand. ({e})')
    print('  Its file now has a random address. The old one is gone; a cached copy may open for a while.')
    return new


def hide(sub_id: str) -> None:
    rows = d1(f"SELECT id, status, r2_key FROM submissions WHERE id='{esc(sub_id)}'")
    if not rows:
        sys.exit(f'submission {sub_id!r} not found')
    hide_file(rows[0])


def set_status(sub_id: str, status: str, reason: str | None = None) -> None:
    rows = d1(f"SELECT id, name, status, bytes, r2_key FROM submissions WHERE id='{esc(sub_id)}'")
    if not rows:
        sys.exit(f'submission {sub_id!r} not found')
    cur = rows[0]
    if status == 'accepted':
        problems = problems_for(cur, admin_token_counts([sub_id]))
        if problems:
            sys.exit(f"cannot accept {sub_id}: " + '; '.join(problems))
    # A key nobody was told stays; any other is moved: stored before uploads got a random folder, once live, or
    # rejected before by a run that may have stopped short of the move.
    move = status == 'rejected' and (cur['status'] != 'pending' or not SECRET_KEY.match(cur['r2_key']))
    if move:
        try:
            r2_size(cur['r2_key'])
        except Exception as e:
            sys.exit(f'Storage cannot be reached, so its file could not be hidden. Nothing was changed. ({e!r})')
    extra = f", rejection_reason='{esc(reason)}'" if reason else ''
    if status == 'accepted':
        # When it went live: the hourly CI gate rebuilds the site for accepts in the last 70 minutes.
        extra += ", accepted_at=datetime('now')"
    # Only from the status just read: a maintainer moderating it meanwhile makes
    # this change nothing (RETURNING gives no row) instead of silently undoing theirs.
    changed = d1(f"UPDATE submissions SET status='{status}'{extra} "
                 f"WHERE id='{esc(sub_id)}' AND status='{esc(cur['status'])}' RETURNING id")
    if not changed:
        now = d1(f"SELECT status FROM submissions WHERE id='{esc(sub_id)}'")
        state = f"its status moved from {cur['status']} to {now[0]['status']}" if now else 'it no longer exists'
        sys.exit(f"{sub_id} was not changed: {state} while this ran (someone else moderated it?). "
                 f"Check with: python3 scripts/moderate_submission.py show {sub_id}")
    print(f"✓ {sub_id} ({cur.get('name') or '(no name)'}): {cur['status']} → {status}")
    if status == 'accepted':
        print('  It is now live in the catalog. Promote to curated parity with:')
        print(f'    python3 scripts/bake_community.py {sub_id}')
    if move:
        hide_file(dict(cur, status=status))
        if cur['status'] == 'accepted':
            print('  If it was baked, its layer files and its catalog.json entry are still public: take those out too.')


def check_all() -> None:
    rows = d1("SELECT id, name, status, bytes, r2_key FROM submissions ORDER BY created_at")
    tokens = admin_token_counts()
    broken = [(r, p) for r in rows if (p := problems_for(r, tokens))]
    print(f'{len(rows)} submissions checked, {len(broken)} incomplete.')
    for r, problems in broken:
        print(f"  {r['id']}  [{r['status']}]  {(r.get('name') or '(no name)')[:40]}")
        for p in problems:
            print(f'      ✗ {p}')


def main() -> None:
    args = sys.argv[1:]
    cmd = args[0] if args else 'list'
    if cmd == 'list':
        list_pending()
    elif cmd == 'hide' and len(args) == 2:
        hide(args[1])
    elif cmd == 'show' and len(args) == 2:
        show(args[1])
    elif cmd == 'accept' and len(args) == 2:
        set_status(args[1], 'accepted')
    elif cmd == 'reject' and len(args) >= 2:
        set_status(args[1], 'rejected', ' '.join(args[2:]) or None)
    elif cmd == 'check':
        check_all()
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
