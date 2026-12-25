// The page chrome (nav, footer, page system) in the "survey sheet" look (Direction A):
// grid paper behind the page, 1.5px navy edges, 4px corners, a navy offset shadow
// on actions, system monospace for map-sheet labels. Every token (colours, type
// scale, weights, spacing, radii, shadows, layers, motion) comes from
// shared/tokens.mjs, which collect uses too; /design documents them. Pure module
// so vitest can test renderNav() etc.
import { wordmarkHtml, WORDMARK_CSS, PALETTE } from '../../shared/brand.mjs';
import { tokensCss } from '../../shared/tokens.mjs';
import { footerHtml } from '../../shared/footer.mjs';
import { breadcrumbsHtml } from '../../shared/breadcrumbs.mjs';

// Pages with a map (the layer map, the contribute preview) use MAP_TOKENS, which
// adds MapLibre's controls in dark mode; the rest skip those bytes.
const MAP_CONTROLS_DARK = `
  @media (prefers-color-scheme: dark) {
    /* MapLibre's zoom and compass buttons: a dark panel, not a white box.
       :root outranks MapLibre's stylesheet, which loads after these tokens. */
    :root .maplibregl-ctrl-group:not(:empty) { background: var(--bg-elevated); box-shadow: 0 0 0 1px var(--line-bright); }
    :root .maplibregl-ctrl-group button + button { border-top-color: var(--line); }
    :root .maplibregl-ctrl-group button:not(:disabled):hover { background-color: var(--bg-card); }
    :root .maplibregl-ctrl-group .maplibregl-ctrl-icon { filter: invert(1); }
    /* The attribution (i) control: the same dark panel, readable credits, a light icon. */
    :root .maplibregl-ctrl.maplibregl-ctrl-attrib, :root .maplibregl-ctrl-attrib.maplibregl-compact { background-color: var(--bg-elevated); color: var(--fg); }
    :root .maplibregl-ctrl-attrib a { color: var(--muted-strong); }
    :root .maplibregl-ctrl-attrib-button { background-color: transparent; filter: invert(1); }
  }`;

// The notch or rounded corners in landscape (viewport-fit=cover): the page column and the header keep at
// least this much in from each side. One value for both sides keeps the column centred.
export const SAFE_X = 'max(env(safe-area-inset-left), env(safe-area-inset-right))';

