// live-typing.js - 처리 중 화면 왼쪽 칸: 인식된 자막을 한 글자씩 적는 실시간 미리보기.
//
// 왜 '글자 단위인 척'인가:
//   faster-whisper 는 디코딩 창(최대 30초 음성) 하나를 다 푼 뒤 그 창의 문장 몇 개를 한꺼번에 내준다.
//   서버는 그 글을 처리 현황 SSE(job.heard·heard_count·heard_epoch)에 싣고, 여기서는 묶음을 글자로 쪼개
//   다음 묶음이 올 때까지 끊기지 않게 속도를 맞춰 적는다. 묶음 간격이 곧 인식 속도라 GPU가 빠르면 빨리 적힌다.
// 주의: 미리보기 글은 최종 자막과 다를 수 있다(완료 때 큐를 다시 나눈다). 완료되면 transcript.js 가 자막 행으로 바꾼다.
// 다른 파일과 주고받는 것: transcript.js renderResult 가 panel(job)을 빈 화면에 붙이고, app.js applyBatch(SSE 메시지와
//   SSE 가 조용할 때의 GET 응답)가 feed(job)를 부른다. 서버 쪽 출처는 worker.py HEARD_FIELDS(heard 는 최근 HEARD_TAIL 줄)다.
//   transcript.js 는 서버 capabilities.live_preview 가 1일 때만 칸을 연다. API 호출은 하지 않는다.
// 로드 순서: app.js 보다 먼저 로드되므로 app.js 의 node·$ 대신 자체 element 도구를 쓴다.
// 전체 흐름에서의 위치: STT 진행 중 화면 표시. 자막 저장·분할과는 무관한 보기 전용 기능이다.
// 주의: tests/test_frontend_values.cjs 가 typingRate 선언을 소스에서 잘라 실행한다. 그 함수 본문에는 중괄호가 든 주석을 넣지 않는다.
'use strict';

/**
 * 지금 글자를 적을 속도(초당 글자 수). 순수 함수라 Node 단위 테스트가 잘라 실행한다.
 * 입력: pending - 아직 안 적은 글자 수, interval - 묶음이 오는 예상 간격(초), sinceArrival - 마지막 묶음 뒤 지난 시간(초)
 * 규칙: 예상 도착 시각보다 조금 늦게(interval × 1.2) 다 쓰도록 맞춰, 보통은 다음 묶음이 먼저 와 글이 멈추지 않는다.
 *       묶음이 늦으면 남은 시간을 interval × 0.5 아래로 줄이지 않아 대기 글자에 비례해 점점 느려진다.
 *       초당 4자보다 느리게 쓰지 않아 마지막 글자도 결국 다 적힌다.
 */
function typingRate(pending, interval, sinceArrival) {
  if (pending <= 0) return 0;
  const remaining = Math.max(interval * 1.2 - sinceArrival, interval * 0.5);
  return Math.max(4, pending / remaining);
}

