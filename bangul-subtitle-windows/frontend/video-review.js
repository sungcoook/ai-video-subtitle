/*
 * video-review.js - 검토 화면의 원본 영상 플레이어: 영상 재생, 재생 위치의 자막 행 강조·따라가기,
 *   편집 중인 초안까지 반영한 CC 자막 미리보기, 자막 행의 '▶ 시각' 버튼으로 이동.
 *
 * 화면에서 맡는 부분: #review-player(#review-video, #inline-captions, #player-status, #player-content,
 *   #player-toggle, #cc-toggle, #cc-version, #follow-caption), #subtitle-body 안 .cue-jump 버튼과 .active-caption 강조.
 * API (backend/app/video_routes.py):
 *   GET  /api/videos/{id}/source - 원본 영상(<video src>, 브라우저가 Range 요청으로 필요한 부분만 받는다).
 *        재생 오류 때 HEAD로 다시 물어 원인(404 등)을 구분한다. 자막 파일 작업은 원본이 없어 요청하지 않는다(서버도 409).
 *   POST /api/videos/{id}/preview?format=vtt {revision, changes|segments} → {format, encoding, revision, text, cues}
 *        저장 안 한 초안까지 넣은 VTT(text)를 받아 <track>으로 붙인다(Blob URL, 바꿀 때 해제). 서버는 DB에 쓰지 않는다.
 * 원칙: 자막 원본 데이터는 app.js(state.result·state.draft)가 가진다. 이 파일은 읽기만 한다.
 * 로드 순서: app.js·transcript.js보다 먼저 로드된다(그 파일들이 실행 시점에 window.ReviewPlayer를 부른다).
 *   그래서 전역 $ 대신 document.getElementById를 쓰고, app.js의 state·api·appURL·timecode·editPayload·selectedJob과
 *   transcript.js의 segmentRows는 함수 안에서만(호출 시점에) 부른다. DOM 요소 찾기와 이벤트 연결은 로드 즉시 한다
 *   (defer 스크립트라 그 시점에 index.html의 요소가 이미 있다).
 * 이 파일이 쓰는 모듈: window.FileWaveforms.review(job, video)(file-waveforms.js, 먼저 로드) - 플레이어 아래 파형.
 *   파형 그리기(WaveSurfer)는 file-waveforms.js가 맡고, 이 파일은 <video> 요소만 넘긴다.
 * 왜 따로 있는가: 영상 재생 상태(현재 시각·트랙·전체화면)는 자막 목록 그리기(transcript.js)와 수명이 달라
 *   영상 교체 세대(generation)·CC 요청 번호로 늦은 응답을 따로 걸러야 한다. 이 파일이 없으면 자막을 음성과 대조할 수 없다.
 * 전체 흐름에서의 위치: 처리가 끝난(또는 진행 중인) 영상의 검토 단계. 서버 처리에는 관여하지 않는다.
 * 다른 파일과의 연결 (window.ReviewPlayer):
 *   sync() - 선택 영상이 바뀌면 영상을 바꿔 로드한다(transcript.js).
 *   rendered() - 자막 목록을 다시 그린 뒤 행 목록을 다시 모으고 CC를 맞춘다(transcript.js).
 *   jumpButton(segment) - 자막 행에 넣을 '▶ 시각' 버튼을 만든다(transcript.js).
 *   draftChanged() - 초안이 바뀌면 300ms 뒤 CC 미리보기를 다시 받는다(transcript.js).
 *   seek(time, options) - 목차 이동(analysis.js)과 이 파일의 자막 행 버튼(jump)이 쓴다.
 */