export const TOKENS = `
  ${tokensCss()}
  *, *::before, *::after { box-sizing: border-box; }
  /* Reduced motion: nothing slides, pings or spins (a spinner stays a still ring). */
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
  }
  html, body { margin: 0; padding: 0; color: var(--fg); }
  /* Grid paper on the root, so it fills the window, not just body's column. */
  html {
    background: var(--bg);
    background-image: linear-gradient(var(--grid) 1px, transparent 1px), linear-gradient(90deg, var(--grid) 1px, transparent 1px);
    background-size: 48px 48px;
    overflow-x: clip;
    /* Anchor jumps land below the sticky header. */
    scroll-padding-top: var(--header-h);
  }
  body { font: var(--fs-base)/var(--lh-base) var(--font-sans); padding-top: 0 !important; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  a:focus-visible, button:focus-visible, [role=button]:focus-visible,
  input:focus-visible, textarea:focus-visible, select:focus-visible {
    outline: var(--border-focus) !important;
    outline-offset: var(--focus-offset, 2px) !important;
    border-radius: var(--radius-sm);
  }
  .skip-link {
    position: absolute; left: -9999px; top: var(--sp-2);
    background: var(--bg); color: var(--accent);
    padding: var(--sp-2) var(--sp-3); border: var(--border-line);
    border-radius: var(--radius-md); z-index: var(--z-skip);
  }
  .skip-link:focus { left: var(--sp-2); }
  /* No single word alone on a last line. */
  :is(p, li, dd) { text-wrap: pretty; }
  :is(h2, h3) { text-wrap: balance; }
  main :is(p, li, dd) a { text-decoration: underline; text-underline-offset: 2px; }
  /* Page column: one width for every page, so the logo, nav and footer stay put
     between pages (reading text keeps --measure inside it). The header is
     a full-width bar whose content lines up with that column. */
  .site-header {
    position: sticky; top: 0; z-index: var(--z-sticky);
    display: flex; align-items: center; justify-content: space-between;
    gap: var(--sp-4); flex-wrap: wrap;
    margin-inline: calc(50% - 50vw); margin-bottom: var(--sp-6);
    padding: var(--sp-3) max(var(--sp-4), ${SAFE_X}, calc(50vw - var(--page-max) / 2 + var(--sp-6)));
    background: var(--bg-elevated); border-bottom: var(--border-edge);
  }
  ${WORDMARK_CSS}
  .site-brand { font-size: var(--fs-xl); }
  .site-brand .tagline { color: var(--muted); font-weight: 400; margin-left: var(--sp-1-5); font-size: var(--fs-base); }
  .site-nav { display: flex; gap: var(--sp-5); flex-wrap: wrap; align-items: center; margin-left: auto; }
  /* Tablets: the tagline gives way so Home … Add a map stay on one line. */
  @media (max-width: 900px) { .site-brand .tagline { display: none; } .site-nav { gap: var(--sp-3); } }
  .site-nav a {
    color: var(--muted); text-decoration: none; font-size: var(--fs-base); font-weight: 500;
    padding: var(--sp-1-5) var(--sp-0-5);
    min-height: 44px;
    display: inline-flex;
    align-items: center;
  }
  .site-nav a:hover { color: var(--fg); }
  .site-nav a[aria-current] { color: var(--fg); font-weight: 650; }
  .site-nav a.nav-cta {
    min-height: 44px; padding: 0 var(--sp-4); color: var(--fg); font-weight: 650;
    border: var(--border-edge); border-radius: var(--radius-sm); box-shadow: var(--shadow-sm);
  }
  .site-nav a.nav-cta:hover, .site-nav a.nav-cta[aria-current] { background: var(--accent-fill); color: var(--on-accent-fill); text-decoration: none; }
  .site-nav a[aria-current]:not(.nav-cta) { box-shadow: inset 0 -3px 0 var(--accent-fill); }
  /* Phone menu button (public/nav-menu.js sets aria-expanded): ☰ closed, ✕ open. */
  .nav-burger {
    display: none; align-items: center; justify-content: center;
    min-width: 44px; min-height: 44px; padding: 0; font: inherit; font-size: var(--fs-xl); line-height: 1;
    color: var(--fg); background: none; cursor: pointer; border: var(--border-line); border-radius: var(--radius-md);
  }
  .nav-burger[aria-expanded="true"] .nav-burger__open, .nav-burger:not([aria-expanded="true"]) .nav-burger__close { display: none; }
  @media (max-width: 640px) {
    .site-header { gap: var(--sp-2); margin-bottom: var(--sp-4); }
    .nav-burger { display: inline-flex; }
    .site-nav { display: none; flex-direction: column; align-items: stretch; gap: 0; width: 100%; margin-top: var(--sp-2); }
    .nav-burger[aria-expanded="true"] ~ .site-nav { display: flex; }
    .site-nav a { width: 100%; padding: var(--sp-3) var(--sp-1); min-height: 48px; border-top: var(--border-line); }
    .site-nav a.nav-cta { border-radius: 0; border-width: 1px 0 0; padding: var(--sp-3) var(--sp-1); }
  }
  /* "Install app": shown by src/install.ts only where install is possible.
     Desktop: after the nav links. Mobile: between the wordmark and the burger. */
  .install-app {
    display: inline-flex; align-items: center; min-height: 32px; padding: 0 var(--sp-3);
    font: inherit; font-size: var(--fs-sm); font-weight: var(--fw-medium); color: var(--fg);
    background: var(--bg-elevated); border: var(--border-edge); border-radius: var(--radius-sm); cursor: pointer;
  }
  .install-app:hover { background: var(--land); }
  .install-app[hidden] { display: none; }
  @media (max-width: 640px) {
    .install-app { order: 1; margin-left: auto; }
    .nav-burger { order: 2; }
    .site-nav { order: 3; }
  }
  dialog.install-guide {
    max-width: min(360px, calc(100vw - 32px)); padding: var(--sp-5);
    color: var(--fg); background: var(--bg-elevated);
    border: var(--border-line); border-radius: var(--radius-xl);
  }
  dialog.install-guide::backdrop { background: rgba(0, 0, 0, .45); }
  /* The dialog lives on <body>, outside .prose and main, so no page heading or list rule reaches it. */
  .install-guide h2 { margin: 0 0 var(--sp-3); font-size: var(--fs-md); font-weight: 600; color: var(--fg); }
  .install-guide ol { margin: 0 0 var(--sp-4); padding-left: var(--sp-5); list-style: decimal; color: var(--muted-strong); }
  .install-guide li + li { margin-top: var(--sp-2); }
  .install-guide form { display: flex; justify-content: flex-end; }
  .install-guide button {
    min-height: 44px; padding: 0 var(--sp-5); font: inherit; font-weight: var(--fw-bold); color: var(--on-accent-fill);
    background: var(--accent-fill); border: var(--border-edge); border-radius: var(--radius-sm); cursor: pointer;
  }
  .install-guide button:hover { background: var(--accent-fill-hover); }
  /* Content pages: one type scale for every page (the home page's too). */
  .page-title { margin: var(--sp-6) 0 var(--sp-3-5); max-width: 760px; font-size: var(--fs-4xl); line-height: 1.04; font-weight: 850; letter-spacing: -.03em; text-wrap: balance; }
  /* A map-sheet label: monospace, green, above a title or beside a count. */
  .sheet-note { margin: 0 0 var(--sp-3); font: 600 var(--fs-sm) var(--font-mono); color: var(--brand-green); }
  .page-lead { margin: 0 0 28px; max-width: var(--measure); font-size: var(--fs-lg); line-height: 1.55; color: var(--muted); }
  .section-title, .prose h2, :where(.page main) h2 { margin: 44px 0 var(--sp-3-5); font-size: var(--fs-2xl); line-height: 1.2; font-weight: 850; letter-spacing: -.02em; color: var(--fg); }
  .prose :is(p, ul, ol, dl) { max-width: var(--measure); } /* the sheet spans the column; its text keeps a reading measure */
  .prose ul { list-style: none; margin: 0 0 var(--sp-4); padding: 0; }
  .prose li { position: relative; padding: var(--sp-1) 0 var(--sp-1) var(--sp-5); }
  .prose li::before { content: ""; position: absolute; left: 4px; top: .9em; width: 6px; height: 6px; border-radius: 50%; background: var(--accent-fill); }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2); min-height: 48px; padding: 0 var(--sp-5); border: var(--border-edge); border-radius: var(--radius-sm); font: inherit; font-size: var(--fs-md); font-weight: 750; text-decoration: none !important; cursor: pointer; }
  .btn--fill { background: var(--accent-fill); color: var(--on-accent-fill) !important; box-shadow: var(--shadow); }
  .btn--fill:hover { background: var(--accent-fill-hover); }
  .btn--fill:active { box-shadow: none; transform: translate(4px, 4px); }
  .btn--line { background: var(--bg-elevated); color: var(--fg) !important; }
  .btn--line:hover { background: var(--land); }
  .btn:disabled, .btn[aria-disabled=true] { opacity: .55; cursor: not-allowed; box-shadow: none; transform: none; }
  /* Forced colours (Windows contrast themes) drop fills and shadows: keep the
     primary action, the current page and focus distinguishable. */
  @media (forced-colors: active) {
    .btn--fill, .site-nav a.nav-cta[aria-current] { forced-color-adjust: none; background: Highlight; color: HighlightText !important; border-color: Highlight; }
    .btn--line { border-color: ButtonText; }
    .site-nav a[aria-current] { text-decoration: underline 3px; text-underline-offset: 6px; }
    :focus-visible { outline-color: Highlight !important; }
  }
  @media (max-width: 640px) {
    .page-title { font-size: var(--fs-3xl); }
    .page-lead { font-size: var(--fs-md); }
    .section-title, .prose h2, :where(.page main) h2 { margin-top: 36px; font-size: var(--fs-xl); }
  }
  /* Content pages: <body class="page">. One column and the survey-sheet details,
     so pages keep only what is theirs (tests/page-system.test.ts). */
  body.page { max-width: var(--page-max); margin: 0 auto; padding: 0 max(var(--sp-6), ${SAFE_X}) 80px; line-height: 1.6; }
  .page main :is(p, ul, ol, dd) { max-width: var(--measure); }
  /* :where() keeps these defaults below any page's own heading rules. */
  :where(.page main) h3 { margin: var(--sp-4) 0 var(--sp-1); font-size: var(--fs-md); font-weight: 750; }
  .page code { font: var(--fs-sm) var(--font-mono); background: var(--bg-card); padding: 1px 5px; border-radius: var(--radius-sm); color: var(--fg); }
  .page pre {
    margin: var(--sp-3) 0; padding: var(--sp-4) var(--sp-4-5); overflow-x: auto; font: var(--fs-sm)/1.65 var(--font-mono);
    color: ${PALETTE.white}; background: ${PALETTE.navy}; border: var(--border-edge); border-radius: var(--radius-sm);
    box-shadow: 6px 6px 0 var(--brand-green);
  }
  .page pre code { font: inherit; color: inherit; background: none; padding: 0; }
  .page table { width: 100%; border-collapse: collapse; margin: var(--sp-2) 0; font-size: var(--fs-base); background: var(--bg-elevated); border: var(--border-edge); }
  .page th, .page td { text-align: left; vertical-align: top; padding: var(--sp-2-5) var(--sp-3-5); border-bottom: var(--border-line); }
  .page th { font: 600 var(--fs-xs) var(--font-mono); color: var(--muted); border-bottom: var(--border-edge); }
  .page td { color: var(--muted); overflow-wrap: anywhere; } /* long paths wrap, so tables fit a phone */
  .page td code { font-size: var(--fs-xs); }
  .table-wrap { overflow-x: auto; }
  .note { padding: var(--sp-3) var(--sp-4); background: var(--bg-elevated); border: var(--border-edge); border-radius: var(--radius-sm); }
  .note p { margin: 0; }
  .badge {
    display: inline-block; vertical-align: middle; padding: var(--sp-0-5) var(--sp-2); font: 600 var(--fs-xs) var(--font-mono); letter-spacing: 0;
    color: var(--fg); background: var(--bg-elevated); border: var(--border-edge); border-radius: var(--radius-sm);
  }
  .badge--stable { background: color-mix(in srgb, var(--brand-green) 18%, var(--bg-elevated)); }
  .badge--soon { color: var(--muted); }
  /* Licence badge (shared/licences.mjs licenceBadgeHtml): green for open, red tint + "Non-commercial only" for NC. */
  .lic-badge { background: color-mix(in srgb, var(--brand-green) 18%, var(--bg-elevated)); text-decoration: none; }
  a.lic-badge:hover, .lic-badge--multi a:hover { text-decoration: underline; }
  .lic-badge--multi a { color: inherit; text-decoration: none; }
  .lic-badge--nc { background: color-mix(in srgb, var(--err) 16%, var(--bg-elevated)); }
  /* "Useful" on community layers (shared/useful.mjs), the look of the About panel's Useful button. */
  .useful-toggle { min-height: 44px; padding: 0 var(--sp-4); font-size: var(--fs-base); gap: var(--sp-1-5); }
  .useful-toggle[aria-pressed="true"] { background: var(--land); border-color: var(--brand-green); }
  .useful-toggle__count { font-variant-numeric: tabular-nums; }
  .useful-toggle__count:empty { display: none; }
  /* "Requested by <name>" on a requested layer's row (shared/requested-by.mjs requestedByTagHtml). */
  .req-badge { background: var(--accent-tint); border-color: var(--accent-fill); }
  /* Touch screens and phones: the licence links and Install app keep their look, with a 44 px hit area. */
  @media (pointer: coarse), (max-width: 640px) {
    a.lic-badge, .lic-badge--multi a, .install-app { position: relative; }
    /* 44 px tall whatever the badge's own height (it is smaller in a phone's 12 px rows). */
    a.lic-badge::before, .lic-badge--multi a::before { content: ""; position: absolute; left: 0; right: 0; top: 50%; height: 44px; transform: translateY(-50%); }
    .install-app::before { content: ""; position: absolute; inset: -7px 0; }
  }
  @media (max-width: 640px) {
    body.page { padding: 0 max(var(--sp-4), ${SAFE_X}) 60px; } /* = the header's 16px, so content lines up with the logo */
    .page pre { font-size: var(--fs-xs); }
    .page th, .page td { padding: var(--sp-2) var(--sp-2-5); }
  }
  /* Shared by the home page and /layers: the search box text, its status line,
     and the theme symbols (THEME_GLYPH) in the legend and the theme index. */
  .catalog-search { flex: 1; min-width: 0; padding: var(--sp-1-5) 0; font: var(--fs-md) var(--font-sans); color: var(--fg); background: transparent; border: none; outline: none; }
  .catalog-search::placeholder { color: var(--muted); }
  .catalog-search:focus-visible { outline: none !important; }
  .search-meta { color: var(--muted); font: var(--fs-sm) var(--font-mono); }
  .legend-glyph path { stroke: var(--edge); stroke-width: 1.6; stroke-linejoin: round; }
  .legend-glyph .ink { fill: var(--fg); }
  /* Reading pages: the text on a white sheet, sections numbered in the margin's voice. */
  main.sheet {
    margin: var(--sp-2) 0 0; padding: clamp(var(--sp-5), 4vw, 56px); counter-reset: sheet-section;
    background: var(--bg-elevated); border: var(--border-edge);
  }
  main.sheet > .page-title:first-child { margin-top: 0; }
  /* The number is decoration: "/ ''" keeps it out of the heading's accessible name. */
  main.sheet h2:not(.unnumbered)::before {
    counter-increment: sheet-section; content: "§" counter(sheet-section) / "";
    display: block; margin-bottom: var(--sp-1); font: 600 var(--fs-sm) var(--font-mono); letter-spacing: 0; color: var(--brand-green);
  }
  /* Reading pages as a ledger: each <section>'s heading in a 200px left column,
     its text beside it at the reading measure; .wide spans both. Phones stack. */
  main.sheet > section {
    display: grid; grid-template-columns: 200px minmax(0, 720px); gap: var(--sp-3) 40px; align-items: start;
    padding: var(--sp-6) 0; border-top: var(--border-line);
  }
  main.sheet > section > * { margin-top: 0; margin-bottom: 0; }
  main.sheet > section > h2 { grid-column: 1; font-size: var(--fs-xl); }
  main.sheet > section > :not(h2) { grid-column: 2; }
  main.sheet > section > .wide { grid-column: 1 / -1; max-width: none; }
  /* A list whose items start with a label (span.k) set beside their text. */
  .prose .pairs { list-style: none; margin: 0; padding: 0; }
  .prose .pairs > li { display: grid; grid-template-columns: 150px minmax(0, 1fr); gap: var(--sp-1) var(--sp-4); padding: var(--sp-2-5) 0; border-bottom: var(--border-line); }
  .prose .pairs > li:last-child { border-bottom: 0; }
  .prose .pairs > li::before { display: none; }
  .pairs .k { font-weight: 800; color: var(--fg); }
  /* Phones: the page is the sheet; a box inside the page margin only narrows the text. */
  @media (max-width: 640px) {
    main.sheet { padding: 0; background: none; border: 0; }
  }
  @media (max-width: 760px) {
    main.sheet > section { grid-template-columns: 1fr; }
    main.sheet > section > :not(h2) { grid-column: 1; }
    .prose .pairs > li { grid-template-columns: 1fr; }
  }
  /* The footer (shared/footer.mjs): every page in four groups, a note, the credit.
     Four columns, two on phones; the bottom padding clears the home indicator
     in the installed app, which has no browser bar below the page. */
  .site-footer {
    margin-top: var(--sp-8); padding: var(--sp-6) 0 env(safe-area-inset-bottom);
    border-top: var(--border-edge);
    color: var(--muted); font-size: var(--fs-sm); line-height: 1.6;
  }
  .site-footer__nav { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--sp-5) var(--sp-6); margin-bottom: var(--sp-5); }
  .site-footer__h { margin: 0 0 var(--sp-1); font: 600 var(--fs-xs) var(--font-mono); letter-spacing: 0; color: var(--brand-green); }
  .site-footer ul { list-style: none; margin: 0; padding: 0; }
  .site-footer li a { display: inline-flex; align-items: center; min-height: 32px; color: var(--fg); text-decoration: none; overflow-wrap: anywhere; }
  .site-footer li a:hover { text-decoration: underline; text-underline-offset: 2px; }
  .site-footer p { margin: 0 0 var(--sp-2); }
  .site-footer p a { color: var(--muted); text-decoration: underline; text-underline-offset: 2px; }
  .site-footer p a:hover { color: var(--fg); }
  @media (max-width: 760px) { .site-footer__nav { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-4) var(--sp-4); } }
  @media (max-width: 640px), (pointer: coarse) { .site-footer li a { min-height: 44px; } }
  /* "Back to top" / "Back to contents" at the end of a long page. */
  .back-to-top { margin: var(--sp-6) 0 0; font-size: var(--fs-sm); }
  .back-to-top a { display: inline-flex; align-items: center; min-height: 44px; }
  /* Breadcrumbs (shared/breadcrumbs.mjs), under the header on every page but home:
     one line; a long step is cut with an ellipsis, never wrapped into a block. */
  .crumbs { margin: calc(var(--sp-3) * -1) 0 var(--sp-3); min-width: 0; font-size: var(--fs-sm); line-height: 1.4; color: var(--muted); }
  .crumbs ol { display: flex; margin: 0; padding: 0; list-style: none; white-space: nowrap; }
  .crumbs li { display: flex; align-items: center; min-width: 0; }
  /* The steps above keep their width (a long one cut at 16em); the current page gives way first. */
  .crumbs li:not(:last-child) { flex: none; max-width: 16em; }
  .crumbs li + li::before { content: "/" / ""; flex: none; padding: 0 var(--sp-1-5); color: var(--muted); }
  .crumbs :is(a, span) { display: block; min-width: 0; overflow: hidden; text-overflow: ellipsis; padding: var(--sp-1-5) 0; }
  .crumbs a { color: var(--muted); text-decoration: underline; text-underline-offset: 2px; text-decoration-color: color-mix(in srgb, currentColor 40%, transparent); }
  .crumbs a:hover { color: var(--fg); text-decoration-color: currentColor; }
  .crumbs [aria-current] { color: var(--fg); font-weight: 600; }
  @media (max-width: 640px) {
    .crumbs { margin-top: calc(var(--sp-2) * -1); }
    .crumbs li:not(:first-child):not(:last-child) { max-width: 8em; }
  }
  @media (pointer: coarse) { .crumbs :is(a, span) { padding: var(--sp-3) 0; } }
`;

