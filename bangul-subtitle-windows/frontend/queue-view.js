// queue-view.js - 왼쪽 "처리 현황"의 영상 목록과 진행 표시.
//
// 화면에서 맡는 부분: #queue(영상 행 목록), #queue-count, 행마다 번호·이름·상태·재시도 버튼.
// 부르는 API: POST /api/videos/{id}/retry (실패 영상 재시도)
// 다른 파일과 주고받는 것:
//   - app.js의 state·node·api·toast·selectJob·refreshHistory를 쓴다.
//   - 파형은 window.FileWaveforms.sync(jobs), 전체 진행 표시는 window.ProgressStatus.render(batch)가 그린다.
//   - renderQueue·renderProgress는 SSE 메시지, 작업 열기, 업로드 뒤에 app.js 등이 부르고, 테스트도 직접 부른다.
'use strict';

// ─── 처리 현황 목록 ───

// 영상 id → 목록 행 DOM. 행을 매번 새로 만들지 않고 고쳐 써서 포커스·파형이 끊기지 않게 한다.
const queueRows = new Map();

// 서버가 재시도를 받지 않는 묶음 상태(일시중지 정리 중·작업 초기화 중). 그 밖에는 처리 중이어도 줄 뒤에 세운다.
const RETRY_LOCKED_STATES = ['stop_requested', 'resetting', 'reset_failed'];

/** 요청 중(state.busy)이거나 재시도를 받지 않는 상태면 행의 버튼을 끈다. updateControls가 부른다. */
function updateQueueControls() {
  for (const row of queueRows.values()) {
    row.querySelector('.queue-name').disabled = state.busy;
    row.querySelector('.retry').disabled = RETRY_LOCKED_STATES.includes(state.batch?.state) || state.busy;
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

/** 처리 현황(progress-status.js)을 고른 영상 기준으로 다시 그린다. app.js가 1초마다·영상을 고를 때도 부른다. */
function renderProgress() {
  ProgressStatus.render(state.batch, state.selected);
}

/**
 * 실패한 영상을 다시 처리한다(행의 재시도 버튼).
 * 서버가 "확정 구간을 재사용할 수 없어 처음부터"라고 답하면, 사용자에게 물은 뒤 처음부터 처리를 다시 요청한다.
 * 다른 작업이 처리 중이면 서버가 이 작업을 맨 뒤에 세우고(waiting_turn), 이 작업이 처리 중이면 남은 영상 뒤에 한다.
 */
async function retryJob(id) {
  if (state.busy) return;
  const wasRunning = state.batch?.state === 'running';
  state.busy = true;
  updateControls();
  try {
    let result;
    try {
      result = await api(`/api/videos/${id}/retry`, {method: 'POST'});
    } catch (error) {
      if (error.code !== 'CHECKPOINT_RESTART_REQUIRED' || !confirm(`${error.message}\n확정 구간을 재사용하지 않고 이 영상만 처음부터 처리할까요?`)) throw error;
      result = await api(`/api/videos/${id}/retry`, {method: 'POST', body: JSON.stringify({allow_from_beginning: true})});
    }
    toast(result?.waiting_turn ? '앞 작업이 끝나면 이 영상을 다시 처리합니다. 그동안 대기로 표시됩니다.'
      : wasRunning ? '이 작업의 남은 영상을 처리한 뒤 이 영상을 다시 처리합니다.' : '실패한 영상을 다시 처리합니다.');
    // 끝난 작업이 다시 처리 중·대기 중이 되므로 작업 기록 선택칸의 상태 문구를 맞춘다.
    refreshHistory().catch(() => {});
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    updateControls();
  }
}
