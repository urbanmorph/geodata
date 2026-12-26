// The parts of /challenge built from data: the form choices (shared/challenge.ts), the problems and solutions we have
// accepted (web/challenge.json, edited by hand), the ideas (challenge-ideas.mjs), the layers worth starting from (catalog.json),
// and the four sketches.
import { escapeHtml as esc } from '../../shared/format.mjs';
import { layerIsNonCommercial, NC_LABEL } from '../../shared/licences.mjs';
import { AGREE, HAVES, MADE, NEEDS, STATES, TEAMS } from '../../shared/challenge.ts';

const option = (type, name, value, label, cls = '') =>
  `<label class="opt${cls}"><input type="${type}" name="${name}" value="${esc(String(value))}"> <span>${esc(label)}</span></label>`;
const options = (list) => list.map((s) => `<option>${esc(s)}</option>`).join('');

export const formParts = {
  CH_NEEDS: NEEDS.map(([label, team, next], i) => option('radio', 'need', i, label, team ? '' : ' none').replace('<input', `<input data-next="${esc(next)}"`)).join('\n'),
  CH_HAVES: HAVES.map((h) => option('checkbox', 'have', h, h)).join('\n'),
  CH_STATES: options(STATES),
  CH_MADE: MADE.map((m) => option('radio', 'made', m, m)).join('\n'),
  CH_USED: TEAMS.map((t) => option('checkbox', 'used', t, t)).join('\n'),
  CH_AGREE: AGREE.map(([k, t]) => option('checkbox', k, 'yes', t)).join('\n'),
};

// ---- problems and solutions -------------------------------------------------------------------------------------
const STATE_CLASS = { Open: ' open', 'Being worked on': '', Answered: ' done' };
const LINK = /^https?:\/\/[^\s"<>]+\.[^\s"<>]+$/;

/** What is wrong in web/challenge.json, in words; [] when nothing is. The build stops on any. */
export function dataErrors({ problems, solutions, examples = [] }) {
  const errs = [], ids = new Set();
  const need = (e, name, keys) => { for (const k of keys) if (typeof e[k] !== 'string' || !e[k].trim()) errs.push(`${name}: ${k} is missing`); };
  for (const p of problems) {
    const name = `problem ${p.id}`;
    if (!/^[a-z0-9-]{1,40}$/.test(p.id) || p.id === 'own') errs.push(`${name}: the id can have small letters, digits and dashes`);
    if (ids.has(p.id)) errs.push(`${name}: the id is used twice`);
    ids.add(p.id);
    need(p, name, ['topic', 'title', 'place', 'from', 'has', 'text', 'good', 'bharatlas', 'corestack']);
    if (!Object.hasOwn(STATE_CLASS, p.state)) errs.push(`${name}: state must be one of ${Object.keys(STATE_CLASS).join(', ')}`);
    if (!Number.isInteger(p.working) || p.working < 0) errs.push(`${name}: working must be a number`);
    if (!Array.isArray(p.talk) || !p.talk.every((t) => Array.isArray(t) && t.length === 2)) errs.push(`${name}: talk must be a list of [who, words]`);
  }
  for (const s of solutions) {
    const name = `solution ${s.title}`;
    need(s, name, ['title', 'by', 'kind', 'link', 'used', 'licence']);
    if (!LINK.test(s.link)) errs.push(`${name}: link must start with https://`);
    if (!TEAMS.includes(s.on)) errs.push(`${name}: on must be ${TEAMS.join(' or ')}`);
    if (s.problem && !ids.has(s.problem)) errs.push(`${name}: there is no problem ${s.problem}`);
  }
  for (const e of examples) {
    const name = `example ${e.title}`;
    need(e, name, ['title', 'by', 'link', 'licence', 'what', 'care']);
    if (!LINK.test(e.link)) errs.push(`${name}: link must start with https://`);
  }
  return errs;
}

const tag = (state) => `<span class="tag${STATE_CLASS[state]}">${esc(state)}</span>`;

export const problemList = (problems) => problems.length
  ? problems.map((p) => `<a class="prob" href="#problem/${p.id}"><b>${esc(p.title)}</b><span>${esc(p.topic)}. ${esc(p.place)}. ${esc(p.from)}.</span>${tag(p.state)}</a>`).join('\n')
  : '<p class="note">No problems yet. Yours can be the first. If you want to build something now, <a href="#ideas">start with an idea</a>.</p>';

