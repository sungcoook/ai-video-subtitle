# 현재 작업 ZIP 일괄 다운로드 — 2026-10-14

TXT/SRT/VTT/SMI/자막 삽입 MP4를 현재 batch의 저장 완료 결과에서 모아 ZIP 하나로 제공합니다. 기존 우측 개별 다운로드·편집·모델/추론·CC는 유지하며 추가 패키지 설치는 없습니다.

## 대상과 버전

좌측 형식 선택 → 전체 다운로드 → 전체/가능/제외 수·사유·파일명·저장 revision 확인 → ZIP 준비 → 자동 전송 또는 ZIP 받기. completed이면서 segment가 있는 영상만 포함합니다. 대기/처리/실패/인식 결과 없음은 명시적으로 제외하며 부분 결과는 확인 후 진행합니다. 미저장은 경고하고 임의 저장하지 않습니다.

plan_key는 batch 상태·정렬·revision·형식/인코딩 해시입니다. 시작/실제 snapshot 때 달라지면 재확인을 요구합니다. snapshot은 동일 DB 읽기 트랜잭션에서 영상별 export_text를 호출해 디스크에 기록합니다. 이후 저장은 이미 고정한 ZIP/MP4에 섞지 않습니다.

## API

| API | 목적 |
|---|---|
| GET /api/batches/{id}/download-plan?format=...&encoding=... | 대상/제외 사유·저장 revision·파일명·plan_key |
| POST /api/batches/{id}/downloads | format, encoding, plan_key, allow_partial; 변경 요청 토큰 필요 |
| GET /api/batch-downloads/{id} | 준비/렌더/ZIP/완료/실패/취소/만료, 완료 수·현재/실패 영상·오류 |
| POST /api/batch-downloads/{id}/cancel | 해당 준비/전송 취소 |
| GET /api/batch-downloads/{id}/file | 1MiB 청크 ZIP 전송, 종료 후 임시 정리 |

## 생성과 자원 관리

- zipfile 표준 라이브러리·디스크 ZIP64. 원본 영상 stem의 한국어 파일명, 금지/제어 문자·경로/예약 이름 처리, NFC/대소문자 충돌을 고려한 `_2` suffix. 자연 정렬된 평면 경로만 ZIP에 포함.
- TXT UTF-8 BOM, SRT/VTT UTF-8, SMI 기본UTF-8/선택CP949. 개별 다운로드와 같은 변환기를 쓰며 CP949 손실 변환 금지.
- MP4는 같은 job/revision의 정상 파일 또는 진행 렌더를 재사용. 완료 파일이 없어졌으면 새 렌더. 필요한 것만 snapshot SRT로 기존 Worker에 순차 등록. 자막 ZIP은 render를 생성하지 않음.
- 한 영상이라도 준비/렌더 실패하면 전체 ZIP을 실패 처리하고 영상·원인을 표시. 실패 파일을 조용히 빼지 않음. 이미 정상 생성된 MP4는 재사용을 위해 보존.
- 기본10GiB·최소512MiB 여유·TTL3600초. 예상 ZIP 공간 및 렌더/ZIP 중 용량·공간 감시. MP4 ZIP_STORED, 자막 ZIP_DEFLATED.
- 취소 event는 새로 등록한 render에만 전달. 다른 요청의 재사용 render를 임의 종료하지 않음. 전송 lease는 중복 전송/조기 삭제 방지. Chrome 다운로드 목록에서 최종 저장 여부 확인.
- outputs/batch_downloads/<UUID>/.batch-export marker가 있는 자체 임시 폴더만 취소/전송 종료/TTL/종료/재시작 때 정리. 원본·DB 자막·기존 렌더 보존. 준비 상태는 메모리여서 재시작 후 다시 요청. 새 DB 스키마 없음.

## 변경 파일

backend/app/batch_download.py 신규, main.py/config.py/worker.py 연결·설정·일괄 렌더 취소/한도. frontend/index.html 및 신규 batch-download.js/css의 좌측 UI·확인창·진행/취소. 신규 tests/test_batch_download.py 및 tests/batch_download_browser.py. README/DEVELOPMENT_STATUS/NEXT_STEPS/MANUAL 및 이 보고서.

## 테스트

- 집중8개 + 기존 순차 처리/편집 저장/개별 MP4 회귀3개 = 11개 통과. 최종 전송 종료 정리 보강 후 관련2개 통과.
- 네 형식 ZIP 바이트·CRC·개수/순서·수정본/원본·개별 파일 일치, CP949/불가 문자, stale plan/토큰/제외 확인/빈 결과, 파일명 특수문자/예약 이름/대소문자, 동시 준비 차단, 취소/lease/용량/디스크/TTL, 실제 짧은 MP4·재사용·수정 revision만 재생성·생성 중 저장과 snapshot 분리·실패 영상 확인.
- Chrome 다섯 형식 실제 ZIP 다운로드15그룹 통과: test_runs/batch-download-browser-20261014-133809-a7b3/report.json. 작업 전환 표시 보완 후 TXT/MP4 대표형식12그룹 통과: test_runs/batch-download-browser-20261014-134051-883d/report.json.
- 1440x900/1280x768/1280x600/900x768/480x768/360x768 배치·수평 넘침·목록/버튼 검증. 기존 test_runs/four-formats-20261013-142715/test-only.mp4(2초)와 격리 합성 자막. 원본 영상 해시 동일. 실제 Whisper 재추론 없음.
- 긴 실제 MP4/10GiB급 전송·모든 강제 종료 상황은 미검증. 서버 중단 후 준비 재요청 필요.

## 실행과 보존

README의 단일 Uvicorn 실행, Chrome http://127.0.0.1:8000에서 Ctrl+F5 후 좌측 기능 확인. 기존 data/result/models/test_runs/원본 자료 보존. 변경 전 커밋 소스71개 백업 backups/before-batch-source-20261014-133932/source-before.zip, CRC/SHA-256 검증. Git 이력 변경/패키지 설치 없음.
