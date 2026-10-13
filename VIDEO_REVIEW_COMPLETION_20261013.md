# 영상·자막 연결 검수 기능 완료

기존 수정 → 편집 → 저장, AI 원본 비교, 네 형식 다운로드와 자막 삽입 MP4 기능을 유지하면서 원본 영상 검수 기능을 추가했습니다. 새 패키지·모델·FFmpeg 설치 및 Git 작업 없음.

## 단계별 완료 기준 확인

| 단계 | 구현 및 검증 결과 |
|---|---|
| 1. 구조 확인 | 기존 영상 ID/보관 경로, 공통 세그먼트/draft, revision, VTT 변환기 재사용 확인. Starlette FileResponse의 Range 지원 확인. |
| 2. 화면 배치 | 우측 상단에 접이식 플레이어와 CC/따라가기 도구 추가. 6개 화면 크기에서 네 탭·액션·120px 이상 자막 작업 영역 검증 통과. |
| 3. 원본 재생 | GET/HEAD source API, 전체/부분/끝부분 요청, 404/416, 원본 불변 검증. Chrome 실제 재생·일시정지·탐색·접기 통과. |
| 4. 구간 강조 | 공통 시작/종료 시각으로 현재 구간 강조. 네 탭 동일 구간, 탐색·일시정지·무음 구간 강조 해제 통과. |
| 5. 구간 이동 | 각 자막의 시간 버튼으로 해당 시점 이동·재생. 입력창 클릭은 편집만 수행하며 재생 위치 유지 검증 통과. |
| 6. 자동 따라가기 | 체크박스로 켜기/끄기. 편집 시작·사용자 휠/터치 스크롤 시 중지, 명시적 재개 검증 통과. 페이지 전체가 아닌 자막 목록만 스크롤. |
| 7. CC | 기존 서버 VTT 변환 결과를 한국어 native track으로 연결. 실제 Chrome 파서에서 시간·한국어·특수문자·CC 켜기/끄기 통과. 브라우저 자체 자막 메뉴의 선택도 CC 버튼에 반영. |
| 8. 편집 연결 | 동일 draft에서 300ms 지연 후 CC 갱신. 네 탭 편집·미저장 표시·취소·저장·다운로드 저장본 일치 통과. 영상 소스를 다시 로딩하지 않으므로 재생 위치 유지. |
| 9. 전환·오류 | 영상 전환 시 이전 재생 중지, 요청 취소/버전 확인, track·Blob URL 정리. 미저장 경고 취소/승인, 늦은 응답·빠른 전환·누락 파일·AVI 미지원 안내 검증 통과. 기존 test_video.mp4 실제 재생 및 해시 불변 확인. |
| 10. 통합 검증 | 연속 입력 중 재생 유지·최신 CC만 적용, 6개 크기에서 네 탭·접기/펼치기, 기존 편집/저장/비교/다운로드/MP4 회귀 통과. |

각 단계의 완료 기준을 확인한 후 다음 단계로 진행했습니다. 중간 보고와 결과는 test_runs/video-review-stage3~10-*/ 및 video-review-layout-20261013-133851/에 보존했습니다.

## 최종 검증 결과

- 서버/형식/기존 핵심 기능: unittest 26개 통과. source API, TXT/SRT/VTT/SMI, 저장 충돌/복구, 업로드·순차 처리·진행, 실제 FFmpeg MP4 출력 포함. 실패 상황 시험의 controlled RuntimeError 로그는 예상된 오류이며 해당 테스트는 통과했습니다.
- 영상 검수 Chrome: 9개 그룹 통과. test_runs/video-review-stage10-20261013-135209/report.json 및 화면 이미지.
- 기존 네 형식 Chrome 회귀: 12개 그룹 통과. test_runs/four-formats-20261013-135309/report.json 및 실제 다운로드 결과. 합성 자막과 별도 2초 시험 영상으로 MP4 생성·다운로드 확인.
- 새 Whisper 모델 추론이나 TTS 없음. 기존 실제 영상은 재생·해시 검증에만 사용. 기존 result·모델 캐시·test_whisper.py·과거 시험 결과 보존.
- 재시작한 실제 8000 서버에서도 원본 영상·native VTT 트랙 로딩을 읽기 전용 Chrome으로 확인. 재시작 전 DB 백업과 현재 DB의 논리 내용이 동일함을 확인. 결과: test_runs/video-review-live-20261013-135803/report.json.

## 사용 방법

1. http://127.0.0.1:8000을 Chrome에서 열고 Ctrl+F5.
2. 영상 목록에서 영상을 선택하면 우측 상단에 원본 플레이어가 열립니다. 자막은 생성 완료 후 연결됩니다.
3. 재생하면 해당 자막이 강조됩니다. 자막의 ▶ 시간 버튼을 누르면 해당 구간을 재생합니다.
4. CC 버튼으로 한국어 자막 표시를 켜고 끕니다. ‘현재 자막 따라가기’로 자동 스크롤을 조절합니다.
5. 기존 ‘수정’ 버튼으로 편집합니다. 편집을 시작하면 따라가기가 꺼집니다. 미저장 수정은 CC 미리보기에 반영되며 파일 다운로드는 마지막 저장본 기준입니다.
6. ‘변경 저장’ 또는 ‘취소’하면 CC도 갱신됩니다. ‘영상 접기’는 재생을 멈추고 자막 작업 공간을 넓힙니다.

Chrome이 원본 코덱/컨테이너를 지원하지 않으면 안내를 표시하고 자막 편집·다운로드를 유지합니다. 원본을 자동 변환하지 않습니다. 별도 프록시 영상 변환은 이번 범위에 포함하지 않았습니다.

## 변경 파일

- backend/app/main.py: 원본 GET/HEAD·Range API, 로컬 Blob 미디어에 한정한 CSP 허용.
- frontend/index.html: 플레이어·CC·자동 따라가기·접기 UI 및 리소스 연결.
- frontend/app.js: 기존 렌더/입력 흐름에 검수 모듈 연결, 구간 재생 버튼 추가. 기존 저장·형식 변환·비교·MP4 로직 유지.
- frontend/video-review.js: 원본 재생, 강조/탐색, 따라가기, CC·편집본 연결, 전환/오류/자원 정리.
- frontend/video-review.css: 플레이어·활성 구간·시간 버튼·반응형 배치.
- tests/test_video_review.py, tests/video_review_layout_browser.py, tests/video_review_browser.py: 단계별 및 통합 검증.
- README.md, DEVELOPMENT_STATUS.md 및 본 문서: 사용·검증·재개 정보. 현재 NEXT_STEPS.md는 없어 새로 만들지 않았습니다.

소스 백업: backups/before-video-review-20261013-133822/source.zip. 재시작 전 작업 DB 백업: 같은 폴더의 workspace-before-restart.sqlite3. 진행 중인 추론/렌더링이 없는 것을 확인한 뒤 새 서버로 재시작했습니다.

검증 명령:

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m unittest tests.test_video_review tests.test_four_formats tests.test_webvtt tests.test_app -v
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m tests.video_review_browser --stage 10
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m tests.four_formats_browser
```

권장 커밋 메시지: `feat: add synchronized video and subtitle review with live VTT captions`
