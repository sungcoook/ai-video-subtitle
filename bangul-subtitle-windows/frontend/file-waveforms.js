/*
 * file-waveforms.js - 처리 현황 목록과 현재 영상 칸에 실제 오디오 파형을 그리고, 그 위에 자막 생성 진행률을 칠한다.
 *
 * 화면에서 맡는 부분: 처리 현황 목록의 영상별 파형 칸, #current-waveform(현재 영상 파형).
 *   파형을 쓸 수 없으면 기존 <progress> 막대(fallback)를 보여 준다.
 * API: GET /api/videos/{id}/waveform → {duration: 초, peaks: [-1~1 실수, 최대 16384개]}
 *   전역 fetch를 이름으로 부른다(테스트가 window.fetch를 바꿔 끼운다). 429(서버 혼잡)는 3번까지 다시 시도한다.
 * 원칙: 파형은 실제 오디오 봉우리 값만 쓴다. 영상 재생 위치가 이 표시를 움직이지 않는다.
 *   진행률은 서버가 확인한 값까지만 부드럽게(EASE_MS) 따라간다.
 * 로드 순서: app.js보다 먼저 로드되므로 전역 $ 대신 document.getElementById를 쓴다.
 *   appURL은 실제 요청 시점(app.js 로드 뒤)에만 부른다.
 * 의존: vendor/wavesurfer (window.WaveSurfer), CSP nonce <meta name=wave-style-nonce>.
 * 다른 파일과의 연결 (window.FileWaveforms):
 *   attach(host, fallback, label, job) - 처리 현황 목록이 영상 행마다 부른다.
 *   sync(jobs) - 목록이 갱신될 때 부른다(사라진 영상 정리).
 *   current(job) - progress-status.js가 현재 영상 칸에 부른다.
 */