/** The drag-anywhere overlay (src/file-handoff.ts wireDropAnywhere sets body.is-dragging), on the pages
 *  that take a dropped file and hand it to /preview: the home page and /take-part. */
export const DROP_OVERLAY_CSS = `
      body.is-dragging::after {
        content: 'Drop to verify and share →';
        position: fixed; inset: 0;
        display: flex; align-items: center; justify-content: center;
        font: 600 var(--fs-xl)/1.2 var(--font-sans);
        color: var(--accent);
        background: color-mix(in srgb, var(--accent) 8%, var(--bg));
        border: 4px dashed var(--accent);
        pointer-events: none;
        z-index: calc(var(--z-skip) + 1);
      }`;

/** TOKENS plus MapLibre's controls in dark mode, for pages with a map. */
export const MAP_TOKENS = TOKENS + MAP_CONTROLS_DARK;

// The mockup's nav. `keys` are the page keys a link is active on; labels are
// HTML (escaped). Adding a map (/preview) is the outlined button after them.
export const NAV_LINKS = [
  { keys: ['home'], href: '/', label: 'Home' },
  { keys: ['layers'], href: '/layers', label: 'Layers' },
  { keys: ['collect'], href: 'https://collect.bharatlas.com', label: 'Collect' },
  { keys: ['docs', 'mcp'], href: '/docs', label: 'API &amp; MCP' },
  { keys: ['about'], href: '/about', label: 'About' },
];

