// The "Useful" toggles on community layers (shared/useful.mjs usefulButtonHtml): the /c/<id> page and
// the cards on /layers. A same-origin classic script, so the strict CSP (script-src 'self', no
// 'unsafe-inline') allows it on the edge-rendered /c page too. A one-way vote: a tap marks it useful,
// another takes it back, through /api/c/<id>/rate. The count shows only once there is a vote.
//
// On /c/<id> (body data-submission-id) the live count and this person's vote load at once. On /layers
// nothing is asked until a tap: the first one learns the vote, then flips it.
(() => {
  const url = (id) => '/api/c/' + encodeURIComponent(id) + '/rate';

  for (const btn of document.querySelectorAll('button[data-vote-id]')) {
    const id = btn.dataset.voteId;
    const count = btn.querySelector('.useful-toggle__count');
    let myVote = null; // unknown until the server says

    const apply = (s) => {
      if (count) count.textContent = s.up > 0 ? String(s.up) : '';
      myVote = s.myVote === 1 ? 1 : 0;
      btn.setAttribute('aria-pressed', myVote === 1 ? 'true' : 'false');
    };
    const read = () => fetch(url(id)).then((r) => (r.ok ? r.json() : null)).then((s) => s && apply(s));

    if (document.body.dataset.submissionId === id) read().catch(() => {});

    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        if (myVote === null) await read();
        if (myVote !== null) {
          const r = await fetch(url(id), {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ vote: myVote === 1 ? 0 : 1 }),
          });
          if (r.ok) apply(await r.json());
        }
      } catch {}
      btn.disabled = false;
    });
  }
})();
