/*
 * batch-download.js - 묶음 전체 다운로드: 여러 영상의 마지막 저장본 자막(또는 목차, 자막 입힌 MP4)을 ZIP 하나로 받는다.
 *   형식(data-batch-format): txt·srt·vtt·smi(자막), analysis(목차 내보내기), mp4(자막 입힌 영상).
 *   서버 쪽 형식 목록은 backend/app/batch_download.py FORMATS이다.
 *
 * 화면에서 맡는 부분: #batch-download-wrap(버튼·형식 메뉴·진행 상태 #batch-download-job),
 *   #batch-download-dialog(확인 대화상자: 포함·제외 파일 목록).
 * API (backend/app/batch_download_routes.py → batch_download.py BatchDownloads):
 *   GET  /api/batches/{id}/download-plan?format=&encoding= → 계획(포함 파일·제외 이유·plan_key)
 *   POST /api/batches/{id}/downloads {format, encoding, plan_key, allow_partial} → 준비 작업(task)
 *   GET  /api/batch-downloads/{taskId} → 준비 상태,  POST …/cancel → 취소,  GET …/file → ZIP 파일
 * 흐름: 형식 선택 → 계획 확인 대화상자 → 준비 요청 → 1초마다 상태 확인 → 준비 완료되면 자동으로 한 번 받기.
 *   plan_key로 확인할 때 본 저장 버전에 고정한다(준비 중 새로 저장한 수정은 다음 요청에 반영).
 * 다른 파일과의 연결 (app.js 뒤에 로드, 원래 편집·다운로드 상태는 app.js가 가진다):
 *   window.BatchDownloadUI.update() - generation-controls.js updateControls가 부른다(브라우저 테스트도 직접 부른다).
 *     이 파일의 1초 타이머도 스스로 부른다.
 *   쓰는 전역: state, $, dirty, node, api, toast(app.js), triggerDownload, setDownloadMenu(downloads.js, 영상별 다운로드 메뉴 닫기),
 *     window.ServerControl(종료 중이면 타이머가 아무것도 하지 않음),
 *     window.BangulStorage('subtitle-batch-download': 새로고침 뒤에도 준비 작업을 이어서 확인).
 */
