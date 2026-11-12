/*
 * korean-review.js - 수정 모드에서 사용자 사전(용어 사전)에 등록된 교정 대상을 자막 입력칸 위에 주황색으로 표시하고,
 *   누르면 초안에 교정을 적용한다.
 *
 * 화면에서 맡는 부분: #korean-review-notice(안내 줄, 자막 칸·곁 패널(.review-main) 바로 앞에 만든다),
 *   각 자막 입력칸을 감싸는 .review-editor(입력칸 뒤 강조 층 .review-backdrop + 제안 버튼 .review-hints).
 * API: POST /api/videos/{id}/review {revision, segments: [{id, text}]} → {dictionary_version, items: [{id, text, issues}]}
 *   한 번에 최대 8구간·2000자씩 나눠 보내고, 1000자가 넘는 구간은 검사하지 않는다(수동 확인 안내).
 * 원칙: 자동으로 저장하지 않는다. 교정은 초안(state.draft)에만 들어가고 사용자가 저장해야 반영된다.
 * 다른 파일과의 연결 (window.KoreanReview, app.js 뒤에 로드):
 *   attach(input, segment) - 자막 목록을 그릴 때 입력칸마다 감싸는 요소를 받아 간다.
 *   changed(id) - 입력칸 문구가 바뀌면 부른다(다시 검사 예약).
 *   sync() - 자막 목록을 다시 그린 뒤 부른다(수정 모드·영상·revision이 바뀌었으면 상태 초기화).
 *   learningExclusions() - 저장 뒤 사전 학습(dictionary-learning.js)에서 이미 사전 제안으로 고친 쌍을 빼려고 쓴다.
 *   'server-shutdown' 이벤트(server-control.js) - 진행 중 검사를 멈춘다.
 */
