/*
 * file-waveforms.js - 검토 영역에서 선택한 영상의 실제 오디오 파형을 그린다.
 *   처리 중이면 음성 인식 진행률을, 처리가 끝났으면 영상 재생 위치를 파형 위에 칠한다.
 *
 * 화면에서 맡는 부분: #review-waveform(파형), #review-wave-status(아래 상태 글자).
 *   파형을 쓸 수 없으면 '파형을 표시할 수 없습니다'를 보인다.
 * API: GET /api/videos/{id}/waveform (video_routes.py → waveforms.Waveforms.response)
 *   → {version, duration: 초, sample_rate, peaks: [-v0, v0, -v1, v1, ...]} (v는 0~1 칸별 음량, -1~1 실수 최대 16384개)
 *   이 파일은 duration·peaks만 쓴다. 서버(waveforms.py)가 자식 프로세스에서 PyAV로 오디오를 읽어 봉우리 값을 미리 계산해 두므로 브라우저는 영상을 디코딩하지 않는다.
 *   전역 fetch를 이름으로 부른다(테스트가 window.fetch를 바꿔 끼운다). 429(다른 파형 준비 중)는 RETRY_MS 간격으로 계속 다시 묻는다.
 *   api()가 아닌 fetch를 직접 쓰므로 응답 상태를 그대로 보고 429를 오류가 아닌 '다시 묻기'로 다룬다(GET이라 작업 토큰도 필요 없다).
 * 원칙: 파형은 실제 오디오 봉우리 값만 쓴다. 처리 중인 영상의 진행률은 서버가 확인한 값까지만 부드럽게(EASE_MS) 따라간다.
 *   처리가 끝난 영상에서만 재생 위치를 칠하고, 파형을 누르거나 방향키(5초)·Home/End로 영상을 이동한다(2026-11-01 사용자 결정).
 * 로드 순서: app.js보다 먼저 로드되므로 전역 $ 대신 document.getElementById를 쓴다.
 *   appURL은 실제 요청 시점(app.js 로드 뒤)에만 부른다.
 * 의존: vendor/wavesurfer (window.WaveSurfer), CSP nonce <meta name=wave-style-nonce>.
 *   WaveSurfer(wavesurfer.js 7.12.12, BSD-3-Clause)는 오디오 파형을 브라우저에서 그려 주는 공개 라이브러리다.
 *   여기서는 오디오를 넘기지 않고 서버가 계산한 봉우리 값(peaks)만 넘겨 그리기·진행 칠하기(setTime)·위치선만 쓴다.
 *   CDN 대신 frontend/vendor에 넣어 둔 이유: 인터넷이 없는 환경(Rocky 폐쇄망)에서도 동작해야 하고, CSP가 외부 스크립트를 막는다.
 *   WaveSurfer가 넣는 <style>은 CSP에 걸리므로 main.py가 페이지마다 만든 nonce를 index.html <meta>에서 읽어 cspNonce로 넘긴다.
 *   vendor 파일은 수정하지 않는다(SOURCE.json에 출처·해시가 있다).
 * 다른 파일과의 연결 (window.FileWaveforms):
 *   sync(jobs) - queue-view.js가 영상 목록을 그릴 때마다 부른다(사라진 영상 정리, 진행률 갱신).
 *   review(job, video) - video-review.js sync가 선택 영상이 바뀌거나 상태가 바뀔 때 부른다(내부 이름은 showReview).
 * 왜 따로 있는가: 파형 데이터 요청(한 번에 하나·429 재시도·LRU 캐시)과 진행률 보간 애니메이션은 영상 플레이어와 수명이 달라
 *   별도 모듈로 둔다. 이 파일이 없으면 검토 칸에 파형·진행률 대신 빈 칸만 남는다.
 * 전체 흐름에서의 위치: 업로드 뒤 처리 중(STT 진행률 표시)부터 처리 완료 뒤 검토(재생 위치 표시)까지 화면 표시만 맡는다.
 */
