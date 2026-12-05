// /take-part. "Add your map" opens the file picker straight from the tap and hands the picked file to /preview,
// already loaded; a file dropped anywhere on the page does the same. Both use the home page's own hand-off
// (file-handoff.ts). The other three cards switch the form below in place (request-layer.ts).
import { wireOpenFile } from './home-hero';
import { handOffFile, wireDropAnywhere } from './file-handoff';
import { wireRequestForm } from './request-layer';

const add = document.getElementById('tp-add') as HTMLAnchorElement | null;
const file = document.getElementById('tp-file') as HTMLInputElement | null;
if (add && file) wireOpenFile(add, file, (f) => void handOffFile(f, 'take-part'));
wireDropAnywhere('take-part');
wireRequestForm();
