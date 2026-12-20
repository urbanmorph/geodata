// One search for every surface: the home popover and /layers (web/src/
// catalog-filter.ts, over the prerendered /layer-index.json) and the API / MCP
// list_layers q (web/functions/lib/catalog-api.ts). Plain ESM so the node
// prerender, the Pages Functions and vitest all import it.
//
// How a query matches a haystack:
//   - Words like "my", "which", "am", "in", "near" are dropped ("which ward am
//     i in" is a search for "ward"), unless nothing else is left.
//   - Each remaining word must start a word of the haystack ("hosp" finds
//     hospitals; "dam" no longer finds andaman, "my" no longer finds mysuru).
//   - A plural finds its singular ("wetlands" finds wetland, "colonies" colony).
//
// Aliases add synonyms to a haystack when one of their keys is a whole word of
// it, so a layer titled "Districts" is found by "zilla", and "economy" no
// longer picks up the "eco" synonyms.

export const SEARCH_ALIASES = {
  'PMGSY':       ['Pradhan Mantri Gram Sadak Yojana', 'rural roads'],
  'LGD':         ['Local Government Directory'],
  'SOI':         ['Survey of India'],
  'NRSC':        ['ISRO Bhuvan', 'national remote sensing centre'],
  'MoRTH':       ['Ministry of Road Transport Highways', 'NHAI', 'highways'],
  'MoEFCC':      ['Ministry of Environment Forest Climate Change'],
  'ESZ':         ['eco sensitive zone'],
  'CRZ':         ['coastal regulation zone'],
  'WRIS':        ['India-WRIS', 'water resources information system'],
  'parliament':  ['lok sabha', 'loksabha', 'PC', 'constituency', 'election', 'electoral', 'vote', 'MP', 'member of parliament'],
  'assembly':    ['vidhan sabha', 'vidhansabha', 'AC', 'MLA', 'election', 'electoral', 'vote'],
  'ward':        ['municipality', 'corporation', 'municipal corporation', 'municipal', 'city', 'urban',
                  'ward number', 'ward map', 'councillor', 'corporator', 'parshad', 'prabhag', 'nagar nigam',
                  'electoral ward', 'वार्ड'],
  'pincode':     ['pin code', 'postal code', 'zip', 'post office'],
  'wildlife':    ['national park', 'sanctuary', 'reserve forest', 'protected area'],
  'eco':         ['protected area', 'environment', 'pollution'],
  'country':     ['India outline', 'national boundary', 'India map'],
  'GatiShakti':  ['PM GatiShakti'],
  'Bharatmaps':  ['NIC', 'national informatics centre'],
  'CC0':         ['public domain'],
  'CC-BY':       ['attribution'],
  'ODbL':        ['open database license'],
  // Local-government words. The court words these keys once carried found 16
  // wrong layers for "court"; the one court layer is high_court.
  'district':    ['zilla', 'zila', 'jilla', 'zilla parishad', 'zilla panchayat', 'zila panchayat', 'district panchayat', 'ZP'],
  'subdistrict': ['tehsil', 'tahsil', 'taluk', 'taluka', 'taluq', 'mandal', 'sub-division', 'sub district'],
  'block':       ['CD block', 'community development block', 'panchayat samiti', 'janpad'],
  'panchayat':   ['gram panchayat', 'grampanchayat', 'panchayath', 'GP', 'sarpanch'],
  'state':       ['union territory', 'UT'],
  'uttar pradesh': ['UP'],
  'high_court':  ['high court', 'high courts', 'HC', 'appellate court', 'court', 'courts'],
  'NGT':         ['national green tribunal', 'environment tribunal', 'green court'],
  'NCLT':        ['national company law tribunal', 'company court', 'insolvency', 'IBC'],
  'police_station': ['police station', 'thana', 'thana area'],
  'centre':      ['center'],
  'parquet':     ['arrow', 'columnar'],
  'pmtiles':     ['vector tiles', 'maplibre'],
  'geojson':     ['gis', 'qgis'],
  'kml':         ['google earth'],
  // Cities' former and other names.
  'bengaluru':     ['bangalore'],
  'mumbai':        ['bombay'],
  'kolkata':       ['calcutta'],
  'chennai':       ['madras'],
  'gurugram':      ['gurgaon'],
  'pune':          ['poona'],
  'kochi':         ['cochin'],
  'mysuru':        ['mysore'],
  'vadodara':      ['baroda'],
  'visakhapatnam': ['vizag', 'vishakhapatnam'],
  'bhubaneshwar':  ['bhubaneswar'],
  'bhubaneswar':   ['bhubaneshwar'],
  'guwahati':      ['gauhati'],
  'puducherry':    ['pondicherry'],
  'thiruvananthapuram': ['trivandrum'],
  'prayagraj':     ['allahabad'],
  // Towns of the all-India ward map by the name its wards carry, and the older or other name people search
  // (the town answer reads the same pairs from web/src/ward-names.ts CITY_ALIASES).
  'panaji':        ['panjim'],
  'kozhikode':     ['calicut'],
  'thrissur':      ['trichur'],
  'varanasi':      ['banaras', 'benares'],
  'kanpur':        ['cawnpore'],
  'mangalore':     ['mangaluru'],
  'belagavi':      ['belgaum'],
  'kalaburagi':    ['gulbarga'],
  'shimla':        ['simla'],
  'thoothukudi':   ['tuticorin'],
  'udhagamandalam': ['ooty'],
  'bellary':       ['ballari'],
  'shimoga':       ['shivamogga'],
  'tumakuru':      ['tumkur'],
  'mormugoa':      ['mormugao', 'vasco'],
  'kollam':        ['quilon'],
  'alappuzha':     ['alleppey'],
  'thalassery':    ['tellicherry'],
  'palakkad':      ['palghat'],
  'ayodhya':       ['faizabad'],
  'hosapete':      ['hospet'],
  'hubli':         ['hubballi'],
  // v3: CoRE Stack water / groundwater / agro-zone domain bridges.
  'aquifer':       ['groundwater', 'water table', 'hydrogeology', 'borewell', 'principal aquifer', 'CGWB'],
  'groundwater':   ['aquifer', 'water table', 'recharge', 'bore well'],
  'canal':         ['irrigation', 'command area', 'distributary', 'water infrastructure'],
  'agro-ecological': ['AEZ', 'agroecology', 'agriculture', 'soil', 'bioclimate', 'cropping'],
  'agro-climatic':   ['ACZ', 'agriculture', 'rainfall', 'cropping', 'farming zone'],
  'biogeographic':   ['biogeography', 'ecoregion', 'ecology', 'biotic province', 'conservation'],
  'earthquake':    ['quake', 'tremor', 'bhukamp'],
  'seismic':       ['earthquake', 'earthquake zone', 'earthquake prone'],
  'landslide':     ['landslide prone', 'natural hazard', 'disaster'],
  'cyclone':       ['storm', 'natural hazard', 'disaster'],
  'flood':         ['flood prone', 'inundation', 'natural hazard', 'disaster'],
  'wetland':       ['marsh', 'swamp', 'jheel', 'beel'],
  'railway':       ['Indian Railways', 'train', 'rail'],
};

