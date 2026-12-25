// The owner's Share tab: the admin, collect and view links, named links, and
// replacing the admin link.
import { apiJson } from '../api';
import { escapeHtml, plural } from '../util';
import { toast } from '../toast';
import { confirmTwice, busy } from '../buttons';
import { rememberMap, myMaps, replaceAdminLink, startAdminReplace, endAdminReplace } from '../maps-store';
import { linksMailtoHref, shareTabLinks, heldToken, type MapLinks, type LinkInfo } from '../share';
import { shareItemHtml, wireShareItems } from '../share-ui';
import { pendingHint } from './review';
import { S } from '../app-state';

// Share: each link is a collapsible row — tap it to reveal Copy / Share / QR.
// The admin link is this device's URL; collect and view links are minted lazily
// the first time their row is opened (so there's no confusing "+ create" button —
// the link already exists conceptually, opening the row just reveals it).
type LinkRow = { role: string; perm?: 'edit' | 'view'; icon: string; title: string; hint: string; note?: string };
// Links minted this session, so re-opening a link row returns the same one.
const minted: { edit?: string; view?: string } = {};

const LINK_ROWS: LinkRow[] = [
  { role: 'admin', icon: '🔑', title: 'Admin link', hint: 'this device, keep secret', note: 'Use this to open the map on your other device. Keep it private.' },
  { role: 'collect', perm: 'edit', icon: '🔗', title: 'Collect link', hint: 'lets people add points' },
  { role: 'view', perm: 'view', icon: '👁', title: 'View-only link', hint: 'read only' },
];

export function renderShareTab(body: HTMLElement): void {
  const title = S.meta.name || 'bharatlas collect map';
  let adminLink = location.href;
  body.innerHTML = `
    ${pendingHint()}
    <p class="hint">Tap a link to open its copy options. No accounts, so the link is the key: whoever holds it can use it at that level.</p>
    ${LINK_ROWS.map((r) => `<div class="linkrow" data-role="${r.role}">
      <button type="button" class="linkrow__head" aria-expanded="false">
        <span class="linkrow__title">${r.icon} ${escapeHtml(r.title)} <span class="hint">${escapeHtml(r.hint)}</span></span>
        <span class="linkrow__chev" aria-hidden="true">▾</span>
      </button>
      <div class="linkrow__body" hidden></div>
    </div>`).join('')}
    <a class="btn wide" id="email-links" style="margin-top:12px">✉ Email these links to me</a>
    <button type="button" class="linklike" id="replace-admin">Replace admin link</button>
    <div id="ra-new"></div>
    <strong style="display:block;margin-top:18px">Collect and view links</strong>
    <p class="hint">Give a team or a person their own link. You'll see which points came through it, and can turn it off without changing anyone else's link.</p>
    <div class="row">
      <input id="nl-label" maxlength="60" placeholder="e.g. Ward 12 team" aria-label="Name for the new link" style="flex:1" />
      <button type="button" id="nl-make">Create</button>
    </div>
    <div id="nl-new"></div>
    <div id="nl-list"><p class="hint">Loading links…</p></div>`;

  const emailA = document.getElementById('email-links') as HTMLAnchorElement;
  const refreshEmail = (): void => { emailA.href = linksMailtoHref({ admin: adminLink, ...minted } as MapLinks, S.meta.name); };
  refreshEmail();

  // The URL for a row — admin is this page. Collect/view reuse the link this
  // device saved for the map while it is still on (else mint one and save it),
  // then cache for the session.
  const linkFor = async (r: LinkRow): Promise<string | null> => {
    if (r.role === 'admin') return adminLink;
    const perm = r.perm!;
    if (minted[perm]) return minted[perm]!;
    try {
      const reuse = heldToken(myMaps().find((m) => m.id === S.ctx.id)?.links[perm], perm);
      const res = await apiJson<{ link: string }>(`/collections/${S.ctx.id}/tokens`, S.ctx.token, { method: 'POST', body: JSON.stringify({ permission: perm, reuse }) });
      minted[perm] = res.link;
      rememberMap(S.ctx.id, S.meta.name, perm === 'edit' ? 'collect' : 'view', res.link);
      refreshEmail();
      return res.link;
    } catch (e) { toast((e as Error).message, 'error'); return null; }
  };

  void wireNamedLinks(body, title);

  // Replace the admin link (it leaked, or a device that had it is lost): two
  // taps, then the new link is shown once and this page carries on with it.
  const replaceBtn = body.querySelector<HTMLButtonElement>('#replace-admin')!;
  let newToken = ''; // the same one for a try after a lost reply, also where storage is blocked
  confirmTwice(replaceBtn, 'Tap again to replace. The current admin link stops working everywhere.', async (rearm) => {
    replaceBtn.disabled = true;
    try {
      newToken ||= startAdminReplace(S.ctx.id, S.ctx.token);
      const res = await apiJson<{ link: string; token: string }>(`/collections/${S.ctx.id}/admin-link`, S.ctx.token, { method: 'POST', body: JSON.stringify({ new_token: newToken }) });
      replaceAdminLink(S.ctx.id, S.meta.name, adminLink, res.link); // syncs to the other devices when sync is on
      endAdminReplace(S.ctx.id);
      S.ctx.token = res.token;
      history.replaceState(null, '', res.link);
      adminLink = res.link;
      refreshEmail();
      const adminBody = body.querySelector<HTMLElement>('.linkrow[data-role="admin"] .linkrow__body')!;
      delete adminBody.dataset.filled; // the row shows the new link next time it opens
      adminBody.setAttribute('hidden', '');
      adminBody.previousElementSibling?.setAttribute('aria-expanded', 'false');
      const out = body.querySelector<HTMLElement>('#ra-new')!;
      out.innerHTML = shareItemHtml('admin-new', '🔑 New admin link', res.link,
        'Save it now. The old admin link no longer works, on any device or tool that had it.');
      wireShareItems(out, title);
      replaceBtn.hidden = true;
    } catch (e) {
      toast((e as Error).message, 'error');
      rearm();
      replaceBtn.textContent = 'Replace admin link';
      replaceBtn.disabled = false;
    }
  });

  let busy = false; // a mint is in flight — block other taps (else double-mint / two rows open)
  LINK_ROWS.forEach((r) => {
    const row = body.querySelector<HTMLElement>(`.linkrow[data-role="${r.role}"]`)!;
    const head = row.querySelector<HTMLButtonElement>('.linkrow__head')!;
    const bodyEl = row.querySelector<HTMLElement>('.linkrow__body')!;
    head.onclick = async () => {
      if (busy) return;
      const wasOpen = !bodyEl.hasAttribute('hidden');
      // accordion: only one row open at a time — collapse them all first
      body.querySelectorAll('.linkrow__body').forEach((b) => b.setAttribute('hidden', ''));
      body.querySelectorAll('.linkrow__head').forEach((h) => h.setAttribute('aria-expanded', 'false'));
      if (wasOpen) return; // toggling the open row closed
      if (!bodyEl.dataset.filled) {
        busy = true;
        head.setAttribute('aria-busy', 'true');
        const url = await linkFor(r);
        head.removeAttribute('aria-busy');
        busy = false;
        if (!url) return;
        bodyEl.innerHTML = shareItemHtml(r.role, '', url, r.note); // no label — the row header is the label
        wireShareItems(bodyEl, title);
        bodyEl.dataset.filled = '1';
      }
      bodyEl.removeAttribute('hidden');
      head.setAttribute('aria-expanded', 'true');
    };
  });
}

