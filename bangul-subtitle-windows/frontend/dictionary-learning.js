/*
 * dictionary-learning.js - 자막을 저장한 뒤, 사용자가 고친 표현을 사용자 사전에 추가할지 묻는 작은 패널.
 *
 * 화면에서 맡는 부분: #dictionary-learning 패널(자막 칸·곁 패널을 감싼 .review-main 바로 앞에 처음 쓸 때 만든다).
 * API (video_routes.py → dictionary_learning.py):
 *   POST /api/videos/{id}/dictionary-candidates {revision, excluded_pairs}
 *     → {revision, dictionary_version, candidates: [{incorrect, correct, before, after}] 최대 50개, omitted: 남은 수}
 *     방금 저장한 revision과 그 직전 revision을 비교해 후보를 만든다. 사전·DB를 바꾸지 않는다.
 *   POST /api/videos/{id}/dictionary-register {revision, dictionary_version, pairs, excluded_pairs} → {added, already_present}
 *     고른 쌍을 사용자 사전 CSV에 추가한다(서버가 백업 뒤 바꿔 쓴다). 사전이 바뀌었으면 409.
 * 원칙: 자막 저장은 이미 끝난 뒤다. 이 패널이 실패해도 저장된 자막은 그대로다. 사용자가 고른 표현만 등록한다.
 * 다른 파일과의 연결 (window.DictionaryLearning, app.js 뒤에 로드):
 *   afterSave(job, revision, excluded) - 자막 저장 성공 뒤 부른다. excluded는 KoreanReview.learningExclusions()
 *     (사전 제안으로 이미 고친 쌍은 다시 묻지 않는다).
 *   sync() - 자막 목록을 다시 그린 뒤 부른다. 다른 영상·수정 모드·다른 revision이면 패널을 닫는다.
 *   두 함수 모두 transcript.js가 부른다(afterSave는 save에서 문구 변경이 있을 때, sync는 renderResult 끝에서).
 *   쓰는 전역: app.js의 state·node·api.
 * 왜 따로 있는가: 저장 흐름(transcript.js save)과 떼어 두어, 이 패널이 실패하거나 사용자가 넘겨도 저장 결과에 영향이 없게 한다.
 * 전체 흐름에서의 위치: 검토·수정 단계의 마지막(저장 뒤). 등록한 표현은 korean-review.js의 다음 검사부터 교정 제안으로 쓰인다.
 */
