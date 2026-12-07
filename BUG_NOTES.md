# BUG_NOTES

주석 작업(브랜치 `docs/add-comments`, 2026-12-07) 중 코드를 읽다가 발견한 의심 버그와 문서 불일치 목록이다.
코드는 고치지 않았다. 줄 번호는 주석을 단 뒤 기준이다. 대부분 코드 판독으로 찾았고, 재현이나 실측을 따로 적은 항목만 확인한 것이다.

등급: **중** 사용자 결과나 데이터에 영향이 있을 수 있음 / **하** 표시·로그·수동 도구·드문 경로 / **확인** 의도인지 사용자 판단이 필요함.

## 1. 백엔드

| 등급 | 위치 | 내용 |
|---|---|---|
| 중 | `bangul-subtitle-windows/backend/app/store.py:568` `Store.waveform_jobs`, `backend/app/main.py:496` `lifespan` | `waveform_jobs`가 자막 파일 작업을 빼므로, 서버를 다시 시작할 때 `remove_orphan_uploads(store.waveform_jobs())`가 자막 파일 작업의 `uploads` 폴더를 고아로 보고 지울 수 있다. 이 경우를 다루는 테스트가 없다(미재현). |
| 중 | `backend/app/upload_routes.py:204` `uploads`, `backend/app/subtitle_import.py:75` `_decode` | 파일별 처리가 `except (DomainError, OSError)`만 잡는다. `_decode`가 BOM 경로에서 `UnicodeDecodeError`(ValueError 계열)를 올리면, BOM이 붙은 깨진 자막 하나로 요청 전체가 500이 되고 함께 올린 정상 파일도 지워진다. |
| 중 | `backend/app/subtitle_reflow_preview.py:45` `preview_reflow`, `backend/app/video_routes.py:212` `reflow` | `readable_regroup`의 ValueError(초안 시간표 계약 위반, 영상 길이 0 이하)가 그대로 올라간다. 그러면 `main`의 예외 처리기가 500과 함께 "디스크 공간·파일 권한" 안내를 보낸다. 라우트는 400을 의도한 것으로 보인다. |
| 확인 | `backend/app/analysis_overview.py:38` `save` | 수정 저장은 요약의 `chapter_hash`는 다시 묶지만 `question_runs`는 묶지 않는다. 그래서 제목만 고쳐도 문제가 '낡음'이 되고, km101 `question_answer`가 빈 목록이 된다. |
| 확인 | `backend/app/checkpoints.py:382` `transcribe` | 말소리가 없는 영상은 빈 자막 목록으로 `eof`가 된다. 이때 `store.complete`가 자막 0줄인 결과를 완료로 저장할 수 있다. |
| 하 | `backend/app/clip_retry.py:78` `decode_clip` | `av.open`에 `options=LOCAL_FILE_ONLY`(protocol_whitelist=file)를 넘기지 않는다. `media_probe`·`waveforms`가 따르는 원칙과 다르다. |
| 하 | `backend/app/analysis_model.py:386` `LlamaTextModel.start` | GPU 실행기를 띄울 때 `except DomainError`만 잡는다. `Popen`의 OSError(권한·형식)가 나면 CPU로 폴백하지 않고 실패한다. |
| 하 | `backend/app/analysis_model.py:231` `question_lora_sha` | 실행 중에 어댑터 파일을 바꾸면, 다시 뜬 llama-server는 새 파일을 쓰는데 지문은 옛 해시로 남아 둘이 어긋난다. |
| 하 | `backend/app/analysis_model.py:459` `_await_server` | GPU 실행기를 띄울 때도 오류 문구가 'CPU 텍스트 분석 실행기…'다. |
| 하 | `backend/app/analysis_model.py:390` | `compute_device.disable('llama', str(exc))`가 DomainError 문구를 `/api/config`와 로그로 내보낸다. diagnostics의 '예외 문구를 남기지 않는다' 원칙과 어긋난다. |
| 하 | `backend/app/derived_runs.py:158` `RunService._enqueue` | `_submit`이 실패하면 실패한 그 실행만 `notified`에서 빠진다. 뒤의 실행은 큐에 들어가지 못했는데도 `notified`에 남아, 재시작 전까지 다시 알리지 않는다. |
| 하 | `backend/app/summary_service.py:402` `recover` | `Questions`가 이 메서드를 상속해, 문제 행도 `error_code='SUMMARY_CHAPTERS_REQUIRED'`로 닫힌다. |
| 하 | `backend/app/summary_style.py:114` `strip_leads` | 문장 경계를 `[.!?…]` 뒤 공백 정확히 한 칸으로만 본다. 공백이 두 칸 이상이거나 전각 부호(。！？) 뒤에 오는 첫머리 지칭어는 떼지 못한다(`SENTENCE_END`에는 전각 부호가 들어 있다). |
| 하 | `backend/app/sentence_segmentation.py:179` `is_protected_pair` | 오른쪽 검사가 `re.match`라 시작 부분만 본다. 왼쪽이 숫자로 끝나면, '시·분·초'로 시작하는 일반 낱말 앞에서도 끊지 않는다. |
| 하 | `backend/app/analysis_anchor.py:862` `plan_chapters` | 진단값 `anchors`(matched)는 모델이 낸 anchor 수이고, `find_anchor`로 실제 찾은 수가 아니다. 그래서 매칭 성공률이 어디에도 기록되지 않는다. ENGINEERING 7.1은 '매칭률(로그)'로 판정한다고 적고 있다. |
| 하 | `backend/app/batch_download.py:263` `_plan` | stopped·stop_requested·interrupted 영상의 제외 사유가 `REASONS`에 없어서 '인식된 자막 결과 없음'으로 나온다. |
| 하 | `backend/app/video_routes.py:323` `preview` | 응답의 `cues`(preview_labels)를 읽는 화면 JS가 없다. 테스트 2개만 이 필드를 검사한다. |