(() => {
  'use strict';
  const EASE_MS = 650; // 진행률이 바뀌었을 때 새 값까지 따라가는 시간. test_waveform_timing.cjs가 같은 이름으로 넣어 준다.
  const MAX_WAVE_INSTANCES = 10; // 동시에 살아 있는 WaveSurfer 수 상한(메모리)
  const MAX_CACHED_PEAKS = 16; // 받아 둔 파형 데이터 개수 상한(오래된 것부터 버림)
  const MAX_PEAKS = 16384;
  const MAX_RETRIES = 3; // 429 응답 재시도 횟수
  const RETRY_MS = 1500;

  const entries = new Map(); // 영상 ID → 진행 상태 item (아래 entry 참고)
  const views = new Map(); // 파형 칸 DOM(host) → view {host, canvas, hint, label, fallback, item, wave, visible, duration}
  const cache = new Map(); // 영상 ID → 파형 데이터 {duration, peaks}. Map 순서를 최근 사용 순으로 쓴다.
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  // app.js PAUSED_STATES + 'failed'. 이 파일은 app.js보다 먼저 로드되어 자체 목록을 둔다.
  const inactive = item => ['failed', 'stopped', 'stop_requested', 'resetting', 'reset_failed'].includes(item.job.state);
  let active = null; // 진행 중인 파형 요청 {item, controller}. 한 번에 하나만 받는다.
  let frame = 0; // 예약된 requestAnimationFrame ID
  let current = null; // 현재 영상 칸의 view
  let instances = 0; // 살아 있는 WaveSurfer 수
  // 완료 전에는 99%를 넘기지 않는다(progress-status.js와 같은 규칙).
  const targetOf = job => job.state === 'completed' ? 100 : Math.min(99, Math.floor(Math.max(0, Math.min(1, Number(job.progress) || 0)) * 100));

  // 화면에 보이는 칸만 파형을 만들고, 화면 밖으로 나가면 해제한다.
  const observer = 'IntersectionObserver' in window ? new IntersectionObserver(changes => {
    for (const change of changes) {
      const view = views.get(change.target);
      if (!view) continue;
      view.visible = change.isIntersecting;
      if (!view.visible) release(view);
      else prepare(view);
    }
    pump();
  }) : null;

  // ─── 진행률 상태와 보간 ───

  /** 영상의 진행 상태 item을 찾거나 새로 만든다. 처음 만들 때는 애니메이션 없이 현재 값에서 시작한다. */
  function entry(job) {
    let item = entries.get(job.id);
    if (!item) {
      const value = targetOf(job);
      item = {
        id: job.id,
        job,
        attempt: job.started, // 처리 시작 시각. 바뀌면 다시 처리한 것이므로 진행률을 새로 시작한다.
        value, // 지금 화면에 그린 값(0~100 실수)
        target: value, // 서버가 확인한 값
        from: value, // 보간 시작 값
        since: 0, // 보간 시작 시각(performance.now 기준 ms)
        moving: false,
        views: new Set(),
        error: '', // 파형을 쓸 수 없는 이유(있으면 기본 진행률 막대 표시)
        retries: 0
      };
      entries.set(job.id, item);
    }
    return item;
  }

  /** item의 현재 값을 그 영상의 모든 칸(파형·숫자·막대·접근성 값)에 그린다. */
  function paint(item) {
    const value = Math.min(item.target, Math.max(0, item.value));
    for (const view of item.views) {
      view.host.dataset.value = String(value);
      view.host.dataset.target = String(item.target);
      view.host.setAttribute('aria-valuenow', String(Math.floor(value + 1e-6)));
      if (view.label) view.label.textContent = `${Math.floor(value + 1e-6)}%`;
      if (view.fallback) view.fallback.value = value / 100;
      if (view.wave) view.wave.setTime(value / 100 * view.duration);
    }
  }

  /**
   * requestAnimationFrame 콜백. 움직이는 item을 ease-out(3차) 곡선으로 target까지 옮긴다.
   * 입력: now - RAF 타임스탬프(ms)
   * 주의(막는 과거 결함): Chrome은 대기 중이던 프레임에 진행률 갱신 시각(item.since)보다 앞선
   *   타임스탬프를 줄 수 있다. 그러면 비율이 음수가 되어 막대가 뒤로 움직였다(50 → 49.47).
   *   Math.max(0, …)로 비율을 0 이상으로 자른다.
   * 테스트 계약: test_waveform_timing.cjs가 이 선언만 잘라 실행한다. 여기서 쓰는 이름은
   *   entries, document, reduced, frame, EASE_MS, paint, requestAnimationFrame 뿐이어야 한다.
   */
  function tick(now) {
    frame = 0;
    let moving = false;
    for (const item of entries.values()) {
      if (!item.moving) continue;
      // 대기 중이던 RAF 타임스탬프가 프레임 중간의 진행률 갱신보다 앞설 수 있다.
      const fraction = document.hidden || reduced.matches ? 1 : Math.max(0, Math.min(1, (now - item.since) / EASE_MS));
      const ease = 1 - Math.pow(1 - fraction, 3);
      item.value = fraction === 1 ? item.target : item.from + (item.target - item.from) * ease;
      item.moving = fraction < 1;
      moving ||= item.moving;
      paint(item);
    }
    if (moving) frame = requestAnimationFrame(tick);
  }

  /**
   * 새 작업 상태를 item에 반영하고 필요하면 보간을 시작한다.
   * 다시 처리(attempt 변경)·값 감소·종료 상태·움직임 줄이기·숨은 탭이면 애니메이션 없이 바로 그 값으로 그린다.
   */
  function update(job) {
    const item = entry(job);
    const target = targetOf(job);
    const reset = item.attempt !== job.started || target < item.target;
    const terminal = !['processing', 'queued'].includes(job.state) && job.state !== 'completed';
    item.job = job;
    item.attempt = job.started;
    if (reset) {
      item.error = '';
      item.retries = 0;
    }
    // 멈춘 영상의 파형 요청은 취소한다.
    if (inactive(item) && active?.item === item) active.controller.abort();
    if (reset || terminal || reduced.matches || document.hidden) {
      item.value = item.target = target;
      item.moving = false;
    } else if (target !== item.target) {
      item.from = item.value;
      item.target = target;
      item.since = performance.now();
      item.moving = item.value !== target;
      if (item.moving && !frame) frame = requestAnimationFrame(tick);
    }
    paint(item);
    return item;
  }

  // ─── 파형 칸 연결과 해제 ───

  /** 칸의 WaveSurfer를 없애고 기본 진행률 막대로 되돌린다(데이터 캐시는 남긴다). */
  function release(view) {
    if (view.wave) {
      view.wave.destroy();
      view.wave = null;
      instances--;
    }
    view.canvas.replaceChildren();
    view.canvas.hidden = true;
    if (view.fallback) view.fallback.hidden = false;
    view.host.dataset.ready = 'false';
  }

  /** 칸을 완전히 떼어 낸다. 그 영상을 보는 칸이 더 없으면 진행 중인 파형 요청도 취소한다. */
  function dispose(host) {
    const view = views.get(host);
    if (!view) return;
    observer?.unobserve(host);
    release(view);
    view.item.views.delete(view);
    views.delete(host);
    if (current === view) current = null;
    if (active?.item === view.item && ![...view.item.views].some(otherView => otherView.visible)) active.controller.abort();
  }

  /**
   * 파형 칸(host)을 영상(job)에 연결한다. 같은 영상이 이미 연결돼 있으면 진행률만 갱신한다.
   * 입력: host - 파형을 그릴 요소, fallback - 대체 <progress>, label - 퍼센트 글자 요소(없어도 됨)
   * 출력: view 객체. host 안을 파형 캔버스와 안내 문구로 바꾸고 progressbar 접근성 속성을 단다.
   */
  function attach(host, fallback, label, job) {
    const existing = views.get(host);
    if (existing?.item.id === job.id) {
      update(job);
      return existing;
    }
    dispose(host);
    const item = update(job);
    host.classList.add('file-waveform');
    host.setAttribute('role', 'progressbar');
    host.setAttribute('aria-label', `${job.name} 자막 생성 진행률`);
    host.setAttribute('aria-valuemin', '0');
    host.setAttribute('aria-valuemax', '100');
    const canvas = document.createElement('div');
    canvas.className = 'wave-canvas';
    canvas.hidden = true;
    canvas.setAttribute('aria-hidden', 'true');
    const hint = document.createElement('span');
    hint.className = 'wave-hint';
    hint.textContent = '오디오 파형 준비 중';
    host.replaceChildren(canvas, hint);
    const view = { host, canvas, hint, label, fallback, item, wave: null, visible: !observer };
    views.set(host, view);
    item.views.add(view);
    if (observer) observer.observe(host);
    else prepare(view);
    paint(item);
    pump();
    return view;
  }

  /**
   * 데이터가 준비된 보이는 칸에 WaveSurfer를 만든다.
   * 데이터가 아직 없으면 그냥 돌아간다(pump가 받은 뒤 다시 부른다).
   * 실패하면 칸을 해제하고 '기본 진행률 표시'로 남긴다.
   */
  async function prepare(view) {
    if (!view.visible || view.wave || !views.has(view.host)) return;
    const item = view.item;
    const data = cache.get(item.id);
    if (inactive(item) && !data) {
      view.hint.textContent = '기본 진행률 표시';
      return;
    }
    if (!window.WaveSurfer || item.error) {
      view.hint.textContent = '기본 진행률 표시';
      view.host.title = item.error || '파형 실행기를 불러오지 못했습니다.';
      return;
    }
    if (!data || instances >= MAX_WAVE_INSTANCES) return;
    // 지우고 다시 넣어 캐시의 '최근 사용' 순서 맨 뒤로 보낸다.
    cache.delete(item.id);
    cache.set(item.id, data);
    view.canvas.hidden = false;
    let wave;
    try {
      wave = WaveSurfer.create({
        container: view.canvas,
        height: view.host.id === 'current-waveform' ? 52 : 38,
        cspNonce: document.querySelector('meta[name=wave-style-nonce]')?.content,
        ...waveColors(view.host),
        cursorWidth: 0,
        cursorColor: 'transparent',
        interact: false,
        dragToSeek: false,
        autoScroll: false,
        autoCenter: false,
        hideScrollbar: true,
        normalize: true,
        fillParent: true,
        minPxPerSec: 0,
        mediaControls: false
      });
      view.wave = wave;
      instances++;
      view.duration = data.duration;
      wave.on('error', () => {
        if (view.wave === wave) {
          release(view);
          view.hint.textContent = '기본 진행률 표시';
        }
      });
      // 오디오 파일 없이(빈 URL) 미리 계산한 봉우리 값으로만 그린다.
      await wave.load('', [Float32Array.from(data.peaks)], data.duration);
      // 기다리는 동안 칸이 해제·교체됐으면 아무것도 하지 않는다.
      if (view.wave !== wave || !views.has(view.host)) return;
      view.host.dataset.ready = 'true';
      view.host.title = '실제 오디오 파형 · 자막 생성 진행률';
      view.hint.textContent = '';
      if (view.fallback) view.fallback.hidden = true;
      paint(item);
    } catch {
      if (views.has(view.host) && view.wave === wave) {
        release(view);
        view.hint.textContent = '기본 진행률 표시';
      }
    }
  }

  /** 파형 색은 테마 토큰에서 읽는다(라이트: 회색 위 토스 블루, 다크: 회색 위 초록). */
  function waveColors(host) {
    const style = getComputedStyle(host);
    return {
      waveColor: style.getPropertyValue('--color-wave').trim() || '#64748B',
      progressColor: style.getPropertyValue('--color-progress').trim() || '#84CC16'
    };
  }

  // 테마를 바꾸면 이미 그린 파형은 다시 받지 않고 색만 새 테마로 칠한다.
  new MutationObserver(() => {
    for (const view of views.values()) if (view.wave) view.wave.setOptions(waveColors(view.host));
  }).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});

  // ─── 파형 데이터 받기 ───

  /**
   * 보이는 칸이 있는데 데이터가 없는 영상 하나의 파형을 받는다. 끝나면 다음 영상으로 이어서 부른다.
   * 주의: 동시에 요청 하나만 둔다(active). 응답이 늦게 와도 영상이 목록에서 빠졌거나
   *   요청이 취소됐으면 저장하지 않는다. 받은 데이터는 범위·개수를 검사한 뒤에만 쓴다.
   */
  async function pump() {
    if (active || document.hidden || !window.WaveSurfer) return;
    const item = [...entries.values()].find(candidate => !inactive(candidate) && !cache.has(candidate.id) && !candidate.error && [...candidate.views].some(view => view.visible));
    if (!item) return;
    const controller = new AbortController();
    active = { item, controller };
    let retry = false;
    try {
      const response = await fetch(appURL(`/api/videos/${encodeURIComponent(item.id)}/waveform`), { signal: controller.signal });
      if (response.status === 429 && item.retries++ < MAX_RETRIES) {
        retry = true;
        return;
      }
      if (!response.ok) throw new Error('이 파일의 파형 대신 기본 진행률을 표시합니다.');
      const data = await response.json();
      if (!Number.isFinite(data.duration) || data.duration <= 0 || !Array.isArray(data.peaks) || data.peaks.length > MAX_PEAKS || data.peaks.length < 2 || data.peaks.some(peak => !Number.isFinite(peak) || Math.abs(peak) > 1)) throw new Error('파형 데이터가 유효하지 않습니다.');
      if (!entries.has(item.id) || controller.signal.aborted) return;
      cache.set(item.id, data);
      while (cache.size > MAX_CACHED_PEAKS) cache.delete(cache.keys().next().value);
      for (const view of item.views) prepare(view);
    } catch (error) {
      if (inactive(item)) {
        for (const view of item.views) prepare(view);
      } else if (!controller.signal.aborted || [...item.views].some(view => view.visible)) {
        // F4: 직접 만든 Error 문구만 보이고, 'Failed to fetch'·JSON 해석 오류 같은 내부 예외는 기본 문구로
        item.error = error.name === 'AbortError' ? '파형 요청이 취소되어 기본 진행률을 표시합니다.'
          : error.name === 'Error' ? error.message : '이 파일의 파형 대신 기본 진행률을 표시합니다.';
        for (const view of item.views) prepare(view);
      }
    } finally {
      active = null;
      if (retry) setTimeout(pump, RETRY_MS);
      else pump();
    }
  }

  // ─── 공개 함수 ───

  /** 현재 목록(jobs)에 없는 영상의 칸·상태·캐시를 지우고, 남은 영상의 진행률을 갱신한다. */
  function sync(jobs) {
    const ids = new Set(jobs.map(job => job.id));
    for (const [id, item] of entries) if (!ids.has(id)) {
      for (const view of [...item.views]) dispose(view.host);
      entries.delete(id);
      cache.delete(id);
    }
    for (const job of jobs) update(job);
    if (!entries.size && frame) {
      cancelAnimationFrame(frame);
      frame = 0;
    }
    pump();
  }

  /** 현재 영상 칸(#current-waveform)에 job을 연결한다. job이 없으면 칸을 비우고 '—'로 표시한다. */
  function showCurrent(job) {
    const host = document.getElementById('current-waveform');
    const fallback = document.getElementById('current-progress');
    const label = document.getElementById('current-percent');
    if (!job) {
      dispose(host);
      host.replaceChildren();
      host.hidden = true;
      fallback.hidden = false;
      fallback.value = 0;
      label.textContent = '—';
      return;
    }
    host.hidden = false;
    current = attach(host, fallback, label, job);
  }

  /** 탭이 숨겨졌거나 '움직임 줄이기'가 켜지면 남은 보간을 끝내고 목표값으로 바로 그린다. */
  function finishMotion() {
    if (document.hidden || reduced.matches) {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      for (const item of entries.values()) {
        item.value = item.target;
        item.moving = false;
        paint(item);
      }
    } else pump();
  }

  document.addEventListener('visibilitychange', finishMotion);
  reduced.addEventListener?.('change', finishMotion);
  addEventListener('pagehide', () => {
    active?.controller.abort();
    for (const host of [...views.keys()]) dispose(host);
    entries.clear();
    cache.clear();
    if (frame) cancelAnimationFrame(frame);
  });

  window.FileWaveforms = { attach, sync, current: showCurrent };
})();