window.LiveTyping = (() => {
  const MAX_PENDING = 2000;      // 이보다 많이 밀리면(탭을 오래 가린 경우 등) 넘치는 만큼은 바로 붙인다
  const FIRST_INTERVAL = 3;      // 간격을 잴 수 없을 때(처음 연 화면이 바로 받은 꼬리 등)의 기본값
  const FOLLOW_GAP = 24;         // 바닥에서 이 픽셀 안이면 자동으로 따라 내려간다

  // 지금 미리보기 중인 영상 하나의 상태. 주요 필드:
  //   jobId·epoch - 어느 영상의 어느 실행인지, seen - 지금까지 받은 heard_count, pending - 아직 안 적은 글자,
  //   interval - 묶음 도착 간격 추정(초), arrived·started - 마지막 묶음 도착·칸 생성 시각(performance.now ms),
  //   budget·cost - 이번 프레임에 쓸 수 있는 글자 몫과 다음 글자의 몫, follow·autoTop - 바닥 따라가기 상태
  let live = null;
  let frame = 0;                 // 예약된 requestAnimationFrame id. 0이면 예약 없음

  // app.js 의 node()와 같은 일을 하는 작은 도구(이 파일이 app.js 보다 먼저 로드된다). 빈 글자는 넣지 않는다.
  function element(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text) item.textContent = text;
    return item;
  }

  /** 새 영상용 칸을 만든다. 같은 영상의 새 실행이면 화면에 붙은 칸을 그대로 두고 글만 비운다. */
  function reset(job) {
    if (live?.jobId === job.id) {
      live.lines.replaceChildren();
      live.panel.classList.remove('has-text');
      Object.assign(live, {seen: 0, pending: '', interval: FIRST_INTERVAL, arrived: 0, budget: 0, cost: 0,
                           started: performance.now()});
      newLine();
      return;
    }
    const panel = element('section', 'live-transcript');
    panel.setAttribute('aria-label', '실시간 인식 미리보기');
    panel.append(element('p', 'live-caption', '인식 중 미리보기 · 완료되면 정리된 자막으로 바뀝니다'),
                 // 첫 글이 오기 전(모델 준비·음성 분석·말소리 없는 앞부분)에도 고장 난 칸처럼 보이지 않게 한다
                 element('p', 'live-waiting', '음성을 인식하는 대로 여기에 한 글자씩 적힙니다'));
    const lines = element('div', 'live-lines');
    lines.setAttribute('aria-hidden', 'true');   // 글자마다 화면 읽기기가 읽지 않게 한다. 진행은 처리 현황이 알린다
    const cursor = element('span', 'live-cursor');
    panel.append(lines);
    live = {jobId: job.id, epoch: job.heard_epoch ?? null, seen: 0, panel, lines, cursor, line: null,
            pending: '', interval: FIRST_INTERVAL, arrived: 0, budget: 0, cost: 0, follow: true, autoTop: 0, last: 0,
            started: performance.now()};
    newLine();
    panel.addEventListener('scroll', () => {
      // 사용자가 위로 올렸을 때만 따라가기를 끈다. 자동 스크롤의 scroll 이벤트는 다음 프레임에 오므로 그사이 글이
      // 늘면(느린 CPU에서 밀린 글을 한 번에 붙일 때) 바닥에서 멀어 보여도 사용자가 올린 것이 아니다.
      const gap = panel.scrollHeight - panel.scrollTop - panel.clientHeight;
      live.follow = gap < FOLLOW_GAP || (live.follow && panel.scrollTop >= live.autoTop - 1);
    });
  }

  // 새 줄(div)을 만들고 깜빡이는 커서를 그 줄 끝으로 옮긴다. 첫 자식 글자 노드에 글을 이어 붙인다.
  function newLine() {
    const line = element('div', 'live-line');
    line.append(document.createTextNode(''), live.cursor);
    live.lines.append(line);
    live.line = line;
  }

  // 글을 화면에 바로 붙인다. '\n' 마다 새 줄을 연다. 글이 처음 생기면 has-text 로 대기 안내를 숨긴다(CSS).
  function write(text) {
    if (text.trim()) live.panel.classList.add('has-text');
    for (const part of text.split('\n').entries()) {
      if (part[0]) newLine();
      if (part[1]) live.line.firstChild.appendData(part[1]);
    }
  }

  // 따라가기 중이면 맨 아래로 스크롤하고, 그 위치를 autoTop 에 적어 scroll 이벤트가 사용자 조작과 구분하게 한다.
  function stickToBottom() {
    if (!live.follow) return;
    live.panel.scrollTop = live.panel.scrollHeight;
    live.autoTop = live.panel.scrollTop;
  }

  /** 다음 글자 하나를 적는 데 드는 몫. 글자마다 ±30% 흔들고 띄어쓰기·문장부호 뒤에는 조금 더 쉰다. */
  function costOf(char) {
    return (0.7 + Math.random() * 0.6) * (/[\s,.?!…]/.test(char) ? 1.8 : 1);
  }

  /**
   * 애니메이션 프레임 하나. 지난 프레임 뒤 흐른 시간 × typingRate 만큼 몫(budget)을 쌓고,
   * 글자마다 cost 를 빼며 쓸 수 있는 만큼 pending 에서 꺼내 적는다. 남은 글이 있으면 다음 프레임을 예약한다.
   * 칸이 화면에서 떨어졌으면(다른 영상·완료로 다시 그림) 멈춘다. panel()이 다시 붙이면 schedule 로 이어 간다.
   */
  function tick(now) {
    frame = 0;
    if (!live || !live.panel.isConnected || !live.pending) return;
    const elapsed = Math.min((now - live.last) / 1000, 0.25);   // 가려졌던 탭이 돌아와도 한 번에 쏟지 않는다
    live.last = now;
    live.budget += elapsed * typingRate(live.pending.length, live.interval, (now - live.arrived) / 1000);
    let typed = 0;
    while (live.pending && live.budget >= live.cost) {
      live.budget -= live.cost;
      typed += 1;
      live.cost = costOf(live.pending[typed] || '');
      if (typed >= live.pending.length) break;
    }
    if (typed) {
      write(live.pending.slice(0, typed));
      live.pending = live.pending.slice(typed);
      stickToBottom();
    }
    if (!live.pending) live.budget = 0;
    else schedule();
  }

  // 적을 글이 있고 예약이 없을 때만 다음 프레임을 예약한다. last 를 지금으로 두어 첫 프레임의 경과 시간이 0에 가깝게 한다.
  function schedule() {
    if (!frame && live?.pending) {
      live.last = performance.now();
      frame = requestAnimationFrame(tick);
    }
  }

  /**
   * SSE로 받은 선택 영상에서 새 줄만 꺼내 대기열에 넣는다.
   * 처음 보는 영상이면 그때까지 온 꼬리는 바로 보이고, 그 뒤 새 줄만 타이핑한다.
   * heard_epoch 가 바뀌면(같은 영상을 다시 시작) 칸을 비우고 새로 적는다.
   * 입력: job - app.js selectedJob() 결과(처리 중이 아니거나 heard_count 가 없으면 무시)
   * 호출: app.js applyBatch(1초마다), panel(칸을 붙이기 직전)
   */
  function feed(job) {
    if (!job || job.state !== 'processing' || job.heard_count == null) return;
    const firstSight = live?.jobId !== job.id;
    if (firstSight || live.epoch !== job.heard_epoch) reset(job);
    // 같은 실행에서 줄 수가 줄면 늦게 온 옛 응답이다(터널이 붙잡았던 SSE 가 GET 뒤에 도착). 받으면 이미 적은 줄을 다시 적는다.
    else if (job.heard_count < live.seen) return;
    live.epoch = job.heard_epoch;
    const fresh = Math.min(job.heard_count - live.seen, job.heard.length);   // 1초에 꼬리보다 많이 오면 빠진 줄은 건너뛴다
    live.seen = job.heard_count;
    if (fresh <= 0) return;
    const lines = job.heard.slice(-fresh);
    const hasText = live.line.firstChild.length > 0 || live.pending.length > 0;
    const text = (hasText ? '\n' : '') + lines.join('\n');
    if (firstSight) {
      write(text);
      stickToBottom();
      return;
    }
    const now = performance.now();
    // 첫 묶음은 칸을 연 뒤 첫 글이 오기까지 걸린 시간(1~30초)을 간격으로 본다. 실제 CPU 실행에서 3초로 가정하니
    // 첫 묶음을 너무 빨리 다 써 두 번째 묶음 전에 2.2초 멈췄다(ENGINEERING 8.2, 2026-11-12).
    // 두 번째 묶음부터는 지수 이동 평균(옛값 60% + 새 간격 40%, 새 간격은 최소 0.2초)으로 간격을 고친다.
    if (live.arrived) live.interval = live.interval * 0.6 + Math.max((now - live.arrived) / 1000, 0.2) * 0.4;
    else live.interval = Math.min(Math.max((now - live.started) / 1000, 1), 30);
    live.arrived = now;
    live.pending += text;
    if (live.pending.length > MAX_PENDING) {
      write(live.pending.slice(0, live.pending.length - MAX_PENDING));
      live.pending = live.pending.slice(-MAX_PENDING);
      stickToBottom();
    }
    if (!live.cost) live.cost = costOf(live.pending[0]);
    schedule();
  }

  /**
   * 처리 중 빈 화면 왼쪽에 붙일 칸. 같은 영상이면 이미 적힌 글이 있는 같은 칸을 다시 돌려준다.
   * 호출: transcript.js renderResult(처리 중이고 결과가 없을 때 다시 그릴 때마다). 출력: section.live-transcript 요소
   */
  function panel(job) {
    feed(job);
    if (!live || live.jobId !== job.id) reset(job);
    live.autoTop = 0;   // 다시 붙인 칸은 scrollTop 이 0 으로 돌아간다. 그 scroll 이벤트로 따라가기를 끄지 않는다
    requestAnimationFrame(() => { stickToBottom(); schedule(); });
    return live.panel;
  }

  return {panel, feed};
})();
