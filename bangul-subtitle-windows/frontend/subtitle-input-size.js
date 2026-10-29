/* Content-sized review inputs; never replace the editor node or its value. */
(() => {
  'use strict';
  const selector = '.segment textarea';
  let rows, width = -1, frame = 0;

  function fit(input) {
    if (!input.isConnected || !input.clientWidth) return;
    const style = getComputedStyle(input);
    const border = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
    input.style.height = '0px';
    input.style.height = Math.ceil(input.scrollHeight + border) + 'px';
  }

  function fitAll() {
    (rows || document.getElementById('subtitle-rows'))?.querySelectorAll(selector).forEach(fit);
  }

  function schedule() {
    if (frame) return;
    frame = requestAnimationFrame(() => { frame = 0; fitAll(); });
  }

  window.SubtitleInputSize = Object.freeze({ fitAll });
  function init() {
    rows = document.getElementById('subtitle-rows');
    if (!rows) return;
    rows.addEventListener('input', event => {
      if (event.target.matches(selector)) fit(event.target);
    });
    // Observe the column once. Height changes must not trigger another sizing pass.
    new ResizeObserver(entries => {
      const next = entries[0].contentRect.width;
      if (next !== width) { width = next; schedule(); }
    }).observe(rows);
    document.fonts?.ready.then(schedule);
    fitAll();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