// Words that carry no search meaning on their own: "which ward am i in",
// "hospitals near me", "show me the map of districts".
const STOPWORDS = new Set([
  'a', 'an', 'the', 'my', 'me', 'i', 'am', 'is', 'are', 'in', 'of', 'for', 'to', 'at', 'on', 'and',
  'which', 'what', 'where', 'who', 'how', 'near', 'nearby', 'nearest', 'show', 'find', 'get', 'list',
  'all', 'live', 'under', 'whats', "what's", 'there', 'do', 'does', 'this', 'that', 'with', 'by',
  'no', 'number', 'num', // "ward no 9": the number is dropped by the numbers retry, these with it
]);

const WORD_CHAR = /[\p{L}\p{M}\p{N}]/u;
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** The words of a query, lowercased, with filler words dropped (unless that
 *  leaves none) and surrounding punctuation trimmed. */
export function queryTokens(query) {
  const words = String(query || '').toLowerCase().replace(/[\u2018\u2019]/g, "'")
    .split(/\s+/)
    .map((w) => w.replace(/^[^\p{L}\p{M}\p{N}]+|[^\p{L}\p{M}\p{N}]+$/gu, ''))
    .filter(Boolean);
  const kept = words.filter((w) => !STOPWORDS.has(w));
  return kept.length ? kept : words;
}

/** A word's singular forms ("colonies" -> colony, "wetlands" -> wetland,
 *  "boxes" -> box), each to be matched as a whole word: as a prefix, "states"
 *  -> "stat" found police stations and "lakes" -> "lak" Lakshadweep. Short
 *  words stay as they are ("gis", "bus"). */
function singulars(word) {
  const out = [];
  if (word.length > 4 && word.endsWith('ies')) out.push(word.slice(0, -3) + 'y');
  if (word.length > 4 && /(s|x|z|ch|sh)es$/.test(word)) out.push(word.slice(0, -2));
  if (word.length > 3 && word.endsWith('s') && !word.endsWith('ss')) out.push(word.slice(0, -1));
  return out;
}

