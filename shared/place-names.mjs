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
};

/** A spelling-tolerant key: letters and digits only, ee as i, oo as u, doubled letters (not digits: Sector 2
 *  is not Sector 22) once. scripts/build_wards_derived.py name_key is the same (shared/name_key_cases.json). */
export function nameKey(s) {
  return String(s).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean).join('')
    .replace(/ee/g, 'i').replace(/oo/g, 'u').replace(/([a-z])\1+/g, '$1');
}
