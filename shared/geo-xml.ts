// Reading an XML geo file (KML, GPX, TCX) into GeoJSON, for web's /preview
// (web/src/parse-geo.ts) and collect's import (collect/src/import/parse.ts).
// Browser-only (DOMParser).
//
// The converter is @tmcw/togeojson's kml/gpx/tcx. Each app passes its own,
// because a bare import here would resolve from shared/, where no
// node_modules is installed.

/** Parses `text` as XML and converts it. A file that is not well-formed XML
 *  throws, so a broken file reads as an error instead of 0 rows. */
export function readXmlGeo<T>(text: string, convert: (doc: Document) => T): T {
  const doc = new DOMParser().parseFromString(text, 'text/xml');
  // Firefox makes <parsererror> the root; Chrome, Safari and happy-dom put it inside.
  if (doc.getElementsByTagName('parsererror').length) throw new Error('The file is not well-formed XML, so nothing in it could be read.');
  return convert(doc);
}
