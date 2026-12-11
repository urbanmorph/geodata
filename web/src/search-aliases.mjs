// The search haystack helpers moved to shared/search.mjs so the API / MCP
// search uses the same aliases and matching as the site. Re-exported here for
// the prerender and the tests that import this path.
export { SEARCH_ALIASES, expandAliases, buildBodyHaystack, buildPrimaryHaystack } from '../../shared/search.mjs';
