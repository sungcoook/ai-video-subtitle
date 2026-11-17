/*
 * question-view.js - 자막 옆 곁 패널에 선택 영상의 문제를 목차별로 보여 준다(목차마다 상·중·하 3문항, 보기 2~5개).
 *
 * 화면에서 맡는 부분: 보기 버튼 #question-toggle(글자는 '문제'), 결과 칸 #question-view(#question-status·#question-list).
 * API: GET /api/videos/{id}/analysis/download?format=km101 - 다운로드 메뉴의 'JSON 다운로드'와 같은 내용이다.
 *   문항은 timeline_text[i].question_answer(AIHub 문항 형식: question, answer_1~5, answer, fib_info, question_level,
 *   question_script=근거 자막 원문, audio_start_time·audio_end_time, 방울 추가 verification='review'면 확인 필요 +
 *   verification_reasons=사유 코드)에 있다. 이 파일은 그 JSON 을 읽어 그리기만 한다.
 * 다른 파일과의 연결: transcript.js renderResult·app.js 가 window.QuestionView.sync()를 불러 선택 영상을 따라간다.
 *   곁 패널에는 하나만 보인다: 문제를 켜면 목차/요약·표·JSON을 닫고, 그쪽 패널이 열릴 때 close()로 문제를 닫는다.
 * 원칙: 글은 textContent로만 넣는다(HTML로 해석되지 않게). 버튼은 생성 범위가 '문제 생성'인 작업에서만 켠다.
 */
