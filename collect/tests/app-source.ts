// The /c/<id> map app's source, for tests that read it: app.ts and the screen
// modules split out of it.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

export const APP_MODULES = [
  'app.ts', 'app-state.ts', 'map-view.ts', 'sheet.ts', 'record-editor.ts',
  'capture/capture-ui.ts', 'admin/manage.ts', 'admin/review.ts', 'admin/settings.ts', 'admin/share-tab.ts', 'import/flow.ts',
];

export const appSource = (): string =>
  APP_MODULES.map((f) => readFileSync(resolve(__dirname, '../src', f), 'utf8')).join('\n');
