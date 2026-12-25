// The three forms on /challenge: what they ask and what each answer must be. The page (web/src/challenge.ts,
// web/scripts/challenge-page.mjs) and the server (web/functions/api/challenge.ts) both read this one list, so a
// form never lets through what the server refuses.

export const TEAMS = ['bharatlas', 'CoRE Stack'] as const;

/** What a CSO may need: the choice, the team that reads it first (null: both), and what to ask next. */
export const NEEDS: readonly (readonly [string, string | null, string])[] = [
  ['I need a map or a list of something', TEAMS[0], 'What should the map or list show? What will you use it for?'],
  ['I have a list, and I want to see it on a map', TEAMS[0], 'What is in your list? What do you want to see on the map?'],
  ['I want to know what is at a place: soil, water, forest', TEAMS[0], 'What do you want to know about the place, and why?'],
  ['I want to see how a place has changed over the years', TEAMS[1], 'What do you think has changed? When did you first notice it?'],
  ['I want to know if our work made a difference', TEAMS[1], 'What work did you do, and in which year? What change did you hope to see?'],
  ['I want to decide where to work next', TEAMS[1], 'What work do you plan to do? How do you choose places now?'],
  ['I need help with a report, a plan or a proposal', TEAMS[1], 'Who will read it? What do they need to decide?'],
  ['None of these. I will describe it.', null, 'What is the problem? Who does it affect? What would you like to know or do?'],
];
export const NOTHING_YET = 'Nothing yet';
export const HAVES = ['A list of places, such as ponds, wells or villages', 'A survey or records', 'Photos, or stories from the community',
  'A map, on paper or on a computer', 'Reports from earlier work', NOTHING_YET];
export const STATES = ['Andaman and Nicobar Islands', 'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chandigarh', 'Chhattisgarh',
  'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Goa', 'Gujarat', 'Haryana', 'Himachal Pradesh', 'Jammu and Kashmir', 'Jharkhand', 'Karnataka',
  'Kerala', 'Ladakh', 'Lakshadweep', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram', 'Nagaland', 'Odisha', 'Puducherry', 'Punjab',
  'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura', 'Uttar Pradesh', 'Uttarakhand', 'West Bengal', 'More than one state'];

/** What a solution can be. The first kind goes to bharatlas, the rest to CoRE Stack. */
export const MADE = ['A new map, or a list of places', 'A dashboard', 'A report or a plan', 'A data story', 'Code, or a method others can use'];
/** What a person agrees to when they send a solution. Change AGREED_TEXT when these words change: it is saved with each one. */
export const AGREED_TEXT = '2026-12-25';
export const AGREE: readonly (readonly [string, string])[] = [
  ['open', 'My work has an open licence: CC BY 4.0, MIT for code, or the licence my sources need. Anyone can use it, change it and share it, also for paid work, if they give my name.'],
  ['give', 'bharatlas and CoRE Stack may publish my work on their sites, keep a copy, and improve it. I still own it.'],
  ['right', 'I made this, or I have the right to share it. I have named every source and its licence, and used no non-commercial data.'],
  ['safe', 'It has no names, phone numbers or homes of people in the community.'],
];

const LIMITS: Record<string, number> = { need: 2, tell: 3000, place: 300, state: 60, name: 120, org: 150, contact: 150, problem: 40, title: 120, made: 60,
  link: 500, answer: 1000, for: 1000, data: 500, how: 3000, asked: 5000, care: 1000, about: 20, client_key: 64 };
const LISTS = ['have', 'used'];
const TICKS = ['ok', 'list', ...AGREE.map(([k]) => k)];

export type Kind = 'problem' | 'solution' | 'note';
export type Answers = Record<string, string | string[] | boolean>;
export type Checked = { ok: true; kind: Kind; value: Answers } | { ok: false; field: string; error: string };

