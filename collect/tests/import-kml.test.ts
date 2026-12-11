// @vitest-environment happy-dom
// KML import reads files the way web's /preview does (@tmcw/togeojson through
// shared/geo-xml.ts): SimpleData attributes, holes and MultiGeometry survive,
// and a malformed file is an error, not 0 rows.
import { describe, it, expect } from 'vitest';
import { parseImport, parseKML } from '../src/import/parse';

// As QGIS / ogr2ogr write it: a Schema, SimpleData attributes, an inline Style.
const QGIS = `<?xml version="1.0" encoding="utf-8" ?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document id="root_doc">
<Schema name="wards" id="wards">
	<SimpleField name="ward_no" type="int"></SimpleField>
	<SimpleField name="ward_name" type="string"></SimpleField>
</Schema>
<Folder><name>wards</name>
  <Placemark>
	<Style><LineStyle><color>ff0000ff</color></LineStyle><PolyStyle><fill>0</fill></PolyStyle></Style>
	<ExtendedData><SchemaData schemaUrl="#wards">
		<SimpleData name="ward_no">12</SimpleData>
		<SimpleData name="ward_name">Shivajinagar</SimpleData>
	</SchemaData></ExtendedData>
      <Polygon><outerBoundaryIs><LinearRing><coordinates>77.60,12.98 77.61,12.98 77.61,12.99 77.60,12.98</coordinates></LinearRing></outerBoundaryIs></Polygon>
  </Placemark>
</Folder>
</Document></kml>`;

// As Google Earth / My Maps write it: <name>, Data/value, a styleUrl.
const HOLE = `<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Style id="s1"><PolyStyle><color>7f00ff00</color></PolyStyle></Style>
<Placemark><name>Lake park</name><styleUrl>#s1</styleUrl>
<ExtendedData><Data name="cond"><value>Good</value></Data></ExtendedData>
<Polygon>
  <outerBoundaryIs><LinearRing><coordinates>77.60,12.90,0 77.70,12.90,0 77.70,13.00,0 77.60,13.00,0 77.60,12.90,0</coordinates></LinearRing></outerBoundaryIs>
  <innerBoundaryIs><LinearRing><coordinates>77.62,12.92,0 77.64,12.92,0 77.64,12.94,0 77.62,12.92,0</coordinates></LinearRing></innerBoundaryIs>
</Polygon></Placemark>
</Document></kml>`;

const MULTI = `<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark><name>Two plots</name><MultiGeometry>
  <Polygon><outerBoundaryIs><LinearRing><coordinates>77.60,12.90 77.61,12.90 77.61,12.91 77.60,12.90</coordinates></LinearRing></outerBoundaryIs></Polygon>
  <Polygon><outerBoundaryIs><LinearRing><coordinates>77.70,12.90 77.71,12.90 77.71,12.91 77.70,12.90</coordinates></LinearRing></outerBoundaryIs></Polygon>
</MultiGeometry></Placemark>
<Placemark><name>Two paths</name><MultiGeometry>
  <LineString><coordinates>77.60,12.90 77.61,12.91</coordinates></LineString>
  <LineString><coordinates>77.70,12.90 77.71,12.91</coordinates></LineString>
</MultiGeometry></Placemark>
<Placemark><name>Gates</name><MultiGeometry>
  <Point><coordinates>77.60,12.90</coordinates></Point>
  <Point><coordinates>77.70,12.90</coordinates></Point>
</MultiGeometry></Placemark>
</Document></kml>`;

const MALFORMED = `<?xml version="1.0"?><kml><Document><Placemark><name>Broken</name><Point><coordinates>77.6,12.9</coordinates></Point></Placemark>`;

describe('parseKML', () => {
  it('reads SimpleData attributes (QGIS, ogr, ArcGIS), not the style', () => {
    const p = parseKML(QGIS);
    expect(p.columns.sort()).toEqual(['ward_name', 'ward_no']);
    expect(p.features).toHaveLength(1);
    expect(p.features[0].props).toEqual({ ward_no: '12', ward_name: 'Shivajinagar' });
    expect((p.features[0].geometry as { type: string }).type).toBe('Polygon');
  });

  it('keeps a polygon hole, <name> and Data values', () => {
    const p = parseKML(HOLE);
    expect(p.columns.sort()).toEqual(['cond', 'name']);
    expect(p.features[0].props).toEqual({ name: 'Lake park', cond: 'Good' });
    const g = p.features[0].geometry as { type: string; coordinates: number[][][] };
    expect(g.type).toBe('Polygon');
    expect(g.coordinates).toHaveLength(2);
    expect(g.coordinates[1][0]).toEqual([77.62, 12.92, 0]);
  });

  it('turns MultiGeometry of one kind into a Multi shape', () => {
    const p = parseKML(MULTI);
    expect(p.features.map((f) => (f.geometry as { type: string }).type)).toEqual(['MultiPolygon', 'MultiLineString', 'MultiPoint']);
    expect((p.features[0].geometry as { coordinates: unknown[] }).coordinates).toHaveLength(2);
    expect((p.features[2].geometry as { coordinates: unknown[] }).coordinates).toEqual([[77.6, 12.9], [77.7, 12.9]]);
  });

  it('reports a malformed file as an error instead of 0 rows', () => {
    expect(() => parseImport(MALFORMED, 'kml')).toThrow(/not well-formed/);
  });
});
