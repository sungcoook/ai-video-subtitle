# 보안·데이터 무결성 보완 — 2026-10-19

## 목적과 범위

감사에서 재현한 저장 실패 오표시, 생성 시간 검증 누락, 손상 체크포인트 재시도, ZIP 복구 실패와 입력 경로 검증을 최소 수정한다. 운영 SQLite의 스키마 변경·보정·삭제, 기존 자막 재분할, 모델·CSV 수정은 수행하지 않는다. 이번 재현에서 P0 데이터 손상은 확인하지 않았으며, 미검증 위험을 해결로 표시하지 않는다.

## 결함별 원인과 구현

| 항목 | 발생 조건·원인 | 최소 수정·함수 | 검증·남은 한계 |
|---|---|---|---|
| 저장 결과 오표시 / P1 | `Store.save()`가 먼저 커밋하고 별도 `result()` 조회 중 실패하면 저장됐는데 HTTP 500 | `store.py`의 `_result(db, job_id)`로 같은 트랜잭션에서 응답 스냅샷을 구성하고 커밋 후 반환 | 응답 구성 오류 시 revision·내용 롤백, 동시 revision=0 저장은 1건만 성공. 커밋 후 네트워크 단절은 여전히 응답 유실 가능하므로 최신 저장본을 재조회해야 함 |
| 생성 시간 검증 누락 / P1 | 자동 분할 경로에서 영상 끝을 넘는 인식 결과도 완료 처리 | `Store.complete()`가 원시/최종 구간의 유한수·양수 길이·순서·겹침·영상 길이·빈 텍스트 검사 후 저장 | 1ms 부동소수 오차 허용. 잘못된 결과는 시간을 보정하지 않고 저장 거부. 무음의 빈 목록은 허용. 기존 저장본은 변경하지 않음 |
| 실패한 체크포인트 재시도 반복 / P1 | 손상 체크포인트를 유지한 채 retry가 queued로 전환해 같은 오류 반복 | `main.retry()`에서 체크포인트를 검증하고 409로 사용자 확인 요구. `Store.retry(discard_checkpoint=True)`에서 확인된 해당 체크포인트 삭제와 상태 변경을 같은 트랜잭션으로 처리 | `app.js:retryJob()`의 확인 후에만 해당 영상 처음부터 재처리. 중복 요청 409, 보존된 인식 원본이 있으면 차단. 원본 영상·다른 영상은 유지 |
| ZIP 복구 중 스레드 종료 / P1 | 최초 생성 오류 뒤 `_delete_folder()`가 추가 예외를 던지면 Worker 탈출 | `batch_download.py:_cleanup_task()`가 정리 예외를 별도 기록하고 실패 상태를 먼저 확정. `start()`는 중지된 처리기에 503 | 첫 오류+정리 오류 모의 후 스레드 생존과 다음 ZIP 생성 검증. 정리 실패는 `cleanup_error`로 알리고 잔여 파일을 보존. 무한 재시도·강제 삭제 없음 |
| 파일 연결 경로 / P2 | DB 등록 파일이 사후에 심볼릭 링크·junction·hardlink로 교체되면 다른 파일 참조 가능 | `file_safety.regular_media_file()`를 영상 응답, 체크포인트 identity, FFmpeg 렌더 직전에 적용 | 실제 hardlink와 모의 symlink 거부. 과거의 정상 DB 등록 경로는 유지. 검사 후 파일 교체 TOCTOU 및 동일 OS 계정의 악의적 조작까지 격리하는 샌드박스는 아님 |
| 위장 컨테이너 / P2 | 확장자/Content-Type과 별개로 FFmpeg가 다른 형식을 자동 감지할 수 있음 | `main.probe()`는 확장자별 mov/matroska/avi demuxer와 file 프로토콜만 사용하고 실제 컨테이너 계열·영상 스트림·길이 검증 | 위장 HLS 거부, 정상 MP4는 잘못된 Content-Type이어도 허용. 미디어 파서의 모든 취약점을 제거하거나 완전 디코딩 검증하지는 않음 |
| 비정상 Origin / P2 | 잘못된 IPv6 URL이 `urlsplit()` ValueError로 500 반환 | `main.guard()`에서 파싱 실패와 scheme/host/path 불일치 403. 토큰은 UTF-8 바이트로 비교 | 정상 same-origin 유지. Origin 없는 요청도 토큰 필수. 로그인이나 사용자별 권한을 제공하지 않음 |

변경은 자막 인식·분할 기준을 바꾸지 않는다. 생성 시간 검증에 걸리는 기존 시험 중 하나가 2초 영상에 3초 이상의 합성 인식 구간을 넣고 있어 `tests/test_sentence_segmentation.py`의 해당 합성 시간만 영상 범위에 맞췄다.

## 온라인 백업과 복원

`scripts/backup_workspace.py`는 운영 원본을 SQLite URI `mode=ro`로 열고 온라인 `Connection.backup()`을 사용한다. 실행 중 DB의 WAL을 무시한 단순 파일 복사 대신 SQLite의 일관된 스냅샷을 만든다. 목적지는 배타 생성(`xb`)하여 기존 파일·백업을 덮어쓰지 않는다. 연결은 명시적으로 닫으며 실패 복사본은 조사용으로 보존한다. 검증 실패한 복사본은 정상 백업으로 사용하지 않는다.