/** Does `word` start a word of `hay`? The character before it must not be a
 *  letter, mark or digit, so "dam" does not match inside "andaman". A word of
 *  one or two letters ("nh", "zp", "ac"), or `whole`, must be the whole word. */
function startsAWord(hay, word, whole = word.length <= 2) {
  let from = 0;
  for (;;) {
    const at = hay.indexOf(word, from);
    if (at < 0) return false;
    const end = at + word.length;
    if ((at === 0 || !WORD_CHAR.test(hay[at - 1])) && (!whole || end === hay.length || !WORD_CHAR.test(hay[end]))) return true;
    from = at + 1;
  }
}

/** Every token starts a word of the (lowercased) haystack, or its singular is a whole word of it. */
export function matchesAll(hay, tokens) {
  return tokens.every((t) => startsAWord(hay, t) || singulars(t).some((v) => startsAWord(hay, v, true)));
}

/** Which haystacks the query matches, as both searches decide it, trying in
 *  turn until one matches:
 *    1. the tokens against every primary haystack;
 *    2. without ward numbers (one to three digits), so "ward 26" finds every
 *       ward layer, not only one whose description holds a 26;
 *    3. the tokens against every body (years, four digits, still count here);
 *    4. without any bare number, primary then body ("ward 9 ahmedabad").
 *  A six-digit number is a pin code: "110058" searches for "pincode".
 *  Returns one boolean per entry. */
export function searchMatches(entries, query) {
  const tokens = queryTokens(query).map((t) => (/^\d{6}$/.test(t) ? 'pincode' : t));
  if (!tokens.length) return entries.map(() => true);
  const primary = (toks) => entries.map((e) => matchesAll(e.primary, toks));
  const body = (toks) => entries.map((e) => matchesAll(e.body, toks));
  const without = (re) => {
    const kept = tokens.filter((t) => !re.test(t));
    return kept.length && kept.length < tokens.length ? kept : null;
  };
  const wardWords = without(/^\d{1,3}$/);
  const words = without(/^\d+$/);
  const tries = [
    () => primary(tokens),
    wardWords && (() => primary(wardWords)),
    () => body(tokens),
    words && (() => primary(words)),
    words && (() => body(words)),
  ].filter(Boolean);
  let m = [];
  for (const run of tries) {
    m = run();
    if (m.some(Boolean)) break;
  }
  return m;
}

// Alias keys match as whole words, with a plural allowed ("districts"), and
// not after a hyphen ("Sub-districts" is not a district layer).
const ALIAS_RES = Object.entries(SEARCH_ALIASES).map(([key, expansions]) => [
  new RegExp(`(^|[^\\p{L}\\p{M}\\p{N}-])${escapeRe(key.toLowerCase())}(e?s)?(?![\\p{L}\\p{M}\\p{N}])`, 'u'),
  expansions,
]);

/** The text with the synonyms of every alias key it holds appended. */
export function expandAliases(text) {
  const lower = String(text || '').toLowerCase();
  const hits = [];
  for (const [re, expansions] of ALIAS_RES) if (re.test(lower)) hits.push(...expansions);
  return hits.length ? text + ' ' + hits.join(' ') : text;
}

/** The high-signal haystack: what a layer is (its title, level and search
 *  tags, plus the tags of any other layer sharing its row). */
export function buildPrimaryHaystack(o) {
  const tags = [o.tags, ...(o.moreTags || [])].flat().filter(Boolean);
  return expandAliases([o.label, o.level, ...tags].filter(Boolean).join(' ')).toLowerCase();
}

/** The low-signal haystack: what a layer says about itself, and the places it
 *  holds (townWords). Searched only when no layer matches on its primary
 *  haystack, so a town's name never hides a layer that is about the word. */
export function buildBodyHaystack(o) {
  const parts = [
    o.description,
    o.places,
    o.attributionName,
    o.notes,
    o.source,
    o.licence,
    o.category,
    o.formats,
    o.altSources,
    Array.isArray(o.tags) ? o.tags.join(' ') : '',
  ];
  return expandAliases(parts.filter(Boolean).join(' ')).toLowerCase();
}

/** The towns a layer holds as search words, by layer: shared/town_index.json
 *  (scripts/build_town_index.py), each town's name and its other spellings, so
 *  "Panaji" finds the all-India ward map that holds it. */
export function townWords(index) {
  if (!Array.isArray(index?.layers) || !Array.isArray(index.towns)) return {};
  const out = {};
  for (const t of index.towns) {
    const layer = index.layers[t[8]];
    if (!layer) continue;
    (out[layer] ??= []).push(t[0], ...(Array.isArray(t[7]) ? t[7] : []));
  }
  return Object.fromEntries(Object.entries(out).map(([l, w]) => [l, w.join(' ')]));
}
