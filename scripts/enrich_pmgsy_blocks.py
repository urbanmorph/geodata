#!/usr/bin/env python3
"""
PMGSY_Blocks ships with BLOCK_ID / STATE_ID / DISTRICT_I (truncated) + geometry,
but no names — REPORT.md item #4. PMGSY_Masterdata.csv provides BLOCK_NAME,
DISTRICT_NAME, STATE_NAME keyed by BLOCK_ID.

This script LEFT JOINs masterdata into the parquet so PMGSY_Blocks becomes
joinable on names, not just IDs (the pmgsy_blocks row in build_catalog.py
promises them). Rewrites PMGSY_Blocks.parquet in place.

A rebuild needs it: scripts/fetch.sh runs it after its downloads, and
build_catalog.py reads the enriched file.

Idempotent: a parquet that already has BLOCK_NAME is left untouched.
"""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pipeline import make_con  # noqa: E402

SRC = HERE.parent / 'sources' / 'india-geodata'


def enrich(parquet: Path, csv: Path) -> bool:
    """Join the names into `parquet` in place. False when it already has them."""
    con = make_con()
    cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{parquet}'").fetchall()}
    if 'BLOCK_NAME' in cols:
        print(f"  {parquet.name} already has names: nothing to do")
        return False

    # Sanity: how many blocks have masterdata coverage?
    total = con.execute(f"SELECT COUNT(*) FROM '{parquet}'").fetchone()[0]
    matched = con.execute(f"""
        SELECT COUNT(*) FROM '{parquet}' b
        INNER JOIN '{csv}' m ON b.BLOCK_ID = m.BLOCK_ID
    """).fetchone()[0]
    print(f"  blocks: {total} · masterdata matches: {matched} ({100 * matched // max(total, 1)}%)")

    # Write to temp, then atomic rename.
    tmp = parquet.with_suffix('.parquet.enriched')
    con.execute(f"""
        COPY (
          SELECT
            b.BLOCK_ID,
            b.STATE_ID,
            b.DISTRICT_I AS DISTRICT_ID,
            m.STATE_NAME,
            m.DISTRICT_NAME,
            m.BLOCK_NAME,
            b.geometry
          FROM '{parquet}' b
          LEFT JOIN '{csv}' m ON b.BLOCK_ID = m.BLOCK_ID
        ) TO '{tmp}' (FORMAT 'parquet', COMPRESSION 'zstd')
    """)
    tmp.replace(parquet)
    print(f"  wrote {parquet.name} ({parquet.stat().st_size:,} bytes)")
    return True


def main() -> int:
    parquet, csv = SRC / 'PMGSY_Blocks.parquet', SRC / 'PMGSY_Masterdata.csv'
    for f in (parquet, csv):
        if not f.exists():
            sys.exit(f"missing {f} — run scripts/fetch.sh first")
    enrich(parquet, csv)
    return 0


if __name__ == '__main__':
    sys.exit(main())
