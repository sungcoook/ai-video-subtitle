// downloads.js - 선택 영상의 자막 파일 다운로드 메뉴와 자막을 입힌 MP4 생성(렌더 상태 확인).
//
// 화면에서 맡는 부분: #download-toggle·#download-menu(TXT·SRT·VTT·SMI, SMI 인코딩 #smi-encoding),
//   #download-mp4와 #render-state(MP4 진행 문구).
// 부르는 API(모두 backend/app/video_routes.py): GET /api/videos/{id}/download?format=&encoding=,
//   POST /api/videos/{id}/render(본문 {revision}), GET /api/renders/{id}, GET /api/renders/{id}/download
// 다른 파일과 주고받는 것:
//   - app.js의 state·$·api·appURL·node·toast·dirty·OFFLINE_MESSAGE, generation-controls.js의 updateControls,
//     theme.js의 window.BangulStorage.
//   - triggerDownload·setDownloadMenu는 analysis.js·batch-download.js도 부른다(setDownloadMenu는 generation-controls.js
//     updateControls도 부른다). 두 함수는 테스트도 쓴다.
//   - DOWNLOAD_FORMATS·updateRenderLabel은 generation-controls.js updateControls가 버튼 상태를 정할 때 쓴다.
//   - 렌더 요청은 BangulStorage 'subtitle-render'에 남겨, 새로고침해도 app.js의 init과 1초 주기가 pollRender로 이어 확인한다.
//   - 이 파일은 app 조각 중 마지막으로 로드되므로, 맨 끝에서 첫 실행 init()을 부른다.
// 전체 흐름에서의 위치: 검토·저장이 끝난 자막을 파일(TXT·SRT·VTT·SMI)이나 자막 입힌 MP4로 내보내는 마지막 단계.
'use strict';

// ─── 자막 파일 다운로드 ───

// 메뉴의 형식 버튼(#download-<형식>)과 서버 export_text가 받는 format 값. 형식을 더하면 index.html 버튼도 함께 더한다.
const DOWNLOAD_FORMATS = ['txt', 'srt', 'vtt', 'smi'];
const OBJECT_URL_KEEP_MS = 60000;  // 브라우저가 내려받기를 시작할 시간을 준 뒤 임시 URL을 해제한다

// 다운로드 메뉴(#download-menu)를 열고 닫는다. aria-expanded로 화면 읽기기에 상태를 알린다.
function setDownloadMenu(open) {
  $('download-menu').hidden = !open;
  $('download-toggle').setAttribute('aria-expanded', String(open));
}

/** SMI만 인코딩을 고를 수 있고(한국 재생기 호환용, 'utf-8' | 'cp949'), 나머지 형식은 UTF-8이다. */
function formatEncoding(format) {
  return format === 'smi' ? $('smi-encoding').value : 'utf-8';
}

/**
 * 마지막 저장본 자막을 파일로 내려받는다. 저장 안 한 초안은 포함되지 않음을 먼저 확인받는다.
 * 파일 이름은 서버 Content-Disposition의 filename*(UTF-8)을 쓰고, 없으면 subtitles.<형식>.
 * 왜 fetch+blob인가: 실패하면 서버 detail 문구를 알림으로 보여 주기 위해서다.
 * 입력: format - DOWNLOAD_FORMATS 중 하나. 호출: 메뉴의 형식 버튼.
 * 주의: 이 GET은 토큰 헤더 없이 보낸다(읽기 요청은 SecurityGuard가 토큰을 요구하지 않는다).
 */
async function download(format) {
  if (!DOWNLOAD_FORMATS.includes(format) || !state.selected) return;
  if (dirty() && !confirm('저장되지 않은 변경사항은 포함되지 않습니다. 마지막 저장본을 다운로드할까요?')) return;
  const encoding = formatEncoding(format);
  setDownloadMenu(false);
  try {
    // F2: 연결 실패는 F1 문구로, JSON 이 아닌 오류 본문(프록시 502 등)은 기본 문구로
    const response = await fetch(appURL(`/api/videos/${state.selected}/download?format=${format}&encoding=${encoding}`))
      .catch(() => {
        throw new Error(OFFLINE_MESSAGE);
      });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(typeof data.detail === 'string' ? data.detail : '다운로드에 실패했습니다.');
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    // 정규식: download_names.py attachment_header가 만든 "filename*=UTF-8''<퍼센트 인코딩 이름>"에서 이름 부분만 꺼낸다.
    const name = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''(.+)$/i)?.[1];
    saveLink(url, name ? decodeURIComponent(name) : `subtitles.${format}`);
    setTimeout(() => URL.revokeObjectURL(url), OBJECT_URL_KEEP_MS);
  } catch (error) {
    toast(error.message, true);
  }
}

/** 임시 <a>를 눌러 브라우저 내려받기를 시작한다. name 이 빈 문자열이면 파일 이름은 서버가 정한다. */
function saveLink(href, name) {
  const anchor = node('a');
  anchor.href = href;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
}

/**
 * 앱 안 URL을 브라우저 내려받기로 연다(파일 이름은 서버가 정한다).
 * 호출: pollRender(MP4 완료), analysis.js(목차 파일), batch-download.js(ZIP). 실패해도 화면에는 알림이 뜨지 않는다.
 */
