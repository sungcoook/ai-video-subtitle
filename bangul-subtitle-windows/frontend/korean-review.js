/*
 * korean-review.js - 수정 모드에서 사용자 사전(용어 사전)에 등록된 교정 대상을 자막 입력칸 위에 주황색으로 표시하고,
 *   누르면 초안에 교정을 적용한다.
 *
 * 화면에서 맡는 부분: #korean-review-notice(안내 줄, 자막 칸·곁 패널(.review-main) 바로 앞에 만든다),
 *   각 자막 입력칸을 감싸는 .review-editor(입력칸 뒤 강조 층 .review-backdrop + 제안 버튼 .review-hints).
 * API: POST /api/videos/{id}/review {revision, segments: [{id, text}]} → {items: [{id, text, issues}], engine, advisory, dictionary_version}
 *   (video_routes.py → korean_review.KoreanReview.review, 사용자 사전 term_dictionary로 찾는다. DB에 쓰지 않는다)
 *   한 번에 최대 8구간·2000자씩 나눠 보내고, 1000자가 넘는 구간은 검사하지 않는다(수동 확인 안내).
 *   이 상한은 서버 ReviewBody(최대 8줄, 줄당 1000자)·REVIEW_MAX_TOTAL_CHARS와 맞춘 값이다. 넘으면 서버가 400을 준다.
 *   issue 한 개: {source: 'dictionary', start, end, original, suggestion, detail, change: {start, end, replacement}, spacing_edits?}
 *   (start·end는 문구 안 UTF-16 글자 위치)
 * 원칙: 자동으로 저장하지 않는다. 교정은 초안(state.draft)에만 들어가고 사용자가 저장해야 반영된다.
 * 다른 파일과의 연결 (window.KoreanReview, app.js 뒤에 로드):
 *   attach(input, segment) - transcript.js editableSegment가 자막 목록을 그릴 때 입력칸마다 감싸는 요소를 받아 간다.
 *   changed(id) - transcript.js 입력칸 input 처리기가 문구가 바뀌면 부른다(다시 검사 예약).
 *   sync() - transcript.js가 자막 목록을 다시 그린 뒤(renderResult)와 저장 뒤 부른다(수정 모드·영상·revision이 바뀌었으면 상태 초기화).
 *   learningExclusions() - transcript.js save가 저장 직전에 받아 DictionaryLearning.afterSave(dictionary-learning.js)로 넘긴다.
 *     사전 학습 후보에서 이미 사전 제안으로 고친 쌍을 빼기 위해서다.
 *   'server-shutdown' 이벤트(server-control.js) - 진행 중 검사를 멈춘다.
 *   쓰는 전역: app.js의 state·node·appURL·draftText·refreshToken.
 * 왜 따로 있는가: 입력칸 위 강조 층·제안 버튼·묶음 요청·늦은 응답 버리기는 자막 행 그리기(transcript.js)와 관심사가 달라 분리했다.
 *   이 파일이 없으면(window.KoreanReview가 없으면) transcript.js는 입력칸만 그대로 붙이고 사전 교정 표시가 없다.
 * 전체 흐름에서의 위치: 처리가 끝난 영상의 검토·수정 단계. 저장 뒤 사전 학습(dictionary-learning.js)으로 이어진다.
 */