(() => {
  'use strict';
  const EASE_MS = 650; // 진행률이 바뀌었을 때 새 값까지 따라가는 시간. test_waveform_timing.cjs가 같은 이름으로 넣어 준다.
  const MAX_CACHED_PEAKS = 16; // 받아 둔 파형 데이터 개수 상한(오래된 것부터 버림)
  const MAX_PEAKS = 16384; // 받아들일 봉우리 값 개수 상한(서버는 8192칸 × 2 = 16384개를 보낸다). 넘으면 잘못된 데이터로 본다
  const RETRY_MS = 1500; // 429 뒤 다시 묻기까지 기다리는 시간

  const entries = new Map(); // 영상 ID → 진행 상태 item (아래 entry 참고). tick 테스트가 같은 이름으로 넣어 준다
  const views = new Map(); // 파형 칸 DOM(host) → view {host, canvas, hint, item, video, status, wave, visible, duration}
  const cache = new Map(); // 영상 ID → 파형 데이터 {duration, peaks}. Map 순서를 최근 사용 순으로 쓴다.
  // app.js PAUSED_STATES + 'failed'. 이 파일은 app.js보다 먼저 로드되어 자체 목록을 둔다.
  const inactive = item => ['failed', 'stopped', 'stop_requested', 'resetting', 'reset_failed'].includes(item.job.state);
  let active = null; // 진행 중인 파형 요청 {item, controller}. 한 번에 하나만 받는다.
  let frame = 0; // 예약된 requestAnimationFrame ID
  let current = null; // 검토 영역 파형 칸의 view
  const SEEK_STEP = 5; // 방향키 한 번에 이동하는 초
  // 완료 전에는 99%를 넘기지 않는다. progress(0~1)가 1이어도 상태가 completed로 바뀌기 전에는 100%를 보이지 않기 위해서다.
  // (예전 주석은 progress-status.js와 같은 규칙이라 했지만 지금 progress-status.js는 퍼센트를 그리지 않는다.)
  const targetOf = job => job.state === 'completed' ? 100 : Math.min(99, Math.floor(Math.max(0, Math.min(1, Number(job.progress) || 0)) * 100));

  // 화면에 보이는 칸만 파형을 만들고, 화면 밖으로 나가면 해제한다.
  // IntersectionObserver가 없는 브라우저에서는 observer가 null이고 칸을 항상 보이는 것으로 친다(showReview의 visible).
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
        moving: false, // 보간 애니메이션 진행 중인지
        views: new Set(), // 이 영상을 보여 주는 파형 칸(view) 집합
        error: '', // 파형을 쓸 수 없는 이유(있으면 '파형을 표시할 수 없습니다')
        retryAt: 0 // 429 뒤 다시 요청해도 되는 시각(Date.now ms). 그 전에는 pump가 건너뛴다
      };
      entries.set(job.id, item);
    }
    return item;
  }

  /** item의 현재 값을 그 영상의 모든 칸(파형·숫자·막대·접근성 값)에 그린다. */
  function paint(item) {
    // 보간 중 값이 목표를 넘거나 0 아래로 가지 않게 자른다.
    const value = Math.min(item.target, Math.max(0, item.value));
    for (const view of item.views) {
      view.host.dataset.value = String(value);
      view.host.dataset.target = String(item.target);
      view.host.setAttribute('aria-valuenow', String(Math.floor(value + 1e-6)));
      describe(view, value);
    }
  }

  /** 초 → 'MM:SS' 또는 'H:MM:SS' */
  function clock(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600), m = Math.floor(total % 3600 / 60), sec = total % 60;
    const two = n => String(n).padStart(2, '0');
    return h ? `${h}:${two(m)}:${two(sec)}` : `${two(m)}:${two(sec)}`;
  }

  /**
   * 검토 파형 칸의 칠하기·상태 글자·접근성 역할을 선택 영상 상태에 맞춘다.
   *   완료: 재생 위치(slider, 누르기·방향키 이동) / 처리 중: 인식 진행률(progressbar) / 그 밖: 회색 파형과 상태 글자
   */
  function describe(view, value) {
    const job = view.item.job;
    const video = view.video;
    const duration = view.duration || (Number.isFinite(video?.duration) ? video.duration : 0);
    const playback = job.state === 'completed';
    // 역할(slider·progressbar)과 키보드 초점 여부는 모드가 바뀔 때만 다시 단다.
    if (view.playback !== playback) {
      view.playback = playback;
      view.host.setAttribute('role', playback ? 'slider' : 'progressbar');
      view.host.tabIndex = playback ? 0 : -1;
      view.host.setAttribute('aria-label', playback ? `${job.name} 재생 위치` : `${job.name} 음성 인식 진행률`);
      view.host.dataset.mode = playback ? 'playback' : 'progress';
    }
    // 재생 모드에서만 1px 위치선을 보인다. 파형이 나중에 만들어져도 한 번 맞춘다.
    if (view.wave && (view.cursorWave !== view.wave || view.cursorMode !== playback)) {
      view.cursorWave = view.wave;
      view.cursorMode = playback;
      view.wave.setOptions({ cursorWidth: playback ? 1 : 0, cursorColor: playback ? waveColors(view.host).progressColor : 'transparent' });
    }
    let text;
    if (playback) {
      const time = Math.min(duration || 0, video?.currentTime || 0);
      if (view.wave) view.wave.setTime(time);
      view.host.dataset.value = String(duration ? time / duration * 100 : 0);
      view.host.setAttribute('aria-valuemax', String(Math.round(duration)));
      view.host.setAttribute('aria-valuenow', String(Math.round(time)));
      view.host.setAttribute('aria-valuetext', `${clock(time)} / ${clock(duration)}`);
      text = `재생 위치 ${clock(time)} / ${clock(duration)}`;
    } else {
      // 진행률을 파형 길이 위 시각으로 바꿔 setTime에 넘기면 WaveSurfer가 그 앞부분을 progressColor로 칠한다.
      if (view.wave) view.wave.setTime(value / 100 * view.duration);
      view.host.setAttribute('aria-valuemax', '100');
      view.host.removeAttribute('aria-valuetext');
      text = job.state === 'processing' ? `자막 생성 ${Math.floor(value + 1e-6)}%`
        : job.state === 'queued' ? '대기'
        : ['stopped', 'stop_requested'].includes(job.state) ? '일시중지'
        : job.state === 'failed' ? '실패' : '';
    }
    // 파형을 못 그려도 처리 중 진행률 글자는 남긴다.
    if (view.item.error && !view.wave) text = text ? `${text} · 파형을 표시할 수 없습니다` : '파형을 표시할 수 없습니다';
    view.status.textContent = text;
  }

  /**
   * requestAnimationFrame 콜백. 움직이는 item을 ease-out(3차) 곡선으로 target까지 옮긴다.
   * 입력: now - RAF 타임스탬프(ms)
   * 주의(막는 과거 결함): Chrome은 대기 중이던 프레임에 진행률 갱신 시각(item.since)보다 앞선
   *   타임스탬프를 줄 수 있다. 그러면 비율이 음수가 되어 막대가 뒤로 움직였다(50 → 49.47).
   *   Math.max(0, …)로 비율을 0 이상으로 자른다.
   * 테스트 계약: test_waveform_timing.cjs가 이 선언만 잘라 실행한다. 여기서 쓰는 이름은
   *   entries, document, frame, EASE_MS, paint, requestAnimationFrame 뿐이어야 한다.
   */
  function tick(now) {
    frame = 0;
    let moving = false;
    for (const item of entries.values()) {
      if (!item.moving) continue;
      // 대기 중이던 RAF 타임스탬프가 프레임 중간의 진행률 갱신보다 앞설 수 있다.
      const fraction = document.hidden ? 1 : Math.max(0, Math.min(1, (now - item.since) / EASE_MS));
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
   * 다시 처리(attempt 변경)·값 감소·종료 상태·숨은 탭이면 애니메이션 없이 바로 그 값으로 그린다.
   */
  function update(job) {
    const item = entry(job);
    const target = targetOf(job);
    // 다시 처리(started 변경)이거나 값이 줄었으면 보간하지 않고 바로 맞춘다(거꾸로 움직이는 애니메이션 방지).
    const reset = item.attempt !== job.started || target < item.target;
    // 종료 상태: 처리 중·대기·완료가 아닌 모든 상태(실패·일시중지 등).
    const terminal = !['processing', 'queued'].includes(job.state) && job.state !== 'completed';
    item.job = job;
    item.attempt = job.started;
    if (reset) {
      item.error = '';
      item.retryAt = 0;
    }
    // 멈춘 영상이 검토 칸에도 없으면 파형 요청을 취소한다.
    if (inactive(item) && active?.item === item && !item.views.size) active.controller.abort();
    if (reset || terminal || document.hidden) {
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

  /** 칸의 WaveSurfer를 없앤다(데이터 캐시는 남긴다). */
  function release(view) {
    if (view.wave) {
      view.wave.destroy();
      view.wave = null;
    }
    view.canvas.replaceChildren();
    view.canvas.hidden = true;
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
   * 데이터가 준비된 보이는 칸에 WaveSurfer를 만든다.
   * 데이터가 아직 없으면 그냥 돌아간다(pump가 받은 뒤 다시 부른다).
   * 실패하면 칸을 해제하고 '파형을 표시할 수 없습니다'로 남긴다.
   */
  async function prepare(view) {
    if (!view.visible || view.wave || !views.has(view.host)) return;
    const item = view.item;
    const data = cache.get(item.id);
    if (!window.WaveSurfer || item.error) {
      view.hint.textContent = ''; // 못 그린 이유는 아래 상태 줄이 알린다
      view.host.title = item.error || '파형 실행기를 불러오지 못했습니다.';
      paint(item);
      return;
    }
    if (!data) return;
    // 지우고 다시 넣어 캐시의 '최근 사용' 순서 맨 뒤로 보낸다.
    cache.delete(item.id);
    cache.set(item.id, data);
    view.canvas.hidden = false;
    let wave;
    try {
      // 그리기 전용 설정: 클릭·드래그 이동(interact·dragToSeek)과 스크롤을 끄고 칸 너비에 맞춰 그린다.
      // 클릭·방향키 이동은 이 파일이 직접 처리한다(아래 reviewHost 처리기). height는 px, normalize는 최대 봉우리를 칸 높이에 맞춘다.
      wave = WaveSurfer.create({
        container: view.canvas,
        height: 112,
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
      view.duration = data.duration;
      wave.on('error', () => {
        if (view.wave === wave) {
          release(view);
          view.hint.textContent = ''; // 못 그린 이유는 아래 상태 줄이 알린다
        }
      });
      // 오디오 파일 없이(빈 URL) 미리 계산한 봉우리 값으로만 그린다.
      await wave.load('', [Float32Array.from(data.peaks)], data.duration);
      // 기다리는 동안 칸이 해제·교체됐으면 아무것도 하지 않는다.
      if (view.wave !== wave || !views.has(view.host)) return;
      view.host.dataset.ready = 'true';
      view.host.title = '실제 오디오 파형';
      view.hint.textContent = '';
      paint(item);
    } catch {
      if (views.has(view.host) && view.wave === wave) {
        release(view);
        view.hint.textContent = ''; // 못 그린 이유는 아래 상태 줄이 알린다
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
    // 다음으로 받을 영상: 캐시에 없고, 오류가 없고, 429 대기 시각이 지났고, 보이는 칸이 있는 첫 영상.
    const item = [...entries.values()].find(candidate => !cache.has(candidate.id) && !candidate.error && !(candidate.retryAt > Date.now()) && [...candidate.views].some(view => view.visible));
    if (!item) return;
    const controller = new AbortController();
    active = { item, controller };
    let retry = false;
    try {
      const response = await fetch(appURL(`/api/videos/${encodeURIComponent(item.id)}/waveform`), { signal: controller.signal });
      if (response.status === 429) {
        // 서버가 다른 파형(새로고침 전 페이지가 버린 요청 포함)을 만드는 중이다. 포기하지 않고 간격을 두고 다시 묻는다.
        // sync()가 진행 상황마다 pump를 부르므로 시각으로 막아야 간격이 지켜진다(전에는 3번을 2초 안에 다 쓰고 포기했다).
        item.retryAt = Date.now() + RETRY_MS;
        retry = true;
        return;
      }
      if (!response.ok) throw new Error('이 파일의 파형을 표시할 수 없습니다.');
      const data = await response.json();
      // 서버 응답도 그대로 믿지 않는다: 길이 양수, 봉우리 2~MAX_PEAKS개, 모두 -1~1 유한수여야 WaveSurfer에 넘긴다.
      if (!Number.isFinite(data.duration) || data.duration <= 0 || !Array.isArray(data.peaks) || data.peaks.length > MAX_PEAKS || data.peaks.length < 2 || data.peaks.some(peak => !Number.isFinite(peak) || Math.abs(peak) > 1)) throw new Error('파형 데이터가 유효하지 않습니다.');
      if (!entries.has(item.id) || controller.signal.aborted) return;
      cache.set(item.id, data);
      // Map은 넣은 순서를 지키므로 첫 키가 가장 오래 쓰지 않은 데이터다.
      while (cache.size > MAX_CACHED_PEAKS) cache.delete(cache.keys().next().value);
      for (const view of item.views) prepare(view);
    } catch (error) {
      // 멈춘(실패·일시중지) 영상의 요청이 취소된 것은 오류로 남기지 않는다. 다시 보이면 처음부터 받는다.
      if (inactive(item)) {
        for (const view of item.views) prepare(view);
      } else if (!controller.signal.aborted || [...item.views].some(view => view.visible)) {
        // F4: 직접 만든 Error 문구만 보이고, 'Failed to fetch'·JSON 해석 오류 같은 내부 예외는 기본 문구로
        item.error = error.name === 'AbortError' ? '파형 요청이 취소되었습니다.'
          : error.name === 'Error' ? error.message : '이 파일의 파형을 표시할 수 없습니다.';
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

  /**
   * 검토 영역 파형 칸(#review-waveform)에 선택 영상(job)과 그 <video>를 연결한다. job이 없으면 칸을 비운다.
   * 같은 영상이면 상태(처리 중 → 완료 등)만 다시 반영한다. 새 영상이면 칸 안을 파형 캔버스와 안내 문구로 바꾼다.
   */
  function showReview(job, video) {
    const host = document.getElementById('review-waveform');
    const status = document.getElementById('review-wave-status');
    if (!job) {
      dispose(host);
      host.replaceChildren();
      status.textContent = '';
      return;
    }
    const existing = views.get(host);
    if (existing?.item.id === job.id) {
      existing.video = video;
      update(job);
      return;
    }
    dispose(host);
    const item = update(job);
    host.classList.add('file-waveform');
    host.setAttribute('aria-valuemin', '0');
    const canvas = document.createElement('div');
    canvas.className = 'wave-canvas';
    canvas.hidden = true;
    canvas.setAttribute('aria-hidden', 'true');
    const hint = document.createElement('span');
    hint.className = 'wave-hint';
    hint.textContent = '오디오 추출 중';
    host.replaceChildren(canvas, hint);
    current = { host, canvas, hint, item, video, status, wave: null, visible: !observer };
    views.set(host, current);
    item.views.add(current);
    if (observer) observer.observe(host);
    else prepare(current);
    paint(item);
    pump();
  }

  /** 완료 영상의 파형 칸에서 비율(0~1) 위치로 영상을 옮긴다. 처리 중(진행률 모드)에는 아무것도 하지 않는다. */
  function seekReview(ratio) {
    const view = current;
    const video = view?.video;
    const duration = view?.duration || video?.duration;
    if (!view?.playback || !video || !Number.isFinite(duration) || duration <= 0) return;
    video.currentTime = Math.max(0, Math.min(duration, ratio * duration));
    paint(view.item);
  }

  const reviewHost = document.getElementById('review-waveform');
  reviewHost?.addEventListener('click', event => {
    const box = reviewHost.getBoundingClientRect();
    if (box.width > 0) seekReview((event.clientX - box.left) / box.width);
  });
  // 슬라이더 키보드 조작: 좌·하 방향키는 SEEK_STEP초 뒤로, 우·상은 앞으로, Home은 처음, End는 끝.
  reviewHost?.addEventListener('keydown', event => {
    const view = current;
    const video = view?.video;
    const duration = view?.duration || video?.duration;
    if (!view?.playback || !video || !duration) return;
    const steps = { ArrowLeft: -SEEK_STEP, ArrowDown: -SEEK_STEP, ArrowRight: SEEK_STEP, ArrowUp: SEEK_STEP };
    let time = null;
    if (event.key in steps) time = video.currentTime + steps[event.key];
    else if (event.key === 'Home') time = 0;
    else if (event.key === 'End') time = duration;
    if (time === null) return;
    event.preventDefault();
    seekReview(time / duration);
  });
  // 재생 위치가 바뀌면 완료 영상의 파형 칠하기를 따라 옮긴다.
  const reviewVideo = document.getElementById('review-video');
  for (const name of ['timeupdate', 'seeked', 'loadedmetadata', 'emptied']) reviewVideo?.addEventListener(name, () => {
    if (current) paint(current.item);
  });

  /** 탭이 숨겨지면 남은 보간을 끝내고 목표값으로 바로 그린다. 동작 줄이기 설정과 상관없이 보간한다(사용자 결정, 2026-11-11). */
  function finishMotion() {
    if (document.hidden) {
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
  // 페이지를 떠날 때 진행 중 요청·WaveSurfer·애니메이션을 모두 정리한다.
  addEventListener('pagehide', () => {
    active?.controller.abort();
    for (const host of [...views.keys()]) dispose(host);
    entries.clear();
    cache.clear();
    if (frame) cancelAnimationFrame(frame);
  });

  // 공개 이름. queue-view.js(sync)와 video-review.js(review)가 부른다.
  window.FileWaveforms = { sync, review: showReview };
})();
