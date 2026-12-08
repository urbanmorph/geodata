"""Census 2011 Primary Census Abstract, village and town level, for Gujarat: total population by 2011 location
code. Used only to check the order's printed populations against the villages a seat was matched to.

Source: Office of the Registrar General & Census Commissioner, India, Census Digital Library (NADA), one Excel
file per 2011 district, downloadable without login. The catalogue states no licence (citation only), so the
figures are used for this check and are not republished."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Callable

CATALOG = 'https://censusindia.gov.in/nada/index.php/catalog/{c}/download/{d}'
LICENCE_NOTE = ('Census of India 2011 PCA (ORGI, Census Digital Library): no licence stated on the catalogue page; '
                'used for a consistency check only, not republished')
TABLE = 'gujarat_pca2011_villages.csv'


def district_urls() -> dict[str, str]:
    """2011 district code (24NN) -> its PCA file: district 24NN is catalogue 41145+NN, download 44776+NN."""
    return {f'24{n:02d}': CATALOG.format(c=41145 + n, d=44776 + n) for n in range(1, 27)}


def read_pca(path: Path) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    rows = wb.worksheets[0].iter_rows(values_only=True)
    head = [str(h).strip() for h in next(rows)]
    ix = {h: i for i, h in enumerate(head)}
    out = []
    for r in rows:
        level = str(r[ix['Level']]).strip()
        if level not in ('VILLAGE', 'TOWN'):
            continue
        out.append({'code': str(r[ix['Town/Village']]).strip(), 'name': str(r[ix['Name']]).strip(), 'level': level,
                    'district': str(r[ix['DT Name']]).strip(), 'tot_p': int(r[ix['TOT_P']])})
    wb.close()
    return out


def _download(url: str, dest: Path) -> None:
    import pipeline
    pipeline.download(url, dest, timeout=300)


def build_table(folder: Path) -> Path:
    out = folder / TABLE
    rows = []
    for p in sorted(folder.glob('pca_24*.xlsx')):
        rows += read_pca(p)
    part = out.with_suffix('.csv.part')
    with open(part, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['code', 'name', 'level', 'district', 'tot_p'])
        w.writeheader()
        w.writerows(rows)
    part.replace(out)
    return out


def fetch_all(folder: Path, log: Callable, download: Callable = _download, build: Callable = build_table) -> None:
    """Every district's file into folder (skipped when there), then the one table of village populations."""
    folder.mkdir(parents=True, exist_ok=True)
    for code, url in district_urls().items():
        dest = folder / f'pca_{code}.xlsx'
        if dest.exists():
            continue
        log(f'census: downloading {code}')
        download(url, dest)
        if dest.read_bytes()[:2] != b'PK':
            dest.unlink()
            raise RuntimeError(f'census {code}: not an xlsx file from {url}')
    if not (folder / TABLE).exists():
        build(folder)
        log(f'census: {TABLE} written')


def populations(folder: Path) -> dict[str, int]:
    """2011 location code -> total population ({} when the table has not been fetched)."""
    p = folder / TABLE
    if not p.exists():
        return {}
    with open(p) as f:
        return {r['code']: int(r['tot_p']) for r in csv.DictReader(f)}
