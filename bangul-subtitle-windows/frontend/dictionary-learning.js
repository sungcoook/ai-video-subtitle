/*
 * dictionary-learning.js - 자막을 저장한 뒤, 사용자가 고친 표현을 사용자 사전에 추가할지 묻는 작은 패널.
 *
 * 화면에서 맡는 부분: #dictionary-learning 패널(#subtitle-body 바로 앞에 처음 쓸 때 만든다).
 * API:
 *   POST /api/videos/{id}/dictionary-candidates {revision, excluded_pairs} → {candidates, omitted, dictionary_version}
 *   POST /api/videos/{id}/dictionary-register {revision, dictionary_version, pairs, excluded_pairs} → {added}
 * 원칙: 자막 저장은 이미 끝난 뒤다. 이 패널이 실패해도 저장된 자막은 그대로다. 사용자가 고른 표현만 등록한다.
 * 다른 파일과의 연결 (window.DictionaryLearning, app.js 뒤에 로드):
 *   afterSave(job, revision, excluded) - 자막 저장 성공 뒤 부른다. excluded는 KoreanReview.learningExclusions()
 *     (사전 제안으로 이미 고친 쌍은 다시 묻지 않는다).
 *   sync() - 자막 목록을 다시 그린 뒤 부른다. 다른 영상·수정 모드·다른 revision이면 패널을 닫는다.
 */
'use strict';
window.DictionaryLearning = (() => {
  let context = null; // 지금 묻고 있는 저장 {job, revision, excluded, result, list}
  let version = 0; // 요청마다 증가. 늦게 온 응답이 닫힌 패널이나 다른 저장에 그려지지 않게 비교한다.
  let panel;

  // ─── 패널 뼈대 ───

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

  function sync() {
    if (context && (state.selected !== context.job || state.editing || state.result?.job.revision !== context.revision)) {
      version++;
      context = null;
      if (panel) panel.hidden = true;
    }
  }

  function status(message, error = false) {
    const statusElement = panel.querySelector('.learning-status');
    if (statusElement) {
      statusElement.textContent = message;
      statusElement.classList.toggle('error', error);
    }
  }

  function dismiss() {
    version++;
    context = null;
    panel.hidden = true;
  }

  function actions() {
    const row = document.createElement('div');
    row.className = 'learning-actions';
    return row;
  }

  function button(label, handler, primary = false) {
    const buttonElement = document.createElement('button');
    buttonElement.type = 'button';
    buttonElement.textContent = label;
    if (primary) buttonElement.className = 'primary';
    buttonElement.onclick = handler;
    return buttonElement;
  }

  /** 패널을 비우고 제목·'넘어가기' 버튼·설명·상태 줄을 다시 만든다. */
  function shell() {
    ensure().hidden = false;
    panel.replaceChildren();
    const head = document.createElement('div');
    head.className = 'learning-heading';
    const title = document.createElement('strong');
    title.textContent = '수정한 표현을 사전에 추가할까요?';
    head.append(title, button('넘어가기', dismiss));
    panel.append(head);
    const help = document.createElement('p');
    help.textContent = '선택한 표현은 다른 영상에도 교정 제안으로 표시됩니다. 자막은 이미 저장되었습니다.';
    panel.append(help);
    const message = document.createElement('p');
    message.className = 'learning-status';
    message.setAttribute('role', 'status');
    panel.append(message);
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
      const result = await api(`/api/videos/${current.job}/dictionary-candidates`, {
        method: 'POST',
        body: JSON.stringify({ revision: current.revision, excluded_pairs: current.excluded })
      });
      if (request !== version || context !== current) return;
      if (!result.candidates.length) {
        dismiss();
        return;
      }
      current.result = result;
      status(result.omitted ? '후보가 많아 우선 50개를 표시합니다.' : '추가할 표현만 선택해주세요.');
      const list = document.createElement('div');
      list.className = 'learning-list';
      const register = button('선택 항목 추가', () => add(register), true);
      register.disabled = true;
      for (const item of result.candidates) {
        const label = document.createElement('label');
        label.className = 'learning-item';
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.onchange = () => {
          register.disabled = !list.querySelector('input:checked');
        };
        const text = document.createElement('span');
        text.textContent = `${item.incorrect} → ${item.correct}`;
        label.title = `저장 전: ${item.before}\n저장 후: ${item.after}`;
        label.append(check, text);
        list.append(label);
      }
      current.list = list;
      panel.append(list);
      const row = actions();
      row.append(register);
      panel.append(row);
    } catch (error) {
      if (request === version && context === current) {
        status('자막 저장은 완료됐습니다. ' + error.message, true);
        const row = actions();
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
    const pairs = current.result.candidates.filter((_, index) => current.list.querySelectorAll('input')[index].checked).map(({ incorrect, correct }) => ({ incorrect, correct }));
    if (!pairs.length) return;
    register.disabled = true;
    for (const input of current.list.querySelectorAll('input')) input.disabled = true;
    panel.querySelector('.learning-heading button').disabled = true;
    status('선택한 표현을 사전에 추가하고 있습니다.');
    try {
      const result = await api(`/api/videos/${current.job}/dictionary-register`, {
        method: 'POST',
        body: JSON.stringify({
          revision: current.revision,
          dictionary_version: current.result.dictionary_version,
          pairs,
          excluded_pairs: current.excluded
        })
      });
      if (request !== version || context !== current) return;
      shell();
      panel.querySelector('strong').textContent = result.added ? `사전에 ${result.added}개 추가했습니다.` : '이미 사전에 등록된 표현입니다.';
      panel.querySelector('.learning-heading button').textContent = '닫기';
      status('다음 자막 검토부터 적용됩니다.');
    } catch (error) {
      if (request === version && context === current) {
        panel.querySelector('.learning-heading button').disabled = false;
        status('사전에는 추가하지 못했습니다. 자막 저장은 유지됩니다. ' + error.message, true);
        const row = actions();
        row.append(button('다시 확인', load));
        panel.append(row);
      }
    }
  }

  function afterSave(job, revision, excluded) {
    context = { job, revision, excluded };
    load();
  }

  return { afterSave, sync };
})();
