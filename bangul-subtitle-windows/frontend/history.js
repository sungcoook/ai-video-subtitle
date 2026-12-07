/*
 * history.js - "기록 관리" 대화상자: 작업 기록(묶음)을 골라 휴지통으로 옮기거나, 휴지통에서 복원·영구 삭제한다.
 *
 * 화면에서 맡는 부분: 작업 기록 선택칸(#batch-select) 펼친 목록 맨 위의 '작업 기록 [편집]' 항목(#manage-history, app.js
 *   refreshHistory가 만든다)의 사용 가능 여부, #history-dialog 대화상자(목록·전체 선택·선택 삭제/복원·전체 정리·영구 삭제).
 * API (backend/app/history.py register_history_routes, purge는 reset_jobs.py ResetJobs.purge):
 *   GET  /api/history?trash=true|false → {items, active_count, trash_count}
 *   POST /api/history {action: 'delete'|'restore'|'purge', batch_ids, confirm: true} → {changed}
 * 원칙: 사용자가 명시적으로 고른 기록만 옮긴다. 휴지통 이동은 복원할 수 있고, 원본 영상 파일은 절대 건드리지 않는다.
 *   영구 삭제(purge)는 휴지통 보기에서만 보이며, 앱이 보관한 업로드 사본·자막·MP4·체크포인트를 디스크에서 지운다.
 *   되돌릴 수 없다는 확인을 받은 뒤에만 보낸다. PC 의 원본 영상 파일은 지우지 않는다.
 * 다른 파일과의 연결 (app.js 뒤에 로드되므로 전역 $·node·api 등을 바로 쓴다):
 *   window.HistoryUI.update() - generation-controls.js updateControls 끝과 app.js refreshHistory(선택칸을 다시 만든 뒤)가
 *     불러 '작업 기록 [편집]' 항목의 사용 가능 여부를 맞춘다. 브라우저 테스트도 직접 부른다.
 *   window.HistoryUI.open() - app.js의 #batch-select change 처리에서 그 항목을 골랐을 때 부른다.
 *   쓰는 전역: state, $, node, api, batchStatusLabel, dirty, closeEvents, clearDraft, refreshHistory, openBatch, toast(app.js),
 *     updateControls(generation-controls.js), window.BangulStorage(theme.js), confirm(브라우저 기본, 테스트가 바꿔 끼움).
 */
