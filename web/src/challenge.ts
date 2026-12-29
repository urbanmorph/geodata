// /challenge: the copy button (mcp-page.ts wires it) and, once there is one, the video.
import './mcp-page';

const video = document.querySelector('video');
if (video) {
  // The browser picks the wide or the upright video by itself, but not its cover.
  if (matchMedia('(max-width: 640px)').matches) video.poster = video.dataset.upright!;
  video.addEventListener('contextmenu', (e) => e.preventDefault());   // no "Save video as" (owner, 2026-12-27)
}
