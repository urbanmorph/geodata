// The parts of /challenge built from data: the questions to start with (their layers from catalog.json) and the video.
import { readdirSync } from 'node:fs';
import { escapeHtml as esc } from '../../shared/format.mjs';

/** CoRE Stack's page for the challenge: ideas, set-up steps, examples, rules and the entry form. */
export const CORE_PAGE = 'https://core-stack.org/wp-content/uploads/2026/12/core-stack-bharatlas-challenge.html';

/** Questions bharatlas can answer by itself, each with a picture drawn from its layers (`pic`, by
 *  scripts/draw_challenge_pictures.py). `orange` and `green` say what the colours mean. The first layer is the one the
 *  picture opens. Only layers that are free for any use (tests/challenge.test.ts). */
export const QUESTIONS = [
  { q: 'Which tanks are not in use?', pic: 'tanks', place: 'Around Kolar, Karnataka, 2017-18', alt: 'Most of the tanks are orange.', orange: 'Not in use', green: 'In use', layers: ['wbc1_water_bodies'] },
  { q: 'Is the water in our wells going down?', pic: 'wells', place: 'Karnataka and nearby, 2015 to 2024', alt: 'Most wells are green, with some orange ones in groups.', orange: 'Getting deeper', green: 'Coming up', layers: ['wris_groundwater_levels'] },
  { q: 'Is there too much fluoride in our wells?', pic: 'quality', place: 'Telangana, 2023', alt: 'Most wells are green, with orange ones among them.', orange: 'Above 1.5 mg/L', green: 'Up to 1.5 mg/L', layers: ['gw_quality_cgwb_2023'] },
  { q: 'What is our soil short of?', pic: 'soil', place: 'Around Kurnool, Andhra Pradesh, 2020-23', alt: 'Orange is more common in the west, and green in the east.', orange: 'Low in organic carbon', green: 'Not low', layers: ['slusi_soil_health'] },
  { q: 'Which villages are on a tribal scheme’s list?', pic: 'sched', place: 'South Jharkhand', alt: 'Orange covers more than a third of the area.', orange: 'On the Dharti Aaba list', green: 'Other Fifth Schedule villages', pale: true, layers: ['dajgua_villages', 'scheduled_areas_fifth'] },
  { q: 'Which villages are close to a national park?', pic: 'parks', place: 'Kanha and Pench', alt: 'Orange villages surround both parks.', orange: 'Village within 5 km', green: 'Park or sanctuary', layers: ['gs_wildlife', 'lgd_villages'] },
];

const MEDIA = new URL('../public/challenge-media/', import.meta.url);

export function questionList(questions, catalog) {
  const ids = new Set(catalog.layers.map((l) => l.id));
  const files = readdirSync(MEDIA);
  return `<ul class="asks">${questions.map(({ q, pic, place, orange, green, pale, alt, layers }) => {
    const gone = layers.find((id) => !ids.has(id));
    if (gone) throw new Error(`challenge-page: no layer ${gone} in catalog.json`);
    const file = files.find((f) => f.startsWith(`${pic}.`));
    if (!file) throw new Error(`challenge-page: no picture ${pic} in public/challenge-media`);
    return `<li><a href="/view/${esc(layers[0])}"><img src="/challenge-media/${file}" alt="Map: ${esc(place)}. ${esc(alt)}" width="720" height="480" loading="lazy" />` +
      `<h3>${esc(q)}</h3></a><p class="key"><span>${esc(orange)}</span><span${pale ? ' class="pale"' : ''}>${esc(green)}</span></p><p class="muted">${esc(place)}</p></li>`;
  }).join('\n')}</ul>`;
}

/** The video beside the title; null hides it. The film is on data.bharatlas.com, its covers and captions are in
 *  public/challenge-media/. Each name carries its version: a new cut gets new names. */
export const VIDEO = {
  title: 'How to use bharatlas',
  text: 'See how to find the water bodies in your district, ask the people who live there, and take part in the challenge.',
  length: '2 minutes 22 seconds, in English.',
  wide: 'https://data.bharatlas.com/site/challenge/howto-wide.72d1b94b.mp4',
  upright: 'https://data.bharatlas.com/site/challenge/howto-upright.4db80d2b.mp4',
  cover: '/challenge-media/howto-cover-wide.c5d81c66.webp',
  coverUpright: '/challenge-media/howto-cover.0ef3740f.webp',
  captions: '/challenge-media/howto-captions-en.0dc11f74.vtt',
};

export const videoHtml = (v) => (v ? `<section class="watch" id="video">
  <video controls controlslist="nodownload" disablepictureinpicture playsinline preload="none" width="1280" height="720" poster="${esc(v.cover)}" data-upright="${esc(v.coverUpright)}" aria-label="${esc(v.title)}">
    <source media="(max-width: 640px)" src="${esc(v.upright)}" type="video/mp4" />
    <source src="${esc(v.wide)}" type="video/mp4" />
    <track kind="captions" srclang="en" label="English" src="${esc(v.captions)}" />
  </video>
  <h2>${esc(v.title)}</h2>
  <p>${esc(v.text)} <span class="muted">${esc(v.length)}</span></p>
</section>` : '');
