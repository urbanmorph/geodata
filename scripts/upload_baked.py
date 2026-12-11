"""
Upload data/baked/* (and sources/india-geodata/ files the catalog names) to R2
via the S3-compatible API (pipeline.r2_upload).

R2 serves every object `immutable`, so a published key never gets new bytes
(audit 2026-12-12 B2). Each file goes to its content-versioned key,
<prefix>/<name>.<md5[:8]>.<ext> (tile_keys.versioned_key), with new_only; a
file whose plain key already holds the same bytes (md5) is left as it is. Each
new key is printed as "<plain key> -> <versioned key>": patch catalog.json in
place to point at it (never rebuild the catalog). Files over their download
limit (<name>.over-limit) and half-written ones (.part.) never go up.

Idempotent: an unchanged file keeps its key and is skipped (md5). pipeline.r2_upload
also sets Content-Type and Content-Disposition (attachment, so cross-origin links
to the bucket download; pmtiles stays inline) and uploads large files in parts.

Env required:
  R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY  (S3-compat creds)
  CLOUDFLARE_ACCOUNT_ID                   (endpoint host prefix)

    python3 scripts/upload_baked.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pipeline import R2_PUBLIC as _R2_BASE  # noqa: E402
from pipeline import _remote_md5, file_md5, r2_client, r2_upload  # noqa: E402
from tile_keys import versioned_key  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BAKED = ROOT / "data" / "baked"


def collect_local_files() -> list[tuple[Path, str, int]]:
    """Build (path, r2_key, size) tuples for everything we want to mirror.

    Two trees:
      data/baked/<r2_prefix>/<file>  →  <r2_prefix>/<file>      (mirror)
      sources/india-geodata/<file>   →  R2 key derived from catalog.json's
                                        per-layer URL fields (no duplicate
                                        filename→prefix table).
    """
    import json
    out: list[tuple[Path, str, int]] = []

    # Tree 1: baked whole-layer downloads.
    if BAKED.exists():
        for f in sorted(BAKED.rglob("*")):
            # skip unfinished bakes and files held back over their download limit (bake_whole_layer)
            if f.is_file() and ".part." not in f.name and not f.name.endswith(".over-limit"):
                rel = f.relative_to(BAKED).as_posix()
                out.append((f, rel, f.stat().st_size))

    # Tree 2: sources/india-geodata/ — read catalog.json to get URL→file mapping.
    catalog_path = ROOT / "catalog.json"
    if catalog_path.exists():
        catalog = json.loads(catalog_path.read_text())
        sources_dir = ROOT / "sources" / "india-geodata"
        r2_prefix = _R2_BASE + "/"
        seen: set[str] = set()
        for layer in catalog.get("layers", []) or []:
            for fmt in ("parquet", "pmtiles", "geojson"):
                fmt_obj = layer.get(fmt)
                if not fmt_obj or not fmt_obj.get("url"):
                    continue
                url = fmt_obj["url"]
                if not url.startswith(r2_prefix):
                    continue
                key = url[len(r2_prefix):]
                if key in seen:
                    continue
                seen.add(key)
                # Source filename is the key's basename (sources/ is flat).
                local = sources_dir / Path(key).name
                if local.exists():
                    out.append((local, key, local.stat().st_size))
    return out


def publish(s3, path: Path, key: str) -> str:
    """The key `path` is served under: `key` when it already holds these bytes,
    else its content-versioned key, uploaded new_only (never overwriting)."""
    md5 = file_md5(path)
    if _remote_md5(s3, key) == md5:
        return key
    vkey = versioned_key(key, md5)
    r2_upload(s3, path, vkey, new_only=True)
    return vkey


def main(argv: list[str]) -> int:
    if not all(os.environ.get(k) for k in ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "CLOUDFLARE_ACCOUNT_ID")):
        print("ERROR: need R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, CLOUDFLARE_ACCOUNT_ID in env")
        return 2

    locals_ = collect_local_files()
    if not locals_:
        print("nothing to upload")
        return 0

    s3 = r2_client()
    failed: list[tuple[str, str]] = []
    for i, (path, key, size) in enumerate(locals_, 1):
        print(f"[{i}/{len(locals_)}] {key} ({size:,} bytes)", flush=True)
        try:
            served = publish(s3, path, key)
            print(f"  {key} -> {served}" if served != key else f"  {key} unchanged", flush=True)
        except Exception as e:  # noqa: BLE001  (report every failure, keep going)
            failed.append((key, str(e)))
            print(f"  FAIL {key}: {e}", flush=True)

    print()
    print(f"=== upload summary: files={len(locals_)} failed={len(failed)} ===")
    for k, e in failed:
        print(f"  - {k}: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