export const solutionList = (solutions, problems) => solutions.length
  ? solutions.map((s) => {
    const p = problems.find((x) => x.id === s.problem);
    return `<div class="prob"><b><a href="${esc(s.link)}" target="_blank" rel="noopener">${esc(s.title)}</a></b><span>${esc(s.kind)}, made by ${esc(s.by)}. Used: ${esc(s.used)}. Licence: ${esc(s.licence)}.</span>` +
      `<span>On ${esc(s.on)}. ${p ? `Answers: <a href="#problem/${p.id}">${esc(p.title)}</a>` : 'The maker’s own question.'}</span></div>`;
  }).join('\n')
  : '<p class="note">No solutions yet. Yours can be the first.</p>';

/** Finished work to learn from. Nothing at all until there is one we may show (its maker agreed, with a licence). */
export const exampleList = (examples) => examples.length ? `<h2 id="ideas-examples">Examples</h2>
  <p>Look at how others did it. Read what each one says it cannot show.</p>
  ${examples.map((e) => `<div class="prob"><b><a href="${esc(e.link)}" target="_blank" rel="noopener">${esc(e.title)}</a></b><span>${esc(e.what)}</span><span>Be careful: ${esc(e.care)}</span><span>Made by ${esc(e.by)}. Licence: ${esc(e.licence)}.</span></div>`).join('\n')}` : '';

export const problemOptions = (problems) => `<option value="own">My own problem, not on the list</option>${problems.map((p) => `<option value="${p.id}">${esc(p.title)}</option>`).join('')}`;

const people = (n) => (n === 0 ? 'Nobody is working on this yet.' : n === 1 ? '1 person is working on this.' : `${n} people are working on this.`);

/** One page per problem, with a form to ask a question or to say "I am working on this". */
export const problemPages = (problems, send = '') => problems.map((p) => `<div data-page="problem/${p.id}" hidden>
  <p class="back"><a href="#problems">All problems</a></p>
  <h1 class="page-title" tabindex="-1">${esc(p.title)}</h1>
  <p class="meta">${tag(p.state)} ${esc(p.place)}. ${esc(p.from)}.</p>
  <div class="detail"><div>
    <h2>The problem</h2><p>${esc(p.text)}</p>
    <h2>What a good answer looks like</h2><p>${esc(p.good)}</p>
    <h2>Where to start</h2>
    <dl class="sum"><div><dt>They have</dt><dd>${esc(p.has)}</dd></div><div><dt>From bharatlas</dt><dd>${esc(p.bharatlas)}</dd></div><div><dt>From CoRE Stack</dt><dd>${esc(p.corestack)}</dd></div></dl>
    <h2>Questions and answers</h2>
    ${p.talk.length ? p.talk.map(([who, words]) => `<p class="said"><b>${esc(who)}</b>${esc(words)}</p>`).join('') : '<p>No questions yet.</p>'}
  </div>
  <form class="panel" data-form="note" novalidate>
    <h2>Work on this problem</h2>
    <p>${people(p.working)} You can work alone, or with others.</p>
    <input type="hidden" name="problem" value="${p.id}">
    <div class="opts">${option('radio', 'about', 'working', 'I will work on this').replace('<input', '<input checked')}${option('radio', 'about', 'question', 'I have a question')}</div>
    <label class="f">Your question, or anything we should know<textarea name="tell" maxlength="3000"></textarea></label>
    <label class="f">Your name<input name="name" autocomplete="name" maxlength="120"></label>
    <label class="f">Your email<small>We do not show it. We delete it after 12 months.</small><input name="contact" type="email" autocomplete="email" maxlength="150"></label>
    ${option('checkbox', 'ok', 'yes', 'Both teams, bharatlas and CoRE Stack, may see this and contact me.')}
    <p>If you ask a question, we may put it on this page, without your name. We also send it to the people who sent the problem.</p>
    ${send}
    <p><a href="#share">Send a solution</a></p>
  </form></div>
</div>`).join('\n');

