// Single bridge to the web libs collect reuses unchanged (submission saving,
// Turnstile, ids, IP hashing). Keeping the deep relative paths in one place means
// the route/handler files import at a stable, shallow depth.

import type { Env } from '../types';
import { ipHashFor, ipSalt } from '../../../web/functions/lib/submit-helpers';

export { nanoid, secretName, sha256Hex } from '../../../web/functions/lib/submit-helpers';
export { verifyTurnstile } from '../../../web/functions/lib/turnstile';
export { persistSubmission } from '../../../web/functions/lib/persist-submission';
export { tokenInsert } from '../../../web/functions/lib/submissions';

/** The caller's IP, hashed with the IP_SALT secret. Unset, web's ipSalt() falls
 *  back to collect's own public value (distinct from web's, so collect's
 *  rate-limit rows never collide with submit's) and says so in the Worker log. */
export const collectIpHash = (req: Request, env: Env): Promise<string> => ipHashFor(req, ipSalt(env.IP_SALT, 'collect-v1'));
