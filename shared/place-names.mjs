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