(() => {
  const POLL_MS = 1000; // 준비 상태 확인·버튼 갱신 간격(ms). 늘리면 진행 표시와 자동 받기가 그만큼 늦어진다
  const FINISHED = ['failed', 'cancelled', 'downloaded', 'expired']; // 더 받을 것이 없는 준비 작업 상태
  /** 서버가 아직 준비 중인 작업인지(queued·preparing·rendering·zipping). 준비 완료(ready)와 끝난 상태는 거짓. */
  const active = task => task && !['ready', ...FINISHED].includes(task.state);
  let task = null; // 서버의 ZIP 준비 작업 상태
  let plan = null; // 확인 대화상자에 보여 준 계획
  let planning = false; // 계획 요청 또는 준비 요청 중
  let polling = false; // 상태 확인 요청 중(겹쳐 보내지 않음)
  let attempted = null; // 자동 받기를 이미 시도한 task.id(같은 ZIP을 두 번 받지 않게)
  let selectedFormat = 'srt';
  const format = () => selectedFormat;
  // 인코딩 선택은 SMI에만 의미가 있다(나머지는 UTF-8 고정).
  const encoding = () => format() === 'smi' ? $('batch-download-encoding').value : 'utf-8';

  /** 형식 메뉴(#batch-download-menu)를 열거나 닫고 버튼의 aria-expanded를 맞춘다. */
  function menu(open) {
    $('batch-download-menu').hidden = !open;
    $('batch-download-start').setAttribute('aria-expanded', String(open));
  }

  // ─── 화면 갱신 ───

  /**
   * 버튼 사용 가능 여부와 준비 진행 상태를 그린다.
   * 영상이 2개 이상이고 작업을 시작한 묶음에서만 보인다. 완료 영상이 하나도 없으면 막는다.
   * MP4는 ffmpeg가 있을 때만, 목차(analysis)는 자막만 생성한 묶음이 아닐 때만 고를 수 있다.
   */
  function update() {
    const jobs = state.batch?.jobs || [];
    const started = ['running', 'completed', 'partial', 'failed', 'interrupted', 'stopped', 'stop_requested'].includes(state.batch?.state);
    const eligible = jobs.length >= 2 && started;
    const completed = jobs.filter(job => job.state === 'completed').length;
    $('batch-download-wrap').hidden = !eligible;
    $('batch-download-summary').textContent = `전체 ${jobs.length}개 · 추론 완료 ${completed}개 · 미완료 ${jobs.length-completed}개 · 저장본 ZIP`;
    const blocked = !eligible || !completed || !state.config || state.busy || state.loading || planning || active(task);
    $('batch-download-start').disabled = blocked;
    $('batch-download-start').title = !completed ? '다운로드할 완료 결과가 아직 없습니다.' : '현재 작업의 완료 결과를 ZIP으로 받습니다. 미완료 영상은 확인 후 제외합니다.';
    for (const button of $('batch-download-menu').querySelectorAll('[data-batch-format]')) {
      button.disabled = blocked || (button.dataset.batchFormat === 'mp4' && !state.config?.ffmpeg.available)
        || (button.dataset.batchFormat === 'analysis' && Boolean(state.batch?.subtitles_only));
    }
    if (blocked) menu(false);
    // 다른 묶음의 준비 작업은 진행 중이거나 준비 완료일 때만 보여 준다.
    $('batch-download-job').hidden = !task || (!active(task) && task.state !== 'ready' && task.batch_id !== state.batch?.id);
    if (!task) return;
    const labels = {
      queued: 'ZIP 준비 대기',
      preparing: '저장본 고정 중',
      rendering: 'MP4 순차 렌더링',
      zipping: 'ZIP 파일 생성',
      ready: 'ZIP 준비 완료',
      failed: '준비 실패',
      cancelled: '취소됨',
      downloaded: 'ZIP 전송 완료',
      expired: 'ZIP 보관 시간 만료'
    };
    const count = task.format === 'mp4' ? ` · 렌더 ${task.render_completed}/${task.render_total} · ZIP ${task.completed}/${task.available}` : ` · ${task.completed}/${task.available}개`;
    $('batch-download-status').textContent = `${task.batch_id!==state.batch?.id?'다른 작업 · ':''}${task.downloading?'ZIP 전송 중':labels[task.state] || task.state}${count}${task.current_name?' · '+task.current_name:''}${task.error?' · '+(task.failed_video?task.failed_video+': ':'')+task.error:''}`;
    $('batch-download-status').classList.toggle('error', task.state === 'failed');
    // MP4는 렌더링과 ZIP 담기 두 단계라 전체를 available * 2로 나눈다.
    $('batch-download-progress').value = task.state === 'ready' || task.state === 'downloaded' ? 1 : task.format === 'mp4' ? (task.render_completed + task.completed) / Math.max(1, task.available * 2) : task.completed / Math.max(1, task.available);
    $('batch-download-cancel').hidden = !active(task) && task.state !== 'ready';
    $('batch-download-file').hidden = task.state !== 'ready';
    $('batch-download-file').disabled = Boolean(task.downloading);
  }

  // ─── 계획 확인과 준비 시작 ───

  /**
   * 고른 형식의 다운로드 계획을 받아 확인 대화상자를 연다.
   * 주의: 응답이 오는 사이 다른 묶음을 열었으면 대화상자를 열지 않는다.
   *   저장 안 한 수정이 있으면 '저장본만 들어간다'는 안내(#batch-confirm-dirty)를 보인다.
   */
  async function confirmPlan() {
    if (!state.batch || planning) return;
    menu(false);
    planning = true;
    update();
    try {
      const batchId = state.batch.id;
      const result = await api(`/api/batches/${batchId}/download-plan?format=${format()}&encoding=${encoding()}`);
      if (batchId !== state.batch?.id) return;
      plan = result;
      $('batch-confirm-summary').textContent = `${result.format.toUpperCase()} · 전체 ${result.total}개 / 다운로드 가능 ${result.available}개 / 제외 ${result.excluded_count}개`;
      $('batch-confirm-dirty').hidden = !dirty();
      $('batch-confirm-mp4').hidden = result.format !== 'mp4';
      $('batch-confirm-version').textContent = result.available ? '아래 저장 버전으로 고정합니다. 준비 중 저장한 새로운 변경은 다음 요청에 반영됩니다.' : '완료된 자막 결과가 없습니다. 추론 상태와 인식 결과를 확인해주세요.';
      const files = $('batch-confirm-files');
      files.replaceChildren();
      for (const file of result.files) {
        const row = node('div', 'batch-confirm-file');
        const name = node('span', '', file.filename);
        name.title = file.relative_path;
        row.append(name);
        files.append(row);
      }
      $('batch-confirm-excluded').hidden = !result.excluded_count;
      $('batch-confirm-excluded').querySelector('ul').replaceChildren(...result.excluded.map(file => node('li', '', `${file.relative_path}: ${file.reason}`)));
      $('batch-confirm-submit').disabled = !result.available;
      $('batch-confirm-submit').textContent = result.excluded_count ? `가능한 ${result.available}개만 ZIP 준비` : '저장본으로 ZIP 준비';
      $('batch-download-dialog').showModal();
    } catch (error) {
      toast(error.message, true);
    } finally {
      planning = false;
      update();
    }
  }

  /** 확인한 계획(plan_key)으로 ZIP 준비를 요청하고, 작업 ID를 저장소에 기억한 뒤 상태 확인을 시작한다. */
  async function begin() {
    if (!plan || planning) return;
    planning = true;
    $('batch-confirm-submit').disabled = true;
    update();
    try {
      task = await api(`/api/batches/${plan.batch_id}/downloads`, {
        method: 'POST',
        body: JSON.stringify({
          format: plan.format,
          encoding: plan.encoding,
          plan_key: plan.plan_key,
          allow_partial: plan.excluded_count > 0
        })
      });
      window.BangulStorage.setItem('subtitle-batch-download', task.id);
      attempted = null;
      $('batch-download-dialog').close();
      toast('마지막 저장본으로 ZIP을 준비합니다.');
      poll();
    } catch (error) {
      toast(error.message, true);
    } finally {
      planning = false;
      update();
    }
  }

  // ─── 받기와 상태 확인 ───

  /**
   * 준비된 ZIP을 받는다. 받기 직전에 상태를 다시 확인해 만료·취소·전송 중이면 받지 않는다.
   * 호출: 준비 완료를 처음 확인했을 때 자동으로 한 번, 또는 '받기' 버튼.
   */
  async function receive() {
    if (task?.state !== 'ready') return;
    const id = task.id;
    attempted = id;
    try {
      const latest = await api(`/api/batch-downloads/${id}`);
      if (task?.id !== id) return;
      task = latest;
      update();
      if (task.state !== 'ready') throw new Error('ZIP이 만료되거나 취소되었습니다. 다시 준비해주세요.');
      if (task.downloading) return;
      triggerDownload(`/api/batch-downloads/${id}/file`);
      toast('ZIP 다운로드를 시작합니다. 브라우저 다운로드 목록에서 완료 여부를 확인하세요.');
    } catch (error) {
      toast(error.message, true);
    }
  }

  /**
   * 준비 상태를 한 번 확인한다. 끝난 상태(실패·취소·전송 완료·만료)면 기억한 작업 ID를 지운다.
   * 주의: polling으로 겹쳐 보내지 않는다. 응답이 오는 사이 다른 작업으로 바뀌었으면 버린다.
   *   서버가 작업이 없다고 할 때(404·410)만 실패로 끝낸다. 연결이 잠깐 끊기거나 서버 오류면 문구만 보이고
   *   다음 주기에 다시 묻는다. 예전에는 한 번 실패로 기억을 지워, 서버가 준비를 마쳐도 받지 못했고
   *   새로 요청하면 '준비 중'(409)이라 취소도 할 수 없었다.
   */
  async function poll() {
    if (polling || !task) return;
    polling = true;
    // F8: 작업 ID 가 아니라 객체로 비교한다 — 그사이 도착한 취소·받기 응답이 이 조회보다 최신이다
    const id = task.id, current = task;
    try {
      const result = await api(`/api/batch-downloads/${id}`);
      if (task !== current) return;
      task = result;
      update();
      if (task.state === 'ready' && attempted !== task.id) receive();
      if (FINISHED.includes(task.state)) window.BangulStorage.removeItem('subtitle-batch-download');
    } catch (error) {
      if (task === current) {
        const gone = [404, 410].includes(error.status);
        task = { ...task, state: gone ? 'failed' : task.state, error: error.message };
        if (gone) window.BangulStorage.removeItem('subtitle-batch-download');
        update();
      }
    } finally {
      polling = false;
    }
  }

  // ─── 이벤트 연결 ───

  $('batch-download-start').onclick = () => {
    setDownloadMenu(false);
    menu($('batch-download-menu').hidden);
  };
  for (const button of $('batch-download-menu').querySelectorAll('[data-batch-format]')) {
    button.onclick = () => {
      selectedFormat = button.dataset.batchFormat;
      confirmPlan();
    };
  }
  // 메뉴 밖을 누르거나 Esc를 누르면 형식 메뉴를 닫는다.
  document.addEventListener('click', event => {
    if (!event.target.closest('.batch-download-wrap')) menu(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') menu(false);
  });
  $('batch-download-encoding').onchange = update;
  $('batch-confirm-close').onclick = () => $('batch-download-dialog').close();
  $('batch-confirm-submit').onclick = begin;
  $('batch-download-file').onclick = receive;
  $('batch-download-cancel').onclick = async () => {
    if (!task) return;
    try {
      task = await api(`/api/batch-downloads/${task.id}/cancel`, { method: 'POST' });
      window.BangulStorage.removeItem('subtitle-batch-download');
      update();
    } catch (error) {
      toast(error.message, true);
    }
  };

  // 새로고침 전에 준비 중이던 작업이 있으면 이어서 확인한다(실제 상태는 첫 poll에서 받는다).
  const remembered = window.BangulStorage.getItem('subtitle-batch-download');
  if (remembered) task = { id: remembered, state: 'queued', format: '', available: 0, completed: 0 };
  // 서버 종료 중에는 새 요청을 보내지 않는다.
  setInterval(() => {
    if (window.ServerControl?.stoppingRequested()) return;
    update();
    if (task && (active(task) || task.state === 'ready')) poll();
  }, POLL_MS);

  window.BatchDownloadUI = { update };
  update();
})();
