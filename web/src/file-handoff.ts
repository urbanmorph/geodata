// A file picked or dropped on a page that is not /preview (the home page, /take-part): stash it via the
// handoff (handoff.ts) and open /preview, which picks it up already loaded. One copy for every page: this
// hand-off once broke intermittently in real browsers while passing headless tests, so it is shared, not copied.
// `from` only names the page in the console breadcrumbs ('home' keeps the home page's lines as they were).
import { withCameFrom } from '../../shared/came-from';

export async function handOffFile(file: File, from = 'home'): Promise<void> {
  console.log(`[${from}] file:`, file.name, file.size, file.type);
  try {
    const { stashForSubmit } = await import('./handoff');
    await stashForSubmit(file);
    console.log(`[${from}] stashed · sessionStorage:`, sessionStorage.getItem('geodata:handoff'));
  } catch (err) {
    console.error(`[${from}] handoff stash failed`, err);
  }
  console.log(`[${from}] → /preview`);
  location.assign(withCameFrom('/preview', location.search));
}

/** Drag-anywhere on the page → handOffFile. body.is-dragging shows the drop overlay (DROP_OVERLAY_CSS). */
export function wireDropAnywhere(from = 'home'): void {
  let dragDepth = 0;
  const hasFiles = (dt: DataTransfer | null) =>
    !!dt && Array.from(dt.types || []).includes('Files');

  window.addEventListener('dragenter', (e) => {
    if (!hasFiles(e.dataTransfer)) return;
    e.preventDefault();
    dragDepth++;
    document.body.classList.add('is-dragging');
  });
  window.addEventListener('dragover', (e) => {
    if (hasFiles(e.dataTransfer)) e.preventDefault();
  });
  window.addEventListener('dragleave', () => {
    dragDepth--;
    if (dragDepth <= 0) {
      dragDepth = 0;
      document.body.classList.remove('is-dragging');
    }
  });
  window.addEventListener('drop', async (e) => {
    const dt = e.dataTransfer;
    // Diagnostic breadcrumbs are deliberate. Removing them has historically
    // re-introduced an intermittent home→verify handoff bug in real browsers
    // (works in headless e2e, breaks in actual Chrome). Don't strip without
    // a replacement diagnostic and a soak test against the real flow.
    console.log(`[${from}] drop fired · files:`, dt?.files?.length, '· types:', dt && Array.from(dt.types));
    if (!dt?.files.length) return;
    e.preventDefault();
    document.body.classList.remove('is-dragging');
    dragDepth = 0;
    await handOffFile(dt.files[0], from);
  });
}