```powershell
python -B -X utf8 scripts/backup_workspace.py data/workspace.sqlite3 backups/manual-YYYYMMDD-HHMMSS.sqlite3
python -B -X utf8 scripts/backup_workspace.py backups/manual-YYYYMMDD-HHMMSS.sqlite3 test_runs/restore-YYYYMMDD-HHMMSS.sqlite3
```

각 목적지는 존재하지 않는 새 이름이어야 한다. 두 번째 명령도 복원 **시험용 별도 파일**만 만들며 운영 DB를 교체하지 않는다. 실제 장애 복구의 운영 DB 교체·재기동은 별도 절차가 필요하다.

실제 운영 DB의 읽기 전용 백업과 격리 복원본에서 각각 `integrity_check=['ok']`, `foreign_key_check` 오류 0, job revision과 revisions 최대값 불일치 0, 기본 start/end 오류 0이었다. 합성 수정본은 복원 후 revision·저장 텍스트·인식 원본이 모두 일치하는지 별도로 검사한다. 전체 업무 규칙·모든 JSON·파일 존재·체크포인트 오디오의 완전성을 이 네 수치만으로 보장하지 않는다.

이 도구는 **DB만** 백업한다. 업로드 영상, 체크포인트 오디오, 출력물, 모델 메타데이터, 사용자 사전은 별도로 함께 보존해야 완전한 작업 복원이 가능하다. 백업 파일은 사내 자막 내용을 포함하므로 Git에 넣지 않고 접근 통제·보존 정책을 적용한다.

추가 업무 규칙 검사에서는 백업·복원본 모두 **영상 길이 초과 구간 1개**, 빈 원본 텍스트 0개, 인접 시간 겹침 0개가 확인됐다. 두 복사본의 전체 SQL 논리 덤프 SHA-256이 같아 복원 내용도 일치했다. 이 기존 시간 초과 구간은 자동 보정하거나 운영 DB에서 변경하지 않았다. `inspect_database()`는 이러한 기존 업무 규칙 이상을 `business_warnings`로 별도 반환하며, SQLite 물리 무결성 통과와 구분한다. 관련 영상 대조 후 별도 승인하에 수정 여부를 판단한다.

## 접근 범위·명령·로그·공급망

- 현재 기본 Host 허용값은 localhost/127.0.0.1/[::1]/testserver이며 실제 기존 서버는 loopback에서 실행 중이다. 로그인·사용자별 파일 권한은 없다. 같은 허용 서버에 접속한 사용자는 공통 작업을 조회할 수 있고 `/api/config`의 작업 토큰도 공유한다. **사내망 다중 사용자 공개 전 인증·권한 경계 설계가 필요하다.** Host/CSRF 토큰/CSP는 인증 대체물이 아니다.
- 기존 UploadGuard의 요청 총량·multipart 임시 공간·최종 공간 제한과 파일별 제한은 유지한다. 여유 공간 검사는 동시 외부 쓰기와 파서의 모든 CPU/메모리 소모를 예약하거나 제한하는 기능은 아니다. 일반 JSON 본문 상한은 잔여 검토 항목이다.
- 기존 SQL 바인딩, 허용된 update 필드 목록, DOM의 `textContent`, argv 배열·`shell=False` 외부 실행, UUID별 출력, 원본 보호 트리거, stopped 상태 재검증 및 초기화 저널은 유지한다. 이번 수정에서 보호 트리거를 해제하지 않는다.
- 작업 실패 로그는 예외 유형 위주이며 API 일반 오류는 내부 경로 대신 공통 안내를 반환한다. 실제 사용자 영상·자막·토큰·DB·감사 원문은 커밋 대상에서 제외한다. 저장소 전체 이력의 비밀정보 부재를 인증한 것은 아니다.
- 설치 버전은 직접 확인했으며 대량 업그레이드는 하지 않았다. OSV querybatch 온라인 조회는 URLError로 실패하여 **전체 의존성 취약점 검증은 BLOCKED**다. 참고로 [python-multipart CVE-2024-24762 공식 권고](https://github.com/advisories/GHSA-2jv5-9r88-3w3p)는 0.0.7에서 수정됐으며 설치 버전 0.0.32에 이 과거 취약점이 그대로 적용된다고 주장하지 않는다. 다른 최신 CVE와 전이 의존성은 추가 SCA 필요.

## 테스트와 제한

`tests/test_security_integrity.py`는 별도 TemporaryDirectory·DB에서 저장 스냅샷/롤백·revision 경쟁·외부 ID 거부·시간 범위·체크포인트 확인·ZIP 2차 실패·경로 링크·위장 미디어·Origin·온라인 백업/복원을 검증한다. 긴 Whisper 추론과 운영 DB 쓰기는 수행하지 않는다.

실행 기록과 최종 개수는 README의 이번 검증 결과를 참고한다. Windows 최신 Chrome의 격리 브라우저 테스트와 실제 Chrome 94·Rocky Linux·Podman 검증을 구분한다. 물리 디스크 고갈, 강제 전원 종료, 악성 미디어 퍼징, 실제 다중 사용자 인증, 8GB 장시간 추론은 미검증이다.