## 2. 프런트엔드

| 등급 | 위치 | 내용 |
|---|---|---|
| 하 | `bangul-subtitle-windows/frontend/transcript.js:405` `showCompare` | `${intervalLabel(...)}로 재구성한…`은 라벨이 '자동'이면 '자동로'가 된다(맞는 조사는 '자동으로'). `tests/whitebox-frontend.spec.cjs`가 이 문구를 기대값으로 고정해 두었다. |
| 하 | `frontend/analysis.css:19` | `.result-top .review-heading-actions button`의 구체성(0,2,1)이 `workspace-shell.css:211` `.view-controls button`(0,1,1, 36px)보다 높다. 그래서 보기 칩이 30px로 그려진다. DESIGN.md는 36px 칩이라고 적는다(headless Chromium 1400px 측정). |
| 하 | `frontend/workspace-shell.css:76`, `frontend/find-replace.css:40` | `.active-caption`과 `.find-match`·`.find-current`의 구체성이 같아서 뒤에 로드되는 shell이 이긴다. 재생 중인 행이 찾은 행이기도 하면, 3px 강조선 대신 1px 파란 선으로 보인다. |
| 확인 | `frontend/generation-controls.js:460` `start` | `model`에 `state.model`을 그대로 넣는다. 서버가 모르는 모델이면 값이 null인데, 자막 파일만 있는 작업은 시작 버튼이 켜져 `model:null`로 422가 날 수 있다(확신 낮음). |
| 하 | `frontend/korean-review.js:348` `run`, `frontend/dictionary-learning.js:100·158` | URL 경로에 영상 ID를 `encodeURIComponent` 없이 넣는다. 다른 파일은 인코딩한다. 영상 ID는 서버가 만들어서 당장은 문제가 없다. |
| 하 | `frontend/upload.js:84` `uploadFiles` | 403 뒤 토큰을 재발급해 다시 보낼 때 진행 막대와 문구를 처음으로 되돌리지 않는다(표시만의 문제). |
| 하 | `frontend/analysis.js:373` `paint` | `km101_ready`가 거짓인 분기는 실행되지 않는다. 서버(`analysis_status.py`)가 `km101_ready`를 `available`과 같게 내기 때문이다. |
| 하 | CSS 죽은 규칙과 토큰 | 다음 규칙은 화면에 영향이 없다. `workspace-shell.css:133` `.setup .wave-hint`, `batch-download.css:36` `.batch-confirm-file small`, `subtitle-workspace.css:133` `.workspace{flex-direction}`, `style.css:123` `#b45309`. `tokens.css:95,161`의 `--color-workflow-done`·`--shadow-toast`는 어디서도 쓰지 않는다. |

