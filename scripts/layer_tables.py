"""Tables without geometry that ship beside a layer (catalog `tables`): a CSV and a parquet, read through the API and
MCP as <layer id>.<table id>. The Gujarat seats' village table is the first; this is the shared way to write one."""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline import atomic_output, parquet_rows  # noqa: E402

ROW_GROUP = 20_000      # small enough that a query on the sort columns reads a few row groups only


@dataclasses.dataclass(frozen=True)
class Table:
    id: str
    title: str
    description: str
    basename: str

    def paths(self, folder: Path) -> dict[str, Path]:
        """{'<id>_csv': ..., '<id>_parquet': ...}: the keys the bake summary and LayerSpec.upload(extra=) use."""
        return {f'{self.id}_{ext}': folder / f'{self.basename}.{ext}' for ext in ('csv', 'parquet')}

    def write(self, con, select: str, order_by: str, folder: Path) -> int:
        """Both files from one query, in one order (so an unchanged table keeps its bytes). Returns the row count."""
        path = self.paths(folder)
        with atomic_output(path[f'{self.id}_parquet']) as part:
            con.execute(f"COPY (SELECT * FROM ({select}) ORDER BY {order_by}) TO '{part.as_posix()}' "
                        f"(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {ROW_GROUP})")
        with atomic_output(path[f'{self.id}_csv']) as part:
            con.execute(f"COPY (SELECT * FROM ({select}) ORDER BY {order_by}) TO '{part.as_posix()}' "
                        "(FORMAT csv, HEADER)")
        return parquet_rows(path[f'{self.id}_parquet'])

    def block(self, summ: dict, base_url: str) -> dict:
        """The entry's `tables` item, from the bake summary's names, sizes and table_rows."""
        def file(ext: str) -> dict:
            key = f'{self.id}_{ext}'
            return {'url': f"{base_url}/{summ['names'][key]}", 'bytes': summ['sizes'][key]}
        return {'id': self.id, 'title': self.title, 'description': self.description,
                'rows': summ['table_rows'][self.id], 'csv': file('csv'), 'parquet': file('parquet')}
