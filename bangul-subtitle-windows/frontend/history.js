/* Recoverable, explicitly selected history cleanup; never touches video files. */
(() => {
  const el = id => document.getElementById(id), selected = new Set();
  let trash = false, records = [], pending = false, loading = false, generation = 0;
  const dialog = el('history-dialog');
  function update() {
    const supported = state.config?.capabilities?.batch_history === 1;
    el('manage-history').disabled = !supported || state.busy || state.loading || pending;
    el('manage-history').title = supported ? '작업 기록 선택 삭제·전체 정리·휴지통 복원' : '기록 관리를 사용하려면 앱 서버를 다시 시작해주세요.';
  }
  function actions() {
    const available = records.filter(r => trash || r.can_delete);
    el('history-select-label').textContent = trash ? '휴지통 기록 전체 선택' : '삭제 가능한 기록 전체 선택';
    el('history-selected').textContent = `${selected.size}개 선택`;
    el('history-apply').textContent = trash ? '선택 복원' : '선택 삭제';
    el('history-apply').disabled = pending || loading || !selected.size;
    el('history-delete-all').hidden = trash;
    el('history-delete-all').disabled = pending || loading || !available.length;
    el('history-select-all').disabled = pending || loading || !available.length;
    el('history-select-all').checked = available.length > 0 && available.every(r => selected.has(r.id));
    el('history-select-all').indeterminate = selected.size > 0 && selected.size < available.length;
    for (const b of dialog.querySelectorAll('button[data-history-view],#history-refresh')) b.disabled = pending || loading;
    el('history-close').disabled = pending;
  }
  function render(data) {
    records = data.items; dialog.dataset.active = data.active_count; dialog.dataset.trash = data.trash_count;
    for (const id of selected) if (!records.some(r => r.id === id && (trash || r.can_delete))) selected.delete(id);
    el('history-summary').textContent = `작업 기록 ${data.active_count}개 · 휴지통 ${data.trash_count}개`;
    for (const b of dialog.querySelectorAll('[data-history-view]')) b.setAttribute('aria-pressed', String((b.dataset.historyView === 'trash') === trash));
    const list = el('history-list'); list.replaceChildren();
    if (!records.length) list.append(node('li', 'history-empty', trash ? '휴지통이 비어 있습니다.' : '저장된 작업 기록이 없습니다.'));
    for (const r of records) {
      const row = node('li', 'history-row'), label = node('label', 'history-choice'), input = document.createElement('input');
      input.type = 'checkbox'; input.checked = selected.has(r.id); input.disabled = pending || loading || (!trash && !r.can_delete);
      const date = new Date(r.created * 1000).toLocaleString('ko-KR'), name = r.first_name || '영상 없는 작업';
      input.setAttribute('aria-label', `${date} · ${name} 선택`);
      input.onchange = () => { input.checked ? selected.add(r.id) : selected.delete(r.id); actions(); };
      const copy = node('span', 'history-copy'), title = node('strong', '', name);
      title.title = name; copy.append(title, node('span', '', `${date} · 영상 ${r.video_count}개 · ${statusLabels[r.state] || r.state}`));
      if (!trash && !r.can_delete) copy.append(node('small', 'history-blocked', r.blocked_reason));
      label.append(input, copy);
      const button = node('button', '', trash ? '복원' : '삭제'); button.type = 'button';
      button.disabled = input.disabled; button.setAttribute('aria-label', `${name} 작업 기록 ${trash ? '복원' : '삭제'}`);
      button.onclick = () => change([r.id]); row.append(label, button); list.append(row);
    }
    actions(); update();
  }
  async function load() {
    const own = ++generation; loading = true; actions();
    for (const e of el('history-list').querySelectorAll('input,button')) e.disabled = true;
    el('history-message').textContent = '작업 기록을 불러오는 중입니다.';
    try {
      const data = await api(`/api/history?trash=${trash}`);
      if (own !== generation || !dialog.open) return;
      loading = false; render(data); el('history-message').textContent = '';
    } catch (error) {
      if (own === generation) { loading = false; el('history-message').textContent = error.message; records = []; selected.clear(); el('history-list').replaceChildren(); actions(); }
    }
  }
  function clearDeletedView() {
    state.source?.close(); window.SegmentEditor?.cancel(); state.editing = false; state.draft.clear();
    state.result = null; state.selected = null; state.batch = null; state.remoteRevision = null; state.reviewedJob = null;
    state.version++; window.BangulStorage.removeItem('subtitle-batch');
  }
  async function change(ids) {
    if (pending || loading || !ids.length) return;
    const current = !trash && ids.includes(state.batch?.id);
    const warning = current && dirty() ? '\n현재 자막의 저장되지 않은 변경사항은 취소됩니다.' : '';
    const detail = ids.length === 1 ? `\n${records.find(r => r.id === ids[0])?.first_name || '영상 없는 작업'}` : '';
    const message = trash ? `${ids.length}개 작업 기록을 복원할까요?${detail}` : `${ids.length}개 작업 기록을 휴지통으로 이동할까요?${detail}\n원본 영상과 저장된 자막·목차·요약은 보존되며 기록 관리에서 복원할 수 있습니다.${warning}`;
    if (!confirm(message)) return;
    pending = true; state.busy = true; actions(); updateControls();
    for (const e of el('history-list').querySelectorAll('input,button')) e.disabled = true;
    el('history-message').textContent = trash ? '기록을 복원하는 중입니다.' : '기록을 정리하는 중입니다.';
    let failed = '';
    try {
      const result = await api('/api/history', {method:'POST', body:JSON.stringify({action:trash ? 'restore' : 'delete', batch_ids:ids, confirm:true})});
      if (current) clearDeletedView();
      selected.clear(); await refreshHistory();
      state.busy = false;
      if (current) await openBatch('');
      toast(`${result.changed}개 작업 기록을 ${trash ? '복원했습니다.' : '휴지통으로 이동했습니다.'}`);
    } catch (error) {
      failed = error.message; el('history-message').textContent = error.message; toast(error.message, true);
    } finally {
      state.busy = false; pending = false; updateControls();
      // Keep a failed operation's explanation after refreshing stale eligibility.
      await load(); if (failed) el('history-message').textContent = failed;
    }
  }
  el('manage-history').onclick = () => { trash = false; selected.clear(); dialog.showModal(); load(); };
  el('history-close').onclick = () => dialog.close();
  dialog.addEventListener('cancel', e => { if (pending) e.preventDefault(); });
  dialog.addEventListener('close', () => { generation++; selected.clear(); el('manage-history').focus(); });
  for (const b of dialog.querySelectorAll('[data-history-view]')) b.onclick = () => { trash = b.dataset.historyView === 'trash'; selected.clear(); load(); };
  el('history-refresh').onclick = load;
  el('history-select-all').onchange = e => { selected.clear(); if (e.target.checked) for (const r of records) if (trash || r.can_delete) selected.add(r.id); render({items:records,active_count:Number(dialog.dataset.active || 0),trash_count:Number(dialog.dataset.trash || 0)}); };
  el('history-apply').onclick = () => change([...selected]);
  el('history-delete-all').onclick = () => change(records.filter(r => r.can_delete).map(r => r.id));
  window.HistoryUI = {update}; update();
})();
