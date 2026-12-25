// Notes from a point's photo, written by a model on Cloudflare Workers AI after
// the photo reaches the server (never while the collector waits). The model
// suggests a one-line description, a few tags, and answers to the map's choice
// and short-text questions (never numbers). Its notes are kept in records.ai,
// apart from the point's answers, until a person accepts or discards them.
//
// The model is set in one place (AI_MODEL, or the env override) and recorded
// with every note, so moving to a newer model is a one-line change.
import type { Env } from '../types';
import { bad, json, readJson, TooLarge } from './http';
import { adminMap } from './auth';
import * as db from './db';
import { photoIdsIn, firstPhotoBytes } from './photos';
import { modeOf, usesAi, aiFillable } from '../../src/schema/modes';
import { validateRecordProperties, type Field } from '../../src/schema/validate-record';
import { keepHidden, visibleFields } from '../../src/schema/hidden';
import { changedSinceOpened, revOf } from './records';
import { loggedWrite, WRITE_FAILED, type AttemptNote, type Defer } from './handler-kit';

export const AI_MODEL = '@cf/google/gemma-4-26b-a4b-it';
const DEFAULT_DAILY_PHOTOS = 600; // ~5 neurons a photo (measured Oct 2026): well inside the free 10,000 a day
const DEFAULT_DAILY_PER_MAP = 200; // so one busy map (or one link holder) can't use up everyone's
const STALE_RUN_MS = 5 * 60_000;   // a run this old never finished (the worker stopped): try again
const MAX_TRIES = 3;
const MAX_DESCRIPTION = 300;
const MAX_TAGS = 6;

export interface AiNotes {
  status: 'queued' | 'running' | 'waiting' | 'done' | 'failed';
  since?: string; // when a run started (status running)
  reason?: 'daily' | 'unavailable';
  model?: string;
  at?: string;
  description?: string;
  tags?: string[];
  answers?: Record<string, unknown>;
  tries?: number;
  error?: string;
  review?: 'accepted' | 'discarded';
  reviewed_at?: string;
}

const modelOf = (env: Env) => env.AI_MODEL || AI_MODEL;
const today = () => new Date().toISOString().slice(0, 10);

// ---- what the model is asked ------------------------------------------------------

export function aiQuestions(fields: Field[]): Field[] {
  return fields.filter(aiFillable);
}

export function aiPrompt(fields: Field[], map: { name: string; purpose: string }): string {
  const qs = aiQuestions(fields).map((f) => {
    const kind = f.type === 'select' ? `pick one of: ${f.options!.map((o) => JSON.stringify(o)).join(', ')}`
      : f.type === 'multiselect' ? `pick any of: ${f.options!.map((o) => JSON.stringify(o)).join(', ')}`
      : 'a few words';
    return `- "${f.key}": ${f.label}${f.hint ? ` (${f.hint})` : ''}; ${kind}`;
  });
  return [
    `This photo was taken for a community map: "${map.name}". What the map is for: ${map.purpose}`,
    'Describe what the photo shows in one plain sentence (at most 25 words), and give up to 5 short lowercase tags.',
    qs.length ? `Answer these questions from what is visible. Leave out any you can't tell from the photo:\n${qs.join('\n')}` : '',
    'Reply as JSON: {"description": "...", "tags": ["..."], "answers": {"question key": answer}}.',
  ].filter(Boolean).join('\n\n');
}

function aiSchema(fields: Field[]): Record<string, unknown> {
  const answers: Record<string, unknown> = {};
  for (const f of aiQuestions(fields)) {
    answers[f.key] = f.type === 'select' ? { type: 'string', enum: f.options }
      : f.type === 'multiselect' ? { type: 'array', items: { type: 'string', enum: f.options } }
      : { type: 'string' };
  }
  return {
    type: 'object',
    properties: {
      description: { type: 'string' },
      tags: { type: 'array', items: { type: 'string' } },
      answers: { type: 'object', properties: answers },
    },
    required: ['description'],
  };
}

// ---- what the model said, kept only where it fits ------------------------------------

