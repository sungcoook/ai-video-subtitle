/*
 * find-replace.js - 수정 모드의 "찾아 바꾸기": 지금 열린 영상 한 개의 자막 초안에서 낱말을 찾아 바꾼다.
 *
 * 화면에서 맡는 부분: #find-replace(자막 목록 위 고정 막대), 아래 막대의 #find-replace-open 버튼,
 *   '모두 바꾸기' 확인 창(dialog.segment-dialog.find-replace-dialog), 자막 행 표시(.find-match·.find-current).
 * API 호출 없음. 바꾼 글자는 state.draft(입력칸 초안)에만 들어가고, '변경 저장'이 기존 PUT 으로 저장한다.
 * 동작(사용자 확정 2026-11-11):
 *   - 수정 모드에서만 연다(버튼, Ctrl+F·Ctrl+H). 수정 모드가 아니면 브라우저 기본 찾기를 그대로 둔다.
 *   - '바꾸기'는 지금 위치 한 곳만 입력칸 글자 입력 명령으로 바꿔 입력칸의 Ctrl+Z 를 살린다.
 *   - '모두 바꾸기'는 찾은 곳을 시각·앞뒤 문맥과 함께 체크 목록으로 보여 주고, 체크한 곳만 바꾼다.
 *   - 바꾼 뒤 빈 자막이나 글자 수 초과가 되는 자막은 서버가 거부하므로 바꾸지 않고 알린다.
 * 로드 순서: app.js·transcript.js 뒤. 쓰는 전역은 app.js의 state·node·toast·timecode·draftText와
 *   transcript.js의 segmentRows이며, 모두 사용자 조작 때만 부른다($ 대신 자체 el을 쓴다).
 *   로드할 때는 bind()만 실행하고, 막대 요소가 없으면 아무것도 연결하지 않는다.
 * 다른 파일과의 연결 (window.FindReplace):
 *   refresh() - 자막 목록을 다시 그렸거나(renderResult) 입력칸 글자가 바뀌면(행 input 처리기) transcript.js가 부른다.
 *   sync()    - generation-controls.js updateControls 가 부른다. 수정 모드가 끝나면 막대를 닫고 실행 취소 기록을 버린다.
 *   matches / replaceAt / allowed - 순수 함수(tests/test_find_replace.cjs 가 DOM 없이 vm에서 직접 부른다).
 * 테스트 계약: test_find_replace.cjs가 이 파일을 {window, document: {getElementById: () => null, addEventListener}}만 주고 실행한다.
 *   그래서 로드 시점에는 bind()의 요소 확인 외에 DOM·다른 전역을 건드리면 안 된다.
 * 왜 따로 있는가: 브라우저 기본 찾기(Ctrl+F)는 textarea 안 글자를 바꿀 수 없고 초안(state.draft)과 연결되지 않는다.
 * 전체 흐름에서의 위치: 처리가 끝난 영상의 검토·수정 단계(저장 전 초안 편집).
 */