// Named links: mint a labelled collect link, list every collect/view link
// (named, or plainly numbered when unnamed) with how many points each added,
// and turn one off (two taps). The token is shown once, at creation; the list
// only ever has names and counts.
async function wireNamedLinks(body: HTMLElement, title: string): Promise<void> {
  const list = body.querySelector<HTMLElement>('#nl-list')!;
  const render = async (): Promise<void> => {
    try {
      const { links } = await apiJson<{ links: LinkInfo[] }>(`/collections/${S.ctx.id}/tokens`, S.ctx.token);
      list.innerHTML = shareTabLinks(links).map((l) => `<div class="link-box${l.active ? '' : ' link-box--off'}">
          <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(l.name)}
            <span class="hint">· ${l.permission === 'view' ? 'view only' : plural(l.records, 'point')}${l.active ? '' : ' · turned off'}</span></span>
          ${l.active ? `<button type="button" data-revoke="${escapeHtml(l.id)}">Turn off</button>` : ''}
        </div>`).join('');
      list.querySelectorAll<HTMLButtonElement>('button[data-revoke]').forEach((b) => confirmTwice(b, 'Tap again to turn off', () => busy(b, async () => {
        await apiJson(`/collections/${S.ctx.id}/tokens/${b.dataset.revoke}`, S.ctx.token, { method: 'DELETE' });
        await render();
      })));
    } catch (e) {
      list.innerHTML = `<p class="warn">${escapeHtml((e as Error).message)}</p>`;
    }
  };

  const input = body.querySelector<HTMLInputElement>('#nl-label')!;
  const make = body.querySelector<HTMLButtonElement>('#nl-make')!;
  make.onclick = async () => {
    const label = input.value.trim();
    if (!label) { input.focus(); return; }
    await busy(make, async () => {
      const res = await apiJson<{ link: string; label: string }>(`/collections/${S.ctx.id}/tokens`, S.ctx.token, {
        method: 'POST', body: JSON.stringify({ permission: 'edit', label }),
      });
      const fresh = body.querySelector<HTMLElement>('#nl-new')!;
      fresh.innerHTML = shareItemHtml('named', `🔗 ${res.label}`, res.link, 'Shown once. Copy or share it now; the list below only keeps its name.');
      wireShareItems(fresh, title);
      input.value = '';
      await render();
    }, true);
  };
  await render();
}
