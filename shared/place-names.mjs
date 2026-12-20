// Place names in the home search, read alike by the ward answer (web/src/ward-names.ts, ward-answer.ts), the town
// answer (web/src/town-names.ts) and prerender. Plain ESM so plain Node loads it.

/** Older and common spellings people still search with, each to the name the maps carry. */
export const CITY_ALIASES = {
  bangalore: 'bengaluru', bombay: 'mumbai', gurgaon: 'gurugram', calcutta: 'kolkata',
  madras: 'chennai', baroda: 'vadodara', vizag: 'visakhapatnam', cochin: 'kochi', mysore: 'mysuru',
  bhubaneshwar: 'bhubaneswar',
  // towns of the all-India ward map: the older or other name, then the one its wards carry (shared/search.mjs
  // SEARCH_ALIASES holds the same pairs the other way round, for the layer search)
  panjim: 'panaji', calicut: 'kozhikode', trichur: 'thrissur', banaras: 'varanasi', benares: 'varanasi',
  cawnpore: 'kanpur', mangaluru: 'mangalore', belgaum: 'belagavi', gulbarga: 'kalaburagi', simla: 'shimla',
  tuticorin: 'thoothukudi', ooty: 'udhagamandalam', ballari: 'bellary', shivamogga: 'shimoga', tumkur: 'tumakuru',
  mormugao: 'mormugoa', vasco: 'mormugoa', quilon: 'kollam', alleppey: 'alappuzha', tellicherry: 'thalassery',
  palghat: 'palakkad', faizabad: 'ayodhya', hospet: 'hosapete', hubballi: 'hubli',
  dombivali: 'dombivli', // Kalyan Dombivali (all-India map), Kalyan-Dombivli (its city ward map)
};

/** A spelling-tolerant key: letters and digits only, ee as i, oo as u, doubled letters (not digits: Sector 2
 *  is not Sector 22) once. scripts/build_wards_derived.py name_key is the same (shared/name_key_cases.json). */
export function nameKey(s) {
  return String(s).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean).join('')
    .replace(/ee/g, 'i').replace(/oo/g, 'u').replace(/([a-z])\1+/g, '$1');
}

/** A text's words, lowercased, letters and digits only. */
export function placeWords(s) {
  return String(s).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
}

/** A name's key with older names read as the current one (Mysore and Mysuru, Panjim and Panaji are one key). */
export function placeKey(words) {
  return nameKey(words.map((w) => CITY_ALIASES[w] || w).join(' '));
}

/** A text's words and its commas, lowercased: a comma parts the places an address lists. */
export function placeTokens(s) {
  return String(s).toLowerCase().match(/[a-z0-9]+|,/g) ?? [];
}

/** The names a search can mean, in the order to try them, from its words and commas (placeTokens): all of it
 *  (commas read as spaces, so a name with a comma in it is found as written), then each comma part, first to
 *  last, and after each part the runs of its words, the longest and the first first. All of it and a whole part
 *  are `loose` (they may match the start of a name, as one types); a run of some words only as a whole name. So
 *  the data decides which words make a name ("Krishna Nagar" of "Sri Krishna Nagar"), not a list of words.
 *  `inPlace`: the search names the town or city to look in. With none, only the first part (an address names
 *  the place first, and where it is after: "West" of "padumpur-ii, west" is no place to look for) and no runs
 *  (a run finds names all over India: "West" of "west bengal"). */
export function nameCandidates(tokens, filler, minKey, inPlace) {
  const parts = [[]];
  for (const t of tokens) {
    if (t === ',') parts.push([]);
    else if (!filler.has(t)) parts[parts.length - 1].push(t);
  }
  const out = [];
  const seen = new Set();
  const add = (ws, loose) => {
    const key = placeKey(ws);
    if (key.length >= minKey && !seen.has(key)) out.push({ key, loose }), seen.add(key);
  };
  add(parts.flat(), true);
  for (const p of inPlace ? parts : parts.slice(0, 1)) {
    add(p, true);
    for (let len = inPlace ? p.length - 1 : 0; len >= 1; len--) {
      for (let i = 0; i + len <= p.length; i++) add(p.slice(i, i + len), false);
    }
  }
  return out;
}

// Words too common in ward names to find one by ("Nagar" of "Indira Nagar"): a ward is found by its whole name,
// each comma part of it, and each later word on that is not one of these.
const GENERIC_WARD_WORDS = new Set(['nagar', 'ward', 'colony', 'road', 'para', 'pada', 'gali', 'mohalla', 'basti',
  'north', 'south', 'east', 'west', 'chowk', 'bazar', 'bazaar', 'market', 'vihar', 'puram', 'tola', 'toli', 'area',
  'sector', 'block', 'part', 'khurd', 'kalan', 'camp', 'line', 'lines', 'new', 'old', 'upper', 'lower', 'gram',
  'village', 'ganj', 'patti', 'wadi', 'peth', 'nagri', 'purva', 'paschim', 'uttar', 'dakshin',
  // and in localities' names ("Shanti Society", "Indira Nagar Extension")
  'society', 'societies', 'apartment', 'apartments', 'residency', 'complex', 'extension', 'layout', 'phase',
  'street', 'enclave']);

/** The places a name lists ("Ravidass Nagar, Gobind Nagar"): split on commas, slashes, & and "and". */
export const NAME_PARTS = /,|\/|&|\band\b/i;

/** The keys a ward name is found by: the whole name, each comma part, each later word on (not a generic one). */
export function wardKeys(name) {
  const keys = new Set();
  for (const part of String(name).split(NAME_PARTS)) {
    const ws = placeWords(part);
    if (!ws.length) continue;
    keys.add(placeKey(ws));
    ws.forEach((w, i) => {
      if (i > 0 && w.length >= 4 && !GENERIC_WARD_WORDS.has(w)) keys.add(placeKey(ws.slice(i)));
    });
  }
  return [...keys].filter((k) => k.length >= 2);
}
