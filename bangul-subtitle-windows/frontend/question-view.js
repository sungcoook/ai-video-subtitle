/*
 * question-view.js - 자막 옆 곁 패널에 선택 영상의 문제를 목차별로 보여 준다(목차마다 상·중·하 3문항, 보기 2~5개).
 *
 * 화면에서 맡는 부분: 보기 버튼 #question-toggle(글자는 '문제'), 결과 칸 #question-view(#question-status·#question-list).
 * API: GET /api/videos/{id}/analysis/download?format=km101 - 다운로드 메뉴의 'JSON 다운로드'와 같은 내용이다.
 *   문항은 timeline_text[i].question_answer(AIHub 문항 형식: question, answer_1~5, answer, fib_info, question_level,
 *   question_script=근거 자막 원문, audio_start_time·audio_end_time, 방울 추가 verification='review'면 확인 필요 +
 *   verification_reasons=사유 코드)에 있다. 이 파일은 그 JSON 을 읽어 그리기만 한다.
 * 다른 파일과의 연결: 켜고 끄기·받아 오기 뼈대는 analysis.js의 sidePanel이다(그래서 index.html에서 analysis.js 뒤에 로드).
 *   transcript.js renderResult 끝과 app.js의 SSE 메시지 처리 끝이 window.QuestionView.sync()를 불러 선택 영상을 따라간다.
 *   watchPhase가 켜져 있어 처리 단계(workflow_phase)가 문제 생성으로 넘어갈 때도 다시 받는다.
 *   tests/whitebox-frontend.spec.cjs·tests/css-snapshot.cjs도 sync()를 직접 부른다.
 *   곁 패널에는 하나만 보인다: 문제를 켜면 목차/요약·표·JSON을 닫고, 그쪽 패널이 열릴 때 close()로 문제를 닫는다.
 * 원칙: 글은 textContent로만 넣는다(HTML로 해석되지 않게). 버튼은 생성 범위가 '문제 생성'인 작업에서만 켠다.
 */
