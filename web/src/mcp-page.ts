// /mcp: the "Copy" button beside the server URL. clipboard.writeText must start inside the
// tap handler, synchronously (iOS WebKit drops it behind an await or a dynamic import);
// awaiting the promise it returns afterwards is fine.

/** Wire every <button data-copy="text"> under root: copy the text, then say so on the button for a moment. */
export function wireCopyButtons(root: ParentNode): void {
  for (const btn of root.querySelectorAll<HTMLButtonElement>('button[data-copy]')) {
    const label = btn.textContent;
    btn.addEventListener('click', () => {
      const text = btn.dataset.copy ?? '';
      const done = (msg: string) => {
        btn.textContent = msg;
        setTimeout(() => { btn.textContent = label; }, 1600);
      };
      let pending: Promise<void>;
      try { pending = navigator.clipboard.writeText(text); }
      catch { pending = Promise.reject(); }
      pending.then(() => done('Copied'), () => done('Select and copy'));
    });
  }
}

/** Open the collapsed <details> that holds the element a link points at (/mcp#collect), and bring it into view. */
export function openForHash(doc: Document, hash: string): void {
  const id = decodeURIComponent(hash.replace(/^#/, ''));
  const target = id ? doc.getElementById(id) : null;
  const details = target?.closest('details');
  if (!target || !details) return;
  details.open = true;
  target.scrollIntoView();
}

if (typeof document !== 'undefined') {
  wireCopyButtons(document);
  openForHash(document, location.hash);
  addEventListener('hashchange', () => openForHash(document, location.hash));
}
