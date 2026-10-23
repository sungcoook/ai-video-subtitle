/* Pure values shared by the existing classic-script UI. */
'use strict';
window.SubtitleValues = (() => {
  function processingTimeLabel(job) {
    if (job.state !== 'completed' || !Number.isFinite(job.started) ||
        !Number.isFinite(job.finished) || job.finished < job.started) return '—';
    const seconds = Math.floor(job.finished - job.started);
    return `${String(Math.floor(seconds / 60)).padStart(2, '0')}분 ${String(seconds % 60).padStart(2, '0')}초`;
  }

  function intervalLabel(value, mode) {
    return mode === 'adaptive' ? '가독성 최적화' :
      mode === 'sentence' ? '문장 우선 (이전)' :
      value == null ? '자동 (모델 인식 기준)' : `${value}초 목표`;
  }

  function controlState(state) {
    const resetting = ['resetting', 'reset_failed'].includes(state.batch?.state);
    const active = ['running', 'stop_requested', 'resetting'].includes(state.batch?.state);
    const draft = !state.batch || state.batch.state === 'draft';
    const available = state.config?.models.find(model => model.id === 'turbo')?.available;
    const ready = state.result?.job.state === 'completed' && !state.loading && !resetting;
    const blocked = state.busy || state.loading || resetting;
    return {resetting, active, draft, available, ready, blocked};
  }

  return {processingTimeLabel, intervalLabel, controlState};
})();
