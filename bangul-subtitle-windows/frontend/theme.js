/*
 * theme.js - 라이트/다크 화면 테마를 정하고, 안전한 브라우저 저장소 도구를 제공한다.
 *
 * 화면에서 맡는 부분: 헤더의 테마 전환 스위치(#theme-toggle)와 <html data-theme> 속성.
 * 로드 방식: index.html <head>에서 defer 없이 동기로 로드된다(파일명 고정).
 *   스타일과 본문이 그려지기 전에 data-theme를 정해야 첫 화면이 깜빡이지 않는다.
 *   CSP가 script-src 'self'라서 인라인 스크립트 대신 이 파일을 쓴다.
 * API 호출·화면 렌더링 없음.
 * 다른 파일과의 연결:
 *   window.BangulStorage - localStorage를 감싼 저장소. app.js(선택 묶음·렌더 작업)와
 *     batch-download.js(일괄 다운로드 작업 ID)가 새로고침 뒤 이어 보기용으로 쓴다.
 *   .theme-changing 클래스 - workspace-shell.css가 전환하는 동안에만 색 transition(140ms)을 켜는 데 쓴다.
 */
(() => {
  'use strict';
  const root = document.documentElement;
  const THEME_KEY = 'bangul-ui-theme';
  const THEME_SWITCH_MS = 180; // 전환 중 표시(.theme-changing)를 유지하는 시간

  // ─── 저장소 ───

  // 저장소가 막혀 있어도(사생활 보호 모드 등) 작업 화면이 멈추면 안 된다.
  // 그래서 값은 메모리에 먼저 두고, localStorage는 가능할 때만 쓴다.
  const memory = Object.create(null);
  const storage = Object.freeze({
    getItem(name) {
      if (Object.prototype.hasOwnProperty.call(memory, name)) return memory[name];
      try {
        return window.localStorage.getItem(name);
      } catch {
        return Object.prototype.hasOwnProperty.call(memory, name) ? memory[name] : null;
      }
    },
    setItem(name, value) {
      memory[name] = String(value);
      try {
        window.localStorage.setItem(name, String(value));
      } catch {
        // 저장하지 못해도 이 페이지 세션에서는 메모리 값으로 계속 쓸 수 있다.
      }
    },
    removeItem(name) {
      memory[name] = null;
      try {
        window.localStorage.removeItem(name);
      } catch {
        // 영구 저장은 선택 사항이다.
      }
    }
  });
  window.BangulStorage = storage;

  // ─── 테마 적용 ───

  const normalize = value => value === 'dark' ? 'dark' : 'light';
  let button, timer;

  /**
   * 테마를 <html data-theme>에 적용하고, 스위치가 있으면 상태 문구를 맞춘다.
   * 입력: 'dark' 또는 그 밖의 값(그 밖은 모두 'light'로 본다)
   * 출력: 실제로 적용한 테마 이름
   */
  function apply(value) {
    const theme = normalize(value);
    root.setAttribute('data-theme', theme);
    if (button) {
      button.setAttribute('aria-checked', String(theme === 'dark'));
      button.title = theme === 'dark' ? '라이트 모드로 전환' : '다크 모드로 전환';
    }
    return theme;
  }

  // 본문이 그려지기 전에 저장된 테마를 먼저 적용한다.
  apply(storage.getItem(THEME_KEY));

  document.addEventListener('DOMContentLoaded', () => {
    button = document.getElementById('theme-toggle');
    if (!button) return;
    apply(root.getAttribute('data-theme'));
    button.addEventListener('click', event => {
      // 테마를 바꿔도 열려 있는 작업 메뉴는 닫히면 안 된다(문서 클릭 핸들러로 전파 차단).
      event.stopPropagation();
      clearTimeout(timer);
      root.classList.add('theme-changing');
      const next = apply(root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
      storage.setItem(THEME_KEY, next);
      timer = setTimeout(() => root.classList.remove('theme-changing'), THEME_SWITCH_MS);
    });
  }, { once: true });
})();
