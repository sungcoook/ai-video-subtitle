/* Runs before styles and body under script-src 'self'. No app rendering or I/O. */
(() => {
  'use strict';
  const root = document.documentElement;
  const key = 'bangul-ui-theme';
  const memory = Object.create(null);
  // Preferences are optional; denied storage must not interrupt a workspace.
  const storage = Object.freeze({
    getItem(name) {
      if (Object.prototype.hasOwnProperty.call(memory, name)) return memory[name];
      try { return window.localStorage.getItem(name); }
      catch { return Object.prototype.hasOwnProperty.call(memory, name) ? memory[name] : null; }
    },
    setItem(name, value) {
      memory[name] = String(value);
      try { window.localStorage.setItem(name, String(value)); } catch { /* Page session remains usable. */ }
    },
    removeItem(name) {
      memory[name] = null;
      try { window.localStorage.removeItem(name); } catch { /* Optional persistence. */ }
    }
  });
  window.BangulStorage = storage;
  const normalize = value => value === 'dark' ? 'dark' : 'light';
  let button, timer;
  function apply(value) {
    const theme = normalize(value);
    root.setAttribute('data-theme', theme);
    if (button) {
      button.setAttribute('aria-checked', String(theme === 'dark'));
      button.title = theme === 'dark' ? '라이트 모드로 전환' : '다크 모드로 전환';
    }
    return theme;
  }
  apply(storage.getItem(key));
  document.addEventListener('DOMContentLoaded', () => {
    button = document.getElementById('theme-toggle');
    if (!button) return;
    apply(root.getAttribute('data-theme'));
    button.addEventListener('click', event => {
      // A theme change must leave open workspace menus untouched.
      event.stopPropagation();
      clearTimeout(timer);
      root.classList.add('theme-changing');
      const next = apply(root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
      storage.setItem(key, next);
      timer = setTimeout(() => root.classList.remove('theme-changing'), 180);
    });
  }, { once: true });
})();
