/* Original media preview. Canonical subtitle data remains owned by app.js. */
(() => {
  const el = id => document.getElementById(id);
  const video = el('review-video');
  const inlineCaptions = el('inline-captions');
  let jobId = null, sourceURL = '', generation = 0;
  let rows = new Map(), activeIds = new Set();
  let captionKey = null, captionRequest = 0, captionController = null, captionTrack = null;
  let ccWanted = true, replacingTrack = false, inlineCaptionKey = '';
  let captionTimer;
  const ownedTracks = new Map();
  function disposeTrack(track) {
    track.remove();
    const url = ownedTracks.get(track);
    if (url) URL.revokeObjectURL(url);
    ownedTracks.delete(track);
  }
  function clearCaptions() {
    clearTimeout(captionTimer);
    captionRequest++;
    captionController?.abort();
    captionController = null;
    for (const track of ownedTracks.keys()) disposeTrack(track);
    captionTrack = null; captionKey = null; replacingTrack = false;
    renderInlineCaptions();
    el('cc-toggle').disabled = true;
    el('cc-version').textContent = '자막은 생성 완료 후 연결됩니다.';
  }
  function ccButton() {
    el('cc-toggle').setAttribute('aria-pressed', String(ccWanted));
    el('cc-toggle').textContent = ccWanted ? '자막 끄기' : '자막 켜기';
  }
  function nativeCaptionDisplay() {
    return document.fullscreenElement === video || video.webkitDisplayingFullscreen || document.pictureInPictureElement === video;
  }
  function renderInlineCaptions() {
    // Use the browser's parsed VTT cues, including unsaved preview edits and exact cue timing.
    const cues = ccWanted && captionTrack && !nativeCaptionDisplay() && !video.error
      ? Array.from(captionTrack.track.activeCues || []) : [];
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
  function syncCaptionDisplay() {
    // Native video fullscreen/PiP cannot display a sibling overlay. Keep its existing CC rendering.
    video.classList.toggle('native-captions', Boolean(nativeCaptionDisplay()));
    if (captionTrack) captionTrack.track.mode = ccWanted ? 'showing' : 'hidden';
    renderInlineCaptions();
    ccButton();
  }
  async function syncCaptions() {
    clearTimeout(captionTimer);
    if (!jobId || state.result?.job.id !== jobId || state.result.job.state !== 'completed') return;
    const revision = state.result.job.revision;
    const changes = draftChanges();
    const key = JSON.stringify([jobId, revision, editPayload()]);
    if (key === captionKey) return;
    captionKey = key;
    captionController?.abort();
    captionController = new AbortController();
    for (const track of ownedTracks.keys()) if (track !== captionTrack) disposeTrack(track);
    const request = ++captionRequest, version = generation, id = jobId;
    replacingTrack = true;
    el('cc-version').textContent = dirty() ? '미저장 편집본 · CC 갱신 중 · 다운로드는 마지막 저장본 기준' : '저장본 VTT 미리보기를 준비하고 있습니다.';
    try {
      const result = await api(`/api/videos/${encodeURIComponent(id)}/preview?format=vtt`, {
        method: 'POST', signal: captionController.signal, body: JSON.stringify({revision, ...editPayload()})
      });
      if (request !== captionRequest || version !== generation) return;
      const url = URL.createObjectURL(new Blob([result.text], {type: 'text/vtt;charset=utf-8'}));
      const track = document.createElement('track');
      track.kind = 'subtitles'; track.srclang = 'ko'; track.label = '한국어'; track.src = url;
      ownedTracks.set(track, url);
      track.addEventListener('load', () => {
        if (request !== captionRequest || version !== generation) {disposeTrack(track);return;}
        const old = captionTrack;
        captionTrack = track;
        if (old) disposeTrack(old);
        replacingTrack = false;
        el('cc-toggle').disabled = false;
        el('cc-version').textContent = dirty() ? `미저장 편집본 미리보기 · 다운로드는 저장본 r${revision} 기준` : `마지막 저장본 r${revision} · 한국어 VTT 미리보기`;
        syncCaptionDisplay();
      }, {once: true});
      track.addEventListener('error', () => {
        disposeTrack(track);
        if (request !== captionRequest || version !== generation) return;
        clearCaptions();
        el('cc-version').textContent = 'CC 트랙을 읽지 못했습니다. 자막 탭을 다시 선택해 재시도하세요.';
      }, {once: true});
      video.append(track);
      track.track.addEventListener('cuechange', () => {
        if (captionTrack === track) renderInlineCaptions();
      });
      track.track.mode = 'hidden';
    } catch (error) {
      if (request !== captionRequest || version !== generation || error.name === 'AbortError') return;
      clearCaptions();
      el('cc-version').textContent = `CC 미리보기 실패: ${error.message} 자막 탭을 다시 선택해 재시도하세요.`;
    }
  }
  function draftChanged() {
    clearTimeout(captionTimer);
    captionRequest++;
    captionController?.abort();
    for (const track of ownedTracks.keys()) if (track !== captionTrack) disposeTrack(track);
    captionKey = null;
    replacingTrack = true;
    el('cc-version').textContent = dirty() ? '미저장 편집본 · CC 갱신 중 · 다운로드는 마지막 저장본 기준' : '저장본 CC를 갱신하고 있습니다.';
    captionTimer = setTimeout(syncCaptions, 300);
  }
  function follow(row) {
    if (!row || !el('follow-caption').checked || state.editing || el('subtitle-body').querySelector('.review-overview[open]')) return;
    const body = el('subtitle-body'), bounds = body.getBoundingClientRect(), item = row.getBoundingClientRect();
    if (item.top < bounds.top + 8 || item.bottom > bounds.bottom - 8) body.scrollTop += item.top - bounds.top - 8;
  }
  function highlight(forceFollow = false) {
    const segments = state.result?.job.id === jobId ? state.result.segments : [];
    const time = video.currentTime;
    const next = new Set(segments.filter(s => time >= s.start && time < s.end).map(s => s.id));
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
  function rendered() {
    rows = new Map([...el('subtitle-body').querySelectorAll('.segment')].map(row => [row.dataset.segment, row]));
    activeIds = new Set();
    highlight();
    updateJumpButtons();
    syncCaptions();
  }
  function updateJumpButtons() {
    for (const button of el('subtitle-body').querySelectorAll('.cue-jump')) button.disabled = video.readyState < 1 || Boolean(video.error);
  }
  function jumpButton(segment) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'cue-jump';
    button.dataset.cue = segment.id;
    button.textContent = `▶ ${timecode(Math.round(segment.start)).slice(0, -4)}`;
    button.setAttribute('aria-label', `${segment.sequence}번 자막 구간 재생`);
    button.title = '이 시점으로 이동하여 재생';
    return button;
  }
  async function jump(id) {
    const segment = state.result?.segments.find(s => s.id === id);
    if (!segment) return;
    return seek(segment.start);
  }
  async function seek(time, options = {}) {
    if (!Number.isFinite(time) || !currentMedia() || video.readyState < 1 || video.error || (options.expectedJob && options.expectedJob !== jobId)) {
      status('영상을 불러올 수 없어 시간 이동을 하지 못했습니다. 자막은 계속 확인할 수 있습니다.', true);
      return false;
    }
    const version = generation;
    if(options.strict && (time<0 || !Number.isFinite(video.duration) || time>=video.duration)){
      status('목차 시간이 영상 범위와 맞지 않습니다. 목차를 다시 생성해주세요.',true);return false;
    }
    const resume = options.autoplay !== false || !video.paused;
    if (el('player-content').hidden) setExpanded(true);
    const arrived = options.strict && Math.abs(video.currentTime-time)>.05 ? new Promise(resolve=>{
      let timer;
      const finish=()=>{clearTimeout(timer);video.removeEventListener('seeked',finish);video.removeEventListener('error',finish);const ok=version===generation&&!video.error&&Math.abs(video.currentTime-time)<.5;if(!ok&&version===generation)status('목차 시점으로 이동하지 못했습니다. 영상 상태를 확인해주세요.',true);resolve(ok);};
      video.addEventListener('seeked',finish,{once:true});video.addEventListener('error',finish,{once:true});timer=setTimeout(finish,8000);
    }) : Promise.resolve(true);
    video.currentTime = Math.max(0, Math.min(time, Number.isFinite(video.duration)?video.duration:time));
    try { if(resume)await video.play(); }
    catch { if (version === generation) status('해당 시점으로 이동했습니다. 영상의 재생 버튼을 눌러주세요.'); }
    return arrived;
  }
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
  video.textTracks.addEventListener('change', () => {
    if (!captionTrack || replacingTrack) return;
    ccWanted = captionTrack.track.mode === 'showing';
    renderInlineCaptions();
    ccButton();
  });
  document.addEventListener('fullscreenchange', syncCaptionDisplay);
  for (const event of ['webkitbeginfullscreen', 'webkitendfullscreen', 'enterpictureinpicture', 'leavepictureinpicture']) video.addEventListener(event, syncCaptionDisplay);
  for (const event of ['seeked', 'loadedmetadata', 'emptied', 'error']) video.addEventListener(event, renderInlineCaptions);
  function status(text, error = false) {
    el('player-status').textContent = text;
    el('player-status').classList.toggle('error', error);
  }
  function currentMedia() { return jobId && (!video.currentSrc || video.currentSrc === sourceURL); }
  function sync() {
    const job = state.batch?.jobs.find(j => j.id === state.selected);
    el('review-player').hidden = !job;
    if ((job?.id || null) === jobId) return;
    setExpanded(false);
    generation++;
    clearCaptions();
    ccWanted = true;
    ccButton();
    el('follow-caption').checked = true;
    activeIds = new Set();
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
    if (currentMedia()) status('원본 영상 · 시간 버튼으로 해당 자막 구간을 확인하세요.');
  });
  video.addEventListener('timeupdate', () => { if (currentMedia()) highlight(); });
  for (const event of ['seeked', 'pause', 'ended', 'loadedmetadata']) video.addEventListener(event, () => { if (currentMedia()) {highlight();updateJumpButtons();} });
  video.addEventListener('error', async () => {
    if (!currentMedia() || !video.error) return;
    const version = generation, url = sourceURL;
    status('Chrome에서 재생할 수 없는 형식이거나 영상이 손상되었습니다. 자막 편집·다운로드는 계속 사용할 수 있습니다.', true);
    updateJumpButtons();
    try {
      const response = await fetch(url, {method: 'HEAD'});
      if (version !== generation) return;
      if (!response.ok) status(response.status === 404 ? '원본 영상 파일을 찾을 수 없습니다. 자막 편집·다운로드는 계속 사용할 수 있습니다.' : '영상을 불러오지 못했습니다. 서버 연결 상태를 확인해주세요.', true);
    } catch { if (version === generation) status('영상 연결에 실패했습니다. 서버 연결 상태를 확인해주세요.', true); }
  });
  function setExpanded(expanded) {
    const content = el('player-content');
    content.hidden = !expanded;
    el('review-player').classList.toggle('player-collapsed', content.hidden);
    el('player-toggle').setAttribute('aria-expanded', String(!content.hidden));
    el('player-toggle').textContent = content.hidden ? '영상 펼치기' : '영상 접기';
    if (content.hidden) video.pause();
  }
  el('player-toggle').addEventListener('click', () => setExpanded(el('player-content').hidden));
  window.addEventListener('pagehide', () => {video.pause();clearCaptions();});
  window.ReviewPlayer = {sync, rendered, jumpButton, draftChanged, seek};
})();
