/* Local, page-scoped Easter egg: no requests or persistent click history. */
(() => {
  'use strict';
  const character = document.querySelector('.brand-character');
  if (!character) return;

  let firstClick = null;
  let clicks = 0;
  let playing = false;

  function resetClicks() {
    firstClick = null;
    clicks = 0;
  }

  // Replace this function's playback implementation for a future frame animation.
  // Keep its Promise pending until playback has finished and the image is restored.
  function playEasterEgg() {
    return new Promise(resolve => {
      let fallback;
      const finish = event => {
        if (event && (event.target !== character || event.animationName !== 'bangwooli-dance')) return;
        clearTimeout(fallback);
        character.removeEventListener('animationend', finish);
        character.removeEventListener('animationcancel', finish);
        character.classList.remove('brand-character-dancing');
        resolve();
      };
      character.addEventListener('animationend', finish);
      character.addEventListener('animationcancel', finish);
      character.classList.add('brand-character-dancing');
      // Also recover if CSS is unavailable or the browser cancels an animation.
      fallback = setTimeout(finish, 3200);
    });
  }

  character.addEventListener('dragstart', event => event.preventDefault());
  character.addEventListener('click', async event => {
    if (event.button !== 0 || event.detail === 0 || playing) return;
    const now = performance.now();
    if (firstClick === null || now - firstClick > 10000) {
      resetClicks();
      firstClick = now;
    }
    clicks += 1;
    if (clicks < 10) return;
    playing = true;
    resetClicks();
    try {
      await playEasterEgg();
    } finally {
      resetClicks();
      playing = false;
    }
  });
})();
