# 방울자막 제품 기준

<!-- impeccable:product-schema 1 -->

## Platform

web — 로컬 Python 서버를 브라우저에서 조작한다.

## Users and purpose

한국수자원공사에서 한국어 영상의 자막을 생성하고 영상별 자막·목차·전체 요약을 검토하는 작업을 지원한다. 세부 사용자 직군은 확정하지 않았다.

## Stack and operating context

공식 소스는 `bangul-subtitle-windows/`다. 기존 HTML·CSS·JavaScript와 FastAPI를 사용하며, 현재 실행 검증의 기준은 Windows다. 이식 목표인 Rocky Linux·Chrome 94·폐쇄망의 실제 운영 검증은 별도다.

## Confirmed capabilities and constraints

- CPU 로컬 추론, Small·Medium·Large 선택, 기본 Large는 Faster Whisper Large-v3 Turbo(`turbo`).
- 영상 등록 → 영상별 자막·목차·제목·전체 요약의 순차 처리 → 검토·편집·다운로드.
- 폴더는 여러 영상을 등록하는 수단이며 결과의 소유 단위는 영상 한 개다.
- 저장본·미저장 수정·갱신 필요 상태, 자막 시간 탐색과 기본 펼친 영상 재생(업로드 직후부터, 2026-11-01)을 유지한다.
- 사용자 영상·자막·사전·DB·가중치를 개발 도구나 Git에 포함하지 않는다.

## Brand commitments

헤더·탭 제목 '방울스튜디오', 방울이 마스코트, 한국어 기능 명칭과 로컬 Pretendard를 유지한다. 기본 라이트는 토스 디자인 시스템(TDS) 팔레트를 따른 차가운 회색 바탕 위 흰 카드와 토스 블루 강조의 작업 공간이며(DESIGN.md 2절), 우측 상단 버튼으로 중립 검정·회색과 분명한 파랑의 다크를 선택한다. 선택은 브라우저 주소별로 저장하고 OS 설정으로 덮어쓰지 않는다. 사용자가 확정한 구성·간격·모서리·폰트·표시 밀도와 실제 파형·투명 주변을 유지한다(진행색은 양 테마 모두 토스 블루 계열). 웹 UI용 청색을 공식 CI 지정색으로 표현하지 않는다. 다크 좌우 패널의 표면·외곽선·그림자는 공용 역할로 맞추고 자막 수정칸은 내용에 따라 자동 높이를 사용한다. 로고 아래 설명은 “AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작” 한 줄이다. 처리 현황은 제목 오른쪽에 경과 시간만 표시하며, 별도 처리 상태 문구와 실패 개수는 두지 않는다(실패는 영상 목록 상태로 확인).

세부 현재 사양과 검증 근거는 [ENGINEERING](docs/ENGINEERING.md), 시각 기준은 [DESIGN](DESIGN.md)을 따른다.
