// Does a submission's raw file look like its extension? The browser parses
// KML/KMZ/GPX/TCX/parquet and sends a FeatureCollection, but the raw file is
// stored as sent and later baked with GDAL, which picks a reader from the
// content, not the name: a GDAL VRT saved as .kml reads local files into a
// public layer (audit 13 Dec 2026). scripts/bake_community.py check_raw
// applies the same rules again before any tool runs.

const SNIFF_BYTES = 64 * 1024;
const FORBIDDEN = ['ogrvrtdatasource', '<!doctype', '<!entity', '/vsi'];
const XML_ROOT: Record<string, string> = { kml: 'kml', gpx: 'gpx', tcx: 'trainingcenterdatabase' };

function decodeHead(bytes: Uint8Array): string {
  const head = bytes.subarray(0, SNIFF_BYTES);
  const utf16 = head[0] === 0xff && head[1] === 0xfe ? 'utf-16le' : head[0] === 0xfe && head[1] === 0xff ? 'utf-16be' : null;
  return new TextDecoder(utf16 ?? 'utf-8').decode(head);
}

/** The root element's local name, after a BOM, the XML declaration,
 *  comments and processing instructions; null for anything else. */
export function xmlRoot(text: string): string | null {
  let rest = text.replace(/^﻿/, '');
  for (;;) {
    rest = rest.trimStart();
    const pair = rest.startsWith('<?') ? '?>' : rest.startsWith('<!--') ? '-->' : null;
    if (!pair) break;
    const cut = rest.indexOf(pair);
    if (cut < 0) return null;
    rest = rest.slice(cut + pair.length);
  }
  const m = /^<(?:[A-Za-z_][\w.-]*:)?([A-Za-z_][\w.-]*)[\s/>]/.exec(rest);
  return m ? m[1].toLowerCase() : null;
}

/** null when the file looks like `ext`, else why not (for the 400). */
export function sniffUpload(ext: string, bytes: Uint8Array): string | null {
  if (ext === 'kmz') {
    return bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 0x03 && bytes[3] === 0x04 ? null : 'is not a zip archive';
  }
  if (ext === 'parquet') {
    const n = bytes.length;
    const marker = (at: number) => String.fromCharCode(...bytes.subarray(at, at + 4)) === 'PAR1';
    return n >= 8 && marker(0) && marker(n - 4) ? null : 'lacks the parquet PAR1 markers';
  }
  const text = decodeHead(bytes);
  const low = text.toLowerCase();
  const bad = FORBIDDEN.find((t) => low.includes(t));
  if (bad) return `contains ${bad === 'ogrvrtdatasource' ? 'OGRVRTDataSource' : bad.toUpperCase()}`;
  const want = XML_ROOT[ext];
  if (want) {
    const root = xmlRoot(text);
    return root === want ? null : `has root element ${root ? `<${root}>` : '(none)'}, not <${want}>`;
  }
  return null; // geojson/json: JSON.parse decides
}
