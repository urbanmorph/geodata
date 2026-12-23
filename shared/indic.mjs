// Indian scripts in Latin letters, so a name typed in Hindi, Kannada or Tamil finds the same place typed in
// English. The nine scripts lay out their Unicode blocks alike (each letter sits at the same offset as its
// Devanagari cousin), so one table serves them all. Plain spelling, no accents: the search key (place-names.mjs)
// and the closest-name search take up the rest.

const FIRST = 0x0900;
const LAST = 0x0d7f; // Devanagari, Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam
const VOWELS = { 0x05: 'a', 0x06: 'a', 0x07: 'i', 0x08: 'i', 0x09: 'u', 0x0a: 'u', 0x0b: 'ri', 0x0d: 'e', 0x0e: 'e',
  0x0f: 'e', 0x10: 'ai', 0x11: 'o', 0x12: 'o', 0x13: 'o', 0x14: 'au' };
const SIGNS = { 0x3e: 'a', 0x3f: 'i', 0x40: 'i', 0x41: 'u', 0x42: 'u', 0x43: 'ri', 0x45: 'e', 0x46: 'e', 0x47: 'e',
  0x48: 'ai', 0x49: 'o', 0x4a: 'o', 0x4b: 'o', 0x4c: 'au', 0x57: 'au' };
const CONSONANTS = ['k', 'kh', 'g', 'gh', 'n', 'ch', 'chh', 'j', 'jh', 'n', 't', 'th', 'd', 'dh', 'n', 't', 'th', 'd',
  'dh', 'n', 'n', 'p', 'ph', 'b', 'bh', 'm', 'y', 'r', 'r', 'l', 'l', 'zh', 'v', 'sh', 'sh', 's', 'h']; // from 0x15
const NUKTA = { 0x58: 'k', 0x59: 'kh', 0x5a: 'g', 0x5b: 'z', 0x5c: 'r', 0x5d: 'rh', 0x5e: 'f', 0x5f: 'y' };
const CHILLU = { 0x0d7a: 'n', 0x0d7b: 'n', 0x0d7c: 'r', 0x0d7d: 'l', 0x0d7e: 'l', 0x0d7f: 'k', 0x09ce: 't' };
const VIRAMA = 0x4d;

export const hasIndic = (s) => /[\u0900-\u0d7f]/.test(String(s));

/** The text with its Indian-script words in Latin letters; everything else as it was. */
export function toLatin(text) {
  let out = '';
  let open = false; // the last letter is a consonant still carrying its own "a"
  let south = false; // Tamil, Telugu, Kannada or Malayalam: a word's last "a" is said (Karnataka)
  const chars = [...String(text)];
  chars.forEach((ch, i) => {
    const c = ch.codePointAt(0);
    if (c < FIRST || c > LAST) {
      if (open && south) out += 'a';
      open = false; // elsewhere a word's last consonant drops its "a": Rajasthan, not Rajasthana
      if (c !== 0x200c && c !== 0x200d) out += ch;
      return;
    }
    if (CHILLU[c]) { if (open) out += 'a'; out += CHILLU[c]; open = false; return; }
    south = c >= 0x0b80;
    const at = c & 0x7f;
    const cons = NUKTA[at] && c < 0x0b80 ? NUKTA[at] : at >= 0x15 && at <= 0x39 ? CONSONANTS[at - 0x15] : '';
    if (cons) { if (open) out += 'a'; out += cons; open = true; }
    else if (VOWELS[at]) { if (open) out += 'a'; out += VOWELS[at]; open = false; }
    else if (SIGNS[at]) { out += SIGNS[at]; open = false; }
    else if (at === VIRAMA) open = false;
    else if (at === 0x01 || at === 0x02 || at === 0x70) {
      if (open) out += 'a';
      // the dot is an "m" at the end of a word in the southern scripts: Kollam, Visakhapatnam
      out += south && !hasIndic(chars[i + 1] ?? '') ? 'm' : 'n';
      open = false;
    } else if (at >= 0x66 && at <= 0x6f) { open = false; out += String(at - 0x66); }
    // a visarga, nukta or danda adds nothing
  });
  return open && south ? `${out}a` : out;
}
