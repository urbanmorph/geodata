// POST /api/challenge: the forms that /challenge had until 29 December 2026. A page kept from before can still send
// one, so it is told where to go. Nothing is read or kept.
import type { Env } from './_middleware';
import { json } from '../lib/http';

export const onRequestPost: PagesFunction<Env> = async () => json(410, {
  error: 'This form is closed, and nothing was sent. To ask for a map, use bharatlas.com/take-part. For the challenge, reload this page.',
});
