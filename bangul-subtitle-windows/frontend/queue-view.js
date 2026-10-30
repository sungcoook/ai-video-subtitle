// queue-view.js - 왼쪽 "처리 현황"의 영상 목록과 진행 표시.
//
// 화면에서 맡는 부분: #queue(영상 행 목록), #queue-count, 행마다 번호·이름·상태·재시도 버튼.
// 부르는 API: POST /api/videos/{id}/retry (실패 영상 재시도)
// 다른 파일과 주고받는 것:
//   - app.js의 state·node·api·toast·selectJob을 쓴다.
//   - 파형은 window.FileWaveforms.sync(jobs), 전체 진행 표시는 window.ProgressStatus.render(batch)가 그린다.
//   - renderQueue·renderProgress는 SSE 메시지, 작업 열기, 업로드 뒤에 app.js 등이 부르고, 테스트도 직접 부른다.
'use strict';

// ─── 처리 현황 목록 ───

/**
 * 완료된 영상의 처리 시간 "MM분 SS초". 완료가 아니거나 시각이 없거나 뒤집혀 있으면 '—'.
 * 주의: tests/test_frontend_values.cjs가 이 함수만 잘라 Node에서 실행한다.
 *       본문에 문자열·정규식·주석으로 중괄호를 넣지 말고, 다른 전역을 쓰지 않는다.
 */
function processingTimeLabel(job) {
  if (job.state !== 'completed' || !Number.isFinite(job.started) || !Number.isFinite(job.finished) || job.finished < job.started) return '—';
  const seconds = Math.floor(job.finished - job.started);
  return `${String(Math.floor(seconds/60)).padStart(2,'0')}분 ${String(seconds%60).padStart(2,'0')}초`;
}

// 영상 id → 목록 행 DOM. 행을 매번 새로 만들지 않고 고쳐 써서 포커스·파형이 끊기지 않게 한다.
const queueRows = new Map();

/** 요청 중(state.busy)이거나 작업이 돌고 있으면 행의 버튼을 끈다. updateControls가 부른다. */
function updateQueueControls() {
  for (const row of queueRows.values()) {
    row.querySelector('.queue-name').disabled = state.busy;
    row.querySelector('.retry').disabled = state.batch?.state === 'running' || state.busy;
  }
}

/**
 * state.batch.jobs로 처리 현황 목록을 맞춘다.
 * 출력: 없어진 영상 행은 지우고, 새 영상 행은 만들고, 순서·선택 표시·상태 문구('완료'·'진행 중'·'대기')를 고친다.
 *       영상이 없으면 안내 문구를 보인다.
 * 주의: 일시중지·초기화 중(PAUSED_STATES)인 작업의 영상은 '진행 중'으로 보이지 않는다.
 */
function renderQueue() {
  const root = $('queue');
  const jobs = state.batch?.jobs || [];
  const ids = new Set(jobs.map(job => job.id));
  $('queue-count').textContent = jobs.length;
  for (const [id, row] of queueRows) {
    if (!ids.has(id)) {
      row.remove();
      queueRows.delete(id);
    }
  }
  window.FileWaveforms?.sync(jobs);
  if (!jobs.length) {
    if (!root.querySelector('.queue-empty')) root.append(node('p', 'queue-empty', '등록한 영상이 이곳에 표시됩니다.'));
    return;
  }
  root.querySelector('.queue-empty')?.remove();
  for (const [index, job] of jobs.entries()) {
    let row = queueRows.get(job.id);
    if (!row) {
      row = node('div', 'queue-row');
      row.dataset.job = job.id;
      row.append(node('span', 'queue-number'));
      const button = node('button', 'queue-name');
      button.append(node('span'), node('small'));
      button.onclick = () => selectJob(job.id);
      row.append(button);
      row.append(node('span', 'status'));
      const retry = node('button', 'retry', '재시도');
      retry.onclick = () => retryJob(job.id);
      row.append(retry);
      queueRows.set(job.id, row);
    }
    if (root.children[index] !== row) root.insertBefore(row, root.children[index] || null);
    row.classList.toggle('selected', job.id === state.selected);
    row.querySelector('.queue-number').textContent = String(job.position + 1);
    const button = row.querySelector('.queue-name');
    button.title = job.relative_path;
    if (job.id === state.selected) button.setAttribute('aria-current', 'true');
    else button.removeAttribute('aria-current');
    // 폴더로 올린 영상은 이름 아래 작게 상대 경로를 보인다.
    button.querySelector('span').textContent = job.name;
    button.querySelector('small').textContent = job.relative_path !== job.name ? job.relative_path : '';
    button.querySelector('small').hidden = job.relative_path === job.name;
    const complete = job.workflow_state === 'completed';
    const label = row.querySelector('.status');
    const active = !PAUSED_STATES.includes(state.batch.state) && (job.state === 'processing' || job.workflow_state === 'processing');
    label.className = `status ${complete?'completed':active?'processing':'waiting'}`;
    label.textContent = complete ? '완료' : active ? '진행 중' : '대기';
    label.title = job.workflow_error || job.error || '';
    const retry = row.querySelector('.retry');
    retry.hidden = job.state !== 'failed';
  }
  updateQueueControls();
}

/** 전체 진행 표시(progress-status.js)를 다시 그린다. app.js가 1초마다도 부른다. */
function renderProgress() {
  ProgressStatus.render(state.batch);
}

/**
 * 실패한 영상을 다시 처리한다(행의 재시도 버튼).
 * 서버가 "확정 구간을 재사용할 수 없어 처음부터"라고 답하면, 사용자에게 물은 뒤 처음부터 처리를 다시 요청한다.
 */
async function retryJob(id) {
  if (state.busy) return;
  state.busy = true;
  updateControls();
  try {
    try {
      await api(`/api/videos/${id}/retry`, {method: 'POST'});
    } catch (error) {
      if (!error.message.includes('처음부터') || !confirm(`${error.message}\n확정 구간을 재사용하지 않고 이 영상만 처음부터 처리할까요?`)) throw error;
      await api(`/api/videos/${id}/retry`, {method: 'POST', body: JSON.stringify({allow_from_beginning: true})});
    }
    toast('실패한 영상을 다시 처리합니다.');
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    updateControls();
  }
}