'use strict';
window.KoreanReview = (() => {
  const REVIEW_DELAY_MS = 650; // 입력이 멈춘 뒤 검사를 시작할 때까지 기다리는 시간
  const RESYNC_DELAY_MS = 50; // 목록을 다시 그린 뒤·범위가 바뀐 뒤 검사를 다시 시작할 때까지(그리기와 겹치지 않게 잠깐 미룬다)
  const FEEDBACK_MS = 2200; // '교정을 적용했습니다' 같은 알림을 보여 주는 시간
  const MAX_SEGMENT_CHARS = 1000; // 이보다 긴 구간은 검사하지 않는다
  const MAX_BATCH_SEGMENTS = 8; // 한 요청에 보낼 최대 구간 수
  const MAX_BATCH_CHARS = 2000; // 한 요청에 보낼 최대 글자 수
  const MAX_RETRIES = 2; // 429(서버 혼잡) 재시도 횟수
  const RETRY_MS = 1200; // 429 뒤 다시 보낼 때까지 기다리는 시간
  const BATCH_PAUSE_MS = 60; // 요청 사이 쉬는 시간(서버 부담 완화)

  let key = ''; // 지금 검사 중인 범위 '영상ID:revision'. 수정 모드가 아니면 ''.
  let generation = 0; // key가 바뀔 때마다 증가. 늦게 온 응답이 다른 영상·revision에 섞이지 않게 비교한다.
  let cache = new Map(); // 구간 ID → 검사 결과 {id, text, issues}. text가 지금 입력값과 같을 때만 유효.
  let timer, running = false, controller; // timer: 예약된 run, running: run 실행 중, controller: 진행 중 요청 취소용 AbortController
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
    // signature가 같으면(문구·제안이 그대로면) 강조·버튼 DOM을 다시 만들지 않고 위치·크기만 맞춘다.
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
        inner.append(node('mark', '', input.value.slice(from, to)));
        cursor = to;
      }
      // 끝의 폭 없는 공백: 마지막 줄바꿈 뒤에도 층 높이가 입력칸과 같게 한다.
      inner.append(document.createTextNode(input.value.slice(cursor) + '\u200b'));
      for (const issue of issues) {
        const button = node('button', 'review-hint', JSON.stringify(issue.original) + ' → ' + JSON.stringify(issue.suggestion));
        button.type = 'button';
        button.title = '클릭 또는 Enter로 초안에 적용 · 용어 사전 제안: ' + JSON.stringify(issue.suggestion) + (issue.detail ? ' · ' + issue.detail : '');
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
    // 강조 층을 입력칸과 같은 글꼴·여백·크기로 맞추고, 입력칸 스크롤만큼 반대로 옮겨 글자 위치를 일치시킨다.
    const style = getComputedStyle(input);
    for (const name of ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'paddingTop', 'paddingBottom', 'paddingLeft', 'paddingRight', 'tabSize']) layer.style[name] = style[name];
    layer.style.width = input.clientWidth + 'px';
    layer.style.height = input.clientHeight + 'px';
    inner.style.transform = `translate(${-input.scrollLeft}px,${-input.scrollTop}px)`;
  }

  // ─── 제안 검증과 적용 ───

  /** 비교용 정규화: NFC, 폭 없는 문자 제거, 연속 공백 하나로. */
  function comparable(text) {
    // U+200B(폭 없는 공백)·U+2060(단어 결합자)·U+FEFF(BOM)는 보이지 않아 같은 문구로 본다.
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
    // input.maxLength는 transcript.js가 MAX_CAPTION_LENGTH(10000)로 정한 입력칸 상한이다.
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
    // setRangeText는 input 이벤트를 내지 않으므로 초안이 아직 옛 값이면 직접 보내 transcript.js 입력 처리를 태운다.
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
    // 옮긴 제안을 바로 보이되 pending에 넣어 서버 검사를 다시 받는다(옮긴 결과는 임시값이다).
    cache.set(id, { id, text: expected, issues: remaining });
    pending.add(id);
    paint(id);
    // focus·insertText로 바뀐 스크롤 위치를 되돌리고, 그 위치에 맞춰 강조 층을 한 번 더 맞춘다.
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
    const wrapper = node('div', 'review-editor');
    const viewport = node('div', 'review-input');
    const layer = node('div', 'review-backdrop');
    layer.setAttribute('aria-hidden', 'true');
    const inner = node('div');
    layer.append(inner);
    const hints = node('div', 'review-hints');
    viewport.append(layer, input);
    wrapper.append(viewport, hints);
    // 같은 구간을 다시 그리면 이전 입력칸의 크기 관찰을 끊는다(입력칸 크기가 바뀌면 강조 층을 다시 맞춘다).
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
          const text = draftText(segment);
          if (text.length > MAX_SEGMENT_CHARS) {
            skipped++;
            continue;
          }
          // 한글 조합 중이거나, 지금 문구로 이미 검사했고 다시 검사할 표시가 없으면 건너뛴다.
          if (wrappers.get(segment.id)?.input.dataset.composing || cache.get(segment.id)?.text === text && !pending.has(segment.id)) continue;
          // 묶음이 가득 차면 이번 요청은 여기까지 보내고 나머지는 다음 반복에서 보낸다.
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
        const response = await fetch(appURL(`/api/videos/${encodeURIComponent(state.selected)}/review`), {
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
        // 그사이 사전이 바뀌었으면(다른 화면에서 사전 등록 등) 옛 사전으로 만든 결과를 모두 버린다.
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

  /**
   * 사용자가 제안으로 고친 쌍(최대 1000개, 각 100자 이하) → [{incorrect, correct}]
   * 1000개·100자 상한은 서버 DictionaryCandidatesBody.excluded_pairs(최대 1000개)·DictionaryPair(최대 100자)와 맞춘 것이다. 넘는 쌍을 보내면 요청 전체가 거부된다.
   */
  function learningExclusions() {
    return [...appliedPairs].slice(0, 1000).map(value => {
      const [incorrect, correct] = JSON.parse(value);
      return { incorrect, correct };
    }).filter(pair => pair.incorrect.length <= 100 && pair.correct.length <= 100);
  }

  // 서버 종료가 받아들여지면 범위를 비우고 요청·타이머를 멈춘다(종료 중인 서버에 검사를 계속 보내지 않게).
  window.addEventListener('server-shutdown', () => {
    generation++;
    key = '';
    controller?.abort();
    clearTimeout(timer);
  });

  // 공개 이름. transcript.js가 이 이름으로 부른다.
  return { attach, changed, sync, learningExclusions };
})();
