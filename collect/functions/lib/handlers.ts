// Handler functions for the collect API. The catch-all router ([[path]].ts)
// parses the route and calls these through this one name (h.*). Each returns a
// Response. They live by resource:
//
//   collections.ts  create a map, its settings, the home page's counts
//   forms.ts        edit a map's form
//   links.ts        mint, list, turn off and replace links
//   records.ts      list, add, moderate, record-owner edits
//   import.ts       bulk import
//   publish.ts      publish to the catalogue
//   keyrings.ts     encrypted sync of a device's links
//   handler-kit.ts  what they share (logged attempts, captcha, background work)
//
// Photos (photos.ts) and the model's notes (ai.ts) have their own modules.

export { createCollection, getCollectionMeta, getStats, editCollection } from './collections';
export { editForm } from './forms';
export { mintToken, replaceAdminLink, explainRefusal, listTokens, revokeToken } from './links';
export {
  listRecords, addRecord, plausibleCaptureTime, moderateRecord, moderateAll,
  getRecordForEdit, editRecord, deleteRecordHandler, deidentifyRecordHandler,
} from './records';
export { importRecords } from './import';
export { publish, publishedAnswers, PUBLISH_MAX_POINTS } from './publish';
export { getKeyring, putKeyring, deleteKeyring } from './keyrings';