(() => {
  let active = false; // 문제 보기가 켜져 있는지
  let shown = ''; // 지금 칸에 그린 영상·상태 키(같으면 다시 받지 않음)
  let request = 0; // 요청마다 증가. 영상을 바꾼 뒤 늦게 온 응답을 버린다.
  // 검증 사유 코드(question_generation.py rule_reasons·solve_reason) → 화면 문구
  const REVIEW_REASONS = {
    answer_mismatch: '다시 풀어 보니 다른 보기가 정답으로 나왔어요',
    multiple_answers: '정답이 될 수 있는 보기가 여러 개예요',
    no_answer: '정답이 되는 보기를 찾지 못했어요',
    duplicate_question: '같은 목차의 다른 문제와 겹쳐요',
    evidence_mismatch: '정답 내용이 근거 자막에 보이지 않아요',
    banned_phrase: "'영상에서' 같은 표현이 남아 있어요",
    verify_failed: '자동 확인을 마치지 못했어요',
  };

  /** 문제 보기를 켜거나 끈다. 켜면 선택 영상의 문제를 받는다. */
  function setActive(on) {
    active = on;
    $('question-toggle').setAttribute('aria-pressed', String(on));
    $('question-view').hidden = !on;
    // 곁 패널에는 하나만: 열린 목차/요약 패널을 그 닫기 버튼으로 닫는다(포커스 처리는 analysis.js가 맡음).
    if (on && !$('overview').hidden) $('overview').querySelector('.overview-close').click();
    if (on) {
      window.JsonView?.close();
      window.ResultTable?.close();
    }
    shown = '';
    if (on) sync();
  }

  /** 태그 하나를 만든다. text 가 있으면 글자를 넣는다. */
  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  /** 'HH:MM:SS(.mmm)' → 화면 시각(1시간 미만이면 MM:SS). */
  function clock(value) {
    const [hours, minutes, seconds] = String(value).split('.')[0].split(':');
    return hours === '00' ? `${minutes}:${seconds}` : `${Number(hours)}:${minutes}:${seconds}`;
  }

  /** AIHub 문항 하나 → 카드. 정답 보기는 표시하고, 근거 자막 시각과 원문을 아래에 적는다. */
  function card(item, number) {
    const article = element('article', 'question-card');
    const meta = element('div', 'question-meta');
    meta.append(element('span', 'question-level', `난이도 ${item.question_level}`));
    if (item.fib_info === 'true') meta.append(element('span', 'question-kind', '옳지 않은 것 고르기'));
    const review = item.verification === 'review';
    if (review) meta.append(element('span', 'question-review', '확인 필요'));
    const text = element('p', 'question-text');
    text.append(element('span', 'question-number', `Q${number}`), document.createTextNode(item.question));
    const choices = element('ol', 'question-choices');
    const answers = new Set(item.answer || []);
    for (let index = 1; index <= 5; index++) {
      const choice = item[`answer_${index}`];
      if (!choice) continue;
      const row = element('li', 'question-choice');
      row.append(element('span', 'question-choice-number', String(index)), element('span', 'question-choice-text', choice));
      if (answers.has(index)) {
        row.dataset.answer = 'true';
        row.append(element('span', 'question-answer-badge', '정답'));
        row.setAttribute('aria-label', `${index}번 ${choice}, 정답`);
      }
      choices.append(row);
    }
    // 보기 바로 아래에 근거 자막 원문을 그대로 둔다. 모델 해설은 지어낼 수 있어 만들지 않는다(2026-11-16 사용자 지시).
    // 근거가 길면(실측 최대 1,289자) 카드가 패널을 덮어 처음에는 3줄만 보이고 '전체 보기'로 펼친다(2026-11-17 사용자 보고).
    const evidence = element('div', 'question-evidence');
    const head = element('div', 'question-evidence-head');
    const more = element('button', 'question-evidence-more', '전체 보기');
    more.type = 'button';
    more.hidden = true;   // render 가 원문이 3줄을 넘는지 잰 뒤에 보인다
    more.setAttribute('aria-expanded', 'false');
    more.addEventListener('click', () => {
      const open = evidence.toggleAttribute('data-open');
      more.textContent = open ? '접기' : '전체 보기';
      more.setAttribute('aria-expanded', String(open));
    });
    head.append(element('span', 'question-evidence-label',
                        `근거 자막 · ${clock(item.audio_start_time)} ~ ${clock(item.audio_end_time)}`), more);
    evidence.append(head, element('p', 'question-evidence-text', item.question_script));
    article.append(meta, text, choices, evidence);
    // 자동 검증에 걸린 문항은 지우지 않고 사유를 적어 사람이 보게 한다(검증 도입 전 문항은 verification 이 빈 값).
    if (review) {
      const reasons = (item.verification_reasons || []).map(code => REVIEW_REASONS[code] || code);
      article.append(element('p', 'question-review-note', `확인 필요 · ${reasons.join(' · ')}`));
    }
    return article;
  }

  /** km101 JSON → 목차별 묶음. [문항 수, 확인 필요 문항 수]를 돌려준다. */
  function render(data) {
    const list = $('question-list');
    list.replaceChildren();
    const timeline = data?.local?.[0]?.timeline_text || [];
    let total = 0;
    let review = 0;
    timeline.forEach((chapter, index) => {
      const section = element('section', 'question-chapter');
      const head = element('header', 'question-chapter-head');
      head.append(element('span', 'question-chapter-time', `${index + 1} · ${clock(chapter.timeline_start)} ~ ${clock(chapter.timeline_end)}`),
                  element('h4', 'question-chapter-title', chapter.timeline_title));
      section.append(head);
      const items = chapter.question_answer || [];
      if (!items.length) section.append(element('p', 'question-empty', '이 목차는 문제를 만들지 못했어요.'));
      items.forEach((item, at) => section.append(card(item, at + 1)));
      total += items.length;
      review += items.filter(item => item.verification === 'review').length;
      list.append(section);
    });
    // 3줄에 다 들어가는 근거는 펼칠 것이 없어 버튼을 숨긴 채 둔다. 칸이 보이는 동안 그리므로 바로 잴 수 있다.
    // shortcut: 창 너비가 바뀌면 다시 재지 않는다(버튼이 남거나 빠질 수 있음). 불편이 보고되면 ResizeObserver 로 다시 잰다.
    for (const text of list.querySelectorAll('.question-evidence-text')) {
      text.parentElement.querySelector('.question-evidence-more').hidden = text.scrollHeight <= text.clientHeight + 1;
    }
    return [total, review];
  }

  /** 선택 영상이 바뀌었거나 처리 상태가 바뀌었으면 그 영상의 문제를 다시 받아 그린다. */
  async function sync() {
    const job = !!state.batch?.make_questions && selectedJob();
    $('question-toggle').disabled = !job;
    if (!job && active) setActive(false);
    if (!active || !job) return;
    const key = [job.id, job.state, job.workflow_state, job.workflow_phase, job.revision].join(':');
    if (key === shown) return;
    shown = key;
    const token = ++request;
    $('question-status').textContent = '문제를 불러오고 있어요';
    $('question-list').replaceChildren();
    try {
      const data = await api(`/api/videos/${encodeURIComponent(job.id)}/analysis/download?format=km101`);
      if (token !== request) return;
      const [total, review] = render(data);
      const busy = String(job.workflow_phase || '').startsWith('question') && job.workflow_state !== 'failed';
      if (total) $('question-status').textContent = `${job.name} · 문제 ${total}개${review ? ` · 확인 필요 ${review}개` : ''}`;
      else {
        $('question-list').replaceChildren();
        $('question-status').textContent = busy ? '문제를 만들고 있어요. 다 만들면 여기에 보여요.'
          : '아직 만든 문제가 없어요. 처리가 끝나면 여기에 보여요.';
      }
    } catch (error) {
      if (token !== request) return;
      // 목차가 아직 없거나 낡았으면 서버가 409로 이유를 알려 준다.
      $('question-status').textContent = `목차가 준비되면 문제를 볼 수 있어요 · ${error.message}`;
    }
  }

  $('question-toggle').addEventListener('click', () => setActive(!active));

  window.QuestionView = { sync, close: () => active && setActive(false) };
})();
