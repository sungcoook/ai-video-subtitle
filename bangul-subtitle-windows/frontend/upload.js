// upload.js - 영상 등록: 파일·폴더 선택 메뉴, 끌어다 놓기, 서버 전송과 진행 막대.
//
// 화면에서 맡는 부분: #drop-zone(누르면 선택 메뉴, 끌어다 놓기 대상), #upload-choice-menu(#pick-video·#pick-folder),
//   숨은 #files-input·#folder-input, #upload-status(진행 막대), #upload-rejections(등록 제외 목록).
// 부르는 API: POST /api/uploads (multipart: files, relative_paths, batch_id)
// 다른 파일과 주고받는 것:
//   - app.js의 state·$·appURL·node·toast·connectEvents·loadResult·refreshHistory, queue-view.js의 renderQueue·renderProgress.
//   - updateControls(generation-controls.js)가 등록 가능 여부를 #drop-zone의 aria-disabled로 표시하면, 이 파일이 그 값을 읽는다.
//   - uploadFiles는 테스트도 직접 부른다.
// 폴더 업로드는 여러 영상을 한 작업에 등록하는 수단일 뿐이며, 결과(요약·목차·제목)는 영상마다 따로 만든다.
'use strict';

// ─── 서버 전송 ───

/**
 * 고른 영상들을 서버에 올려 작업에 등록한다.
 * 호출: 파일·폴더 선택(input change), 끌어다 놓기
 * 입력: items - [{file: File, path: 상대 경로(폴더 안 위치, 없으면 파일 이름)}]
 *       열린 작업이 아직 시작 전(draft)이면 그 작업에 더하고, 작업이 없으면 서버가 새 작업을 만든다.
 * 출력: 진행 막대(전송 비율 → 다 보내면 "형식 검증 및 대기열 등록 중"), 등록 제외 목록, 알림.
 *       새 작업이 생기면 SSE를 열고 첫 영상 결과를 불러오며 기록 목록을 고친다.
 * 왜 XHR인가: fetch는 업로드 진행률을 알려 주지 않으므로 xhr.upload.onprogress로 막대를 채운다.
 * 주의: 서버의 작업당 최대 개수(config.max_files)를 넘으면 보내지 않는다.
 *       끝나면 같은 파일을 다시 고를 수 있게 input 값을 비운다.
 */
async function uploadFiles(items) {
  // 설정을 받지 못한 화면(서버 연결 실패)에서는 한도·토큰이 없어 보내지 않는다.
  if (state.busy || !state.config || state.batch && state.batch.state !== 'draft') return;
  const maxFiles = state.config.max_files;
  if (items.length > maxFiles) {
    toast(`한 번에 최대 ${maxFiles}개까지 등록할 수 있습니다.`, true);
    return;
  }
  if (!items.length) {
    toast('선택한 폴더에 파일이 없습니다.');
    return;
  }
  const form = new FormData();
  for (const item of items) form.append('files', item.file, item.file.name);
  form.append('relative_paths', JSON.stringify(items.map(item => item.path)));
  if (state.batch) form.append('batch_id', state.batch.id);
  state.busy = true;
  updateControls();
  const status = $('upload-status');
  status.hidden = false;
  status.querySelector('span').textContent = '서버로 파일 전송 중';
  const progress = status.querySelector('progress');
  progress.value = 0;
  try {
    const send = () => new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', appURL('/api/uploads'));
      xhr.setRequestHeader('X-Workspace-Token', state.config.token);
      xhr.upload.onprogress = event => {
        if (event.lengthComputable) {
          progress.value = event.loaded / event.total * 100;
          if (event.loaded === event.total) status.querySelector('span').textContent = '영상 형식 검증 및 대기열 등록 중';
        }
      };
      xhr.onload = () => {
        let data;
        try {
          data = JSON.parse(xhr.responseText);
        } catch {
          return reject(new Error('서버 응답을 확인할 수 없습니다.'));
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(Object.assign(new Error(typeof data.detail === 'string' ? data.detail : '등록에 실패했습니다.'), {status: xhr.status}));
      };
      xhr.onerror = () => reject(new Error('전송 연결이 끊겼습니다. 작업 기록을 확인한 뒤 다시 등록해주세요.'));
      xhr.send(form);
    });
    let result;
    try {
      result = await send();
    } catch (error) {
      // 서버를 다시 켜면 토큰이 바뀐다. api()처럼 새 토큰을 받아 한 번만 다시 보낸다(새로고침하면 초안이 사라진다).
      if (error.status !== 403 || !await refreshToken()) throw error;
      result = await send();
    }
    const rejected = $('upload-rejections');
    rejected.hidden = !result.rejected.length;
    rejected.querySelector('summary').textContent = `등록 제외 ${result.rejected.length}개`;
    rejected.querySelector('ul').replaceChildren(...result.rejected.map(rejection => node('li', '', `${rejection.name}: ${rejection.reason}`)));
    if (result.batch) {
      state.batch = result.batch;
      window.BangulStorage.setItem('subtitle-batch', result.batch.id);
      connectEvents();
      if (!state.selected) {
        state.selected = result.batch.jobs[0]?.id;
        await loadResult(state.selected);
      }
      await refreshHistory();
    }
    renderQueue();
    renderProgress();
    toast(`${result.accepted}개 영상 등록${result.rejected.length?` · ${result.rejected.length}개 제외`:''}`);
  } catch (error) {
    toast(error.message, true);
  } finally {
    state.busy = false;
    status.hidden = true;
    updateControls();
    $('files-input').value = '';
    $('folder-input').value = '';
  }
}