'use strict';
window.DictionaryLearning = (() => {
  let context = null; // 지금 묻고 있는 저장 {job, revision, excluded, result, list}
  let version = 0; // 요청마다 증가. 늦게 온 응답이 닫힌 패널이나 다른 저장에 그려지지 않게 비교한다.
  let panel; // #dictionary-learning 요소. 처음 필요할 때 ensure가 만든다

  // ─── 패널 뼈대 ───

  /** 패널 요소를 돌려준다. 없으면 숨긴 상태로 만들어 .review-main 앞에 넣는다. */
  function ensure() {
    if (!panel) {
      panel = document.createElement('section');
      panel.id = 'dictionary-learning';
      panel.hidden = true;
      panel.setAttribute('aria-label', '수정한 표현 사전 등록');
      document.querySelector('.review-main').before(panel); // 자막 칸·곁 패널 위 한 줄
    }
    return panel;
  }

  /**
   * 묻던 저장과 화면이 더 이상 맞지 않으면 패널을 닫는다: 다른 영상을 골랐거나, 다시 수정 모드에 들어갔거나,
   * 그 영상의 revision이 바뀌었을 때. version을 올려 진행 중 요청의 늦은 응답도 버린다.
   */
  function sync() {
    if (context && (state.selected !== context.job || state.editing || state.result?.job.revision !== context.revision)) {
      version++;
      context = null;
      if (panel) panel.hidden = true;
    }
  }

  /** 상태 줄(.learning-status) 문구를 바꾼다. error면 오류 모양으로 보인다. */
  function status(message, error = false) {
    const statusElement = panel.querySelector('.learning-status');
    if (statusElement) {
      statusElement.textContent = message;
      statusElement.classList.toggle('error', error);
    }
  }

  /** '넘어가기'·'닫기': 패널을 닫고 진행 중 요청 결과를 버린다. 아무것도 등록하지 않는다. */
  function dismiss() {
    version++;
    context = null;
    panel.hidden = true;
  }

  /** 패널 안 버튼을 만든다. primary면 강조 모양(.primary). */
  function button(label, handler, primary = false) {
    const buttonElement = node('button', primary ? 'primary' : '', label);
    buttonElement.type = 'button';
    buttonElement.onclick = handler;
    return buttonElement;
  }

  /** 패널을 비우고 제목·'넘어가기' 버튼·설명·상태 줄을 다시 만든다. */
  function shell() {
    ensure().hidden = false;
    panel.replaceChildren();
    const head = node('div', 'learning-heading');
    head.append(node('strong', '', '수정한 표현을 사전에 추가할까요?'), button('넘어가기', dismiss));
    const message = node('p', 'learning-status');
    message.setAttribute('role', 'status');
    panel.append(head, node('p', '', '선택한 표현은 다른 영상에도 교정 제안으로 표시됩니다. 자막은 이미 저장되었습니다.'), message);
  }

  // ─── 후보 불러오기와 등록 ───

  /**
   * 저장 전후 문구를 비교한 등록 후보를 받아 체크 목록으로 보여 준다. 후보가 없으면 패널을 닫는다.
   * 실패하면 '다시 확인' 버튼을 둔다.
   */
  async function load() {
    const current = context;
    const request = ++version;
    shell();
    status('등록할 표현을 확인하고 있습니다.');
    try {
      const result = await api(`/api/videos/${encodeURIComponent(current.job)}/dictionary-candidates`, {
        method: 'POST',
        body: JSON.stringify({ revision: current.revision, excluded_pairs: current.excluded })
      });
      if (request !== version || context !== current) return;
      if (!result.candidates.length) {
        dismiss();
        return;
      }
      current.result = result;
      // 서버는 후보를 최대 50개(dictionary_learning.MAX_CANDIDATES)만 보내고 나머지 개수를 omitted로 알려 준다.
      status(result.omitted ? '후보가 많아 우선 50개를 표시합니다.' : '추가할 표현만 선택해주세요.');
      const list = node('div', 'learning-list');
      const register = button('선택 항목 추가', () => add(register), true);
      register.disabled = true;
      for (const item of result.candidates) {
        const label = node('label', 'learning-item');
        const check = node('input');
        check.type = 'checkbox';
        check.onchange = () => {
          register.disabled = !list.querySelector('input:checked');
        };
        // 마우스를 올리면 그 표현이 나온 자막의 저장 전·후 문구를 보여 준다.
        label.title = `저장 전: ${item.before}\n저장 후: ${item.after}`;
        label.append(check, node('span', '', `${item.incorrect} → ${item.correct}`));
        list.append(label);
      }
      current.list = list;
      panel.append(list);
      const row = node('div', 'learning-actions');
      row.append(register);
      panel.append(row);
    } catch (error) {
      if (request === version && context === current) {
        status('자막 저장은 완료됐습니다. ' + error.message, true);
        const row = node('div', 'learning-actions');
        row.append(button('다시 확인', load));
        panel.append(row);
      }
    }
  }

  /**
   * 체크한 후보만 사전에 등록한다. 요청 중에는 체크·버튼을 잠근다.
   * dictionary_version을 함께 보내 그사이 사전이 바뀌었으면 서버가 거절하게 한다.
   */
  async function add(register) {
    const current = context;
    if (!current?.result) return;
    const request = ++version;
    // 체크박스는 후보와 같은 순서로 만들었으므로 위치로 짝을 맞춘다.
    const pairs = current.result.candidates.filter((_, index) => current.list.querySelectorAll('input')[index].checked).map(({ incorrect, correct }) => ({ incorrect, correct }));
    if (!pairs.length) return;
    register.disabled = true;
    for (const input of current.list.querySelectorAll('input')) input.disabled = true;
    panel.querySelector('.learning-heading button').disabled = true;
    status('선택한 표현을 사전에 추가하고 있습니다.');
    try {
      const result = await api(`/api/videos/${encodeURIComponent(current.job)}/dictionary-register`, {
        method: 'POST',
        body: JSON.stringify({
          revision: current.revision,
          dictionary_version: current.result.dictionary_version,
          pairs,
          excluded_pairs: current.excluded
        })
      });
      if (request !== version || context !== current) return;
      // 결과 화면: 제목을 결과 문구로, '넘어가기' 버튼을 '닫기'로 바꾼다. added가 0이면 고른 쌍이 모두 이미 사전에 있었다.
      shell();
      panel.querySelector('strong').textContent = result.added ? `사전에 ${result.added}개 추가했습니다.` : '이미 사전에 등록된 표현입니다.';
      panel.querySelector('.learning-heading button').textContent = '닫기';
      status('다음 자막 검토부터 적용됩니다.');
    } catch (error) {
      if (request === version && context === current) {
        panel.querySelector('.learning-heading button').disabled = false;
        // 체크·등록 버튼은 잠긴 채 두고 '다시 확인'으로 후보를 새로 받게 한다(사전이 바뀌었을 수 있다).
        status('사전에는 추가하지 못했습니다. 자막 저장은 유지됩니다. ' + error.message, true);
        const row = node('div', 'learning-actions');
        row.append(button('다시 확인', load));
        panel.append(row);
      }
    }
  }

  /**
   * 자막 저장이 성공한 뒤 부른다(transcript.js save).
   * 입력: job - 영상 ID, revision - 방금 저장된 revision, excluded - [{incorrect, correct}] 후보에서 뺄 쌍
   */
  function afterSave(job, revision, excluded) {
    context = { job, revision, excluded };
    load();
  }

  // 공개 이름. transcript.js가 이 이름으로 부른다.
  return { afterSave, sync };
})();
