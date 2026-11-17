# 리팩토링 점검 파일 목록

2026-11-17 `git ls-files` 기준. 파일 하나를 처음부터 끝까지 읽고 점검을 마치면 `[x]`로 바꾸고 항목 번호를 적는다.
점검 결과는 [audit.md](audit.md)에 있다. 맥락이 끊기면 `[ ]`로 남은 파일부터 이어서 한다.
묶음 기호(A1~I2)는 audit.md 항목 번호의 앞글자다.

## A1. 백엔드 앱 골격·설정·공용

- [x] `bangul-subtitle-windows/backend/__init__.py` (1줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/__init__.py` (1줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/main.py` (481줄) — 항목 9개 (A1-001, A1-002, A1-003, A1-008, A1-014, A1-015, A1-018, A1-019, A1-020)
- [x] `bangul-subtitle-windows/backend/app/upload_routes.py` (300줄) — 항목 6개 (A1-002, A1-010, A1-011, A1-012, A1-013, A1-015)
- [x] `bangul-subtitle-windows/backend/app/video_routes.py` (243줄) — 항목 3개 (A1-006, A1-015, A1-017)
- [x] `bangul-subtitle-windows/backend/app/batch_routes.py` (82줄) — 항목 1개 (A1-006)
- [x] `bangul-subtitle-windows/backend/app/batch_download_routes.py` (108줄) — 항목 3개 (A1-007, A1-009, A1-017)
- [x] `bangul-subtitle-windows/backend/app/api_models.py` (213줄) — 항목 1개 (A1-004)
- [x] `bangul-subtitle-windows/backend/app/config.py` (207줄) — 항목 2개 (A1-015, A1-018)
- [x] `bangul-subtitle-windows/backend/app/errors.py` (25줄) — 항목 1개 (A1-020)
- [x] `bangul-subtitle-windows/backend/app/states.py` (64줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/file_safety.py` (103줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/json_text.py` (19줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/diagnostics.py` (77줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/instance_lock.py` (59줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/code_version.py` (27줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/compute_device.py` (219줄) — 항목 0개

## A2. 백엔드 저장·상태·초기화

- [x] `bangul-subtitle-windows/backend/app/store.py` (1014줄) — 항목 14개 (A2-001, A2-002, A2-003, A2-004, A2-005, A2-007, A2-008, A2-009, A2-010, A2-011, A2-012, A2-013, A2-014, A2-019)
- [x] `bangul-subtitle-windows/backend/app/store_schema.py` (120줄) — 항목 2개 (A2-018, A2-019)
- [x] `bangul-subtitle-windows/backend/app/stage_times.py` (78줄) — 항목 1개 (A2-019)
- [x] `bangul-subtitle-windows/backend/app/workflow_status.py` (167줄) — 항목 2개 (A2-005, A2-015)
- [x] `bangul-subtitle-windows/backend/app/history.py` (197줄) — 항목 2개 (A2-003, A2-004)
- [x] `bangul-subtitle-windows/backend/app/reset_jobs.py` (482줄) — 항목 6개 (A2-003, A2-004, A2-013, A2-016, A2-017, A2-019)
- [x] `bangul-subtitle-windows/backend/app/output_stage.py` (114줄) — 항목 2개 (A2-005, A2-006)

## B1. 백엔드 작업 실행·입력

- [x] `bangul-subtitle-windows/backend/app/worker.py` (926줄) — 항목 11개 (B1-001, B1-002, B1-003, B1-004, B1-005, B1-006, B1-007, B1-008, B1-009, B1-014, B1-016)
- [x] `bangul-subtitle-windows/backend/app/checkpoints.py` (393줄) — 항목 8개 (B1-006, B1-011, B1-012, B1-013, B1-014, B1-015, B1-016, B1-017)
- [x] `bangul-subtitle-windows/backend/app/recognition_model.py` (59줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/media_probe.py` (137줄) — 항목 2개 (B1-019, B1-020)
- [x] `bangul-subtitle-windows/backend/app/upload_guard.py` (181줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/upload_storage.py` (157줄) — 항목 1개 (B1-015)
- [x] `bangul-subtitle-windows/backend/app/upload_transfer.py` (52줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/waveforms.py` (367줄) — 항목 2개 (B1-019, B1-021)
- [x] `bangul-subtitle-windows/backend/app/clip_retry.py` (287줄) — 항목 5개 (B1-004, B1-005, B1-016, B1-018, B1-020)

## B2. 백엔드 자막·사전·다운로드

- [x] `bangul-subtitle-windows/backend/app/segmentation.py` (164줄) — 항목 7개 (B2-001, B2-002, B2-003, B2-004, B2-005, B2-009, B2-010)
- [x] `bangul-subtitle-windows/backend/app/sentence_segmentation.py` (111줄) — 항목 3개 (B2-002, B2-009, B2-010)
- [x] `bangul-subtitle-windows/backend/app/adaptive_segmentation.py` (135줄) — 항목 4개 (B2-001, B2-002, B2-003, B2-010)
- [x] `bangul-subtitle-windows/backend/app/subtitle_reflow.py` (637줄) — 항목 7개 (B2-001, B2-002, B2-003, B2-006, B2-007, B2-008, B2-009)
- [x] `bangul-subtitle-windows/backend/app/subtitle_reflow_preview.py` (81줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/subtitle_results.py` (48줄) — 항목 2개 (B2-003, B2-010)
- [x] `bangul-subtitle-windows/backend/app/subtitle_exports.py` (174줄) — 항목 4개 (B2-010, B2-011, B2-012, B2-013)
- [x] `bangul-subtitle-windows/backend/app/segment_edits.py` (107줄) — 항목 3개 (B2-003, B2-010, B2-013)
- [x] `bangul-subtitle-windows/backend/app/term_dictionary.py` (222줄) — 항목 4개 (B2-014, B2-015, B2-017, B2-018)
- [x] `bangul-subtitle-windows/backend/app/korean_review.py` (117줄) — 항목 1개 (B2-016)
- [x] `bangul-subtitle-windows/backend/app/dictionary_learning.py` (155줄) — 항목 3개 (B2-017, B2-019, B2-020)
- [x] `bangul-subtitle-windows/backend/app/batch_download.py` (582줄) — 항목 10개 (B2-011, B2-015, B2-020, B2-021, B2-022, B2-023, B2-024, B2-025, B2-026, B2-027)
- [x] `bangul-subtitle-windows/backend/app/batch_export_plan.py` (55줄) — 항목 1개 (B2-024)
- [x] `bangul-subtitle-windows/backend/app/download_names.py` (112줄) — 항목 2개 (B2-004, B2-027)
- [x] `bangul-subtitle-windows/backend/dictionaries/korean_terms.example.csv` (1줄) — 항목 0개

## C1. 백엔드 목차

- [x] `bangul-subtitle-windows/backend/app/analysis_anchor.py` (636줄) — 항목 3개 (C1-004, C1-005, C1-006)
- [x] `bangul-subtitle-windows/backend/app/analysis_compat.py` (133줄) — 항목 4개 (C1-008, C1-009, C1-010, C1-013)
- [x] `bangul-subtitle-windows/backend/app/analysis_embedding.py` (246줄) — 항목 2개 (C1-016, C1-020)
- [x] `bangul-subtitle-windows/backend/app/analysis_exports.py` (117줄) — 항목 0개
- [x] `bangul-subtitle-windows/backend/app/analysis_model.py` (460줄) — 항목 8개 (C1-001, C1-002, C1-003, C1-006, C1-015, C1-017, C1-018, C1-020)
- [x] `bangul-subtitle-windows/backend/app/analysis_model_spec.py` (88줄) — 항목 2개 (C1-006, C1-019)
- [x] `bangul-subtitle-windows/backend/app/analysis_overview.py` (89줄) — 항목 2개 (C1-008, C1-014)
- [x] `bangul-subtitle-windows/backend/app/analysis_requests.py` (41줄) — 항목 1개 (C1-021)
- [x] `bangul-subtitle-windows/backend/app/analysis_routes.py` (117줄) — 항목 1개 (C1-008)
- [x] `bangul-subtitle-windows/backend/app/analysis_schema.py` (466줄) — 항목 4개 (C1-008, C1-009, C1-010, C1-011)
- [x] `bangul-subtitle-windows/backend/app/analysis_service.py` (365줄) — 항목 2개 (C1-008, C1-010)
- [x] `bangul-subtitle-windows/backend/app/analysis_status.py` (99줄) — 항목 2개 (C1-010, C1-012)
- [x] `bangul-subtitle-windows/backend/app/analysis_topics.py` (199줄) — 항목 1개 (C1-007)
- [x] `bangul-subtitle-windows/backend/app/analysis_validation.py` (101줄) — 항목 2개 (C1-007, C1-009)

## C2. 백엔드 요약·문제·공통 실행 뼈대

- [x] `bangul-subtitle-windows/backend/app/derived_runs.py` (163줄) — 항목 1개 (C2-002)
- [x] `bangul-subtitle-windows/backend/app/question_generation.py` (408줄) — 항목 7개 (C2-011, C2-012, C2-013, C2-014, C2-015, C2-016, C2-017)
- [x] `bangul-subtitle-windows/backend/app/question_service.py` (45줄) — 항목 1개 (C2-009)
- [x] `bangul-subtitle-windows/backend/app/summary_context.py` (84줄) — 항목 2개 (C2-009, C2-020)
- [x] `bangul-subtitle-windows/backend/app/summary_generation.py` (194줄) — 항목 5개 (C2-011, C2-016, C2-018, C2-019, C2-020)
- [x] `bangul-subtitle-windows/backend/app/summary_service.py` (481줄) — 항목 10개 (C2-001, C2-002, C2-003, C2-004, C2-005, C2-006, C2-007, C2-008, C2-009, C2-019)
- [x] `bangul-subtitle-windows/backend/app/summary_style.py` (95줄) — 항목 1개 (C2-010)

## D. 프런트 핵심 JS와 HTML

- [x] `bangul-subtitle-windows/frontend/index.html` (193줄) — 항목 2개 (D-019, D-020)
- [x] `bangul-subtitle-windows/frontend/app.js` (551줄) — 항목 7개 (D-001, D-003, D-004, D-012, D-013, D-016, D-018)
- [x] `bangul-subtitle-windows/frontend/queue-view.js` (122줄) — 항목 2개 (D-006, D-011)
- [x] `bangul-subtitle-windows/frontend/generation-controls.js` (607줄) — 항목 9개 (D-004, D-005, D-008, D-010, D-011, D-012, D-016, D-017, D-021)
- [x] `bangul-subtitle-windows/frontend/upload.js` (221줄) — 항목 4개 (D-002, D-011, D-014, D-017)
- [x] `bangul-subtitle-windows/frontend/transcript.js` (448줄) — 항목 4개 (D-006, D-011, D-012, D-013)
- [x] `bangul-subtitle-windows/frontend/live-typing.js` (174줄) — 항목 2개 (D-013, D-016)
- [x] `bangul-subtitle-windows/frontend/downloads.js` (179줄) — 항목 2개 (D-012, D-017)
- [x] `bangul-subtitle-windows/frontend/progress-status.js` (159줄) — 항목 3개 (D-007, D-009, D-016)
- [x] `bangul-subtitle-windows/frontend/server-control.js` (113줄) — 항목 2개 (D-004, D-022)
- [x] `bangul-subtitle-windows/frontend/theme.js` (90줄) — 항목 1개 (D-015)

## E. 프런트 화면 단위 JS

- [x] `bangul-subtitle-windows/frontend/segment-editor.js` (712줄) — 항목 7개 (E-001, E-004, E-009, E-010, E-012, E-017, E-021)
- [x] `bangul-subtitle-windows/frontend/video-review.js` (411줄) — 항목 2개 (E-009, E-021)
- [x] `bangul-subtitle-windows/frontend/analysis.js` (495줄) — 항목 11개 (E-001, E-004, E-005, E-006, E-007, E-009, E-010, E-011, E-014, E-015, E-018)
- [x] `bangul-subtitle-windows/frontend/whole-summary.js` (204줄) — 항목 4개 (E-006, E-010, E-015, E-018)
- [x] `bangul-subtitle-windows/frontend/history.js` (238줄) — 항목 2개 (E-008, E-019)
- [x] `bangul-subtitle-windows/frontend/batch-download.js` (254줄) — 항목 4개 (E-010, E-011, E-016, E-018)
- [x] `bangul-subtitle-windows/frontend/korean-review.js` (410줄) — 항목 5개 (E-003, E-008, E-009, E-013, E-020)
- [x] `bangul-subtitle-windows/frontend/dictionary-learning.js` (191줄) — 항목 2개 (E-008, E-020)
- [x] `bangul-subtitle-windows/frontend/file-waveforms.js` (489줄) — 항목 5개 (E-002, E-010, E-011, E-018, E-021)
- [x] `bangul-subtitle-windows/frontend/find-replace.js` (352줄) — 항목 5개 (E-001, E-009, E-011, E-020, E-021)
- [x] `bangul-subtitle-windows/frontend/quality-analysis.js` (125줄) — 항목 2개 (E-001, E-004)
- [x] `bangul-subtitle-windows/frontend/subtitle-input-size.js` (62줄) — 항목 2개 (E-013, E-021)
- [x] `bangul-subtitle-windows/frontend/json-view.js` (56줄) — 항목 1개 (E-005)
- [x] `bangul-subtitle-windows/frontend/result-table.js` (85줄) — 항목 1개 (E-005)
- [x] `bangul-subtitle-windows/frontend/question-view.js` (167줄) — 항목 2개 (E-005, E-008)

## F. 프런트 CSS

- [x] `bangul-subtitle-windows/frontend/analysis.css` (52줄) — 항목 5개 (F-001, F-002, F-003, F-004, F-006)
- [x] `bangul-subtitle-windows/frontend/batch-download.css` (25줄) — 항목 1개 (F-007)
- [x] `bangul-subtitle-windows/frontend/dictionary-learning.css` (16줄) — 항목 1개 (F-013)
- [x] `bangul-subtitle-windows/frontend/file-waveforms.css` (10줄) — 항목 0개
- [x] `bangul-subtitle-windows/frontend/find-replace.css` (66줄) — 항목 1개 (F-013)
- [x] `bangul-subtitle-windows/frontend/header.css` (171줄) — 항목 2개 (F-009, F-012)
- [x] `bangul-subtitle-windows/frontend/history.css` (25줄) — 항목 0개
- [x] `bangul-subtitle-windows/frontend/korean-review.css` (22줄) — 항목 1개 (F-015)
- [x] `bangul-subtitle-windows/frontend/portal.css` (55줄) — 항목 3개 (F-002, F-006, F-008)
- [x] `bangul-subtitle-windows/frontend/progress-status.css` (8줄) — 항목 2개 (F-008, F-016)
- [x] `bangul-subtitle-windows/frontend/segment-editor.css` (5줄) — 항목 3개 (F-008, F-013, F-016)
- [x] `bangul-subtitle-windows/frontend/style.css` (8줄) — 항목 6개 (F-002, F-003, F-004, F-006, F-008, F-016)
- [x] `bangul-subtitle-windows/frontend/subtitle-workspace.css` (144줄) — 항목 4개 (F-003, F-004, F-006, F-007)
- [x] `bangul-subtitle-windows/frontend/tokens.css` (347줄) — 항목 3개 (F-005, F-011, F-012)
- [x] `bangul-subtitle-windows/frontend/typography.css` (59줄) — 항목 1개 (F-008)
- [x] `bangul-subtitle-windows/frontend/video-review.css` (57줄) — 항목 6개 (F-002, F-003, F-004, F-006, F-007, F-014)
- [x] `bangul-subtitle-windows/frontend/workspace-controls.css` (197줄) — 항목 3개 (F-006, F-010, F-011)
- [x] `bangul-subtitle-windows/frontend/workspace-shell.css` (551줄) — 항목 8개 (F-001, F-006, F-008, F-009, F-012, F-014, F-017, F-018)

## G. 실행·설치 스크립트, 설정, CI, 학습 스크립트

- [x] `bangul-subtitle-windows/run_windows.py` (686줄) — 항목 4개 (G-009, G-010, G-011, G-012)
- [x] `bangul-subtitle-windows/windows_environment.py` (194줄) — 항목 3개 (G-004, G-006, G-017)
- [x] `bangul-subtitle-windows/prepare_analysis.py` (152줄) — 항목 5개 (G-002, G-007, G-008, G-013, G-017)
- [x] `bangul-subtitle-windows/prepare_ffmpeg.py` (162줄) — 항목 2개 (G-002, G-013)
- [x] `bangul-subtitle-windows/prepare_gpu.py` (164줄) — 항목 2개 (G-004, G-013)
- [x] `bangul-subtitle-windows/download_models.py` (227줄) — 항목 3개 (G-002, G-003, G-005)
- [x] `bangul-subtitle-windows/download_models.bat` (29줄) — 항목 2개 (G-014, G-015)
- [x] `bangul-subtitle-windows/prepare_analysis.bat` (32줄) — 항목 1개 (G-016)
- [x] `bangul-subtitle-windows/setup_windows.bat` (139줄) — 항목 2개 (G-014, G-017)
- [x] `bangul-subtitle-windows/start_windows.bat` (90줄) — 항목 3개 (G-006, G-014, G-017)
- [x] `bangul-subtitle-windows/start_linux.sh` (122줄) — 항목 2개 (G-014, G-017)
- [x] `방울자막 실행.bat` (5줄) — 항목 0개
- [x] `bangul-subtitle-windows/scripts/test.ps1` (28줄) — 항목 2개 (G-001, G-018)
- [x] `bangul-subtitle-windows/scripts/test.sh` (16줄) — 항목 1개 (G-001)
- [x] `bangul-subtitle-windows/pyproject.toml` (19줄) — 항목 1개 (G-001)
- [x] `bangul-subtitle-windows/requirements-windows.txt` (10줄) — 항목 1개 (G-019)
- [x] `bangul-subtitle-windows/requirements-test.txt` (2줄) — 항목 1개 (G-001)
- [x] `bangul-subtitle-windows/python-runtime.txt` (6줄) — 항목 0개
- [x] `bangul-subtitle-windows/MODEL_FILES.txt` (28줄) — 항목 0개
- [x] `bangul-subtitle-windows/bangwooli-banner.txt` (32줄) — 항목 0개
- [x] `bangul-subtitle-windows/models/MODEL_MANIFEST.json` (55줄) — 항목 1개 (G-020)
- [x] `bangul-subtitle-windows/tests/package.json` (11줄) — 항목 1개 (G-001)
- [x] `bangul-subtitle-windows/tests/playwright.config.cjs` (23줄) — 항목 0개
- [x] `.editorconfig` (18줄) — 항목 2개 (G-018, G-022)
- [x] `.gitattributes` (11줄) — 항목 1개 (G-022)
- [x] `.gitignore` (86줄) — 항목 1개 (G-021)
- [x] `.github/workflows/test.yml` (22줄) — 항목 1개 (G-001)
- [x] `finetuning/.gitignore` (11줄) — 항목 1개 (G-021)
- [x] `finetuning/scripts/analyze.py` (193줄) — 항목 1개 (G-023)
- [x] `finetuning/scripts/eval_generate.py` (207줄) — 항목 2개 (G-023, G-024)
- [x] `finetuning/scripts/plots.py` (231줄) — 항목 0개
- [x] `finetuning/scripts/prepare_data.py` (134줄) — 항목 1개 (G-023)
- [x] `finetuning/scripts/queue.sh` (27줄) — 항목 1개 (G-024)
- [x] `finetuning/scripts/realtest.py` (79줄) — 항목 0개
- [x] `finetuning/scripts/reeval.sh` (28줄) — 항목 1개 (G-024)
- [x] `finetuning/scripts/sync.sh` (22줄) — 항목 1개 (G-024)
- [x] `finetuning/scripts/train.py` (167줄) — 항목 1개 (G-024)

## H1a. Python 테스트: 목차·요약·문제

- [x] `bangul-subtitle-windows/tests/test_analysis.py` (486줄) — 항목 3개 (H1a-001, H1a-005, H1a-012)
- [x] `bangul-subtitle-windows/tests/test_analysis_chapters_only.py` (91줄) — 항목 3개 (H1a-004, H1a-005, H1a-006)
- [x] `bangul-subtitle-windows/tests/test_analysis_compat.py` (284줄) — 항목 2개 (H1a-008, H1a-016)
- [x] `bangul-subtitle-windows/tests/test_analysis_default.py` (175줄) — 항목 5개 (H1a-003, H1a-007, H1a-009, H1a-010, H1a-013)
- [x] `bangul-subtitle-windows/tests/test_analysis_embedding.py` (106줄) — 항목 1개 (H1a-006)
- [x] `bangul-subtitle-windows/tests/test_analysis_execution.py` (137줄) — 항목 2개 (H1a-003, H1a-014)
- [x] `bangul-subtitle-windows/tests/test_analysis_model.py` (366줄) — 항목 5개 (H1a-001, H1a-004, H1a-009, H1a-014, H1a-015)
- [x] `bangul-subtitle-windows/tests/test_analysis_projection.py` (111줄) — 항목 1개 (H1a-004)
- [x] `bangul-subtitle-windows/tests/test_analysis_requests.py` (232줄) — 항목 3개 (H1a-001, H1a-003, H1a-013)
- [x] `bangul-subtitle-windows/tests/test_analysis_topics.py` (423줄) — 항목 5개 (H1a-001, H1a-004, H1a-005, H1a-010, H1a-014)
- [x] `bangul-subtitle-windows/tests/test_questions.py` (427줄) — 항목 5개 (H1a-002, H1a-004, H1a-006, H1a-010, H1a-011)
- [x] `bangul-subtitle-windows/tests/test_summary.py` (762줄) — 항목 5개 (H1a-001, H1a-002, H1a-004, H1a-010, H1a-015)
- [x] `bangul-subtitle-windows/tests/test_summary_roles.py` (141줄) — 항목 3개 (H1a-002, H1a-006, H1a-014)
- [x] `bangul-subtitle-windows/tests/test_summary_style.py` (63줄) — 항목 0개

## H1b. Python 테스트: 그 밖의 단위 검사

- [x] `bangul-subtitle-windows/tests/test_basis_checkpoint_open.py` (72줄) — 항목 2개 (H1b-010, H1b-017)
- [x] `bangul-subtitle-windows/tests/test_basis_dispatch.py` (36줄) — 항목 2개 (H1b-002, H1b-010)
- [x] `bangul-subtitle-windows/tests/test_basis_media_probe.py` (76줄) — 항목 1개 (H1b-010)
- [x] `bangul-subtitle-windows/tests/test_basis_segmentation.py` (40줄) — 항목 2개 (H1b-010, H1b-018)
- [x] `bangul-subtitle-windows/tests/test_basis_worker_errors.py` (74줄) — 항목 6개 (H1b-001, H1b-002, H1b-004, H1b-008, H1b-010, H1b-018)
- [x] `bangul-subtitle-windows/tests/test_behavior_baseline.py` (126줄) — 항목 2개 (H1b-004, H1b-012)
- [x] `bangul-subtitle-windows/tests/test_checkpoint_routes.py` (271줄) — 항목 2개 (H1b-005, H1b-018)
- [x] `bangul-subtitle-windows/tests/test_checkpoint_transcribe_paths.py` (320줄) — 항목 2개 (H1b-008, H1b-009)
- [x] `bangul-subtitle-windows/tests/test_clip_retry.py` (203줄) — 항목 3개 (H1b-004, H1b-007, H1b-018)
- [x] `bangul-subtitle-windows/tests/test_completion_contract.py` (113줄) — 항목 3개 (H1b-004, H1b-015, H1b-017)
- [x] `bangul-subtitle-windows/tests/test_compute_device.py` (478줄) — 항목 7개 (H1b-003, H1b-004, H1b-005, H1b-006, H1b-008, H1b-018, H1b-019)
- [x] `bangul-subtitle-windows/tests/test_cpu_configuration.py` (87줄) — 항목 0개
- [x] `bangul-subtitle-windows/tests/test_db_safety.py` (112줄) — 항목 2개 (H1b-004, H1b-019)
- [x] `bangul-subtitle-windows/tests/test_download_models.py` (144줄) — 항목 2개 (H1b-005, H1b-014)
- [x] `bangul-subtitle-windows/tests/test_file_contracts.py` (137줄) — 항목 4개 (H1b-004, H1b-005, H1b-019, H1b-021)
- [x] `bangul-subtitle-windows/tests/test_history.py` (239줄) — 항목 3개 (H1b-004, H1b-005, H1b-019)
- [x] `bangul-subtitle-windows/tests/test_launcher_job.py` (59줄) — 항목 1개 (H1b-016)
- [x] `bangul-subtitle-windows/tests/test_launcher_ports.py` (57줄) — 항목 5개 (H1b-007, H1b-013, H1b-017, H1b-020, H1b-021)
- [x] `bangul-subtitle-windows/tests/test_media_probe.py` (294줄) — 항목 4개 (H1b-005, H1b-007, H1b-021, H1b-022)
- [x] `bangul-subtitle-windows/tests/test_prepare_ffmpeg.py` (191줄) — 항목 5개 (H1b-003, H1b-005, H1b-016, H1b-021, H1b-022)
- [x] `bangul-subtitle-windows/tests/test_prepare_gpu.py` (161줄) — 항목 7개 (H1b-003, H1b-005, H1b-006, H1b-016, H1b-017, H1b-020, H1b-022)
- [x] `bangul-subtitle-windows/tests/test_python_runtime.py` (37줄) — 항목 1개 (H1b-022)
- [x] `bangul-subtitle-windows/tests/test_readable_cues.py` (405줄) — 항목 6개 (H1b-001, H1b-004, H1b-006, H1b-011, H1b-015, H1b-017)
- [x] `bangul-subtitle-windows/tests/test_security_guard.py` (80줄) — 항목 2개 (H1b-007, H1b-013)
- [x] `bangul-subtitle-windows/tests/test_server_shutdown.py` (122줄) — 항목 5개 (H1b-003, H1b-004, H1b-005, H1b-007, H1b-013)
- [x] `bangul-subtitle-windows/tests/test_stage_times.py` (83줄) — 항목 1개 (H1b-004)
- [x] `bangul-subtitle-windows/tests/test_stale_server.py` (128줄) — 항목 3개 (H1b-004, H1b-005, H1b-018)
- [x] `bangul-subtitle-windows/tests/test_turbo_only.py` (43줄) — 항목 2개 (H1b-012, H1b-022)
- [x] `bangul-subtitle-windows/tests/test_video_workflow.py` (603줄) — 항목 4개 (H1b-004, H1b-006, H1b-019, H1b-023)
- [x] `bangul-subtitle-windows/tests/test_waveforms.py` (414줄) — 항목 7개 (H1b-004, H1b-007, H1b-020, H1b-021, H1b-022, H1b-023, H1b-024)
- [x] `bangul-subtitle-windows/tests/test_windows_environment.py` (141줄) — 항목 1개 (H1b-005)
- [x] `bangul-subtitle-windows/tests/test_worker_pipeline_contract.py` (160줄) — 항목 3개 (H1b-004, H1b-008, H1b-018)
- [x] `bangul-subtitle-windows/tests/test_workspace_move.py` (84줄) — 항목 3개 (H1b-002, H1b-004, H1b-017)

## H2a. Python 테스트: 화이트박스(업로드·텍스트·사전)

- [x] `bangul-subtitle-windows/tests/test_whitebox_batch_upload.py` (1687줄) — 항목 6개 (H2a-001, H2a-002, H2a-003, H2a-004, H2a-007, H2a-018)
- [x] `bangul-subtitle-windows/tests/test_whitebox_text.py` (1140줄) — 항목 4개 (H2a-008, H2a-009, H2a-016, H2a-019)
- [x] `bangul-subtitle-windows/tests/test_whitebox_dictionary.py` (681줄) — 항목 0개

## H2b. Python 테스트: 화이트박스 core, 합성 서버·측정 스크립트

- [x] `bangul-subtitle-windows/tests/run_analysis_browser.py` (99줄) — 항목 5개 (H2b-001, H2b-003, H2b-004, H2b-005, H2b-018)
- [x] `bangul-subtitle-windows/tests/run_analysis_quality.py` (251줄) — 항목 2개 (H2b-007, H2b-010)
- [x] `bangul-subtitle-windows/tests/run_analysis_smoke.py` (154줄) — 항목 3개 (H2b-006, H2b-007, H2b-008)
- [x] `bangul-subtitle-windows/tests/run_generation_browser.py` (55줄) — 항목 2개 (H2b-001, H2b-002)
- [x] `bangul-subtitle-windows/tests/run_gpu_check.py` (155줄) — 항목 1개 (H2b-007)
- [x] `bangul-subtitle-windows/tests/run_history_browser.py` (67줄) — 항목 2개 (H2b-001, H2b-002)
- [x] `bangul-subtitle-windows/tests/run_pipeline_timing.py` (294줄) — 항목 3개 (H2b-007, H2b-011, H2b-012)
- [x] `bangul-subtitle-windows/tests/run_review_browser.py` (77줄) — 항목 3개 (H2b-001, H2b-004, H2b-005)
- [x] `bangul-subtitle-windows/tests/run_summary_cpu.py` (156줄) — 항목 3개 (H2b-007, H2b-009, H2b-018)
- [x] `bangul-subtitle-windows/tests/run_summary_quality.py` (186줄) — 항목 5개 (H2b-006, H2b-007, H2b-009, H2b-011, H2b-018)
- [x] `bangul-subtitle-windows/tests/run_waveform_browser.py` (79줄) — 항목 4개 (H2b-001, H2b-004, H2b-005, H2b-018)
- [x] `bangul-subtitle-windows/tests/run_whitebox_chapters_browser.py` (33줄) — 항목 2개 (H2b-001, H2b-002)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_analysis.py` (323줄) — 항목 4개 (H2b-006, H2b-015, H2b-018, H2b-019)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_analysis2.py` (325줄) — 항목 5개 (H2b-006, H2b-014, H2b-015, H2b-018, H2b-019)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_checkpoints.py` (533줄) — 항목 6개 (H2b-008, H2b-014, H2b-015, H2b-016, H2b-017, H2b-019)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_config.py` (326줄) — 항목 4개 (H2b-013, H2b-015, H2b-018, H2b-019)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_main.py` (440줄) — 항목 5개 (H2b-013, H2b-014, H2b-018, H2b-019, H2b-020)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_store.py` (636줄) — 항목 4개 (H2b-008, H2b-014, H2b-015, H2b-016)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_summary.py` (165줄) — 항목 3개 (H2b-008, H2b-014, H2b-018)
- [x] `bangul-subtitle-windows/tests/test_whitebox_core_worker.py` (551줄) — 항목 5개 (H2b-013, H2b-014, H2b-015, H2b-019, H2b-021)
- [x] `bangul-subtitle-windows/tests/summary_fixtures.py` (58줄) — 항목 0개
- [x] `bangul-subtitle-windows/tests/support/__init__.py` (1줄) — 항목 1개 (H2b-006)

## I1. Playwright: 화면 전체 화이트박스

- [x] `bangul-subtitle-windows/tests/whitebox-frontend.spec.cjs` (5283줄) — 항목 15개 (I1-001, I1-002, I1-003, I1-004, I1-005, I1-006, I1-007, I1-008, I1-009, I1-010, I1-011, I1-012, I1-013, I1-014, I1-015)

## I2. Playwright·Node: 나머지 spec과 단위 검사

- [x] `bangul-subtitle-windows/tests/compare-structure.spec.cjs` (222줄) — 항목 3개 (I2-013, I2-016, I2-018)
- [x] `bangul-subtitle-windows/tests/editor-density.spec.cjs` (251줄) — 항목 3개 (I2-013, I2-014, I2-016)
- [x] `bangul-subtitle-windows/tests/generation-state.spec.cjs` (264줄) — 항목 1개 (I2-013)
- [x] `bangul-subtitle-windows/tests/history.spec.cjs` (205줄) — 항목 1개 (I2-013)
- [x] `bangul-subtitle-windows/tests/integration_real.cjs` (471줄) — 항목 2개 (I2-012, I2-022)
- [x] `bangul-subtitle-windows/tests/light-sidebar.spec.cjs` (353줄) — 항목 4개 (I2-003, I2-013, I2-014, I2-016)
- [x] `bangul-subtitle-windows/tests/row-layout.spec.cjs` (177줄) — 항목 0개
- [x] `bangul-subtitle-windows/tests/stage-slider-geometry.spec.cjs` (209줄) — 항목 4개 (I2-001, I2-002, I2-017, I2-018)
- [x] `bangul-subtitle-windows/tests/support/server.cjs` (77줄) — 항목 4개 (I2-001, I2-006, I2-012, I2-019)
- [x] `bangul-subtitle-windows/tests/support/still-transitions.cjs` (15줄) — 항목 0개
- [x] `bangul-subtitle-windows/tests/test_find_replace.cjs` (50줄) — 항목 0개
- [x] `bangul-subtitle-windows/tests/test_frontend_values.cjs` (104줄) — 항목 2개 (I2-012, I2-017)
- [x] `bangul-subtitle-windows/tests/test_quality_garbled.cjs` (17줄) — 항목 1개 (I2-015)
- [x] `bangul-subtitle-windows/tests/test_waveform_timing.cjs` (52줄) — 항목 1개 (I2-012)
- [x] `bangul-subtitle-windows/tests/theme-polish.spec.cjs` (259줄) — 항목 4개 (I2-003, I2-006, I2-013, I2-016)
- [x] `bangul-subtitle-windows/tests/theme.spec.cjs` (541줄) — 항목 4개 (I2-003, I2-004, I2-006, I2-013)
- [x] `bangul-subtitle-windows/tests/web_design.spec.cjs` (419줄) — 항목 4개 (I2-005, I2-013, I2-017, I2-019)
- [x] `bangul-subtitle-windows/tests/whitebox-batch.spec.cjs` (161줄) — 항목 1개 (I2-020)
- [x] `bangul-subtitle-windows/tests/whitebox-chapters.spec.cjs` (183줄) — 항목 1개 (I2-014)
- [x] `bangul-subtitle-windows/tests/whitebox-editor.spec.cjs` (748줄) — 항목 4개 (I2-011, I2-013, I2-014, I2-020)
- [x] `bangul-subtitle-windows/tests/whitebox-navigation.spec.cjs` (115줄) — 항목 0개
- [x] `bangul-subtitle-windows/tests/whitebox-shutdown.spec.cjs` (124줄) — 항목 1개 (I2-021)
- [x] `bangul-subtitle-windows/tests/whitebox-status.spec.cjs` (105줄) — 항목 1개 (I2-006)
- [x] `bangul-subtitle-windows/tests/whitebox-upload.spec.cjs` (212줄) — 항목 0개

## 제외한 파일과 이유

| 대상 | 이유 |
|---|---|
| `bangul-subtitle-windows/frontend/vendor/`, `fonts/`, `images/` | 외부 라이브러리·글꼴·그림(바이너리) |
| `bangul-subtitle-windows/models/turbo/*`, `models/text-analysis/question-lora.gguf` | 모델 데이터 |
| `bangul-subtitle-windows/tests/fixtures/*.json`, `tests/package-lock.json` | 테스트 기준 데이터·잠금 파일(손으로 쓰는 코드가 아님) |
| `finetuning/experiments/`, `configs/`, `plots/`, `realtest/`, `finetuning/*.md` | 학습 실험 결과·설정 값·문서 |
| `docs/`, 각 폴더의 `*.md` | 문서(코드 아님) |
| `reference_project/`, `mylab/`, `.venv/`, `.state/`, `workspace/`, `tools/`, `node_modules/` | Git 미추적(읽기 전용 참고, 런타임, 사용자 데이터) |