/** The model's answers, only for questions it may answer and only allowed values. */
export function cleanAnswers(fields: Field[], raw: unknown): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (!raw || typeof raw !== 'object') return out;
  const src = raw as Record<string, unknown>;
  for (const f of aiQuestions(fields)) {
    const v = src[f.key];
    if (f.type === 'select' && typeof v === 'string' && f.options!.includes(v)) out[f.key] = v;
    else if (f.type === 'multiselect' && Array.isArray(v)) {
      const picked = [...new Set(v.filter((x): x is string => typeof x === 'string' && f.options!.includes(x)))];
      if (picked.length) out[f.key] = picked;
    } else if (f.type === 'text' && typeof v === 'string' && v.trim()) out[f.key] = v.trim().slice(0, Math.min(f.maxLength ?? 200, 200));
  }
  return out;
}

const cleanText = (v: unknown): string => (typeof v === 'string' ? v.trim().replace(/\s+/g, ' ').slice(0, MAX_DESCRIPTION) : '');
const cleanTags = (v: unknown): string[] => (Array.isArray(v)
  ? [...new Set(v.filter((t): t is string => typeof t === 'string').map((t) => t.trim().toLowerCase().slice(0, 40)).filter(Boolean))].slice(0, MAX_TAGS)
  : []);

/** The reply text (or object) → notes. Tolerates a ```json fence around it. */
export function parseReply(reply: unknown, fields: Field[]): Pick<AiNotes, 'description' | 'tags' | 'answers'> {
  let obj: unknown = reply;
  if (typeof reply === 'string') {
    const text = reply.trim().replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
    try { obj = JSON.parse(text); } catch { obj = { description: text }; }
  }
  const o = (obj && typeof obj === 'object' ? obj : {}) as Record<string, unknown>;
  return { description: cleanText(o.description), tags: cleanTags(o.tags), answers: cleanAnswers(fields, o.answers) };
}

function replyContent(out: unknown): unknown {
  const o = out as { choices?: Array<{ message?: { content?: unknown } }>; response?: unknown };
  return o?.choices?.[0]?.message?.content ?? o?.response ?? '';
}

