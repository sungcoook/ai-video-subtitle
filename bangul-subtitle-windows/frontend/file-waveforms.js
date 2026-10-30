/* Real peak envelopes only. The media player never drives these STT masks. */
(() => {
  'use strict';
  const entries = new Map(), views = new Map(), cache = new Map();
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const inactive = item => ['failed', 'stopped', 'stop_requested', 'resetting', 'reset_failed'].includes(item.job.state);
  let active = null, frame = 0, current = null, instances = 0;
  const targetOf = job => job.state === 'completed' ? 100 : Math.min(99, Math.floor(Math.max(0, Math.min(1, Number(job.progress) || 0)) * 100));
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
  function entry(job) {
    let item = entries.get(job.id);
    if (!item) {
      const value = targetOf(job);
      item = {id: job.id, job, attempt: job.started, value, target: value, from: value, since: 0, moving: false, views: new Set(), error: '', retries: 0};
      entries.set(job.id, item);
    }
    return item;
  }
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
  function tick(now) {
    frame = 0;
    let moving = false;
    for (const item of entries.values()) {
      if (!item.moving) continue;
      // A queued RAF timestamp may precede a mid-frame progress update.
      const fraction = document.hidden || reduced.matches ? 1 : Math.max(0, Math.min(1, (now - item.since) / 650));
      const ease = 1 - Math.pow(1 - fraction, 3);
      item.value = fraction === 1 ? item.target : item.from + (item.target - item.from) * ease;
      item.moving = fraction < 1;
      moving ||= item.moving;
      paint(item);
    }
    if (moving) frame = requestAnimationFrame(tick);
  }
  function update(job) {
    const item = entry(job), target = targetOf(job);
    const reset = item.attempt !== job.started || target < item.target;
    const terminal = !['processing', 'queued'].includes(job.state) && job.state !== 'completed';
    item.job = job; item.attempt = job.started;
    if (reset) { item.error = ''; item.retries = 0; }
    if (inactive(item) && active?.item === item) active.controller.abort();
    if (reset || terminal || reduced.matches || document.hidden) {
      item.value = item.target = target; item.moving = false;
    } else if (target !== item.target) {
      item.from = item.value; item.target = target; item.since = performance.now(); item.moving = item.value !== target;
      if (item.moving && !frame) frame = requestAnimationFrame(tick);
    }
    paint(item);
    return item;
  }
  function release(view) {
    if (view.wave) { view.wave.destroy(); view.wave = null; instances--; }
    view.canvas.replaceChildren(); view.canvas.hidden = true;
    if (view.fallback) view.fallback.hidden = false;
    view.host.dataset.ready = 'false';
  }
  function dispose(host) {
    const view = views.get(host);
    if (!view) return;
    observer?.unobserve(host); release(view);
    view.item.views.delete(view); views.delete(host);
    if (current === view) current = null;
    if (active?.item === view.item && ![...view.item.views].some(v => v.visible)) active.controller.abort();
  }
  function attach(host, fallback, label, job) {
    const existing = views.get(host);
    if (existing?.item.id === job.id) { update(job); return existing; }
    dispose(host);
    const item = update(job);
    host.classList.add('file-waveform');
    host.setAttribute('role', 'progressbar');
    host.setAttribute('aria-label', `${job.name} 자막 생성 진행률`);
    host.setAttribute('aria-valuemin', '0'); host.setAttribute('aria-valuemax', '100');
    const canvas = document.createElement('div'); canvas.className = 'wave-canvas'; canvas.hidden = true; canvas.setAttribute('aria-hidden', 'true');
    const hint = document.createElement('span'); hint.className = 'wave-hint'; hint.textContent = '오디오 파형 준비 중';
    host.replaceChildren(canvas, hint);
    const view = {host, canvas, hint, label, fallback, item, wave: null, visible: !observer};
    views.set(host, view); item.views.add(view);
    if (observer) observer.observe(host); else prepare(view);
    paint(item); pump();
    return view;
  }
  async function prepare(view) {
    if (!view.visible || view.wave || !views.has(view.host)) return;
    const item = view.item, data = cache.get(item.id);
    if (inactive(item) && !data) { view.hint.textContent = '기본 진행률 표시'; return; }
    if (!window.WaveSurfer || item.error) {
      view.hint.textContent = '기본 진행률 표시';
      view.host.title = item.error || '파형 실행기를 불러오지 못했습니다.';
      return;
    }
    if (!data || instances >= 10) return;
    cache.delete(item.id); cache.set(item.id, data);
    view.canvas.hidden = false;
    let wave;
    try {
      const progressColor = getComputedStyle(view.host).getPropertyValue('--color-progress').trim() || '#84CC16';
      wave = WaveSurfer.create({container: view.canvas, height: view.host.id === 'current-waveform' ? 52 : 38,
        cspNonce: document.querySelector('meta[name=wave-style-nonce]')?.content,
        waveColor: '#64748B', progressColor, cursorWidth: 0, cursorColor: 'transparent',
        interact: false, dragToSeek: false, autoScroll: false, autoCenter: false, hideScrollbar: true,
        normalize: true, fillParent: true, minPxPerSec: 0, mediaControls: false});
      view.wave = wave; instances++; view.duration = data.duration;
      wave.on('error', () => { if (view.wave === wave) { release(view); view.hint.textContent = '기본 진행률 표시'; } });
      await wave.load('', [Float32Array.from(data.peaks)], data.duration);
      if (view.wave !== wave || !views.has(view.host)) return;
      view.host.dataset.ready = 'true'; view.host.title = '실제 오디오 파형 · 자막 생성 진행률';
      view.hint.textContent = '';
      if (view.fallback) view.fallback.hidden = true;
      paint(item);
    } catch {
      if (views.has(view.host) && view.wave === wave) { release(view); view.hint.textContent = '기본 진행률 표시'; }
    }
  }
  async function pump() {
    if (active || document.hidden || !window.WaveSurfer) return;
    const item = [...entries.values()].find(e => !inactive(e) && !cache.has(e.id) && !e.error && [...e.views].some(v => v.visible));
    if (!item) return;
    const controller = new AbortController(); active = {item, controller};
    let retry = false;
    try {
      const response = await fetch(appURL(`/api/videos/${encodeURIComponent(item.id)}/waveform`), {signal: controller.signal});
      if (response.status === 429 && item.retries++ < 3) { retry = true; return; }
      if (!response.ok) throw new Error('이 파일의 파형 대신 기본 진행률을 표시합니다.');
      const data = await response.json();
      if (!Number.isFinite(data.duration) || data.duration <= 0 || !Array.isArray(data.peaks) || data.peaks.length > 16384 ||
          data.peaks.length < 2 || data.peaks.some(n => !Number.isFinite(n) || Math.abs(n) > 1)) throw new Error('파형 데이터가 유효하지 않습니다.');
      if (!entries.has(item.id) || controller.signal.aborted) return;
      cache.set(item.id, data);
      while (cache.size > 16) cache.delete(cache.keys().next().value);
      for (const view of item.views) prepare(view);
    } catch (error) {
      if (inactive(item)) {
        for (const view of item.views) prepare(view);
      } else if (!controller.signal.aborted || [...item.views].some(v => v.visible)) {
        item.error = error.name === 'AbortError' ? '파형 요청이 취소되어 기본 진행률을 표시합니다.' : error.name === 'Error' ? error.message : '이 파일의 파형 대신 기본 진행률을 표시합니다.';
        for (const view of item.views) prepare(view);
      }
    } finally {
      active = null;
      if (retry) setTimeout(pump, 1500);
      else pump();
    }
  }
  function sync(jobs) {
    const ids = new Set(jobs.map(j => j.id));
    for (const [id, item] of entries) if (!ids.has(id)) {
      for (const view of [...item.views]) dispose(view.host);
      entries.delete(id); cache.delete(id);
    }
    for (const job of jobs) update(job);
    if (!entries.size && frame) { cancelAnimationFrame(frame); frame = 0; }
    pump();
  }
  function showCurrent(job) {
    const host = document.getElementById('current-waveform');
    const fallback = document.getElementById('current-progress'), label = document.getElementById('current-percent');
    if (!job) { dispose(host); host.replaceChildren(); host.hidden = true; fallback.hidden = false; fallback.value = 0; label.textContent = '—'; return; }
    host.hidden = false;
    current = attach(host, fallback, label, job);
  }
  function finishMotion() {
    if (document.hidden || reduced.matches) {
      if (frame) cancelAnimationFrame(frame); frame = 0;
      for (const item of entries.values()) { item.value = item.target; item.moving = false; paint(item); }
    } else pump();
  }
  document.addEventListener('visibilitychange', finishMotion);
  reduced.addEventListener?.('change', finishMotion);
  addEventListener('pagehide', () => { active?.controller.abort(); for (const host of [...views.keys()]) dispose(host); entries.clear(); cache.clear(); if (frame) cancelAnimationFrame(frame); });
  window.FileWaveforms = {attach, sync, current: showCurrent};
})();