// ─── 끌어다 놓기 ───

/**
 * 끌어다 놓은 항목을 uploadFiles가 받는 [{file, path}] 목록으로 바꾼다.
 * 폴더는 안쪽까지 재귀로 따라가며 'parent/child/name' 상대 경로를 만든다.
 * readEntries는 한 번에 일부만 돌려주므로 빈 배열이 나올 때까지 되풀이해 읽는다.
 * 주의: 모은 파일이 config.max_files를 넘는 순간 예외를 던져 더 읽지 않는다(큰 폴더를 끝까지 훑지 않게).
 *       webkitGetAsEntry를 못 쓰는 브라우저는 dataTransfer.files(폴더 구조 없음)로 대신한다.
 */
async function droppedFiles(dataTransfer) {
  const result = [];
  async function walk(entry, parent = '') {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      result.push({file, path: parent + entry.name});
      if (result.length > state.config.max_files) throw new Error(`최대 ${state.config.max_files}개까지 등록할 수 있습니다.`);
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      let children;
      while ((children = await new Promise((resolve, reject) => reader.readEntries(resolve, reject))).length) {
        for (const child of children) await walk(child, parent + entry.name + '/');
      }
    }
  }
  const entries = [...dataTransfer.items].map(item => item.webkitGetAsEntry?.()).filter(Boolean);
  if (entries.length) {
    for (const entry of entries) await walk(entry);
  } else {
    for (const file of dataTransfer.files) result.push({file, path: file.name});
  }
  return result;
}

// ─── 업로드 선택 메뉴 ───

/** #drop-zone 아래 '영상 / 폴더' 선택 메뉴를 열고 닫는다. 등록할 수 없는 상태면 열지 않는다. */
function setUploadChooser(open, focus = false) {
  const allowed = $('drop-zone').getAttribute('aria-disabled') !== 'true';
  const visible = open && allowed;
  $('upload-choice-menu').hidden = !visible;
  $('drop-zone').setAttribute('aria-expanded', String(visible));
  if (visible) {
    $('upload-choice-menu').scrollIntoView({block: 'nearest'});
    if (focus) $('pick-video').focus({preventScroll: true});
  }
}

/** 메뉴에서 고른 종류의 숨은 파일 입력을 연다. 메뉴를 닫고 포커스를 #drop-zone으로 돌린다. */
function chooseUpload(kind) {
  if ($('drop-zone').getAttribute('aria-disabled') === 'true') return;
  setUploadChooser(false);
  $('drop-zone').focus();
  $(kind === 'folder' ? 'folder-input' : 'files-input').click();
}

// ─── 이벤트 연결 ───

const MENU_KEYS = ['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Home', 'End'];

$('pick-video').onclick = () => chooseUpload('video');
$('pick-folder').onclick = () => chooseUpload('folder');
for (const id of ['files-input', 'folder-input']) {
  // 폴더 선택은 webkitRelativePath에 폴더 안 경로가 들어 있다.
  $(id).onchange = event => uploadFiles([...event.target.files].map(file => ({file, path: file.webkitRelativePath || file.name})));
}
$('drop-zone').onclick = () => setUploadChooser($('upload-choice-menu').hidden, true);
$('drop-zone').onkeydown = event => {
  if (['Enter', ' ', 'ArrowDown'].includes(event.key)) {
    event.preventDefault();
    setUploadChooser(event.key === 'ArrowDown' || $('upload-choice-menu').hidden, true);
  }
};
// 메뉴 항목 두 개 사이를 방향키·Home·End로 오간다. Tab으로 나가면 메뉴를 닫는다.
$('upload-choice-menu').onkeydown = event => {
  const items = [$('pick-video'), $('pick-folder')];
  const index = items.indexOf(document.activeElement);
  if (MENU_KEYS.includes(event.key)) {
    event.preventDefault();
    let target;
    if (event.key === 'Home') target = 0;
    else if (event.key === 'End') target = 1;
    else target = (index + (['ArrowUp', 'ArrowLeft'].includes(event.key) ? -1 : 1) + 2) % 2;
    items[target].focus();
  }
  if (event.key === 'Tab') setUploadChooser(false);
};
document.addEventListener('click', event => {
  if (!event.target.closest('.upload-picker')) setUploadChooser(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('upload-choice-menu').hidden) {
    setUploadChooser(false);
    $('drop-zone').focus();
  }
});
for (const type of ['dragenter', 'dragover']) {
  $('drop-zone').addEventListener(type, event => {
    event.preventDefault();
    $('drop-zone').classList.add('over');
  });
}
$('drop-zone').ondragleave = () => $('drop-zone').classList.remove('over');
$('drop-zone').ondrop = async event => {
  event.preventDefault();
  $('drop-zone').classList.remove('over');
  setUploadChooser(false);
  if (!state.config || state.busy || state.batch && state.batch.state !== 'draft') return;
  try {
    await uploadFiles(await droppedFiles(event.dataTransfer));
  } catch (error) {
    toast(error.message, true);
  }
};