function base64(bytes: Uint8Array): string {
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

// ---- running it ------------------------------------------------------------------------

const limitOf = (v: string | undefined, dflt: number): number => (v !== undefined && v.trim() !== '' && Number(v) >= 0 ? Number(v) : dflt);

async function bumpUsage(env: Env, key: string, limit: number): Promise<boolean> {
  if (limit <= 0) return false;
  const r = await env.DB.prepare(
    `INSERT INTO collect_ai_usage (day, calls) VALUES (?, 1)
     ON CONFLICT(day) DO UPDATE SET calls = calls + 1 WHERE calls < ?`,
  ).bind(key, limit).run();
  return (r.meta?.changes ?? 0) > 0;
}

/** Take one photo from today's allowance (the map's share, then the whole); false when used up. */
async function takeSlot(env: Env, collectionId: string): Promise<boolean> {
  return (await bumpUsage(env, `${today()}:${collectionId}`, limitOf(env.AI_DAILY_PER_MAP, DEFAULT_DAILY_PER_MAP)))
    && bumpUsage(env, today(), limitOf(env.AI_DAILY_PHOTOS, DEFAULT_DAILY_PHOTOS));
}

/** Mark a point's notes as being written, unless another run already is (one model
 *  call per point) or the point was edited since it was read (`rev`). The run's start time (its name in saveRun), or null. */
async function claimRun(env: Env, recordId: string, rev: number): Promise<string | null> {
  const since = new Date().toISOString();
  const r = await env.DB.prepare(
    `UPDATE records SET ai = json_set(COALESCE(ai, '{}'), '$.status', 'running', '$.since', ?)
      WHERE id = ? AND rev = ? AND (ai IS NULL OR json_extract(ai, '$.status') IN ('queued', 'waiting', 'failed')
        OR (json_extract(ai, '$.status') = 'running' AND json_extract(ai, '$.since') < ?))`,
  ).bind(since, recordId, rev, new Date(Date.now() - STALE_RUN_MS).toISOString()).run();
  return (r.meta?.changes ?? 0) > 0 ? since : null;
}

/** What a run ends with, kept only while the point still waits for that run: a
 *  photo replaced meanwhile started its notes again. */
const saveRun = (env: Env, id: string, since: string, notes: AiNotes) =>
  env.DB.prepare("UPDATE records SET ai = ? WHERE id = ? AND json_extract(ai, '$.status') = 'running' AND json_extract(ai, '$.since') = ?")
    .bind(JSON.stringify(notes), id, since).run();

/** Ask the model about one point's first photo, and keep what it says. */
export async function runAi(env: Env, recordId: string): Promise<void> {
  const r = await db.getRecord(env.DB, recordId);
  if (!r) return;
  const c = await db.getCollection(env.DB, r.collection_id);
  if (!c) return;
  const schema = db.schemaOf(c);
  if (!usesAi(modeOf(schema))) return;
  const props = JSON.parse(r.properties) as Record<string, unknown>;
  const prev = (r.ai ? JSON.parse(r.ai) : {}) as AiNotes;
  if (prev.status === 'done' || prev.review) return;
  // Accepted notes are public, so never about a photo in a hidden field. With no
  // other photo there is nothing to ask: off the list, or it would be tried for ever.
  const ids = photoIdsIn(visibleFields(schema.fields), props);
  if (!ids.length) return void (r.ai && await db.updateRecord(env.DB, recordId, { ai: null }, r.rev));
  const since = await claimRun(env, recordId, r.rev);
  if (!since) return;

  if (!env.AI) return void (await saveRun(env, recordId, since, { status: 'waiting', reason: 'unavailable', tries: prev.tries }));
  if (!(await takeSlot(env, r.collection_id))) return void (await saveRun(env, recordId, since, { status: 'waiting', reason: 'daily', tries: prev.tries }));
  try {
    const bytes = await firstPhotoBytes(env, recordId, ids[0]);
    if (!bytes) throw new Error('photo not found');
    const model = modelOf(env);
    const out = await env.AI.run(model as Parameters<Ai['run']>[0], {
      messages: [
        { role: 'system', content: 'You describe photos taken for community maps in India. Say only what is visible. Never guess about people.' },
        { role: 'user', content: [
          { type: 'text', text: aiPrompt(schema.fields, c) },
          { type: 'image_url', image_url: { url: `data:image/jpeg;base64,${base64(bytes)}` } },
        ] },
      ],
      response_format: { type: 'json_schema', json_schema: { name: 'photo_notes', schema: aiSchema(schema.fields) } },
      max_tokens: 400,
      // Gemma 4 reasons before answering by default, which used up every reply
      // token and left no answer (and costs ~3x). A description needs none.
      chat_template_kwargs: { enable_thinking: false },
    } as never);
    const content = replyContent(out);
    // No reply text (an error object, a refusal): retry later, never "notes" with nothing in them.
    if (typeof content !== 'object' && !String(content).trim()) throw new Error(`no reply from the model: ${JSON.stringify(out).slice(0, 150)}`);
    const notes = parseReply(content, schema.fields);
    if (!notes.description && !Object.keys(notes.answers ?? {}).length) throw new Error('the model said nothing about the photo');
    await saveRun(env, recordId, since, { status: 'done', model, at: new Date().toISOString(), ...notes });
  } catch (e) {
    await saveRun(env, recordId, since, { status: 'failed', tries: (prev.tries ?? 0) + 1, error: String((e as Error).message || e).slice(0, 200) });
  }
}

/** Points whose notes are still to come (queued, waiting for the allowance, or
 *  failed fewer than MAX_TRIES times): a few at a time, oldest first. */
export async function drainAi(env: Env, collectionId: string, max = 3): Promise<void> {
  const { results } = await env.DB.prepare(
    `SELECT id FROM records WHERE collection_id = ? AND ai IS NOT NULL
       AND (json_extract(ai, '$.status') IN ('queued', 'waiting')
            OR (json_extract(ai, '$.status') = 'failed' AND COALESCE(json_extract(ai, '$.tries'), 0) < ?)
            OR (json_extract(ai, '$.status') = 'running' AND json_extract(ai, '$.since') < ?))
     ORDER BY created_at LIMIT ?`,
  ).bind(collectionId, MAX_TRIES, new Date(Date.now() - STALE_RUN_MS).toISOString(), max).all<{ id: string }>();
  for (const { id } of results) await runAi(env, id);
}

/** What others may see of a point's notes: only accepted ones. */
export function publicNotes(raw: string | null): { description: string; tags: string[]; model: string } | null {
  const n = raw ? (JSON.parse(raw) as AiNotes) : null;
  if (!n || n.review !== 'accepted') return null;
  return { description: n.description ?? '', tags: n.tags ?? [], model: n.model ?? '' };
}

// ---- POST /records/:id/ai — a person accepts or discards the notes ----------------------

export function reviewAi(env: Env, req: Request, recordId: string, defer?: Defer): Promise<Response> {
  return loggedWrite(defer, env, 'review_ai', null, WRITE_FAILED, (note) => reviewNotes(env, req, recordId, note));
}

async function reviewNotes(env: Env, req: Request, recordId: string, note: AttemptNote): Promise<Response> {
  note({ detail: `record ${recordId}` });
  const r = await db.getRecord(env.DB, recordId);
  if (!r) return bad(404, 'not found');
  note({ collection_id: r.collection_id });
  const c = await adminMap(env, req, r.collection_id);
  if (c instanceof Response) return c;
  const body = await readJson(req);
  if (body instanceof TooLarge) return bad(413, body.error);
  if (!body) return bad(400, 'invalid JSON body');
  const notes = (r.ai ? JSON.parse(r.ai) : null) as AiNotes | null;
  if (!notes || notes.status !== 'done') return bad(409, 'no notes from the photo yet');
  const reviewed_at = new Date().toISOString();

  if (body.action === 'discard') {
    // Only the notes that were read: a photo replaced meanwhile started new ones.
    const w = await env.DB.prepare('UPDATE records SET ai = ? WHERE id = ? AND ai = ?')
      .bind(JSON.stringify({ ...notes, review: 'discarded', reviewed_at }), recordId, r.ai).run();
    if (!w.meta?.changes) return changedSinceOpened(env, req, recordId);
    return json(200, { id: recordId, review: 'discarded' });
  }
  if (body.action !== 'accept') return bad(400, 'action must be accept or discard');
  // The version the owner looked at (optional, as for moderate): accepting fills
  // blanks in the point's answers, so it must not land on an edit nobody saw.
  const rev = revOf(body.rev);
  if (rev === null) return bad(400, 'rev must be a whole number (the _rev the point was shown with)');
  if (rev !== undefined && rev !== r.rev) return changedSinceOpened(env, req, recordId);

  const schema = db.schemaOf(c);
  const props = JSON.parse(r.properties) as Record<string, unknown>;
  const answers = body.answers !== undefined ? cleanAnswers(schema.fields, body.answers) : notes.answers ?? {};
  const blank = (v: unknown) => v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length);
  // The collector's answers are never changed: the notes only fill blanks.
  const merged = { ...props };
  for (const [k, v] of Object.entries(answers)) if (blank(merged[k])) merged[k] = v;
  const approve = body.approve === true;
  const valid = validateRecordProperties(schema.fields, merged, { photosOnly: !approve && modeOf(schema) === 'photos_ai' });
  if (!valid.ok) return bad(400, approve ? `${valid.error} before approving` : valid.error);

  const accepted: AiNotes = {
    ...notes, review: 'accepted', reviewed_at,
    description: body.description !== undefined ? cleanText(body.description) : notes.description,
    tags: body.tags !== undefined ? cleanTags(body.tags) : notes.tags,
    answers,
  };
  // The answers and the notes in one write, so an edit can't land between them.
  const write = {
    properties: JSON.stringify(keepHidden(props, valid.properties, schema.fields)), ai: JSON.stringify(accepted),
    ...(approve ? { status: 'published' } : {}),
  };
  if (!(await db.updateRecord(env.DB, recordId, write, r.rev))) return changedSinceOpened(env, req, recordId);
  return json(200, { id: recordId, review: 'accepted', status: approve ? 'published' : r.status, rev: r.rev + 1, properties: valid.properties });
}