'use strict';
window.FindReplace = (() => {
  const MAX_TEXT_LENGTH = 10000; // 자막 한 구간 최대 글자 수(transcript.js MAX_CAPTION_LENGTH, 서버 Change.text 와 같음)
  const CONTEXT_CHARS = 18; // 확인 창에서 찾은 말 앞뒤로 보여 줄 글자 수

  let open = false; // 막대가 열려 있는지
  let found = []; // 지금 찾은 곳 [{id, row, index}] (행 순서 → 행 안 위치 순서)
  let current = -1; // found 안의 지금 위치(-1 이면 없음)
  let undo = null; // 마지막 '모두 바꾸기' 되돌리기: {segments(그때의 배열 참조), previous: Map(id → 이전 초안)}
  let dialog = null; // 열려 있는 '모두 바꾸기' 확인 창

  // ─── 순수 함수 ───

  /**
   * rows([{id, text}])에서 term 을 글자 그대로(정규식 아님) 찾는다. 겹치지 않게 왼쪽부터 찾는다(replaceAll 과 같은 규칙).
   * 출력: [{id, row(행 번호), index(행 안 글자 위치)}]. term 이 비면 [].
   */
  function matches(rows, term) {
    const result = [];
    if (!term) return result;
    rows.forEach((item, row) => {
      // 다음 찾기는 찾은 말 끝에서 시작하므로 '땜땜땜'에서 '땜땜'은 한 번만 찾는다(겹치지 않음).
      for (let index = item.text.indexOf(term); index >= 0; index = item.text.indexOf(term, index + term.length)) {
        result.push({ id: item.id, row, index });
      }
    });
    return result;
  }

  /** text 의 offsets(찾은 위치들) 자리의 term 만 replacement 로 바꾼다. 뒤에서부터 바꿔 앞 위치가 밀리지 않게 한다. */
  function replaceAt(text, offsets, term, replacement) {
    let output = text;
    for (const offset of [...offsets].sort((left, right) => right - left)) {
      if (output.slice(offset, offset + term.length) !== term) throw Error('찾은 위치의 글자가 바뀌었습니다.');
      output = output.slice(0, offset) + replacement + output.slice(offset + term.length);
    }
    return output;
  }

  /** 서버가 받는 자막 문구인지(공백만 있는 빈 문구·글자 수 초과가 아님). 빈 줄은 한 줄 입력칸이라 생기지 않는다. */
  const allowed = text => Boolean(text.trim()) && text.length <= MAX_TEXT_LENGTH;

  // ─── 화면 상태 ───

  const el = id => document.getElementById(id);
  const term = () => el('find-text').value;
  const replacement = () => el('replace-text').value;
  const segments = () => state.result?.segments || [];
  // 구간의 지금 문구는 app.js draftText(입력칸 초안이 있으면 초안, 없으면 저장본)로 읽는다.
  /** '모두 바꾸기' 되돌리기가 가능한지: 기록이 있고, 그때의 구간 배열이 아직 그대로일 때(병합·분할로 배열이 바뀌면 불가). */
  const undoable = () => Boolean(undo) && undo.segments === state.result?.segments;

  /** 찾은 곳을 다시 세고, 개수·버튼·행 표시를 맞춘다. 스크롤은 하지 않는다(이동은 go 가 맡는다). */
  function refresh() {
    if (!open) return;
    const keep = found[current];
    found = matches(segments().map(segment => ({ id: segment.id, text: draftText(segment) })), term());
    // 같은 자리가 남아 있으면 그 자리를, 아니면 같은 순번을 유지한다.
    const same = keep ? found.findIndex(item => item.id === keep.id && item.index === keep.index) : -1;
    current = found.length ? (same >= 0 ? same : Math.min(Math.max(current, 0), found.length - 1)) : -1; // 범위 밖이면 0~끝으로 자른다
    const rows = segmentRows(), hit = new Set(found.map(item => item.id));
    for (const [id, row] of rows) {
      row.classList.toggle('find-match', hit.has(id));
      row.classList.toggle('find-current', current >= 0 && found[current].id === id);
    }
    el('find-count').textContent = !term() ? '' : found.length ? `${current + 1}/${found.length}` : '결과 없음';
    controls();
  }

  /** 막대 버튼의 사용 가능 여부. 요청 중(state.busy)에는 모두 끈다. */
  function controls() {
    if (!open) return;
    const idle = !state.busy, same = term() === replacement(); // same: 찾을 말과 바꿀 말이 같으면 바꿀 것이 없다
    el('find-previous').disabled = !idle || !found.length;
    el('find-next').disabled = !idle || !found.length;
    el('replace-one').disabled = !idle || current < 0 || same;
    el('replace-all').disabled = !idle || !found.length || same;
    el('replace-undo').disabled = !idle || !undoable();
  }

  /** 지금 위치의 자막 행을 화면 가운데로 옮기고, 그 입력칸에서 찾은 글자를 선택해 둔다(초점은 막대에 남긴다). */
  function reveal() {
    const item = found[current];
    const row = item && segmentRows().get(item.id);
    if (!row) return;
    row.scrollIntoView({ block: 'center' });
    row.querySelector('textarea')?.setSelectionRange(item.index, item.index + term().length);
  }

  /** 다음(+1)·이전(-1) 찾은 곳으로 간다. 끝에서는 처음으로 돌아간다. */
  function go(step) {
    if (!found.length) return;
    current = (current + step + found.length) % found.length;
    refresh();
    reveal();
  }

  /** textarea 글자를 value 로 바꾸고 input 이벤트를 보내, 기존 입력 처리(초안·검토·높이·미리보기)를 그대로 태운다. */
  function setText(id, value) {
    const input = segmentRows().get(id)?.querySelector('textarea');
    if (!input) {
      state.draft.set(id, value);
      return;
    }
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }

  // ─── 바꾸기 ───

  /** 지금 위치 한 곳만 바꾸고 그 뒤의 다음 곳으로 간다. 입력칸 글자 입력 명령으로 바꿔 Ctrl+Z 를 살린다. */
  function replaceOne() {
    const item = found[current], find = term(), value = replacement();
    const segment = segments().find(candidate => candidate.id === item?.id);
    if (!segment) return;
    const expected = replaceAt(draftText(segment), [item.index], find, value);
    if (!allowed(expected)) {
      toast('바꾸면 빈 자막이 되거나 글자 수를 넘어 이 곳은 바꾸지 않았습니다.', true);
      return go(1);
    }
    const input = segmentRows().get(item.id)?.querySelector('textarea');
    if (input) {
      input.focus({ preventScroll: true });
      input.setSelectionRange(item.index, item.index + find.length);
      try {
        // execCommand는 폐기 예정 API지만, 입력칸의 실행 취소(Ctrl+Z) 기록에 남는 글자 바꾸기 방법은 이것뿐이다.
        // 바꿀 말이 비었으면 선택한 글자를 지운다. 성공하면 input 이벤트가 나서 초안이 갱신된다.
        document.execCommand(value ? 'insertText' : 'delete', false, value);
      } catch {
        // 아래에서 결과를 확인해 직접 넣는다.
      }
    }
    // execCommand가 실패했거나 입력칸이 없으면 직접 넣는다(이 경우 Ctrl+Z 기록은 남지 않는다).
    if (state.draft.get(item.id) !== expected) setText(item.id, expected);
    el('find-text').focus({ preventScroll: true });
    refresh();
    // 바꾼 글자 뒤의 첫 곳으로 간다(바꿀 말에 찾을 말이 들어 있어도 같은 자리를 다시 고르지 않는다).
    const next = found.findIndex(other => other.row > item.row || (other.row === item.row && other.index >= item.index + value.length));
    current = found.length ? (next >= 0 ? next : 0) : -1;
    refresh();
    reveal();
  }

  /** 찾은 말 앞뒤 문맥 한 줄(찾은 말은 mark). 줄바꿈은 공백으로 보인다. */
  function context(value, index, length) {
    const line = node('span', 'find-context');
    const start = Math.max(0, index - CONTEXT_CHARS), end = Math.min(value.length, index + length + CONTEXT_CHARS);
    const flat = part => part.replace(/\s+/g, ' ');
    line.append((start ? '…' : '') + flat(value.slice(start, index)), node('mark', '', flat(value.slice(index, index + length))),
      flat(value.slice(index + length, end)) + (end < value.length ? '…' : ''));
    return line;
  }

  /** '모두 바꾸기' 확인 창: 찾은 곳마다 체크박스(기본 체크)·시각·문맥. 체크한 곳만 초안에 바꾼다. */
  function showAll() {
    if (!found.length || state.busy) return;
    dialog?.close();
    const find = term(), value = replacement(), items = found.slice(), owner = state.result.segments;
    const byId = new Map(segments().map(segment => [segment.id, segment]));
    const before = new Map(items.map(item => [item.id, draftText(byId.get(item.id))]));
    dialog = node('dialog', 'segment-dialog find-replace-dialog');
    dialog.setAttribute('aria-labelledby', 'find-replace-dialog-title');
    const title = node('h3', '', '모두 바꾸기');
    title.id = 'find-replace-dialog-title';
    const summary = node('p', 'find-summary', `'${find}' → ${value ? `'${value}'` : '(지우기)'} · ${items.length}곳. 바꾸지 않을 곳은 체크를 해제하세요.`);
    const all = node('input');
    all.type = 'checkbox';
    all.checked = true;
    const allLabel = node('label', 'find-select-all');
    allLabel.append(all, node('span', '', '전체 선택'));
    const list = node('ul', 'find-list');
    const boxes = items.map(item => {
      const box = node('input');
      box.type = 'checkbox';
      box.checked = true;
      const label = node('label', 'find-item');
      const segment = byId.get(item.id);
      // 시각은 timecode('HH:MM:SS,mmm')의 앞 8글자 'HH:MM:SS'만 보인다.
      label.append(box, node('span', 'find-time', timecode(segment.start).slice(0, 8)), context(before.get(item.id), item.index, find.length));
      const entry = node('li');
      entry.append(label);
      list.append(entry);
      return box;
    });
    const apply = node('button', 'primary');
    apply.type = 'button';
    const close = node('button', '', '닫기');
    close.type = 'button';
    // 체크 개수에 맞춰 적용 버튼 글자·사용 여부와 '전체 선택'의 체크·중간 상태를 맞춘다.
    const count = () => {
      const selected = boxes.filter(box => box.checked).length;
      apply.textContent = `선택한 ${selected}곳 바꾸기`;
      apply.disabled = !selected;
      all.checked = selected === boxes.length;
      all.indeterminate = selected > 0 && selected < boxes.length;
    };
    all.onchange = () => {
      for (const box of boxes) box.checked = all.checked;
      count();
    };
    list.onchange = count;
    close.onclick = () => own.close();
    apply.onclick = () => {
      // 창을 연 뒤 구조가 바뀌었거나 대상 문구가 바뀌었으면 적용하지 않는다(미리보기 규칙, segment-editor 와 같음).
      if (owner !== state.result?.segments || [...before].some(([id, value]) => draftText(byId.get(id)) !== value)) {
        own.close();
        toast('자막 내용이 바뀌었습니다. 모두 바꾸기를 다시 눌러 확인해주세요.', true);
        return;
      }
      // 체크한 곳을 구간별 위치 목록으로 모은다(한 구간에 여러 곳이 있을 수 있다).
      const offsets = new Map();
      items.forEach((item, index) => {
        if (boxes[index].checked) offsets.set(item.id, [...(offsets.get(item.id) || []), item.index]);
      });
      const previous = new Map();
      let changed = 0, skipped = 0;
      for (const [id, positions] of offsets) {
        const next = replaceAt(before.get(id), positions, find, value);
        if (!allowed(next)) {
          skipped++;
          continue;
        }
        previous.set(id, before.get(id));
        setText(id, next);
        changed += positions.length;
      }
      if (previous.size) undo = { segments: state.result.segments, previous };
      own.close();
      refresh();
      toast(`${changed}곳을 바꿨습니다. 변경 저장 전까지는 저장되지 않습니다.`
        + (skipped ? ` 빈 자막이 되거나 글자 수를 넘는 ${skipped}개 자막은 바꾸지 않았습니다.` : ''), Boolean(skipped));
    };
    const actions = node('div', 'find-dialog-actions');
    actions.append(apply, close);
    dialog.append(title, summary, allLabel, list, actions);
    // close 이벤트는 비동기로 오므로, 그사이 새 창을 열었으면 그 창의 참조는 지우지 않는다.
    const own = dialog;
    own.addEventListener('close', () => {
      own.remove();
      if (dialog !== own) return;
      dialog = null;
      if (open) el('find-text').focus({ preventScroll: true });
    });
    document.body.append(dialog);
    count();
    dialog.showModal();
    apply.focus();
  }

  /** 마지막 '모두 바꾸기'를 되돌린다. 그 사이 구간 병합·분할로 목록이 바뀌었으면 하지 않는다(버튼도 꺼진다). */
  function revert() {
    if (!undoable()) return;
    for (const [id, value] of undo.previous) setText(id, value);
    undo = null;
    refresh();
    toast('모두 바꾸기를 되돌렸습니다.');
  }

  // ─── 열기·닫기 ───

  /** 막대를 열고 찾을 말 칸에 초점을 둔다. 입력칸에서 고른 글자가 있으면 찾을 말로 넣는다(VS Code 와 같음). */
  function show() {
    if (!state.editing || !state.result) return;
    const active = document.activeElement;
    const selected = active?.tagName === 'TEXTAREA' ? active.value.slice(active.selectionStart, active.selectionEnd) : '';
    open = true;
    el('find-replace').hidden = false;
    // 여러 줄 선택은 찾을 말로 쓰지 않고, 찾기 칸의 maxLength까지만 넣는다.
    if (selected && !selected.includes('\n')) el('find-text').value = selected.slice(0, el('find-text').maxLength);
    el('find-text').focus();
    el('find-text').select();
    refresh();
  }

  /** 막대를 닫고 행 표시를 지운다. forget 이면 실행 취소 기록도 버린다(수정 모드가 끝날 때). */
  function close(forget = false) {
    if (forget) undo = null;
    dialog?.close();
    if (!open) return;
    open = false;
    found = [];
    current = -1;
    el('find-replace').hidden = true;
    for (const row of el('subtitle-rows').querySelectorAll('.find-match, .find-current')) row.classList.remove('find-match', 'find-current');
  }

  /** updateControls 가 부른다: 열기 버튼 표시, 수정 모드가 끝나면 닫기, 막대 버튼 상태. */
  function sync() {
    const button = el('find-replace-open');
    button.hidden = !state.editing;
    button.parentElement.classList.toggle('with-find', state.editing);   // 좁은 화면 격자에 열을 더한다(find-replace.css)
    button.disabled = state.busy || !state.result?.segments?.length;
    if (!state.editing) close(true);
    controls();
  }

  /** 막대의 입력·버튼·키보드를 연결한다. 요소가 없으면(단위 테스트) 아무것도 하지 않는다. */
  function bind() {
    if (!el('find-replace')) return;
    el('find-replace-open').onclick = show;
    el('find-previous').onclick = () => go(-1);
    el('find-next').onclick = () => go(1);
    el('replace-one').onclick = replaceOne;
    el('replace-all').onclick = showAll;
    el('replace-undo').onclick = revert;
    el('find-close').onclick = () => {
      close();
      el('find-replace-open').focus();
    };
    // 찾을 말을 바꾸면 첫 결과부터 다시 센다.
    el('find-text').oninput = () => {
      current = 0;
      refresh();
    };
    el('replace-text').oninput = controls;
    el('find-replace').addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
        el('find-replace-open').focus();
      }
      // 한글 조합 중의 Enter 는 글자 확정이므로 무시한다(keyCode 229는 IME 처리 중인 키를 뜻한다).
      // 찾기 칸 Enter는 다음(Shift+Enter는 이전), 바꿀 말 칸 Enter는 '바꾸기'다.
      if (event.key !== 'Enter' || event.isComposing || event.keyCode === 229) return;
      if (event.target === el('find-text')) {
        event.preventDefault();
        go(event.shiftKey ? -1 : 1);
      } else if (event.target === el('replace-text') && !el('replace-one').disabled) {
        event.preventDefault();
        replaceOne();
      }
    });
    // Ctrl+F·Ctrl+H: 수정 모드에서만 가로챈다. 한글 자판에서도 같게 동작하도록 key 대신 code 로 본다.
    document.addEventListener('keydown', event => {
      if (!state.editing || dialog || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      if (event.code !== 'KeyF' && event.code !== 'KeyH') return;
      event.preventDefault();
      show();
    });
  }

  bind();
  // 공개 이름. transcript.js·generation-controls.js와 테스트가 부른다. Object.freeze로 다른 파일이 바꿔 끼우지 못하게 한다.
  return Object.freeze({ refresh, sync, matches, replaceAt, allowed });
})();