/** aria-current for a nav link: "page" on its own page, "true" on a page it
 *  stands for (API & MCP on /mcp). Also what the active style keys on. */
const current = (keys, activeKey) =>
  keys[0] === activeKey ? ' aria-current="page"' : keys.includes(activeKey) ? ' aria-current="true"' : '';

/** The site header, and under it the page's breadcrumb trail ([name, path] pairs
 *  below Home; none on the home page). Edge-rendered pages pass installScript: false
 *  (no /src there).
 *  @param {string} activeKey
 *  @param {{ installScript?: boolean, trail?: Array<[string, string]> }} [opts] */
export function renderNav(activeKey, { installScript = true, trail = [] } = {}) {
  return `<a class="skip-link" href="#main">Skip to content</a>
    <header class="site-header">
      ${wordmarkHtml({ tagline: "India's open atlas" })}
      <button type="button" class="nav-burger" aria-expanded="false" aria-controls="site-nav" aria-label="Menu"><span class="nav-burger__open" aria-hidden="true">☰</span><span class="nav-burger__close" aria-hidden="true">✕</span></button>
      <nav class="site-nav" id="site-nav" aria-label="Primary">
        ${NAV_LINKS.map(
          (l) =>
            `<a href="${l.href}"${current(l.keys, activeKey)}>${l.label}</a>`,
        ).join('\n        ')}
        <a class="nav-cta" href="/take-part"${current(['take-part', 'preview'], activeKey)}>Take part</a>
      </nav>
      <button type="button" id="install-app" class="install-app" hidden>Install app</button>
    </header>${trail.length ? `\n    ${breadcrumbsHtml(trail)}` : ''}
    <script src="/nav-menu.js" defer></script>${installScript ? '\n    <script type="module" src="/src/install.ts"></script>' : ''}`;
}

// One footer for every surface (shared/footer.mjs).
export const FOOTER = footerHtml();
