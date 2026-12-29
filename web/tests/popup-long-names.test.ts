// Some source columns have very long names (smart_cities: status_of_goi_funds___goi_funds_claimed__rs__in_crore_).
// A details row wraps such a name at its underscores, so the card never scrolls sideways and the value is always seen.
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { popupRowHtml } from '../src/popup-value';

const css = readFileSync(new URL('../index.template.html', import.meta.url), 'utf8');
const rule = (sel: string) => css.match(new RegExp(`^\\s*\\${sel} \\{([^}]*)\\}`, 'm'))![1];

describe('a details row', () => {
  it('lets a name break after each run of underscores', () => {
    expect(popupRowHtml('goi_funds___claimed', 5)).toBe(
      '<div class="geo-popup__row"><span class="geo-popup__k">goi_<wbr>funds___<wbr>claimed</span><span class="geo-popup__v">5</span></div>');
  });
  it('uses the plain name when we have one, with the data\'s own name on hover', () => {
    expect(popupRowHtml('scheme_status_reason_name', 'Others')).toContain('<span class="geo-popup__k" title="scheme_status_reason_name">Why not in use</span>');
  });
  it('leaves a name without underscores alone, and escapes both sides', () => {
    expect(popupRowHtml('Site <Name>', '<b>')).toContain('>Site &lt;Name&gt;</span><span class="geo-popup__v">&lt;b&gt;<');
  });
  it('shares the width: a short side keeps its own, a long one wraps', () => {
    expect(rule('.geo-popup__row')).toMatch(/display: grid; grid-template-columns: auto auto;/);
    expect(rule('.geo-popup__k')).toMatch(/overflow-wrap: anywhere/);
    expect(rule('.geo-popup__k')).not.toMatch(/nowrap/);
    expect(rule('.geo-popup__v')).toMatch(/overflow-wrap: anywhere/);
  });
});