const EMAIL = /^[^\s@,]+@[^\s@,]+\.[^\s@,]+$/;
/** A phone number with its code: 10 to 15 digits, in any script, written with spaces, dots, dashes or brackets. */
const isPhone = (s: string) => /^[+(\p{Nd}][\p{Nd}\s().-]*$/u.test(s) && /^\d{10,15}$/.test(s.replace(/\p{Nd}/gu, '0').replace(/\D/g, ''));
/** An email or a phone number, or a few of them with a comma or a slash between. */
const canReach = (s: string) => s.split(/[,;/]/).some((x) => EMAIL.test(x.trim()) || isPhone(x.trim()));
const isLink = (s: string) => { try { return /^https?:$/.test(new URL(s).protocol) && new URL(s).hostname.includes('.'); } catch { return false; } };
const isId = (s: string) => /^[a-z0-9-]{1,40}$/.test(s);

/** One rule: the field, whether its answer is wrong, and what to tell the person. In the order the form asks. */
type Rule = [field: string, wrong: (v: Answers) => boolean, message: string];
const none = (f: string) => (v: Answers) => !v[f];
const CONTACT_NAME: Rule = ['name', none('name'), 'Please write your name.'];
const EMAIL_RULE: Rule = ['contact', (v) => !EMAIL.test(v.contact as string), 'Please write your email, so that we can reply.'];

const RULES: Record<Kind, { fields: string[]; rules: Rule[] }> = {
  problem: {
    fields: ['need', 'tell', 'place', 'state', 'have', 'name', 'org', 'contact', 'ok', 'list'],
    rules: [
      ['need', (v) => !/^\d$/.test(v.need as string) || !NEEDS[Number(v.need)], 'Please choose one. If nothing fits, choose the last one.'],
      ['tell', (v) => !NEEDS[Number(v.need)][1] && !v.tell, 'Please describe the problem in a few words.'],
      ['place', (v) => !v.place && !v.state, 'Please write a place, or choose a state.'],
      ['state', (v) => !!v.state && !STATES.includes(v.state as string), 'Please choose a state from the list.'],
      ['have', (v) => !(v.have as string[]).length || !(v.have as string[]).every((h) => HAVES.includes(h)), 'Please choose at least one. If you have nothing, choose “Nothing yet”.'],
      CONTACT_NAME,
      ['contact', (v) => !canReach(v.contact as string), 'Please write an email, or a phone number with all its digits, so that we can reply.'],
      ['ok', none('ok'), 'Please tick this box, so that we can contact you.'],
      ['list', none('list'), 'Please tick this box, so that we can put your problem on the list.'],
    ],
  },
  solution: {
    fields: ['problem', 'title', 'made', 'link', 'answer', 'for', 'data', 'used', 'how', 'asked', 'care', 'name', 'contact', ...AGREE.map(([k]) => k)],
    rules: [
      ['problem', (v) => !isId(v.problem as string), 'Please choose a problem from the list.'],
      ['title', none('title'), 'Please give it a name.'],
      ['made', (v) => !MADE.includes(v.made as string), 'Please choose what you made.'],
      ['link', (v) => !isLink(v.link as string), 'Please add a link that starts with https://'],
      ['answer', none('answer'), 'Please write the answer in a few sentences.'],
      ['for', none('for'), 'Please write who it is for.'],
      ['data', (v) => !isLink(v.data as string), 'Please add a link to the data, or to a sample. It starts with https://'],
      ['used', (v) => !(v.used as string[]).length || !(v.used as string[]).every((u) => (TEAMS as readonly string[]).includes(u)), 'Please choose bharatlas, CoRE Stack, or both.'],
      ['how', none('how'), 'Please tell us how you used it.'],
      CONTACT_NAME,
      EMAIL_RULE,
      ...AGREE.map(([k]): Rule => [k, none(k), 'Please read and tick all four boxes.']),
    ],
  },
  // A question about a problem on the list, or "I am working on this".
  note: {
    fields: ['problem', 'about', 'tell', 'name', 'contact', 'ok'],
    rules: [
      ['problem', (v) => !isId(v.problem as string) || v.problem === 'own', 'Please open the problem from the list again.'],
      ['about', (v) => !['working', 'question'].includes(v.about as string), 'Please choose one.'],
      ['tell', (v) => v.about === 'question' && !v.tell, 'Please write your question.'],
      CONTACT_NAME,
      EMAIL_RULE,
      ['ok', none('ok'), 'Please tick this box, so that we can contact you.'],
    ],
  },
};

const text = (x: unknown) => (typeof x === 'string' ? x.trim() : '');
const read = (body: Record<string, unknown>, f: string): Answers[string] =>
  TICKS.includes(f) ? body[f] === true
    : LISTS.includes(f) ? [...new Set((Array.isArray(body[f]) ? body[f] as unknown[] : []).map(text))].slice(0, 20)
      : text(body[f]);

/** The answers, trimmed, or the first one that is wrong and what to say about it. */
export function check(body: Record<string, unknown>): Checked {
  const kind = body.kind as Kind;
  if (typeof kind !== 'string' || !Object.hasOwn(RULES, kind)) return { ok: false, field: 'kind', error: 'Please open the form again.' };
  const { fields, rules } = RULES[kind];
  const value: Answers = Object.fromEntries(fields.map((f) => [f, read(body, f)]));
  const wrong = rules.find(([, bad]) => bad(value));
  if (wrong) return { ok: false, field: wrong[0], error: wrong[2] };
  const long = fields.find((f) => typeof value[f] === 'string' && (value[f] as string).length > LIMITS[f]);
  if (long) return { ok: false, field: long, error: `Please make this shorter. It can have ${LIMITS[long].toLocaleString('en-IN')} letters.` };
  if (!/^[A-Za-z0-9-]{16,64}$/.test(text(body.client_key))) return { ok: false, field: 'client_key', error: 'Please open the form again.' };
  return { ok: true, kind, value };
}