/** The end of each form: the "are you a person" check, the message, and the button. */
export const sendPart = (sitekey, label = 'Send') =>
  `<div class="captcha" data-sitekey="${esc(sitekey)}"></div><p class="err" role="alert"></p><div class="go"><button class="btn btn--fill" type="submit">${label}</button></div>`;

// ---- layers worth starting from ---------------------------------------------------------------------------------
export const START_LAYERS = [
  ['Rivers, tanks and ponds', ['wris_rivers', 'wris_subbasin', 'wris_watersheds', 'wbc1_water_bodies', 'amrit_sarovar_ponds', 'bp_wetlands']],
  ['Groundwater', ['wris_groundwater_levels', 'atal_bhujal_wells', 'cgwb_aquifers', 'cgwb_gw_extraction', 'gw_quality_cgwb_2023']],
  ['River water quality, and floods', ['cwc_river_water_quality', 'cpcb_surface_water_quality', 'india_flood_inventory']],
  ['Farms and soil', ['slusi_soil_health', 'crop_apy_districts', 'gaez_crop_suitability_blocks', 'agro_ecological_zones', 'agro_climatic_zones', 'corestack_lulc_blocks']],
  ['Forests and wildlife', ['fsi_recorded_forest_area', 'fsi_beats', 'gs_wildlife', 'wildlife_corridors', 'biogeographic_zones', 'bhuvan_land_degradation_1516']],
  ['Villages, panchayats, blocks and districts', ['lgd_villages', 'pmgsy_habitations', 'lgd_panchayats', 'lgd_blocks', 'lgd_districts']],
  ['Areas under a law or a scheme', ['scheduled_areas_fifth', 'scheduled_areas_sixth', 'aspirational_districts', 'dajgua_villages', 'wgesa_villages']],
];

/** Links to layers, with each layer's own title. A layer that has gone from the catalog stops the build. */
const layerLinks = (ids, catalog, labelOf) => ids.map((id) => {
  const layer = catalog.layers.find((l) => l.id === id);
  if (!layer) throw new Error(`/challenge names a layer the catalog does not have: ${id}`);
  return `<a href="/view/${id}">${esc(labelOf(layer))}</a>${layerIsNonCommercial(layer) ? ` (${NC_LABEL})` : ''}`;
}).join('<br>');

export const layerTable = (groups, catalog, labelOf) =>
  groups.map(([about, ids]) => `<tr><td><strong>${esc(about)}</strong></td><td>${layerLinks(ids, catalog, labelOf)}</td></tr>`).join('\n');

// ---- ideas ------------------------------------------------------------------------------------------------------
export const ideaSubjects = (ideas) => ideas.map((s) => `<li><a href="#ideas/${s.id}">${esc(s.about)}</a></li>`).join('');

/** One part for each subject: what a list can answer on the left, questions to study on the right. Each idea opens. */
export const ideaList = (ideas, catalog, labelOf) => {
  const one = (i) => `<details class="idea"><summary>${esc(i.ask)}</summary><p>${esc(i.why)}</p><dl class="sum">` +
    [['You bring', esc(i.bring)], ['The data can show', esc(i.shows)], ['From bharatlas', layerLinks(i.layers, catalog, labelOf)], ['From CoRE Stack', i.names.map((n) => `<code>${esc(n)}</code>`).join(', ')]]
      .map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('') + '</dl></details>';
  return ideas.map((s) => `<section id="ideas-${s.id}"><h2>${esc(s.about)}</h2><div class="cols"><div><h3>If you have a list</h3>${s.lists.map(one).join('\n')}</div><div><h3>Questions to study</h3>${s.questions.map(one).join('\n')}</div></div></section>`).join('\n');
};

