# 방울자막 — Windows

## 목차·전체 요약 (2026-10-25)

목차 경계는 **Harrier OSS v1 270M + Python**, 제목은 **Qwen3.5-0.8B Q8_0**, 전체 요약은 사용자가 선택한 **Qwen3.5-4B Q4_K_M의 초기 직접 종합 방식**이 담당합니다. 영상마다 자막 추론 → 목차 → 제목 → 전체 요약을 마친 뒤 다음 영상을 처리하고, 요약까지 준비된 영상만 완료로 집계합니다.

전체 요약은 모든 목차의 제목과 실제 자막 전체를 입력해 **3~10문장의 한국어 한 문단**으로 작성합니다. 문맥 초과 영상만 모든 원문 조각을 읽는 내부 압축을 거칩니다. 제목 모델과 요약 모델은 동시에 상주시키지 않습니다. 기존 자동 준비가 두 모델을 확인하며 최초 준비에 캐시 포함 약8GB의 디스크 여유가 필요합니다.

검토 상단 전체 요약의 기본 접힘·실패/재시도·취소·갱신 표시와 기존 목차 JSON(v4/chapters_only)·km101·TXT/VTT/ZIP·과거 결과 읽기를 유지합니다. 전체 요약 API/저장은 schema_version=1이며 목차별 요약과 새 요약 파일 다운로드는 추가하지 않습니다. 저장 자막·목차·설정이 달라진 결과는 현재 결과로 표시하지 않습니다.

실제 실패 입력3목차/246자막에서 선택한 초기 실험과 동일한7문장을 한 번의 요청·약95.8초로 생성했습니다. 모델 peak약4.49GiB, Python+모델 표본 합산 peak약5.01GiB를 관측했습니다. 이는 앱 전체 최대 RAM이나 통제된 속도 비교가 아닙니다. 생성문의 과도한 일반화·근거 없는 효과 가능성은 남아 원문 대조가 필요하며, Rocky Linux와 다양한 실영상의 독립 사람 평가는 미완료입니다.

4B 도입 당시 Windows 전체 검사240개 중239 통과·FFmpeg1 건너뜀, Chrome67·Node4 통과. 실제 Harrier·제목0.8B·요약4B를 사용한 두 영상의 순차 완료와 기존 JSON/TXT 다운로드를 확인했습니다(STT는 고정 자막으로 대체한 검사).

일반 부정 표현을 금지 지침으로 오인하던 전체 요약 검사는 v6에서 분리했습니다. 추가 공개 강의의 요약을 실제 앱에서3문장·198.437초로 재생성했고 원본 자막·목차·기존 실패 기록을 보존했습니다. 최종 전체 검사는248개 중247 통과·FFmpeg1 건너뜀이며, [원인·판정 근거·미채택 실험·남은 한계](docs/SUMMARY_CONDITION_FIX_20261025.md)를 기록했습니다.

현재 사양·설계 판단·회귀 검사·실측과 남은 한계는 [ENGINEERING](docs/ENGINEERING.md)과 [4B 통합 설계·검증](docs/QWEN4B_SUMMARY_INTEGRATION_20261025.md)에 기록합니다. 코드 변경은 서버 재시작 후 적용됩니다.

이 저장소의 공식 프로젝트는 [`bangul-subtitle-windows/`](bangul-subtitle-windows/)입니다. Windows용 최신 실행·개발 소스, 테스트, 설치 명세와 정적 리소스를 이 경로에 모았습니다.

Windows에서 저장소 루트의 **`방울자막 실행.bat`**을 실행하면 필요한 Python 환경을 준비하고 방울자막을 엽니다. 설치·모델 준비와 기능 안내는 [Windows 실행 안내](bangul-subtitle-windows/README_WINDOWS.md)와 [배포 안내](bangul-subtitle-windows/README_DEPLOYMENT.md)를 확인하세요.

방울자막은 Faster Whisper Large-v3 Turbo로 음성을 인식하고, 자막 검토·편집·다운로드와 영상별 목차 분할·제목 생성을 제공합니다. 브라우저 UI는 정적 HTML/CSS/JavaScript이며 별도 프런트엔드 빌드가 없습니다.

GitHub에는 모델 가중치, Python 가상환경, SQLite 실행 데이터베이스, 영상·음성 파일, 사전의 운영본을 포함하지 않습니다. 새 PC에서는 앱 안내에 따라 Python 환경과 모델을 별도로 준비해야 합니다.

현재 기능 사양과 실제 검증 범위는 [설계·검증 문서](docs/ENGINEERING.md), 유효한 후속 계획은 [NEXTSTEP.md](NEXTSTEP.md)와 [요약 구현 계획](AI_SUMMARY_IMPLEMENTATION_PLAN.md)에 기록합니다.

## 개발 검사

공식 앱 폴더에서 `requirements-test.txt`의 의존성을 준비하고 `python -B -m unittest discover -s tests -p "test_*.py" -v`를 실행합니다. 브라우저 검사와 현재 결과·한계는 [검증 안내](TEST_VALIDATION.md)를 따릅니다.

JavaScript의 순수 상태 계산 회귀는 공식 앱 폴더에서 `node --test tests/test_frontend_values.cjs`로 실행합니다. Node.js는 이 개발 검사에 사용하며 앱 실행에는 필요하지 않습니다.
