// The version of each API answer's shape. Answer cache keys (edge-cache.ts answerKey) carry
// it instead of the build id, so a deploy keeps every cached answer whose code did not
// change. Bump an endpoint's number when a change alters its answers: golden-answers.test.ts
// fails until you do (its snapshots are named by these versions).
export const ANSWER_V = {
  layers: 7,   // v7: the request link goes to /take-part, where the form moved from /docs (5 Dec 2026). v6: a search that finds nothing also offers the Contribute page, before the request form (5 Dec 2026). v5: supported_by is a list of supporters, each for their year; a request is free (4 Dec 2026). v4: supported_by on a supported layer, while its support lasts (30 Nov 2026). v3: requested_by may carry url and logo (28 Nov 2026). v2: requested_by on a requested layer; a search that finds nothing says how to request one (28 Nov 2026)
  detail: 6,   // v6: a layer's tables without geometry (their query id, downloads and schema) in its detail (9 Dec 2026). v5: supported_by is a list of supporters, each for their year (4 Dec 2026). v4: supported_by on a supported layer, while its support lasts (30 Nov 2026). v3: requested_by may carry url and logo (28 Nov 2026). v2: requested_by on a requested layer (28 Nov 2026)
  schema: 2,   // v2: a file of up to 20,000 rows is read whole when no baked stats match: every value of a column with at most 20, and distinct_count (10 Dec 2026)
  query: 3,    // v3: one filter spec with the browser (shared/filter-spec.ts): bool matches true/false and the text 'true'/'false' in any case; 'false' no longer counts as true (12 Dec 2026). v2: the __mlocate fields of a converted file left out of the default columns (25 Nov 2026)
  counts: 2,   // v2: filtered counts use the shared filter spec (bool: 'false' no longer counts as true) (12 Dec 2026)
  export: 2,   // the estimate (export rows themselves are never cached). v2: the shared filter spec (12 Dec 2026)
  nearby: 4,   // v4: total counts shapes whose details are the same (23 Dec 2026). v3: __mlocate fields dropped (25 Nov 2026); v2: Mercator latitudes (24 Nov 2026)
  ground: 7,   // v7: geo-heritage sites in the geology section (8 Dec 2026); v6: a zone within 2 km of a coarse coast answers (Great Nicobar); v5: water is no rock (25 Nov 2026)
  surface: 9,  // v9: `air` is a note and mugilu's page for the point, no longer another server's tool to call (11 Dec 2026); v8: India's outline measured on a copy simplified to 100 m that ships with the code, not the 5 MB parquet (6 Dec 2026); v7: outside India or at sea, the outline distance said once and no Indian services abroad; v6: airports with a code (25 Nov 2026)
} as const;

export type AnswerEndpoint = keyof typeof ANSWER_V;