(() => {
  // 검증 사유 코드(question_generation.py rule_reasons·solve_reason) → 화면 문구
  // negative_question은 서버가 결과에서 문항을 빼므로 여기 없다. 모르는 코드는 card가 코드 그대로 보인다.
  const REVIEW_REASONS = {
    answer_mismatch: '다시 풀어 보니 다른 보기가 정답으로 나왔어요',
    multiple_answers: '정답이 될 수 있는 보기가 여러 개예요',
    no_answer: '정답이 되는 보기를 찾지 못했어요',
    duplicate_question: '같은 목차의 다른 문제와 겹쳐요',
    evidence_mismatch: '정답 내용이 근거 자막에 보이지 않아요',
    banned_phrase: "'영상에서' 같은 표현이 남아 있어요",
    verify_failed: '자동 확인을 마치지 못했어요',
  };

  /** 'HH:MM:SS(.mmm)' → 화면 시각(1시간 미만이면 MM:SS). */
  function clock(value) {
    const [hours, minutes, seconds] = String(value).split('.')[0].split(':');
    return hours === '00' ? `${minutes}:${seconds}` : `${Number(hours)}:${minutes}:${seconds}`;
  }

  /**
   * AIHub 문항 하나 → 카드. 정답 보기는 표시하고, 근거 자막 시각과 원문을 아래에 적는다.
   * 입력: item - question_answer 한 개(answer는 정답 보기 번호 배열, fib_info는 문자열 'true'/'false'),
   *   number - 목차 안 문항 순서(1부터). 출력: article 요소.
   */
  function card(item, number) {
    const article = node('article', 'question-card');
    const meta = node('div', 'question-meta');
    meta.append(node('span', 'question-level', `난이도 ${item.question_level}`));
    if (item.fib_info === 'true') meta.append(node('span', 'question-kind', '옳지 않은 것 고르기'));
    const review = item.verification === 'review';
    if (review) meta.append(node('span', 'question-review', '확인 필요'));
    const text = node('p', 'question-text');
    text.append(node('span', 'question-number', `Q${number}`), document.createTextNode(item.question));
    const choices = node('ol', 'question-choices');
    const answers = new Set(item.answer || []);
    for (let index = 1; index <= 5; index++) {
      const choice = item[`answer_${index}`];
      if (!choice) continue;
      const row = node('li', 'question-choice');
      row.append(node('span', 'question-choice-number', String(index)), node('span', 'question-choice-text', choice));
      if (answers.has(index)) {
        row.dataset.answer = 'true';
        row.append(node('span', 'question-answer-badge', '정답'));
        row.setAttribute('aria-label', `${index}번 ${choice}, 정답`);
      }
      choices.append(row);
    }
    // 보기 바로 아래에 근거 자막 원문을 그대로 둔다. 모델 해설은 지어낼 수 있어 만들지 않는다(2026-11-16 사용자 지시).
    // 근거가 길면(실측 최대 1,289자) 카드가 패널을 덮어 처음에는 3줄만 보이고 '전체 보기'로 펼친다(2026-11-17 사용자 보고).
    const evidence = node('div', 'question-evidence');
    const head = node('div', 'question-evidence-head');
    const more = node('button', 'question-evidence-more', '전체 보기');
    more.type = 'button';
    more.hidden = true;   // render 가 원문이 3줄을 넘는지 잰 뒤에 보인다
    more.setAttribute('aria-expanded', 'false');
    more.addEventListener('click', () => {
      const open = evidence.toggleAttribute('data-open');
      more.textContent = open ? '접기' : '전체 보기';
      more.setAttribute('aria-expanded', String(open));
    });
    head.append(node('span', 'question-evidence-label',
                        `근거 자막 · ${clock(item.audio_start_time)} ~ ${clock(item.audio_end_time)}`), more);
    evidence.append(head, node('p', 'question-evidence-text', item.question_script));
    article.append(meta, text, choices, evidence);
    // 자동 검증에 걸린 문항은 지우지 않고 사유를 적어 사람이 보게 한다(검증 도입 전 문항은 verification 이 빈 값).
    if (review) {
      const reasons = (item.verification_reasons || []).map(code => REVIEW_REASONS[code] || code);
      article.append(node('p', 'question-review-note', `확인 필요 · ${reasons.join(' · ')}`));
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
      const section = node('section', 'question-chapter');
      const head = node('header', 'question-chapter-head');
      head.append(node('span', 'question-chapter-time', `${index + 1} · ${clock(chapter.timeline_start)} ~ ${clock(chapter.timeline_end)}`),
                  node('h4', 'question-chapter-title', chapter.timeline_title));
      section.append(head);
      const items = chapter.question_answer || [];
      if (!items.length) section.append(node('p', 'question-empty', '이 목차는 문제를 만들지 못했어요.'));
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

  window.QuestionView = sidePanel({
    toggle: 'question-toggle',
    panel: 'question-view',
    format: 'km101',
    watchPhase: true,
    eligible: () => Boolean(state.batch?.make_questions),
    loading() {
      $('question-status').textContent = '문제를 불러오고 있어요';
      $('question-list').replaceChildren();
    },
    loaded(job, data) {
      const [total, review] = render(data);
      // 처리 단계가 question으로 시작하고 실패가 아니면 아직 만드는 중으로 본다(문항 0개일 때 안내 문구만 다르다).
      const busy = String(job.workflow_phase || '').startsWith('question') && job.workflow_state !== 'failed';
      if (total) $('question-status').textContent = `${job.name} · 문제 ${total}개${review ? ` · 확인 필요 ${review}개` : ''}`;
      else {
        $('question-list').replaceChildren();
        $('question-status').textContent = busy ? '문제를 만들고 있어요. 다 만들면 여기에 보여요.'
          : '아직 만든 문제가 없어요. 처리가 끝나면 여기에 보여요.';
      }
    },
    failed(job, error) {
      $('question-status').textContent = `목차가 준비되면 문제를 볼 수 있어요 · ${error.message}`;
    }
  });
})();