## 3. 실행기·설치

| 등급 | 위치 | 내용 |
|---|---|---|
| 하 | `bangul-subtitle-windows/prepare_analysis.bat:28` | echo 안내가 '목차 제목 0.8B·전체 요약 4B'로 예전 구성이다. 지금은 Qwen3.5-4B 한 벌만 받는다. |
| 하 | `download_models.bat:16·22` `:failed` | prepare_analysis 단계가 실패해도 `model-download.log`만 보여 준다(실제 기록은 `analysis-setup.log`). setup 단계에서 실패하면 log 파일이 없어 `type` 오류가 난다. |
| 하 | `prepare_ffmpeg.py:134` `prepare` | 서버가 ffmpeg.exe로 렌더링하는 중에 다시 받으면 `partial.replace(target)`가 실행 중인 파일을 덮지 못해 실패할 수 있다. ready가 False일 때만 받으므로 드물다. |

## 4. 테스트·수동 도구

| 등급 | 위치 | 내용 |
|---|---|---|
| 하 | `bangul-subtitle-windows/tests/integration_real.cjs:41` | 작업 폴더 검사 `startsWith`가 대소문자를 구분한다. Windows에서 경로 대소문자만 달리 주면 검사를 통과할 수 있다. |
| 하 | `tests/integration_real.cjs:127` `startServer` | `fs.openSync(..., 'a')`로 연 로그 핸들을 닫지 않는다. 서버를 다시 띄울 때마다 핸들이 남는다. |
| 하 | `tests/css-snapshot.cjs:428` `diff` | 왼쪽 파일의 속성 목록만 돈다. 오른쪽에만 있는 속성 차이는 보고하지 않는다. |
| 하 | `tests/whitebox-frontend.spec.cjs:2419` | 테스트 이름에 'brand easter egg'가 남아 있지만, 그 검사는 `brand-easter-egg.js` 삭제(2026-11-01)와 함께 본문에서 없어졌다. `:4517`의 `source = 'ok'`는 쓰이지 않는다. |
| 하 | `tests/run_summary_quality.py:188` `run` | noisy 사례를 '예상된 거부'로 보는 조건이 오류 코드 `SUMMARY_SENTENCE_INVALID`·`SUMMARY_META_INVALID`를 본다. 두 코드는 backend에 없어서 이 분기는 참이 될 수 없다. 그래서 noisy가 실패하면 종료 코드가 1이 된다. |
| 하 | `tests/run_summary_quality.py:61` `ACTIVE_STATES` | `question_runs`가 빠져 있어, 문제 생성이 도는 중에는 평가 시작을 막지 못한다. |
| 하 | `tests/run_pipeline_timing.py:225` `main` | `--job`으로 준 ID가 DB에 없으면 `dict(None)`에서 TypeError가 나고 안내 문구가 없다. `*_SLOT` 상수는 프롬프트 원문과 한 글자라도 다르면 `str.replace`가 조용히 아무것도 바꾸지 않는다(지금은 일치한다). |
| 하 | `tests/test_launcher_ports.py:41·56`, `tests/test_analysis_default.py:76·91`, `tests/test_waveforms.py` backfill 테스트 | 한 줄 안에 `patch(...),` 사이 긴 공백이 끼어 있다. 백슬래시로 이은 줄이 합쳐진 흔적이며, 동작에는 영향이 없다. |

## 5. finetuning (GPU 서버 실험 스크립트)

