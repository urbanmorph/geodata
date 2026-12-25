// /layers, before first paint, so nothing moves once it shows. Synchronous (no defer
// or async), from <head>. The page's CSS reads two classes on <html>:
//   .js         themes start closed (without JS every layer shows)
//   .has-query  ?q=: every layer shows until layers.ts has the index and filters
(function () {
  document.documentElement.classList.add('js');
  try {
    if (new URLSearchParams(location.search).get('q')) {
      document.documentElement.classList.add('has-query');
    }
  } catch (_e) {
    // URLSearchParams is universally supported; if it ever throws,
    // skipping the class just means we get the old CLS behaviour,
    // not a broken page.
  }
})();