'use strict';
window.KoreanReview = (() => {
  const REVIEW_DELAY_MS = 650; // 입력이 멈춘 뒤 검사를 시작할 때까지 기다리는 시간
  const RESYNC_DELAY_MS = 50;
  const FEEDBACK_MS = 2200; // '교정을 적용했습니다' 같은 알림을 보여 주는 시간
  const MAX_SEGMENT_CHARS = 1000; // 이보다 긴 구간은 검사하지 않는다
  const MAX_BATCH_SEGMENTS = 8; // 한 요청에 보낼 최대 구간 수
  const MAX_BATCH_CHARS = 2000; // 한 요청에 보낼 최대 글자 수
  const MAX_RETRIES = 2; // 429(서버 혼잡) 재시도 횟수
  const RETRY_MS = 1200;
  const BATCH_PAUSE_MS = 60; // 요청 사이 쉬는 시간(서버 부담 완화)

  let key = ''; // 지금 검사 중인 범위 '영상ID:revision'. 수정 모드가 아니면 ''.
  let generation = 0; // key가 바뀔 때마다 증가. 늦게 온 응답이 다른 영상·revision에 섞이지 않게 비교한다.
  let cache = new Map(); // 구간 ID → 검사 결과 {id, text, issues}. text가 지금 입력값과 같을 때만 유효.
  let timer, running = false, controller;
  let message = ''; // 안내 줄의 검사 상태 문구
  let dictionaryVersion = ''; // 사전이 바뀌면 이전 결과를 버린다
  let feedback = '', feedbackTimer; // 잠깐 보여 주는 적용 결과 문구
  const pending = new Set(); // 다시 검사해야 하는 구간 ID
  const appliedPairs = new Set(); // 사용자가 제안으로 고친 [원문, 제안] JSON 문자열
  const wrappers = new Map(); // 구간 ID → {input, layer, inner, hints, observer, signature}

  // ─── 화면 그리기 ───

  /** 안내 줄을 만들거나 갱신한다. 수정 모드가 아니면 숨긴다. */
  function notice() {
    let noticeElement = document.getElementById('korean-review-notice');
    if (!noticeElement) {
      noticeElement = document.createElement('div');
      noticeElement.id = 'korean-review-notice';
      noticeElement.setAttribute('role', 'status');
      // 자막 칸과 곁 패널을 감싼 .review-main 위에 한 줄로 둔다(그 안에 넣으면 자막 칸 폭을 빼앗음).
      document.querySelector('.review-main').before(noticeElement);
    }
    noticeElement.hidden = !state.editing;
    noticeElement.textContent = '● 주황색 표시는 사용자 사전에 등록된 교정 대상입니다. 클릭하면 수정됩니다.' + (message ? ' ' + message : '') + (feedback ? ' ' + feedback : '');
  }

  /**
   * 한 구간의 강조 층과 제안 버튼을 다시 그린다.
   * 강조 층은 입력칸과 같은 글꼴·여백·스크롤 위치로 겹쳐 그려서 <mark>가 실제 글자 위에 오게 한다.
   * 주의: 결과의 text가 지금 입력값과 다르면(그새 사용자가 고쳤으면) 강조를 그리지 않는다.
   *   DOM은 createElement/textContent로만 만든다(자막 문구가 HTML로 해석되지 않게).
   */
  function paint(id) {
    const entry = wrappers.get(id);
    if (!entry || !entry.input.isConnected) return;
    const { input, layer, inner, hints } = entry;
    const result = cache.get(id);
    const issues = result?.text === input.value ? result.issues.filter(issue => validIssue(input.value, issue)) : [];
    const signature = JSON.stringify([input.value, issues]);
    if (entry.signature !== signature) {
      entry.signature = signature;
      inner.replaceChildren();
      hints.replaceChildren();
      // 겹치는 강조 범위는 하나로 합친다.
      const ranges = issues.map(issue => [issue.start, issue.end]).sort((a, b) => a[0] - b[0]);
      const merged = [];
      for (const range of ranges) {
        if (range[0] < 0 || range[1] > input.value.length || range[0] >= range[1]) continue;
        const last = merged.at(-1);
        if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1]);
        else merged.push([...range]);
      }
      let cursor = 0;
      for (const [from, to] of merged) {
        inner.append(document.createTextNode(input.value.slice(cursor, from)));
        const mark = document.createElement('mark');
        mark.textContent = input.value.slice(from, to);
        inner.append(mark);
        cursor = to;
      }
      // 끝의 폭 없는 공백: 마지막 줄바꿈 뒤에도 층 높이가 입력칸과 같게 한다.
      inner.append(document.createTextNode(input.value.slice(cursor) + '\u200b'));
      for (const issue of issues) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'review-hint';
        button.textContent = JSON.stringify(issue.original) + ' → ' + JSON.stringify(issue.suggestion);
        button.title = '클릭 또는 Enter로 초안에 적용 · ' + '용어 사전' + ' 제안: ' + JSON.stringify(issue.suggestion) + (issue.detail ? ' · ' + issue.detail : '');
        button.onclick = () => apply(id, input, result.text, issue);
        button.onkeydown = event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            if (!event.repeat) apply(id, input, result.text, issue);
          }
        };
        hints.append(button);
      }
    }
    const style = getComputedStyle(input);
    for (const name of ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'paddingTop', 'paddingBottom', 'paddingLeft', 'paddingRight', 'tabSize']) layer.style[name] = style[name];
    layer.style.width = input.clientWidth + 'px';
    layer.style.height = input.clientHeight + 'px';
    inner.style.transform = `translate(${-input.scrollLeft}px,${-input.scrollTop}px)`;
  }

  // ─── 제안 검증과 적용 ───

  /** 비교용 정규화: NFC, 폭 없는 문자 제거, 연속 공백 하나로. */
  function comparable(text) {
    return text.normalize('NFC').replace(/[\u200b\u2060\ufeff]/g, '').replace(/\s+/g, ' ').trim();
  }

  /**
   * 서버가 준 제안이 지금 문구에 그대로 적용 가능한지 검사한다.
   * 조건: 사전 출처, 범위가 문구 안, 그 자리의 글자가 original과 같음, 실제로 다른 문구로 바뀜,
   *   change(실제 바꿀 범위·문구)가 제안과 일치.
   */
  function validIssue(text, issue) {
    const change = issue.change;
    return issue.source === 'dictionary' && Number.isInteger(issue.start) && Number.isInteger(issue.end) && issue.start >= 0 && issue.end > issue.start && issue.end <= text.length && typeof issue.suggestion === 'string' && text.slice(issue.start, issue.end) === issue.original && comparable(issue.original) !== comparable(issue.suggestion) && change && change.start === issue.start && change.end === issue.end && change.replacement === issue.suggestion;
  }

  /** 안내 줄에 적용 결과 문구를 FEEDBACK_MS 동안 보여 준다. */
  function appliedMessage(value) {
    feedback = value;
    notice();
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => {
      feedback = '';
      notice();
    }, FEEDBACK_MS);
  }

  /**
   * 제안 하나를 입력칸 초안에 적용한다.
   * 호출: 제안 버튼 클릭 또는 Enter/Space
   * 입력: reviewedText - 이 제안을 만든 검사 시점의 문구
   * 출력: 입력칸 값이 바뀌고 input 이벤트로 state.draft가 갱신된다. 남은 제안은 위치를 옮겨 유지한다.
   * 주의: 한글 조합 중(data-composing)이거나 검사 뒤 문구가 바뀌었으면 적용하지 않고 다시 검사한다.
   *   execCommand('insertText')를 먼저 써서 브라우저 되돌리기(Ctrl+Z) 기록을 살린다.
   */
  function apply(id, input, reviewedText, issue) {
    if (!state.editing || !input.isConnected || wrappers.get(id)?.input !== input || input.dataset.composing) return;
    const before = input.value;
    const old = cache.get(id);
    const change = issue.change;
    if (before !== reviewedText || state.draft.get(id) !== before || !validIssue(before, issue)) {
      changed(id);
      appliedMessage('문구가 바뀌어 다시 검토합니다.');
      return;
    }
    const expected = before.slice(0, change.start) + change.replacement + before.slice(change.end);
    if (expected.length > input.maxLength) {
      appliedMessage('자막 최대 글자 수를 초과하여 적용하지 않았습니다.');
      return;
    }
    const top = input.scrollTop, left = input.scrollLeft;
    input.focus();
    input.setSelectionRange(change.start, change.end);
    // Chrome의 기본 글자 입력 명령은 textarea의 되돌리기 기록을 유지한다.
    try {
      document.execCommand('insertText', false, change.replacement);
    } catch {}
    // execCommand를 지원하지 않으면 직접 바꾼다(이때는 되돌리기 기록이 남지 않는다).
    if (input.value === before) {
      input.setRangeText(change.replacement, change.start, change.end, 'end');
    }
    if (input.value !== expected) {
      changed(id);
      appliedMessage('적용 결과를 확인해주세요.');
      return;
    }
    appliedPairs.add(JSON.stringify([issue.original, issue.suggestion]));
    if (state.draft.get(id) !== expected) input.dispatchEvent(new Event('input', { bubbles: true }));
    // 남은 제안: 바뀐 범위와 겹치면 버리고, 뒤에 있으면 글자 수 차이만큼 옮긴다.
    const delta = change.replacement.length - (change.end - change.start);
    const remaining = [];
    for (const candidate of old?.issues || []) {
      if (candidate === issue || candidate.start < change.end && candidate.end > change.start) continue;
      const shift = candidate.start >= change.end ? delta : 0;
      const moved = {
        ...candidate,
        start: candidate.start + shift,
        end: candidate.end + shift,
        change: {
          ...candidate.change,
          start: candidate.change.start + shift,
          end: candidate.change.end + shift
        },
        ...(candidate.spacing_edits ? {
          spacing_edits: candidate.spacing_edits.map(edit => ({ ...edit, start: edit.start + shift, end: edit.end + shift }))
        } : {})
      };
      if (validIssue(expected, moved)) remaining.push(moved);
    }
    cache.set(id, { id, text: expected, issues: remaining });
    pending.add(id);
    paint(id);
    input.scrollTop = top;
    input.scrollLeft = left;
    paint(id);
    clearTimeout(timer);
    timer = setTimeout(run, REVIEW_DELAY_MS);
    appliedMessage('교정을 초안에 적용했습니다. 변경 저장이 필요합니다.');
  }

  // ─── 입력칸 연결 ───

  /**
   * 자막 입력칸을 강조 층과 제안 영역으로 감싼 요소를 만들어 돌려준다.
   * 입력칸 노드 자체는 그대로 옮겨 넣는다(값·커서·한글 조합 상태 보존).
   * 한글 조합 시작(compositionstart)에는 결과를 버리고, 조합이 끝나면 다시 검사한다.
   */
  function attach(input, segment) {
    const wrapper = document.createElement('div');
    wrapper.className = 'review-editor';
    const viewport = document.createElement('div');
    viewport.className = 'review-input';
    const layer = document.createElement('div');
    layer.className = 'review-backdrop';
    layer.setAttribute('aria-hidden', 'true');
    const inner = document.createElement('div');
    layer.append(inner);
    const hints = document.createElement('div');
    hints.className = 'review-hints';
    viewport.append(layer, input);
    wrapper.append(viewport, hints);
    const old = wrappers.get(segment.id);
    old?.observer.disconnect();
    const observer = new ResizeObserver(() => paint(segment.id));
    wrappers.set(segment.id, { input, layer, inner, hints, observer });
    observer.observe(input);
    input.addEventListener('scroll', () => paint(segment.id));
    input.addEventListener('compositionstart', () => {
      input.dataset.composing = 'true';
      cache.delete(segment.id);
      paint(segment.id);
    });
    input.addEventListener('compositionend', () => {
      delete input.dataset.composing;
      changed(segment.id);
    });
    return wrapper;
  }

  /** 구간 문구가 바뀌었다: 결과를 버리고 REVIEW_DELAY_MS 뒤 다시 검사한다. */
  function changed(id) {
    cache.delete(id);
    pending.add(id);
    paint(id);
    clearTimeout(timer);
    timer = setTimeout(run, REVIEW_DELAY_MS);
  }

  /**
   * 수정 모드·영상·revision이 바뀌었으면 검사 상태를 모두 비우고 진행 중 요청을 취소한다.
   * 화면에서 사라진 입력칸의 관찰도 해제한다.
   */
  function sync() {
    const next = state.editing && state.result ? state.selected + ':' + state.result.job.revision : '';
    if (next !== key) {
      key = next;
      generation++;
      controller?.abort();
      cache.clear();
      pending.clear();
      appliedPairs.clear();
      message = '';
      feedback = '';
      dictionaryVersion = '';
    }
    for (const [id, entry] of wrappers) {
      if (!entry.input.isConnected) {
        entry.observer.disconnect();
        wrappers.delete(id);
      } else paint(id);
    }
    notice();
    clearTimeout(timer);
    if (key) timer = setTimeout(run, RESYNC_DELAY_MS);
  }

  // ─── 서버 검사 ───

  /**
   * 검사가 필요한 구간을 묶어 서버에 보내고 결과를 캐시에 넣는다. 더 보낼 구간이 없을 때까지 반복한다.
   * 주의:
   *   - running으로 동시에 하나만 돈다. generation이 바뀌면(영상·revision 변경) 결과를 버리고 멈춘다.
   *   - 응답이 왔을 때 그 구간 초안이 보낸 문구와 다르거나 한글 조합 중이면 결과를 쓰지 않는다.
   *   - 전역 api() 대신 fetch를 직접 쓴다. api()는 실패 시 상태 코드를 알려 주지 않아 429 재시도를
   *     할 수 없고, 실패 문구도 이 화면 전용('검토 불가 · …')과 다르며, AbortController 신호를
   *     sync()에서 끊어야 하기 때문이다. 헤더(토큰·JSON)는 api()와 같게 맞춘다.
   */
  async function run() {
    if (running || !key) return;
    running = true;
    const version = generation;
    let retries = 0;
    let tokenRetried = false;
    try {
      while (key && version === generation) {
        // ── 1. 보낼 구간 고르기 ──
        let length = 0;
        const segments = [];
        let skipped = 0;
        for (const segment of state.result.segments) {
          const text = state.draft.get(segment.id) ?? segment.saved_text;
          if (text.length > MAX_SEGMENT_CHARS) {
            skipped++;
            continue;
          }
          if (wrappers.get(segment.id)?.input.dataset.composing || cache.get(segment.id)?.text === text && !pending.has(segment.id)) continue;
          if (segments.length === MAX_BATCH_SEGMENTS || length + text.length > MAX_BATCH_CHARS) break;
          segments.push({ id: segment.id, text });
          length += text.length;
        }
        if (!segments.length) {
          const count = [...cache.values()].reduce((sum, item) => sum + item.issues.length, 0);
          message = '검토 완료 · ' + (count ? `검토 후보 ${count}개` : '검토할 후보 없음') + (skipped ? ` · 긴 구간 ${skipped}개는 수동 확인` : '');
          notice();
          break;
        }
        message = '검토 중 · 입력과 저장은 계속 가능합니다.';
        notice();

        // ── 2. 요청 ──
        controller = new AbortController();
        const response = await fetch(appURL(`/api/videos/${state.selected}/review`), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Workspace-Token': state.config.token },
          body: JSON.stringify({ revision: state.result.job.revision, segments }),
          signal: controller.signal
        }).catch(error => {
          // F3: 연결 실패는 'Failed to fetch' 대신 검토 불가 안내로. 취소(AbortError)는 그대로 둔다
          if (error.name === 'AbortError') throw error;
          throw new Error('검토 불가 · 편집과 저장은 계속 가능합니다.');
        });
        // 서버를 다시 켜면 토큰이 바뀐다. api()처럼 새 토큰을 받아 한 번만 다시 보낸다.
        if (response.status === 403 && !tokenRetried && await refreshToken()) {
          tokenRetried = true;
          continue;
        }
        if (response.status === 429 && retries++ < MAX_RETRIES) {
          await new Promise(resolve => setTimeout(resolve, RETRY_MS));
          continue;
        }
        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          throw new Error(typeof error.detail === 'string' ? error.detail : '검토 불가 · 편집과 저장은 계속 가능합니다.');
        }
        retries = 0;
        const result = await response.json();

        // ── 3. 결과 반영 (늦게 온 응답 검사) ──
        if (version !== generation || !key) break;
        if (dictionaryVersion && result.dictionary_version !== dictionaryVersion) {
          cache.clear();
          for (const id of wrappers.keys()) paint(id);
        }
        dictionaryVersion = result.dictionary_version;
        for (const item of result.items) {
          if (state.draft.get(item.id) === item.text && !wrappers.get(item.id)?.input.dataset.composing) {
            item.issues = item.issues.filter(issue => validIssue(item.text, issue));
            cache.set(item.id, item);
            pending.delete(item.id);
            paint(item.id);
          }
        }
        await new Promise(resolve => setTimeout(resolve, BATCH_PAUSE_MS));
      }
    } catch (error) {
      if (version === generation && key) {
        cache.clear();
        for (const id of wrappers.keys()) paint(id);
        message = error.message;
        notice();
      }
    } finally {
      running = false;
      // 도는 동안 범위가 바뀌었으면 새 범위로 다시 시작한다.
      if (key && version !== generation) timer = setTimeout(run, RESYNC_DELAY_MS);
    }
  }

  /** 사용자가 제안으로 고친 쌍(최대 1000개, 각 100자 이하) → [{incorrect, correct}] */
  function learningExclusions() {
    return [...appliedPairs].slice(0, 1000).map(value => {
      const [incorrect, correct] = JSON.parse(value);
      return { incorrect, correct };
    }).filter(pair => pair.incorrect.length <= 100 && pair.correct.length <= 100);
  }

  window.addEventListener('server-shutdown', () => {
    generation++;
    key = '';
    controller?.abort();
    clearTimeout(timer);
  });

  return { attach, changed, sync, learningExclusions };
})();