(() => {
  const selected = new Set(); // 선택한 묶음 ID
  let trash = false; // true면 휴지통 보기
  let records = []; // 지금 목록에 보이는 기록
  let pending = false; // 삭제·복원 요청 중
  let loading = false; // 목록 불러오는 중
  let generation = 0; // 목록 요청마다 증가. 늦게 온 응답(보기 전환·대화상자 닫힘 뒤)을 버린다.
  const dialog = $('history-dialog');

  // ─── 버튼 상태 ───

  /**
   * 작업 기록 선택칸 맨 위 '작업 기록 [편집]' 항목(#manage-history)의 사용 가능 여부.
   * 서버가 batch_history 기능을 지원해야 하고(GET /api/config capabilities), 다른 요청·불러오기 중에는 끈다.
   */
  function update() {
    const option = $('manage-history');
    if (!option) return; // 기록 목록을 받기 전
    const supported = state.config?.capabilities?.batch_history === 1;
    const disabled = !supported || state.busy || state.loading || pending;
    const title = supported ? '작업 기록 선택 삭제·전체 정리·휴지통 복원' : '기록 관리를 사용하려면 앱 서버를 다시 시작해주세요.';
    // updateControls를 거쳐 진행 상황(SSE)이 올 때마다 자주 불린다. 같은 값을 다시 쓰면 열린 펼침 목록이 매번 다시 배치되며
    // 너비가 흔들려 바뀔 때만 쓴다.
    if (option.disabled !== disabled) option.disabled = disabled;
    if (option.title !== title) option.title = title;
  }

  /** 관리 대화상자를 연다(선택칸에서 '작업 기록 [편집]'을 골랐을 때). 항상 기록 보기로 시작하고 선택을 비운다. */
  function open() {
    if ($('manage-history')?.disabled) return;
    trash = false;
    selected.clear();
    dialog.showModal();
    load();
  }

  /** 대화상자 안 버튼·전체 선택 체크 상태를 선택 수와 진행 상태에 맞춘다. */
  function actions() {
    // 진행 중인 작업 등으로 삭제할 수 없는 기록은 선택 대상에서 뺀다(휴지통 보기에서는 모두 복원 가능).
    const available = records.filter(record => trash || record.can_delete);
    $('history-select-label').textContent = trash ? '휴지통 기록 전체 선택' : '삭제 가능한 기록 전체 선택';
    $('history-selected').textContent = `${selected.size}개 선택`;
    $('history-apply').textContent = trash ? '선택 복원' : '선택 삭제';
    $('history-apply').disabled = pending || loading || !selected.size;
    $('history-delete-all').hidden = trash;
    $('history-purge').hidden = !trash;
    $('history-purge').disabled = pending || loading || !selected.size;
    $('history-delete-all').disabled = pending || loading || !available.length;
    $('history-select-all').disabled = pending || loading || !available.length;
    $('history-select-all').checked = available.length > 0 && available.every(record => selected.has(record.id));
    $('history-select-all').indeterminate = selected.size > 0 && selected.size < available.length;
    for (const viewButton of dialog.querySelectorAll('button[data-history-view],#history-refresh')) viewButton.disabled = pending || loading;
    $('history-close').disabled = pending;
  }

  // ─── 목록 그리기와 불러오기 ───

  /**
   * GET /api/history 응답으로 목록을 다시 그린다. 목록에서 사라진 기록은 선택에서도 뺀다.
   * 입력 data: {items: [{id, created(초 단위 epoch), first_name, video_count, can_delete, blocked_reason, …}],
   *   active_count, trash_count}. 전체 선택 체크도 서버 재요청 없이 이 함수를 다시 부른다(dataset에 개수를 둔 이유).
   */
  function render(data) {
    records = data.items;
    dialog.dataset.active = data.active_count;
    dialog.dataset.trash = data.trash_count;
    for (const id of selected) if (!records.some(record => record.id === id && (trash || record.can_delete))) selected.delete(id);
    $('history-summary').textContent = `작업 기록 ${data.active_count}개 · 휴지통 ${data.trash_count}개`;
    for (const viewButton of dialog.querySelectorAll('[data-history-view]')) viewButton.setAttribute('aria-pressed', String((viewButton.dataset.historyView === 'trash') === trash));
    const list = $('history-list');
    list.replaceChildren();
    if (!records.length) list.append(node('li', 'history-empty', trash ? '휴지통이 비어 있습니다.' : '저장된 작업 기록이 없습니다.'));
    for (const record of records) {
      const row = node('li', 'history-row');
      const label = node('label', 'history-choice');
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = selected.has(record.id);
      input.disabled = pending || loading || (!trash && !record.can_delete);
      const date = new Date(record.created * 1000).toLocaleString('ko-KR');
      const name = record.first_name || '영상 없는 작업';
      input.setAttribute('aria-label', `${date} · ${name} 선택`);
      input.onchange = () => {
        input.checked ? selected.add(record.id) : selected.delete(record.id);
        actions();
      };
      const copy = node('span', 'history-copy');
      const title = node('strong', '', name);
      title.title = name;
      copy.append(title, node('span', '', `${date} · 영상 ${record.video_count}개 · ${batchStatusLabel(record)}`));
      if (!trash && !record.can_delete) copy.append(node('small', 'history-blocked', record.blocked_reason));
      label.append(input, copy);
      const button = node('button', '', trash ? '복원' : '삭제');
      button.type = 'button';
      button.disabled = input.disabled;
      button.setAttribute('aria-label', `${name} 작업 기록 ${trash ? '복원' : '삭제'}`);
      button.onclick = () => change([record.id]);
      row.append(label, button);
      list.append(row);
    }
    actions();
    update();
  }

  /** 지금 보기(기록/휴지통)의 목록을 불러온다. 불러오는 동안 목록 조작을 잠근다. */
  async function load() {
    const own = ++generation;
    loading = true;
    actions();
    for (const control of $('history-list').querySelectorAll('input,button')) control.disabled = true;
    $('history-message').textContent = '작업 기록을 불러오는 중입니다.';
    try {
      const data = await api(`/api/history?trash=${trash}`);
      if (own !== generation || !dialog.open) return;
      loading = false;
      render(data);
      $('history-message').textContent = '';
    } catch (error) {
      if (own === generation) {
        loading = false;
        $('history-message').textContent = error.message;
        records = [];
        selected.clear();
        $('history-list').replaceChildren();
        actions();
      }
    }
  }

  // ─── 삭제·복원 ───

  /**
   * 지금 열려 있는 묶음을 휴지통으로 옮겼을 때 화면 상태를 비운다(전역 state를 직접 바꾼다).
   * state.version을 올려 진행 중이던 자막 응답(app.js loadResult)이 도착해도 버려지게 한다.
   * SSE 연결을 닫고, 편집 초안을 버리고, 새로고침 뒤 다시 열리지 않게 저장된 묶음 ID도 지운다.
   */
  function clearDeletedView() {
    closeEvents();
    clearDraft();
    state.result = null;
    state.selected = null;
    state.batch = null;
    state.remoteRevision = null;
    state.reviewedJob = null;
    state.version++;
    window.BangulStorage.removeItem('subtitle-batch');
  }

  /**
   * 기록 ids를 휴지통으로 옮기거나(기록 보기) 복원하거나(휴지통 보기) 영구 삭제한다(purge=true).
   * 호출: 행의 삭제/복원 버튼, '선택 삭제/복원', '전체 정리', 휴지통의 '선택 영구 삭제'
   * 주의: 지금 열린 묶음을 지우는데 저장 안 한 수정이 있으면 확인 문구에 경고를 붙인다.
   *   요청 중에는 state.busy로 다른 작업 버튼도 잠근다. 실패해도 목록을 다시 불러와
   *   삭제 가능 여부를 최신으로 맞추되, 실패 이유 문구는 남긴다.
   */
  async function change(ids, purge = false) {
    if (pending || loading || !ids.length) return;
    // 휴지통 보기의 복원·영구 삭제는 지금 열린 묶음일 수 없다(열린 묶음은 휴지통에 없다).
    const current = !trash && ids.includes(state.batch?.id);
    const warning = current && dirty() ? '\n현재 자막의 저장되지 않은 변경사항은 취소됩니다.' : '';
    const detail = ids.length === 1 ? `\n${records.find(record => record.id === ids[0])?.first_name || '영상 없는 작업'}` : '';
    const message = purge ? `${ids.length}개 작업 기록을 영구 삭제할까요?${detail}\n앱에 보관한 영상 사본·자막·목차·요약·MP4·체크포인트를 디스크에서 지웁니다. 되돌릴 수 없습니다.\nPC에 있는 원본 영상 파일은 지우지 않습니다.`
      : trash ? `${ids.length}개 작업 기록을 복원할까요?${detail}` : `${ids.length}개 작업 기록을 휴지통으로 이동할까요?${detail}\n원본 영상과 저장된 자막·목차·요약은 보존되며 기록 관리에서 복원할 수 있습니다.${warning}`;
    if (!confirm(message)) return;
    pending = true;
    state.busy = true;
    actions();
    updateControls();
    for (const control of $('history-list').querySelectorAll('input,button')) control.disabled = true;
    $('history-message').textContent = purge ? '기록을 영구 삭제하는 중입니다.' : trash ? '기록을 복원하는 중입니다.' : '기록을 정리하는 중입니다.';
    let failed = '';
    try {
      const result = await api('/api/history', {
        method: 'POST',
        body: JSON.stringify({ action: purge ? 'purge' : trash ? 'restore' : 'delete', batch_ids: ids, confirm: true })
      });
      if (current) clearDeletedView();
      selected.clear();
      // 목록 새로고침이 실패해도 지운 작업의 화면은 닫는다.
      await refreshHistory().catch(() => {});
      state.busy = false;
      if (current) await openBatch('');
      toast(`${result.changed}개 작업 기록을 ${purge ? '영구 삭제했습니다.' : trash ? '복원했습니다.' : '휴지통으로 이동했습니다.'}`);
    } catch (error) {
      failed = error.message;
      $('history-message').textContent = error.message;
      toast(error.message, true);
    } finally {
      state.busy = false;
      pending = false;
      updateControls();
      // 오래된 삭제 가능 여부를 새로 불러온 뒤에도 실패 이유는 계속 보여 준다.
      await load();
      if (failed) $('history-message').textContent = failed;
    }
  }

  // ─── 이벤트 연결 ───

  $('history-close').onclick = () => dialog.close();
  // 요청 중에는 Esc로 닫지 못하게 한다.
  dialog.addEventListener('cancel', event => {
    if (pending) event.preventDefault();
  });
  dialog.addEventListener('close', () => {
    generation++;
    selected.clear();
    $('batch-select').focus();
  });
  for (const viewButton of dialog.querySelectorAll('[data-history-view]')) viewButton.onclick = () => {
    trash = viewButton.dataset.historyView === 'trash';
    selected.clear();
    load();
  };
  $('history-refresh').onclick = load;
  $('history-select-all').onchange = event => {
    selected.clear();
    if (event.target.checked) for (const record of records) if (trash || record.can_delete) selected.add(record.id);
    render({
      items: records,
      active_count: Number(dialog.dataset.active || 0),
      trash_count: Number(dialog.dataset.trash || 0)
    });
  };
  $('history-apply').onclick = () => change([...selected]);
  $('history-purge').onclick = () => change([...selected], true);
  $('history-delete-all').onclick = () => change(records.filter(record => record.can_delete).map(record => record.id));

  window.HistoryUI = { update, open };
  update();
})();
