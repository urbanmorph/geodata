// The form of a map that may already have points.

import type { Env } from '../types';
import { json, readJson, TooLarge } from './http';
import { adminMap } from './auth';
import * as db from './db';
import { validateFormEdit, schemaFits } from '../../src/schema/validate-collection';
import { withAttempt, type Attempt, type Defer } from './handler-kit';
import { settingsRev, staleSettings, SETTINGS_CHANGED } from './collections';

// ---- PATCH /collections/:id/fields ------------------------------------------
// Admin "Edit form": change the form of a map that may already have points.
// Refused (with how many points and why) when a saved point would no longer be
// valid; fields are hidden, never removed, so no collected data is lost.

export async function editForm(env: Env, req: Request, id: string, defer?: Defer): Promise<Response> {
  return withAttempt(defer, env, 'edit_form', id, { started: Date.now() },
    'Something went wrong on our side and the form was not changed. Please try again.',
    (a) => changeForm(env, req, id, a));
}

async function changeForm(env: Env, req: Request, id: string, { attemptId, log, refuse }: Attempt): Promise<Response> {
  const c = await adminMap(env, req, id, refuse);
  if (c instanceof Response) return c;
  const body = await readJson(req);
  if (body instanceof TooLarge) return refuse(413, 'body', body.error);
  if (!body) return refuse(400, 'body', 'invalid JSON body');

  const stale = await staleSettings(c, body.base_rev);
  if (stale) return refuse(stale.status, 'stale', stale.error);
  const doc = db.schemaOf(c);
  const points = (await db.recordAnswers(env.DB, id)).map((r) => r.properties);
  const v = validateFormEdit(doc.fields, body.fields, points, doc.geometry, doc.mode);
  if (!v.ok) return refuse(400, v.problems ? 'points' : 'form', v.error, v.problems ? { problems: v.problems } : {});
  const schemaDoc = JSON.stringify({ ...doc, fields: v.fields });
  if (!schemaFits(schemaDoc)) return refuse(400, 'form', 'the form is too large to store; shorten its option lists');
  // Written only over the form read above: a save landing meanwhile is not overwritten.
  if (!(await db.updateCollection(env.DB, id, c, {}, schemaDoc))) return refuse(409, 'stale', SETTINGS_CHANGED);
  log({ outcome: 'ok', detail: `${v.fields.length} fields, checked against ${points.length} points` });
  return json(200, { ok: true, fields: v.fields, settings_rev: await settingsRev({ ...c, schema_doc: schemaDoc }), attempt_id: attemptId });
}
