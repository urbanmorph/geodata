// /layers, before first paint, so nothing moves once it shows. Synchronous (no defer
// or async), from <head>. The page's CSS reads two classes on <html>:
//   .js         themes start closed (without JS every layer shows)
//   .has-query  a search to run (?q=, or Back to one): the list is held back until layers.ts has filtered it,
//               for 5 seconds at most
(function () {
  document.documentElement.classList.add('js');
  try {
    var saved = history.state && history.state.layers;
    var q = saved ? saved.q : new URLSearchParams(location.search).get('q');
    if (q && q.trim()) {
      document.documentElement.classList.add('has-query');
      setTimeout(function () { document.documentElement.classList.remove('has-query'); }, 5000);
    }
  } catch (_e) {
    // URLSearchParams is universally supported; if it ever throws,
    // skipping the class just means we get the old CLS behaviour,
    // not a broken page.
  }
})();
