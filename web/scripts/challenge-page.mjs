// The parts of /challenge built from data: the questions to start with (their layers from catalog.json) and the video.
import { escapeHtml as esc } from '../../shared/format.mjs';

/** CoRE Stack's page for the challenge: ideas, set-up steps, examples, rules and the entry form. */
export const CORE_PAGE = 'https://core-stack.org/wp-content/uploads/2026/12/core-stack-bharatlas-challenge.html';

/** Questions bharatlas can answer by itself. Only layers that are free for any use (tests/challenge.test.ts). */
export const QUESTIONS = [
  { q: 'Which tanks and ponds in our block are not in use, and why?', how: 'The census of water bodies says what kind of owner each one has, if it is in use, and why not.', layers: ['wbc1_water_bodies'] },
  { q: 'Is the water in the wells near us going up or down?', how: 'Many government wells have readings for several years, before and after the monsoon.', layers: ['wris_groundwater_levels'] },
  { q: 'Where has the groundwater near us been tested, and what did they find?', how: 'See fluoride, nitrate, arsenic and more, for each well that was tested in 2023.', layers: ['gw_quality_cgwb_2023'] },
  { q: 'What is the soil in our village short of?', how: 'Soil tests show nitrogen, phosphorus, potassium and carbon. Not every village has them.', layers: ['slusi_soil_health'] },
  { q: 'Which of our villages are on the lists for tribal areas and schemes?', how: 'Check a village against the Fifth Schedule areas and the Dharti Aaba scheme.', layers: ['scheduled_areas_fifth', 'dajgua_villages'] },
  { q: 'Which national parks and sanctuaries are close to our villages?', how: 'See where each one is, how big it is and when it was notified.', layers: ['gs_wildlife'] },
];

export function questionList(questions, catalog, label) {
  const byId = new Map(catalog.layers.map((l) => [l.id, l]));
  const link = (id) => {
    if (!byId.has(id)) throw new Error(`challenge-page: no layer ${id} in catalog.json`);
    return `<a href="/view/${esc(id)}">${esc(label(byId.get(id)))}</a>`;
  };
  return `<ul class="asks">${questions.map(({ q, how, layers }) =>
    `<li><h3>${esc(q)}</h3><p>${esc(how)}</p><p class="open">Open the map: ${layers.map(link).join(', ')}</p></li>`).join('\n')}</ul>`;
}

/** The video "How to use bharatlas", ending with what CoRE Stack adds. null until it is made: the page then shows no
 *  gap. To add it: { title, text, length, wide, upright, cover, coverUpright, captions }, the film on
 *  data.bharatlas.com, covers and captions in public/challenge-video/ with their version in the name. */
export const VIDEO = null;

export const videoHtml = (v) => (v ? `<section class="watch" id="video">
  <video controls controlslist="nodownload" disablepictureinpicture playsinline preload="none" width="1280" height="720" poster="${esc(v.cover)}" data-upright="${esc(v.coverUpright)}" aria-label="${esc(v.title)}">
    <source media="(max-width: 640px)" src="${esc(v.upright)}" type="video/mp4" />
    <source src="${esc(v.wide)}" type="video/mp4" />
    <track kind="captions" srclang="en" label="English" src="${esc(v.captions)}" />
  </video>
  <h2>${esc(v.title)}</h2>
  <p>${esc(v.text)} <span class="muted">${esc(v.length)}</span></p>
</section>` : '');