(() => {
  const CAPTION_DEBOUNCE_MS = 300; // 초안 입력이 멈춘 뒤 CC 미리보기를 다시 받을 때까지
  const SEEK_TIMEOUT_MS = 8000; // 엄격 이동(strict)에서 seeked를 기다리는 최대 시간
  const FOLLOW_MARGIN_PX = 8; // 자막 따라가기 때 행을 화면 끝에서 띄우는 여백

  const el = id => document.getElementById(id);
  const video = el('review-video');
  const inlineCaptions = el('inline-captions');
  let jobId = null; // 지금 플레이어에 올린 영상 ID
  let sourceURL = ''; // 그 영상의 원본 주소
  let generation = 0; // 영상을 바꿀 때마다 증가. 이전 영상의 늦은 응답·이벤트를 무시한다.
  let rows = new Map(); // 구간 ID → 자막 행 DOM
  let activeIds = new Set(); // 지금 강조 중인 구간 ID
  let captionKey = null; // 마지막으로 요청한 CC 내용 키 [영상, revision, 편집 내용]
  let captionRequest = 0; // CC 요청마다 증가. 늦은 응답을 버린다.
  let captionController = null; // 진행 중 CC 요청 취소용
  let captionTrack = null; // 지금 쓰는 <track>
  let ccWanted = true; // 사용자가 CC를 켜 두었는지
  let replacingTrack = false; // 트랙 교체 중(textTracks change 이벤트를 사용자 조작으로 보지 않기 위해)
  let inlineCaptionKey = ''; // 화면 위 자막에 마지막으로 그린 글
  let captionTimer; // draftChanged가 건 CC 재요청 setTimeout ID
  const ownedTracks = new Map(); // 이 파일이 만든 <track> → Blob URL (해제용)

  // ─── CC 자막 트랙 ───

  /** <track>을 영상에서 떼고, 이 파일이 만든 Blob URL이면 해제한다(메모리 누수 방지). */
  function disposeTrack(track) {
    track.remove();
    const url = ownedTracks.get(track);
    if (url) URL.revokeObjectURL(url);
    ownedTracks.delete(track);
  }

  /** 진행 중 CC 요청을 취소하고 모든 트랙을 없앤다(영상 변경·페이지 이탈·오류 때). */
  function clearCaptions() {
    clearTimeout(captionTimer);
    captionRequest++;
    captionController?.abort();
    captionController = null;
    for (const track of ownedTracks.keys()) disposeTrack(track);
    captionTrack = null;
    captionKey = null;
    replacingTrack = false;
    renderInlineCaptions();
    el('cc-toggle').disabled = true;
    el('cc-version').textContent = '';
  }

  /** CC 버튼의 눌림 상태(aria-pressed)와 글자를 ccWanted에 맞춘다. */
  function ccButton() {
    el('cc-toggle').setAttribute('aria-pressed', String(ccWanted));
    el('cc-toggle').textContent = ccWanted ? '자막 끄기' : '자막 켜기';
  }

  /** 영상 전체화면·PiP처럼 브라우저가 직접 자막을 그려야 하는 상태인지. */
  function nativeCaptionDisplay() {
    return document.fullscreenElement === video || video.webkitDisplayingFullscreen || document.pictureInPictureElement === video;
  }

  /**
   * 영상 위(#inline-captions)에 지금 활성 자막을 그린다.
   * 브라우저가 해석한 VTT cue를 그대로 쓴다(저장 안 한 미리보기 편집과 정확한 cue 시각 포함).
   * cue 글은 getCueAsHTML()의 textContent로만 꺼내 넣는다(HTML로 해석하지 않음).
   */
  function renderInlineCaptions() {
    const cues = ccWanted && captionTrack && !nativeCaptionDisplay() && !video.error ? Array.from(captionTrack.track.activeCues || []) : [];
    const texts = cues.map(cue => cue.getCueAsHTML().textContent);
    const key = JSON.stringify(texts);
    if (key !== inlineCaptionKey) {
      inlineCaptionKey = key;
      inlineCaptions.replaceChildren(...texts.map(text => {
        const line = document.createElement('span');
        line.className = 'inline-caption';
        line.textContent = text;
        return line;
      }));
    }
    inlineCaptions.hidden = !texts.length;
  }

  /** CC 표시 방식을 맞춘다. 영상 전체화면·PiP에서는 옆 요소를 덮어 그릴 수 없어 브라우저 기본 CC를 쓴다. */
  function syncCaptionDisplay() {
    video.classList.toggle('native-captions', Boolean(nativeCaptionDisplay()));
    if (captionTrack) captionTrack.track.mode = ccWanted ? 'showing' : 'hidden';
    renderInlineCaptions();
    ccButton();
  }

  /**
   * 지금 초안을 반영한 VTT를 받아 새 <track>으로 붙이고, 로드되면 이전 트랙과 바꾼다.
   * 같은 내용(captionKey)이면 다시 받지 않는다.
   * 주의: 요청·로드 사이에 다른 요청이 나갔거나(captionRequest) 영상이 바뀌었으면(generation) 결과를 버린다.
   *   교체가 끝날 때까지 이전 트랙을 남겨 CC가 깜빡이지 않게 한다.
   */
  async function syncCaptions() {
    clearTimeout(captionTimer);
    if (!jobId || state.result?.job.id !== jobId || state.result.job.state !== 'completed') return;
    const revision = state.result.job.revision;
    // editPayload(app.js)는 저장 요청과 같은 모양의 초안 본문이다. 초안이 같으면 같은 키라 다시 받지 않는다.
    const key = JSON.stringify([jobId, revision, editPayload()]);
    if (key === captionKey) return;
    captionKey = key;
    captionController?.abort();
    captionController = new AbortController();
    for (const track of ownedTracks.keys()) if (track !== captionTrack) disposeTrack(track);
    const request = ++captionRequest, version = generation, id = jobId;
    replacingTrack = true;
    el('cc-version').textContent = '';
    try {
      const result = await api(`/api/videos/${encodeURIComponent(id)}/preview?format=vtt`, {
        method: 'POST',
        signal: captionController.signal,
        body: JSON.stringify({ revision, ...editPayload() })
      });
      if (request !== captionRequest || version !== generation) return;
      const url = URL.createObjectURL(new Blob([result.text], { type: 'text/vtt;charset=utf-8' }));
      const track = document.createElement('track');
      track.kind = 'subtitles';
      track.srclang = 'ko';
      track.label = '한국어';
      track.src = url;
      ownedTracks.set(track, url);
      track.addEventListener('load', () => {
        if (request !== captionRequest || version !== generation) {
          disposeTrack(track);
          return;
        }
        const old = captionTrack;
        captionTrack = track;
        if (old) disposeTrack(old);
        replacingTrack = false;
        // 서버 종료 중(작업 공간 잠금 뒤)에 늦게 도착한 자막 트랙은 버튼을 다시 켜지 않는다.
        el('cc-toggle').disabled = document.body.classList.contains('server-stopping');
        el('cc-version').textContent = '';
        syncCaptionDisplay();
      }, { once: true });
      track.addEventListener('error', () => {
        disposeTrack(track);
        if (request !== captionRequest || version !== generation) return;
        clearCaptions();
        el('cc-version').textContent = 'CC 트랙을 읽지 못했습니다. 자막 탭을 다시 선택해 재시도하세요.';
      }, { once: true });
      video.append(track);
      track.track.addEventListener('cuechange', () => {
        if (captionTrack === track) renderInlineCaptions();
      });
      // 처음에는 숨김으로 붙인다. 브라우저가 VTT를 읽어야 load가 오고, 그때 syncCaptionDisplay가 보일지 정한다.
      track.track.mode = 'hidden';
    } catch (error) {
      if (request !== captionRequest || version !== generation || error.name === 'AbortError') return;
      clearCaptions();
      el('cc-version').textContent = `CC 미리보기 실패: ${error.message} 자막 탭을 다시 선택해 재시도하세요.`;
    }
  }

  /** 초안이 바뀌었다: 진행 중 CC 요청을 취소하고 CAPTION_DEBOUNCE_MS 뒤 다시 받는다. */
  function draftChanged() {
    clearTimeout(captionTimer);
    captionRequest++;
    captionController?.abort();
    for (const track of ownedTracks.keys()) if (track !== captionTrack) disposeTrack(track);
    captionKey = null;
    replacingTrack = true;
    el('cc-version').textContent = '';
    captionTimer = setTimeout(syncCaptions, CAPTION_DEBOUNCE_MS);
  }

  // ─── 재생 위치 강조와 따라가기 ───

  /**
   * 재생 중인 자막 행이 화면 밖이면 스크롤해 보이게 한다.
   * '자막 따라가기'가 꺼졌거나 수정 모드이면 움직이지 않는다(편집 중 스크롤이 튀지 않게).
   * 요약·목차·JSON은 자막 옆 곁 패널에 있어 자막 따라가기를 막지 않는다.
   */
  function follow(row) {
    if (!row || !el('follow-caption').checked || state.editing) return;
    const body = el('subtitle-body');
    const bounds = body.getBoundingClientRect();
    const item = row.getBoundingClientRect();
    if (item.top < bounds.top + FOLLOW_MARGIN_PX || item.bottom > bounds.bottom - FOLLOW_MARGIN_PX) body.scrollTop += item.top - bounds.top - FOLLOW_MARGIN_PX;
  }

  /** 재생 시각이 속한 자막 행에 .active-caption·aria-current를 달고, 새로 활성화된 행이 있으면 따라간다. */
  function highlight(forceFollow = false) {
    const segments = state.result?.job.id === jobId ? state.result.segments : [];
    const time = video.currentTime;
    const next = new Set(segments.filter(segment => time >= segment.start && time < segment.end).map(segment => segment.id));
    for (const id of activeIds) if (!next.has(id)) {
      rows.get(id)?.classList.remove('active-caption');
      rows.get(id)?.removeAttribute('aria-current');
    }
    for (const id of next) {
      rows.get(id)?.classList.add('active-caption');
      rows.get(id)?.setAttribute('aria-current', 'time');
    }
    const changed = [...next].some(id => !activeIds.has(id));
    activeIds = next;
    if (changed || forceFollow) follow(rows.get(next.values().next().value));
  }

  /** 자막 목록을 다시 그린 뒤(transcript.js renderResult) 행 지도를 새로 모으고 강조·버튼·CC를 다시 맞춘다. */
  function rendered() {
    rows = segmentRows();
    activeIds = new Set();
    highlight();
    updateJumpButtons();
    syncCaptions();
  }

  /** 영상 메타데이터가 없거나 재생 오류면 '▶ 시각' 버튼을 막는다. */
  function updateJumpButtons() {
    for (const button of el('subtitle-body').querySelectorAll('.cue-jump')) button.disabled = video.readyState < 1 || Boolean(video.error);
  }

  /**
   * 자막 행에 넣을 '▶ 시각' 버튼을 만든다(transcript.js가 행마다 부른다). 클릭은 #subtitle-body 위임 처리기가 받는다.
   * 표시는 시작 초를 반올림한 'HH:MM:SS'(timecode의 ',mmm' 네 글자를 잘라 냄).
   */
  function jumpButton(segment) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'cue-jump';
    button.dataset.cue = segment.id;
    button.textContent = `▶ ${timecode(Math.round(segment.start)).slice(0, -4)}`;
    button.setAttribute('aria-label', `${segment.sequence}번 자막 구간 재생`);
    button.title = state.result?.job?.subtitle_source ? '자막 파일로 만든 작업이라 재생할 영상이 없습니다.' : '이 시점으로 이동하여 재생';
    return button;
  }

  // ─── 시간 이동 ───

  /** 구간 id의 시작 시각으로 이동해 재생한다('▶ 시각' 버튼 클릭). */
  async function jump(id) {
    const segment = state.result?.segments.find(item => item.id === id);
    if (!segment) return;
    return seek(segment.start);
  }

  /**
   * 영상을 time(초)으로 옮긴다. 접혀 있으면 펼친다.
   * 입력 options:
   *   autoplay - false면 재생하지 않는다(단, 이미 재생 중이면 계속 재생)
   *   expectedJob - 이 영상 ID가 아니면 이동하지 않는다(다른 영상으로 바뀐 뒤 늦은 목차 이동 방지)
   *   strict - 목차 이동용. 시각이 영상 범위 밖이면 거절하고, seeked가 올 때까지(최대 SEEK_TIMEOUT_MS) 기다려
   *            실제로 도착했는지(0.5초 이내) 확인한다.
   * 출력: Promise<boolean> - 이동 성공 여부. 실패 이유는 #player-status에 보인다.
   */
  async function seek(time, options = {}) {
    if (!Number.isFinite(time) || !currentMedia() || video.readyState < 1 || video.error || (options.expectedJob && options.expectedJob !== jobId)) {
      status('영상을 불러올 수 없어 시간 이동을 하지 못했습니다. 자막은 계속 확인할 수 있습니다.', true);
      return false;
    }
    const version = generation;
    if (options.strict && (time < 0 || !Number.isFinite(video.duration) || time >= video.duration)) {
      status('목차 시간이 영상 범위와 맞지 않습니다. 목차를 다시 생성해주세요.', true);
      return false;
    }
    const resume = options.autoplay !== false || !video.paused;
    if (el('player-content').hidden) setExpanded(true);
    // 이미 0.05초 이내에 있으면 seeked가 오지 않을 수 있어 기다리지 않고 성공으로 본다.
    const arrived = options.strict && Math.abs(video.currentTime - time) > .05 ? new Promise(resolve => {
      let timer;
      const finish = () => {
        clearTimeout(timer);
        video.removeEventListener('seeked', finish);
        video.removeEventListener('error', finish);
        const ok = version === generation && !video.error && Math.abs(video.currentTime - time) < .5;
        if (!ok && version === generation) status('목차 시점으로 이동하지 못했습니다. 영상 상태를 확인해주세요.', true);
        resolve(ok);
      };
      video.addEventListener('seeked', finish, { once: true });
      video.addEventListener('error', finish, { once: true });
      timer = setTimeout(finish, SEEK_TIMEOUT_MS);
    }) : Promise.resolve(true);
    // 길이를 아직 모르면(duration이 NaN·Infinity) 요청한 시각을 그대로 쓴다.
    video.currentTime = Math.max(0, Math.min(time, Number.isFinite(video.duration) ? video.duration : time));
    try {
      if (resume) await video.play();
    } catch {
      // 브라우저 자동 재생 정책으로 재생이 막혀도 이동은 된 상태다.
      if (version === generation) status('해당 시점으로 이동했습니다. 영상의 재생 버튼을 눌러주세요.');
    }
    return arrived;
  }

  // ─── 이벤트 연결 ───

  // '▶ 시각' 버튼은 행을 다시 그릴 때마다 새로 생기므로 목록 바깥 #subtitle-body에서 한 번만 받는다.
  el('subtitle-body').addEventListener('click', event => {
    const button = event.target.closest('.cue-jump');
    if (button && !button.disabled) jump(button.dataset.cue);
  });
  el('follow-caption').addEventListener('change', () => highlight(true));
  el('cc-toggle').addEventListener('click', () => {
    if (!captionTrack || el('cc-toggle').disabled) return;
    ccWanted = !ccWanted;
    syncCaptionDisplay();
  });
  // 브라우저 기본 CC 메뉴로 켜고 끈 것도 반영한다(트랙 교체 중의 변화는 무시).
  video.textTracks.addEventListener('change', () => {
    if (!captionTrack || replacingTrack) return;
    ccWanted = captionTrack.track.mode === 'showing';
    renderInlineCaptions();
    ccButton();
  });
  document.addEventListener('fullscreenchange', syncCaptionDisplay);
  for (const eventName of ['webkitbeginfullscreen', 'webkitendfullscreen', 'enterpictureinpicture', 'leavepictureinpicture']) video.addEventListener(eventName, syncCaptionDisplay);
  for (const eventName of ['seeked', 'loadedmetadata', 'emptied', 'error']) video.addEventListener(eventName, renderInlineCaptions);

  /** 플레이어 안내(#player-status)를 바꾼다. error면 오류 모양(.error)으로 보인다. */
  function status(text, error = false) {
    el('player-status').textContent = text;
    el('player-status').classList.toggle('error', error);
  }

  /** 지금 재생 중인 영상이 이 파일이 올린 영상인지(다른 src로 바뀐 직후의 이벤트를 걸러 냄). */
  function currentMedia() {
    return jobId && (!video.currentSrc || video.currentSrc === sourceURL);
  }

  // ─── 영상 바꾸기 ───

  /**
   * 선택 영상이 바뀌었으면 이전 영상을 멈추고 내린 뒤(src 제거) 새 원본 영상을 올린다.
   * 플레이어는 펼친 상태로 시작하고(업로드 직후부터, 사용자 결정 2026-11-01), CC·따라가기 설정은 기본값(켜짐)으로 되돌린다.
   */
  function sync() {
    const selected = selectedJob();
    // 자막 파일 작업은 영상·음성이 없다. 플레이어·파형 칸을 통째로 숨기고 원본을 요청하지 않는다(서버도 409).
    const job = selected?.subtitle_source ? null : selected;
    el('review-player').hidden = !job;
    el('player-toggle').disabled = !job;
    el('player-toggle').title = selected?.subtitle_source ? '자막 파일로 만든 작업이라 재생할 영상이 없습니다.' : '';
    // 음성 파일은 같은 <video> 로 재생하되 빈 화면 가운데에 '음성 파일' 표시를 둔다(video-review.css).
    video.parentElement.classList.toggle('audio-only', Boolean(job?.audio_only));
    // 선택 영상의 파형: 같은 영상이어도 상태(처리 중 → 완료)가 바뀌면 칠하는 방식이 바뀐다.
    window.FileWaveforms?.review(job || null, video);
    if ((job?.id || null) === jobId) return;
    setExpanded(Boolean(job));
    generation++;
    clearCaptions();
    ccWanted = true;
    ccButton();
    el('follow-caption').checked = true;
    activeIds = new Set();
    // src를 지우고 load()를 불러야 이전 영상의 내려받기·디코딩이 실제로 멈춘다.
    video.pause();
    video.removeAttribute('src');
    video.load();
    jobId = job?.id || null;
    sourceURL = jobId ? appURL(`/api/videos/${encodeURIComponent(jobId)}/source`) : '';
    if (!jobId) return;
    status('원본 영상을 불러오는 중입니다.');
    video.src = sourceURL;
    video.load();
  }

  video.addEventListener('loadedmetadata', () => {
    if (currentMedia()) status('시간 버튼이나 파형을 누르면 그 구간으로 이동합니다');
  });
  // 영상 칸을 실제 영상 비율에 맞춘다(workspace-shell.css --video-ratio). 화면이 없는 음성 파일·영상을 내린 때는 기본 16:9로 둔다.
  // resize: 재생 중 해상도가 바뀌는 영상도 따라간다.
  for (const eventName of ['loadedmetadata', 'resize', 'emptied']) video.addEventListener(eventName, () => {
    const content = el('player-content');
    if (video.videoWidth && video.videoHeight) content.style.setProperty('--video-ratio', String(video.videoWidth / video.videoHeight));
    else content.style.removeProperty('--video-ratio');
  });
  video.addEventListener('timeupdate', () => {
    if (currentMedia()) highlight();
  });
  for (const eventName of ['seeked', 'pause', 'ended', 'loadedmetadata']) video.addEventListener(eventName, () => {
    if (currentMedia()) {
      highlight();
      updateJumpButtons();
    }
  });
  // 재생 오류: 형식 문제인지, 파일이 없는지(404), 서버 연결 문제인지 HEAD 요청으로 구분해 안내한다.
  // 자막 편집·다운로드는 영상 없이도 계속 쓸 수 있다.
  video.addEventListener('error', async () => {
    if (!currentMedia() || !video.error) return;
    const version = generation, url = sourceURL;
    status('Chrome에서 재생할 수 없는 형식이거나 영상이 손상되었습니다. 자막 편집·다운로드는 계속 사용할 수 있습니다.', true);
    updateJumpButtons();
    try {
      const response = await fetch(url, { method: 'HEAD' });
      if (version !== generation) return;
      if (!response.ok) status(response.status === 404 ? '원본 영상 파일을 찾을 수 없습니다. 자막 편집·다운로드는 계속 사용할 수 있습니다.' : '영상을 불러오지 못했습니다. 서버 연결 상태를 확인해주세요.', true);
    } catch {
      if (version === generation) status('영상 연결에 실패했습니다. 서버 연결 상태를 확인해주세요.', true);
    }
  });

  /** 플레이어 영역을 펼치거나 접는다. 접으면 재생을 멈춘다(영상은 내리지 않음). */
  function setExpanded(expanded) {
    const content = el('player-content');
    content.hidden = !expanded;
    el('review-player').classList.toggle('player-collapsed', content.hidden);
    el('player-toggle').setAttribute('aria-expanded', String(!content.hidden));
    el('player-toggle').querySelector('span').textContent = content.hidden ? '영상 펼치기' : '영상 접기';
    if (content.hidden) video.pause();
  }
  el('player-toggle').addEventListener('click', () => setExpanded(el('player-content').hidden));
  // 페이지를 떠날 때 재생을 멈추고 진행 중 CC 요청·Blob URL을 정리한다.
  window.addEventListener('pagehide', () => {
    video.pause();
    clearCaptions();
  });

  // 공개 이름. transcript.js·analysis.js와 테스트가 이 이름으로 부른다.
  window.ReviewPlayer = { sync, rendered, jumpButton, draftChanged, seek };
})();