// ---- the four sketches ------------------------------------------------------------------------------------------
const box = (x, y, w, h, c = 'b') => `<rect class="${c}" x="${x}" y="${y}" width="${w}" height="${h}"/>`;
const say = (x, y, t, c = '') => `<text x="${x}" y="${y}"${c && ` class="${c}"`}>${t}</text>`;
const lines = (x, y, w, n) => Array.from({ length: n }, (_, i) => `<path class="t" d="M${x} ${y + i * 11}h${i === n - 1 ? w * 0.6 : w}"/>`).join('');
const bars = (x, base, hs, step = 17) => hs.map((h, i) => box(x + i * step, base - h, step - 6, h, i > hs.length / 2 ? 'g' : 'l')).join('');
const area = (x, y) => `<g transform="translate(${x} ${y})"><path class="l" d="M0 30 30 0 72 10 62 52 22 62Z"/><path class="g" d="M72 10 118 4 128 46 62 52Z"/><path class="o" d="M22 62 62 52 128 46 108 88 46 94Z"/></g>`;

const SKETCHES = [
  ['Compare many places', 'For a research question about a whole state. Choose what to compare. Choose a place on the map, and the chart shows the same place.',
    'A sketch of a page with choices at the top, a map on the left and a chart of dots on the right',
    box(12, 34, 88, 22) + box(108, 34, 88, 22) + say(20, 50, 'Water') + say(116, 50, 'Crops') + box(12, 66, 160, 142) + area(28, 88) + box(184, 66, 144, 142) + '<path class="t" d="M200 192h114M200 192V80"/>' +
    [[214, 178], [228, 160], [236, 172], [250, 150], [262, 158], [276, 128], [292, 118], [300, 100]].map(([x, y], i) => `<circle class="${i > 4 ? 'o' : 'g'}" cx="${x}" cy="${y}" r="5"/>`).join('')],
  ['Show what our work did', 'For a donor or a government office. It compares places where you worked with similar places where you did not, before and after the work.',
    'A sketch of a report with two main numbers, a chart of two lines over the years, a map, and a box for what we cannot say',
    box(12, 34, 154, 40) + say(20, 58, 'What changed') + box(174, 34, 154, 40) + say(182, 58, 'Similar places') + box(12, 84, 190, 124) + '<path class="t" d="M26 192h162"/><path class="d" d="M100 94v98"/><path class="s g2" d="M28 176 64 170 100 166 144 132 186 110"/><path class="s" d="M28 178 64 174 100 170 144 164 186 160"/>' +
    say(104, 106, 'Work starts', 's2') + box(212, 84, 116, 62, 'l') + '<circle class="o" cx="240" cy="112" r="5"/><circle class="o" cx="268" cy="126" r="5"/><circle class="o" cx="296" cy="106" r="5"/>' + box(212, 156, 116, 52) + say(220, 172, 'We cannot say', 's2') + lines(220, 184, 98, 2)],
  ['Tell the story of a place', 'For everyone. Each part puts a photo and the words of a person next to the data for the same year. It also says where the two do not agree.',
    'A sketch of a long page with a photo and a quote on one side and a chart on the other, two times',
    [34, 126].map((y, i) => box(12, y, 100, 82, 'l') + say(42, y + 45, 'Photo') + say(124, y + 16, i ? '“The tank filled again.”' : '“The well went dry in March.”', 's2') + bars(126, y + 80, i ? [18, 16, 14, 26, 38, 46, 50] : [48, 44, 40, 30, 24, 16, 12], 26)).join('')],
  ['Plan for a panchayat', 'For a Gram Sabha or a block office. It puts the land into a few groups by the main problem in each, and lists the work and the scheme for each year.',
    'A sketch of a plan with a map in three colours, a list of three areas and a table of work for three years',
    box(12, 34, 158, 114) + area(28, 46) + [['l', 'Little water'], ['g', 'Good soil'], ['o', 'Bare slopes']].map(([c, t], i) => box(182, 38 + i * 36, 22, 22, c) + say(212, 54 + i * 36, t)).join('') +
    ['Year 1', 'Year 2', 'Year 3'].map((t, i) => box(12 + i * 107, 158, 102, 50) + say(20 + i * 107, 175, t) + lines(20 + i * 107, 187, 84, 2)).join('')],
];
export const sketchesHtml = SKETCHES.map(([name, what, alt, art]) => `<figure class="sketch"><svg viewBox="0 0 340 220" role="img" aria-label="${esc(alt)}"><rect class="b" x="1" y="1" width="338" height="218"/><path class="t" d="M12 18h120"/>${art}</svg><figcaption><h3>${esc(name)}</h3><p>${esc(what)}</p></figcaption></figure>`).join('\n');