function triggerDownload(url) {
  saveLink(appURL(url), '');
}

// ─── MP4 생성 ───

/**
 * #render-state 문구. 다른 영상의 렌더가 진행 중이면 그 사실만 보인다.
 * 입력: render - state.render({id, job, pending, state, revision}). state는 서버 렌더 상태(queued·rendering·completed·failed).
 */
function renderStateText(render) {
  if (render.job !== state.selected) return render.pending ? '다른 영상 MP4 처리 중' : '';
  if (render.state === 'queued') return 'MP4 생성 대기';
  if (render.state === 'rendering') return 'MP4 렌더링 중';
  if (render.state === 'completed') return 'MP4 준비 완료 · 마지막 저장본';
  if (render.state === 'failed') return 'MP4 생성 실패';
  return render.pending ? 'MP4 상태 확인 중' : '';
}

// #render-state를 state.render에 맞춘다. 호출: pollRender, generation-controls.js updateControls.
function updateRenderLabel() {
  $('render-state').textContent = state.render ? renderStateText(state.render) : '';
}

/**
 * 마지막 저장본 자막을 영상에 입힌 MP4 생성을 요청한다(편집 중이면 막는다).
 * 출력: state.render에 {id, job, pending:true}를 두고 저장소에도 남긴 뒤 상태 확인을 시작한다.
 *       음성 인식이 진행 중이면 서버가 끝난 뒤 렌더링한다.
 * 호출: #download-mp4 버튼. 서버는 같은 revision의 진행 중·완료 렌더가 있으면 새로 만들지 않고 그것을 돌려준다.
 * 주의: 렌더는 한 번에 하나만 추적한다. 새로 요청하면 이전 state.render를 덮어써 이전 렌더는 더 확인하지 않는다.
 */
async function renderMp4() {
  if (state.editing) {
    toast('편집을 저장하거나 취소한 후 MP4를 생성해주세요.', true);
    return;
  }
  const jobId = state.selected;
  try {
    const render = await api(`/api/videos/${jobId}/render`, {method: 'POST', body: JSON.stringify({revision: state.result.job.revision})});
    state.render = {id: render.id, job: jobId, pending: true};
    window.BangulStorage.setItem('subtitle-render', JSON.stringify(state.render));
    setDownloadMenu(false);
    toast('마지막 저장본으로 MP4를 생성합니다. 추론 중이면 완료 후 렌더링합니다.');
    updateControls();
    pollRender();
  } catch (error) {
    toast(error.message, true);
  }
}

// 상태 확인 요청이 겹치지 않게 막는다(1초 주기·init·renderMp4가 동시에 부를 수 있다).
let renderPolling = false;
// 마지막으로 알린 상태 확인 오류. 같은 오류는 한 번만 알린다(성공하면 비운다).
let renderPollError = '';

/**
 * 진행 중인 MP4 렌더 상태를 한 번 확인한다. app.js의 1초 주기와 init·renderMp4가 부른다.
 * 출력: 완료면 MP4를 내려받고, 실패면 서버 오류를 알린다. 둘 다 끝난 것으로 보고 저장소 기록을 지운다.
 * 주의: 서버가 렌더를 "찾을 수 없다"고 하면(서버 재시작 등) 기록을 버려 다시 묻지 않는다.
 */
async function pollRender() {
  if (renderPolling || !state.render?.pending) return;
  renderPolling = true;
  try {
    const result = await api(`/api/renders/${state.render.id}`);
    renderPollError = '';
    state.render.state = result.state;
    state.render.revision = result.revision;
    updateRenderLabel();
    if (['completed', 'failed'].includes(result.state)) {
      state.render.pending = false;
      window.BangulStorage.removeItem('subtitle-render');
      if (result.state === 'completed') {
        triggerDownload(`/api/renders/${result.id}/download`);
        toast('자막이 삽입된 MP4를 다운로드합니다.');
      } else {
        toast(result.error, true);
      }
      updateControls();
    }
  } catch (error) {
    if (error.status === 404) {
      state.render = null;
      window.BangulStorage.removeItem('subtitle-render');
    }
    // F11: 1초마다 다시 묻으므로 끊김이 계속돼도 같은 오류 알림을 반복하지 않는다
    if (error.message !== renderPollError) toast(error.message, true);
    renderPollError = error.message;
  } finally {
    renderPolling = false;
  }
}

// ─── 이벤트 연결 ───

// 다운로드 버튼은 메뉴를 열고 닫는다. 메뉴 바깥 클릭이나 Esc는 닫는다.
$('download-toggle').onclick = () => {
  setDownloadMenu($('download-menu').hidden);
};
document.addEventListener('click', event => {
  if (!event.target.closest('.download-wrap')) {
    setDownloadMenu(false);
  }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    setDownloadMenu(false);
  }
});
for (const format of DOWNLOAD_FORMATS) $('download-' + format).onclick = () => download(format);
$('download-mp4').onclick = renderMp4;

// ─── 첫 실행 ───

// app.js·queue-view.js·generation-controls.js·upload.js·transcript.js·이 파일의 함수가 모두 정의된 뒤 시작한다.
// (원래 app.js 끝에서 부르던 시점과 같다. 이 뒤에 로드되는 server-control.js 등보다 먼저 시작한다.)
init();