| 등급 | 위치 | 내용 |
|---|---|---|
| 중 | `finetuning/scripts/eval_generate.py:198` `run` | llama-server가 끝내 뜨지 않아도 멈추지 않는다. 그러면 모든 요청 실패가 형식 실패(format_ok 0)로 기록되고, `queue.sh`는 그 실험을 DONE으로 표시한다. |
| 중 | `finetuning/compare/scripts/run.py:178` `blind_answer` | 판정 실패를 0으로 남기는데, `report.py`·`causes.py`는 이를 '못 맞힘'으로 센다. 그만큼 '강의 없이 풀림' 비율이 낮게 나온다. |
| 하 | `finetuning/compare/scripts/report.py:144` `main` | 표 구분 줄이 머리보다 2칸 많다(`compare/RESULTS.md`도 구분 줄 `|` 19개, 머리 17개). GFM에서 표로 렌더링되지 않을 수 있다. |
| 하 | `finetuning/compare/scripts/transcribe.py:40` `DONE_STATES` | `stopped`(일시중지)가 없다. 묶음이 일시중지되면 대기 루프가 끝나지 않는다. |
| 하 | `finetuning/compare/scripts/transcribe.py:131` `main` | 첫 파일이 거절되면 `reply['batch']`가 None이라 TypeError가 난다. |
| 하 | `finetuning/scripts/sync.sh:25` | pull은 이 PC에 DONE이 있는 실험을 빼고 받는다. 그래서 서버에서 `reeval.sh`로 다시 잰 `gen_metrics.json`이 갱신되지 않는다. |
| 하 | `finetuning/compare/scripts/run.py:229` `twostage` | 보기 섞기 시드에 구간 id가 없다. `compare/README` §6.5에 이미 기록된 내용이다. |

## 6. 문서와 코드가 다른 점 (이번 작업에서 고치지 않은 것)

이번 작업에서 이미 고친 불일치는 이 목록에서 뺐다. 그 내역은 README 변경 이력과 Git 기록에 있다.

- `docs/ENGINEERING.md` 7.3 첫 항목은 "기본 Qwen 프롬프트"라고 적는다. 9절과 코드는 LoRA 어댑터가 있으면 문제 요청에 켜며, 이것도 공용 텍스트 모델일 때만이다.
- `docs/ENGINEERING.md` 7.1:
  - 대체 제목이 20자를 넘으면 `...`가 붙는다는 설명이 없다.
  - '매칭률(로그)'은 실제로 기록되지 않는다(1절 `analysis_anchor.py` 항목).
- `docs/ENGINEERING.md` 4.4 다운로드 형식에 `format=table`이 없다.
- `DESIGN.md`는 보기 칩을 36px로 적는다. 실제로는 30px이다(2절 `analysis.css` 항목, 코드와 문서 중 어느 쪽을 맞출지 결정이 필요하다).
- `docs/UI_THEME_TOKENS_20261029.json`이 `tokens.css`보다 오래됐다. step-glow/halo·switch-*·stop-mark·shutdown-alert 토큰이 없고, 지금은 없는 `select-chevron-sidebar`가 남아 있다.
- `frontend/generation-controls.js` 주석은 `#generation-control`을 "작업 초기화" 버튼이라 부르는데, 화면 문구는 '작업 중단'이다.
- `tests/web_design.spec.cjs`, `tests/theme-polish.spec.cjs`의 검사 이름 문자열에 옛 표현('blue canvas', 'TDS')이 남아 있다.
- `finetuning/README.md`:
  - §6 중복 대체 사유에 `negative_question`이 빠져 있다.
  - §3.4는 "앱처럼 다시 만들기"라고 하지만, 평가의 재생성 사유는 형식 오류·중복뿐이다.
- `finetuning/data/app_prompt.json`의 pipeline은 v5이고, 현재 앱은 v6(부정형 금지, kind는 'correct'만)이다.
- `finetuning/compare/README.md`에 blindgate 기법을 설명하는 §8이 없다.
- `python -m unittest tests.파일명` 형식은 `support` 등을 bare import 하는 테스트에서 ImportError가 난다. 모듈 하나만 돌릴 때는 `python -B -m unittest discover -s tests -p "test_x.py"`를 쓴다.
