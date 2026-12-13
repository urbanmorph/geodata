import { describe, it, expect } from 'vitest';
import { sniffUpload } from '../functions/lib/sniff-upload';

// The raw file of a KML/KMZ/GPX/TCX/parquet submission is stored as sent and
// later baked with GDAL, which picks a reader from the content, not the name:
// a GDAL VRT saved as .kml reads local files into a public layer (audit
// 13 Dec 2026). The server refuses a file that does not look like its type.

const enc = (s: string) => new TextEncoder().encode(s);
const VRT = '<OGRVRTDataSource><OGRVRTLayer name="s"><SrcDataSource>/etc/hosts</SrcDataSource></OGRVRTLayer></OGRVRTDataSource>';
const KML = '<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document/></kml>';
const zip = (name: string) => new Uint8Array([0x50, 0x4b, 0x03, 0x04, ...enc(name)]);
const par = new Uint8Array([...enc('PAR1'), 0, 0, 0, 0, ...enc('PAR1')]);

describe('sniffUpload', () => {
  it.each([
    ['kml', enc(KML)],
    ['kml', enc('<kml/>')],
    ['kml', enc('﻿  <!-- exported --><kml:kml xmlns:kml="x"></kml:kml>')],
    ['gpx', enc('<?xml version="1.0"?><gpx version="1.1" creator="x"></gpx>')],
    ['tcx', enc('<?xml version="1.0"?><TrainingCenterDatabase xmlns="x"/>')],
    ['kmz', zip('doc.kml')],
    ['parquet', par],
    ['geojson', enc('{"type":"FeatureCollection"}')],
    ['json', enc('[]')],
  ])('accepts a real .%s', (ext, bytes) => {
    expect(sniffUpload(ext, bytes)).toBeNull();
  });

  it('accepts a UTF-16 KML (BOM first)', () => {
    const s = '<kml></kml>';
    const b = new Uint8Array(2 + s.length * 2);
    b[0] = 0xff; b[1] = 0xfe;
    for (let i = 0; i < s.length; i++) b[2 + i * 2] = s.charCodeAt(i);
    expect(sniffUpload('kml', b)).toBeNull();
  });

  it.each([
    ['kml', enc(VRT), /OGRVRTDataSource/i],
    ['kml', enc(`<?xml version="1.0"?>${VRT}`), /OGRVRTDataSource/i],
    ['kml', enc('<!DOCTYPE kml [<!ENTITY x SYSTEM "file:///etc/hosts">]><kml>&x;</kml>'), /DOCTYPE/i],
    ['gpx', enc(KML), /root/],
    ['tcx', enc(KML), /root/],
    ['kml', enc('not xml at all'), /root/],
    ['kmz', enc(KML), /zip/],
    ['parquet', enc('PAR1 but no end'), /parquet/],
    ['geojson', enc(VRT), /OGRVRTDataSource/i],
  ])('refuses a disguised .%s', (ext, bytes, why) => {
    expect(sniffUpload(ext, bytes)).toMatch(why);
  });
});
