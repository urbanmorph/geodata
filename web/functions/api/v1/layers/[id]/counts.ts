// GET /api/v1/layers/{id}/counts: retired on 22 December 2026. /layers/{id}/query?group_by=col gives the same
// counts for every layer. The few callers left get a 410 that names the call to make instead.
import type { Env } from '../../../_middleware';
import { apiError } from '../../../../lib/http';

export const onRequestGet: PagesFunction<Env> = async ({ request, params }) => {
  const asked = new URL(request.url).searchParams;
  const [groupBy, col, val] = ['group_by', 'filter_col', 'filter_val'].map((k) => asked.get(k));
  const q = [
    groupBy ? `group_by=${encodeURIComponent(groupBy)}` : 'limit=1',
    ...(col && val ? [`where=${encodeURIComponent(`${col}=${val}`)}`] : []),
  ].join('&');
  const to = `/api/v1/layers/${encodeURIComponent(String(params.id))}/query?${q}`;
  return apiError(410, `This endpoint was retired on 22 December 2026. Use ${to} for the same counts.`,
    { link: `<${to}>; rel="successor-version"` });
};
