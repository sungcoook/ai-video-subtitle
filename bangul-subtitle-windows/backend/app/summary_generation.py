"""
summary_generation.py - 목차별 제목·구간 요약 목록을 한 번에 넣어 영상 전체 요약과 키워드(태그)를 만든다(reference Summarizer cascade).

전체 흐름에서의 위치:
  summary_service.Summaries.execute → generate(source, model, check, chapters=…, phase=…, progress=…)
  → 결과 dict(summary·tags·diagnostics)는 summary_runs.result 에 저장되고, 검토 화면 "전체 요약"과
    km101 JSON 의 summary_all_text / tag_all_text 가 된다.

방식 (reference llm/summarizer.py 의 cascade 모드, 사용자 확정 2026-11-01):
  입력은 "i. [HH:MM:SS ~ HH:MM:SS] 제목\\n   구간 요약" 목록과 영상 길이뿐이다(전문 전체를 넣는 direct 모드는
  Qwen 문맥 8,192 를 넘으므로 쓰지 않는다). 모델 요청은 1회이며 응답은 JSON 스키마로 제한한다.
  summary 는 3~4문장·300자 이내 한 문단(넘으면 SUMMARY_CHARS 안의 문장까지만 남긴다), tags 는 5~10개 명사·키워드 목록이다. 영어 요약·영어 태그는 만들지 않는다.
  응답은 전송 형식(키·비지 않은 문자열·목록)만 검사한다. 내용 정규식으로 요약을 거부하지 않는다.
  목차가 많아(4시간 이상 영상 등) 한 번에 들어가지 않을 때만 2단계로 한다: 시간 순서 묶음마다 같은 INSTRUCTION 으로
  부분 요약 → MERGE_INSTRUCTION 으로 합친다. 구간 요약을 잘라 넣지 않으려고(품질 유지) 호출을 나눈다.
  한 번에 들어가는 영상은 1회 호출이다.

  결과 단위는 영상 한 개다. 폴더(묶음) 전체를 합친 요약은 만들지 않는다.

핵심 원칙:
  1. 요약은 목차의 제목·구간 요약에서만 만든다. 자막 원문은 모델에 넣지 않는다(고정 입력은 검증과 해시에만 쓴다).
     그래서 구간 요약이 틀리면 전체 요약도 틀린다. 내용 검증기는 없다(diagnostics.content_validation='disabled').
  2. 모델 답은 문체 보정(summary_style.tidy)과 문장 단위 자르기(clip_sentences)만 거친다. 부분 요약은 보정하지 않는다.
  3. 품질 상태: 사람 품질 평가를 하지 않았다(ENGINEERING 7.2). '300자 이내' 지시로 실제 모델이 내는 길이도 재지 않았다.

주요 공개 함수:
    generate(source, model, check, ...) - 요약·태그·진단 dict
    fingerprint(model)                  - 설정 지문(저장 요약이 지금 설정으로 만든 것인지 가른다)
    validate_output(value)              - 모델 응답의 형식 검사
    cascade(chapters, first)            - 프롬프트에 넣는 목차 목록 글

주의:
  - fingerprint 는 PIPELINE·모델 지문·SAMPLING·시스템 프롬프트·INSTRUCTION·SCHEMA·SUMMARY_CHARS 를 해시한다.
    바꾸면 저장된 모든 요약이 "갱신 필요"가 된다. MERGE_INSTRUCTION 과 summary_style 의 규칙은 해시에 들지 않는다
    (그쪽을 바꿀 때는 PIPELINE 번호를 올려야 낡음이 표시된다).
  - 목차별 구간 요약이 비어 있으면(대체 제목만 있는 구간) 제목만 넣는다.
  - PIPELINE 문자열의 v 번호와 ENGINEERING 7.2 제목의 "v8"은 다르다. 지금 값은 아래 PIPELINE 상수가 기준이다.

의존:
    analysis_model      - SUMMARY_SAMPLING(요청과 같은 값), SUMMARY_SYSTEM_PROMPT (지문에 포함)
    analysis_schema     - snapshot_hash, validate_source
    analysis_validation - fail (오류 코드가 붙은 409 DomainError)
    summary_context     - prepare_chapters, chapter_digest
    summary_style       - tidy, clip_sentences, SENTENCE_END
    json_text           - compact_json (지문)
    이 파일을 쓰는 모듈: summary_service(실행), workflow_status·analysis_overview(fingerprint),
                         tests/run_summary_cpu.py·run_summary_quality.py(측정 스크립트)
"""
import hashlib   # 설정 지문(SHA256)
import time      # 진단의 total_seconds

# 요약 요청에 실제로 쓰는 샘플링·시스템 프롬프트. 요청은 model.generate_summary 가 같은 값으로 보내고,
# 여기서는 지문에 넣어 값이 바뀌면 저장 요약이 낡은 것으로 표시되게 한다.
from .analysis_model import SUMMARY_SAMPLING as SAMPLING, SUMMARY_SYSTEM_PROMPT
# validate_source: 고정 입력(자막 스냅숏)을 검증해 객체로 읽는다, snapshot_hash: 그 입력의 해시(체크포인트 대조)
from .analysis_schema import snapshot_hash, validate_source
from .analysis_validation import fail   # 오류 코드가 붙은 409 DomainError 를 던진다
from .json_text import compact_json     # 순서 고정 JSON(지문 계산)
# prepare_chapters: 저장 목차를 자막과 대조해 검증, chapter_digest: 목차 해시(결과의 chapter_hash)
from .summary_context import prepare_chapters, chapter_digest
# tidy: 해라체·첫머리 지칭어 보정, clip_sentences: 문장 단위 길이 자르기, SENTENCE_END: 문장 수 세기
from .summary_style import SENTENCE_END, clip_sentences, tidy

# ---------------------------------------------------------------------------
# 프롬프트·스키마·한도 상수
# PIPELINE·INSTRUCTION·SCHEMA·SUMMARY_CHARS 는 지문에 들어간다(한 글자라도 바꾸면 모든 저장 요약이 낡은 것으로
# 표시된다). MERGE_INSTRUCTION 은 fingerprint 에 들어가지 않는다.
# ---------------------------------------------------------------------------

# 파이프라인 이름. 결과 JSON·상태 응답의 pipeline 값이고 지문의 첫 항목이다.
# 프롬프트 밖의 처리(문체 보정 등)를 바꿀 때 이 번호를 올려 저장 요약을 낡게 만든다.
PIPELINE = 'qwen35-4b-reference-cascade-v11'   # v9: 요약 문체 보정(summary_style.tidy, 2026-11-13), v10: 강사 주어 제거, v11: 300자 목표·문장 단위 자르기
# 1회 호출(그리고 2단계의 묶음별 부분 요약)에 쓰는 사용자 프롬프트.
#   {cascade}  - cascade() 가 만든 목차 목록. 예: "1. [00:00:00 ~ 00:05:12] 안전 장비\n   보호구 착용 순서를 설명한다."
#   {duration} - 영상 전체 길이 'HH:MM:SS'(묶음별 호출에서도 묶음 길이가 아니라 영상 전체 길이다)
# 문체 규칙(해라체 등)은 여기에 넣지 않고 답을 받은 뒤 summary_style.tidy 로 맞춘다(이유는 summary_style 머리 참고).
INSTRUCTION = (
    '당신은 강의·발표·회의 콘텐츠 요약 전문가입니다. 구간별 분석 결과(제목 + 요약)를 바탕으로 전체 내용을 요약하고 '
    '태그를 추출해 JSON 으로만 응답하세요.\n'
    '규칙: summary 는 3~4문장, 300자 이내의 자연스러운 한 문단이며, 구간 목차의 흐름을 따라 내용을 직접 서술합니다'
    '("영상은 ~한다" 같은 제3자 묘사 금지). 단순 나열이 아니라 전체 흐름의 핵심 맥락을 하나의 일관된 문단으로 씁니다. '
    '자료 밖의 사실을 더하지 않습니다. tags 는 영상 주제를 가장 잘 나타내는 명사·키워드 5~10개입니다.\n\n'
    '[구간별 분석 결과 (제목 + 요약)]\n{cascade}\n\n전체 영상 길이: {duration}')
# 목차가 많아 INSTRUCTION 한 번에 들어가지 않을 때만 쓴다: 목차를 시간 순서 묶음으로 나눠 INSTRUCTION 으로
# 부분 요약을 받고, 이 프롬프트로 합친다. 구간 요약을 잘라 넣지 않으려고(품질 유지) 호출을 나눈다.
#   {parts}    - "i. [묶음 시작 ~ 묶음 끝] 부분 요약" 줄 목록(시간 순서)
#   {tags}     - 부분 태그를 나온 순서대로 중복 없이 ', ' 로 이은 글. 하나도 없으면 '(없음)'
#   {duration} - 영상 전체 길이 'HH:MM:SS'
MERGE_INSTRUCTION = (
    '당신은 강의·발표·회의 콘텐츠 요약 전문가입니다. 영상이 길어 목차를 시간 순서대로 몇 부분으로 나눠 요약했습니다. '
    '부분 요약을 합쳐 영상 전체의 요약과 태그를 JSON 으로만 응답하세요.\n'
    '규칙: summary 는 3~4문장, 300자 이내의 자연스러운 한 문단이며, 부분들의 흐름을 따라 내용을 직접 서술합니다'
    '("영상은 ~한다" 같은 제3자 묘사 금지). 단순 나열이 아니라 전체 흐름의 핵심 맥락을 하나의 일관된 문단으로 씁니다. '
    '자료 밖의 사실을 더하지 않습니다. tags 는 영상 주제를 가장 잘 나타내는 명사·키워드 5~10개이며, '
    '부분 태그 후보 가운데 영상 전체를 대표하는 것을 고릅니다.\n\n'
    '[부분 요약 (시간 순서)]\n{parts}\n\n[부분 태그 후보]\n{tags}\n\n전체 영상 길이: {duration}')
# 응답 JSON 스키마(llama-server 의 문법 제약 디코딩에 넘긴다). {"summary": "…", "tags": ["…", …]} 만 허용한다.
# tags 는 1~10개까지 받는다(지시는 5~10개지만 5개 미만이라고 거부하지 않는다). summary 에 글자 상한(maxLength)은
# 두지 않는다: 길이는 받은 뒤 SUMMARY_CHARS 로 문장 단위로 줄인다.
SCHEMA = dict(type='object', properties=dict(
    summary=dict(type='string', minLength=1),
    tags=dict(type='array', minItems=1, maxItems=10, items=dict(type='string', minLength=1))),
    required=['summary', 'tags'], additionalProperties=False)
# 전체 요약 글자 상한. 넘으면 문장 단위로 줄인다(summary_style.clip_sentences). 4B 모델은 글자 수 지시를 자주 넘긴다:
# 이 PC 의 CPU 결과 31건 중 26건이 350자를 넘었고(최대 1,075자, 지시는 200~500자) GPU 실행은 890자였다(2026-11-17 사용자 보고).
# 지시(300자)를 조금 넘는 마지막 문장은 남기도록 여유를 둔다.
SUMMARY_CHARS = 350


def fingerprint(model):
    """요약 설정 지문. summary_runs.config_fingerprint 에 저장되어 같은 설정인지 가른다.

    호출: summary_service(요청 등록·상태·실행 전 확인), workflow_status·analysis_overview(저장 요약이 현재 설정인지),
          generate(체크포인트 확인·저장)
    입력: model - fingerprint 속성(모델 파일·실행 설정 지문)을 가진 텍스트 모델
    출력: SHA-256 16진 문자열(64자). 항목 순서가 고정된 compact JSON 을 해시한다.
    주의: MERGE_INSTRUCTION 은 들어 있지 않다.
    """
    return hashlib.sha256(compact_json([PIPELINE, model.fingerprint, SAMPLING, SUMMARY_SYSTEM_PROMPT,
                                        INSTRUCTION, SCHEMA, SUMMARY_CHARS]).encode()).hexdigest()


def sentence_count(text):
    """문장 수(진단용 측정치일 뿐 합격 기준이 아니다).

    문장 끝 부호(. ! ? 와 전각 꼴) 뒤가 공백이나 글 끝인 곳을 센다. "3.5" 의 소수점은 세지 않는다.
    마침표 없이 끝난 마지막 문장은 세지 않는다. 결과는 diagnostics.sentence_count 로 나간다.
    """
    return len(SENTENCE_END.findall(text))


def hhmmss(ms):
    """정수 ms → 'HH:MM:SS'(초 미만은 버린다). 예: 3_725_900 → '01:02:05'. 프롬프트의 구간 시각·영상 길이에 쓴다."""
    t = ms // 1000
    return f'{t // 3600:02}:{(t % 3600) // 60:02}:{t % 60:02}'


def cascade(chapters, first=1):
    """'i. [시작 ~ 끝] 제목' + 다음 줄에 구간 요약(있으면) 목록. first 는 첫 번호(묶음으로 나눌 때 전체 번호를 잇는다).

    입력: chapters - prepare_chapters 결과(title, summary, start_ms, end_ms 는 정수 ms)
    출력: 줄바꿈으로 이은 글. 구간 요약은 공백 3칸 들여 쓴 다음 줄에 온다. 소제목(subtitle)은 넣지 않는다.
    예: "3. [00:10:00 ~ 00:15:30] 비상 정지\n   비상 정지 버튼의 위치와 누르는 순서를 설명한다."
    """
    lines = []
    for index, chapter in enumerate(chapters, first):
        line = f"{index}. [{hhmmss(chapter['start_ms'])} ~ {hhmmss(chapter['end_ms'])}] {chapter['title']}"
        lines.append(line + ('\n   ' + chapter['summary'] if chapter.get('summary') else ''))
    return '\n'.join(lines)


def validate_output(value):
    """전송 형식만 검사한다: 키가 정확히 summary·tags, summary 는 비지 않은 문자열, tags 는 문자열 목록. 어휘·문체는 채점하지 않는다.

    입력: value - 모델 응답을 JSON 으로 읽은 값
    출력: (앞뒤 공백을 뗀 summary, 공백을 떼고 빈 것·중복을 뺀 tags 목록(나온 순서 유지))
    실패: 구조가 다르면 OUTPUT_INVALID, 요약이 공백뿐이면 OUTPUT_EMPTY (둘 다 409 DomainError).
    주의: 태그가 모두 공백이라 빈 목록이 돼도 실패가 아니다. 태그 개수(5~10개 지시)도 여기서 보지 않는다.
          스키마 제약 디코딩이 있어도 테스트 대역 모델은 아무 값이나 돌려줄 수 있어 이 검사를 둔다.
    """
    if (not isinstance(value, dict) or set(value) != {'summary', 'tags'} or not isinstance(value['summary'], str)
            or not isinstance(value['tags'], list) or not all(isinstance(tag, str) for tag in value['tags'])):
        fail('OUTPUT_INVALID', '전체 요약의 응답 구조를 확인하지 못했습니다.',
             details=dict(expected_keys=['summary', 'tags'], returned_type=type(value).__name__))
    summary = value['summary'].strip()
    if not summary:
        fail('OUTPUT_EMPTY', '모델이 비어 있는 요약을 반환했습니다.')
    tags = list(dict.fromkeys(tag.strip() for tag in value['tags'] if tag.strip()))
    return summary, tags


def generate(source, model, check, *, checkpoint=None, save=None, phase=None,
             chapters=None, progress=None):
    """영상 하나의 전체 요약과 태그를 만든다.

    호출: summary_service.Summaries.execute (Worker 스레드), 측정 스크립트
    입력: source   - 고정 입력(자막), model - LlamaTextModel(또는 같은 메서드를 가진 대역)
          check    - 취소 확인, chapters - 저장 목차(제목·구간 요약 포함; 없으면 "영상 전체" 한 목차)
          phase(stage)/progress(dict) - 화면 진행 표시, checkpoint/save - 입력 해시(설정 지문·자막·목차) 확인·저장. 부분 결과는 담지 않는다
    출력: {'summary': 문단, 'tags': [키워드…], 'diagnostics': {...}}
    실패: 문맥 초과 SUMMARY_INPUT_TOO_LONG, 형식 OUTPUT_INVALID/OUTPUT_EMPTY, 모델 오류는 그대로.
          목차가 없거나 자막과 어긋나면 SUMMARY_CHAPTERS_REQUIRED, 체크포인트의 해시가 다르면 CHECKPOINT_INCOMPATIBLE.
          check() 가 끊김을 알리면 InterruptedError 가 그대로 올라간다.
    진단(diagnostics): mode('reference_cascade' | 'reference_cascade_two_stage'), chapter_hash, chapter_count,
          sentence_count, tag_count, source_cues(자막 줄 수), generation_calls(1 또는 묶음 수 + 1), group_count,
          prompt_tokens(1회 호출 프롬프트의 토큰 수. 2단계여도 이 값이다), content_validation='disabled',
          total_seconds(모델 로딩 포함 벽시계 초)
    주의: 모델 메서드는 있으면 요약 전용(summary_prompt_tokens·generate_summary: 요약 시스템 프롬프트·샘플링)을 쓰고,
          없는 대역 모델이면 prompt_tokens·generate 를, 그것도 없으면 token_count(글) + 256 을 길이로 쓴다.
          재시도는 없다. 형식이 틀린 응답 한 번이면 실패다.
    """
    began = time.perf_counter()
    # 1) 입력 검증과 목차 해시. 체크포인트는 "같은 입력으로 시작했던 실행"인지 확인하는 용도뿐이다
    #    (요청이 사실상 한 번이라 이어 쓸 부분 결과가 없다). 해시가 다르면 조용히 새로 만들지 않고 실패한다.
    source = validate_source(source, require_text=True)
    chapters = prepare_chapters(source, chapters)
    binding = chapter_digest(chapters)
    if checkpoint and (checkpoint.get('fingerprint') != fingerprint(model)
                       or checkpoint.get('snapshot_hash') != snapshot_hash(source)
                       or checkpoint.get('chapter_hash') != binding):
        fail('CHECKPOINT_INCOMPATIBLE', '전체 요약의 저장 자막·목차·설정이 변경됐습니다.')

    def notify(stage, **details):
        """단계가 바뀔 때마다 부른다: 먼저 끊김을 확인하고, 화면 단계(phase)와 진행 위치(progress)를 알린다.

        stage 는 'loading' | 'summary'. details 는 2단계일 때의 part(1부터)·part_count 다.
        """
        check()
        if phase:
            phase(stage)
        if progress:
            progress(dict(stage=stage, chapter_count=len(chapters), **details))

    # 2) 모델 준비와 문맥 한도 계산
    notify('loading')
    model.start(check)
    duration = hhmmss(source.media.duration_ms)
    prompt = INSTRUCTION.format(cascade=cascade(chapters), duration=duration)
    spec = model.spec
    # 토큰 수를 재는 함수: 요약 시스템 프롬프트 기준(summary_prompt_tokens) → 일반 prompt_tokens → 없으면 None
    count = getattr(model, 'summary_prompt_tokens', None) or getattr(model, 'prompt_tokens', None)
    # cap: 프롬프트(시스템 프롬프트·채팅 템플릿 포함)에 쓸 수 있는 토큰 수 = 문맥 창 - 출력 예약 - 안전 여유
    cap = spec.context_tokens - spec.max_output_tokens - spec.safety_tokens

    def measure(text):
        """프롬프트 글의 토큰 수. 프롬프트 길이를 재는 메서드가 없는 대역 모델은 token_count 에 256 을 더한다."""
        return count(text) if count else model.token_count(text) + 256

    def too_long(tokens):
        """SUMMARY_INPUT_TOO_LONG 으로 실패한다. tokens 는 진단에 남길 토큰 수(1회 호출 프롬프트 기준)."""
        fail('SUMMARY_INPUT_TOO_LONG', '전체 요약의 입력을 문맥 한도에 맞추지 못했습니다.',
             details=dict(chapter_count=len(chapters), prompt_tokens=tokens))

    # 생성 함수: 요약 전용(generate_summary)이 있으면 그것, 없으면 일반 generate(prompt, schema, check)
    ask = getattr(model, 'generate_summary', model.generate)
    tokens = measure(prompt)
    groups = [chapters]
    # 3) 한 번에 들어가면 1회 호출로 끝낸다.
    if tokens <= cap:
        notify('summary')
        summary, tags = validate_output(ask(prompt, SCHEMA, check))
    else:
        # ── 넘치면 2단계: 시간 순서 묶음마다 부분 요약 → 부분 요약들을 합친 최종 요약(구간 요약은 자르지 않는다) ──
        # 3-1) 묶음 나누기(탐욕): 앞에서부터 목차를 하나씩 더해 보며 한도에 드는 만큼을 한 묶음으로 한다.
        #      chapters[first:last] 가 한 묶음이고, 번호는 영상 전체 번호(first + 1 부터)를 잇는다.
        #      목차를 하나 더할 때마다 그 묶음 프롬프트의 토큰 수를 다시 잰다.
        groups, first = [], 0
        while first < len(chapters):
            last = first + 1
            if measure(INSTRUCTION.format(cascade=cascade(chapters[first:last], first + 1), duration=duration)) > cap:
                too_long(tokens)   # 목차 하나도 들어가지 않는다(대상 밖)
            while last < len(chapters) and measure(INSTRUCTION.format(
                    cascade=cascade(chapters[first:last + 1], first + 1), duration=duration)) <= cap:
                last += 1
            groups.append(chapters[first:last])
            first = last
        # 3-2) 묶음별 부분 요약. partials 의 원소는 (묶음 목차들, 부분 요약 글, 부분 태그 목록)이다.
        #      offset 은 그 묶음 첫 목차의 영상 전체 번호(1부터)다. 부분 요약에는 문체 보정을 하지 않는다.
        partials, offset = [], 1
        for index, group in enumerate(groups, 1):
            notify('summary', part=index, part_count=len(groups))
            partials.append((group, *validate_output(ask(INSTRUCTION.format(cascade=cascade(group, offset),
                                                                            duration=duration), SCHEMA, check))))
            offset += len(group)
        # 3-3) 병합: 부분 요약을 "i. [묶음 첫 목차 시작 ~ 묶음 끝 목차 끝] 글" 줄로, 부분 태그를 나온 순서대로
        #      중복 없이 모아 MERGE_INSTRUCTION 에 넣는다. 병합 프롬프트도 한도를 넘으면 실패한다.
        #      병합 단계의 진행 표시는 part = 묶음 수 + 1, part_count = 묶음 수로 나간다.
        parts = '\n'.join(f"{i}. [{hhmmss(group[0]['start_ms'])} ~ {hhmmss(group[-1]['end_ms'])}] {text}"
                          for i, (group, text, _) in enumerate(partials, 1))
        candidates = ', '.join(dict.fromkeys(tag for _, _, part_tags in partials for tag in part_tags))
        merge = MERGE_INSTRUCTION.format(parts=parts, tags=candidates or '(없음)', duration=duration)
        if measure(merge) > cap:
            too_long(tokens)
        notify('summary', part=len(groups) + 1, part_count=len(groups))
        summary, tags = validate_output(ask(merge, SCHEMA, check))
    # 4) 후처리와 체크포인트. 최종 요약만 문체를 맞추고 SUMMARY_CHARS 를 넘으면 그 안에 드는 앞 문장까지만 남긴다
    #    (첫 문장이 이미 더 길면 그 문장은 남는다). 태그는 손대지 않는다.
    #    save 로 넘기는 것은 입력 해시 셋뿐이다. 요약 글은 반환값으로만 나가고 호출자가 result 에 저장한다.
    summary = clip_sentences(tidy(summary), SUMMARY_CHARS)   # 해라체 통일·'본 영상은' 시작 제거, 길면 문장 단위로 줄임
    check()
    if save:
        save(dict(fingerprint=fingerprint(model), snapshot_hash=snapshot_hash(source), chapter_hash=binding))
    return dict(summary=summary, tags=tags,
                diagnostics=dict(mode='reference_cascade' if len(groups) == 1 else 'reference_cascade_two_stage',
                                 chapter_hash=binding, chapter_count=len(chapters),
                                 sentence_count=sentence_count(summary), tag_count=len(tags),
                                 source_cues=len(source.segments),
                                 generation_calls=1 if len(groups) == 1 else len(groups) + 1,
                                 group_count=len(groups), prompt_tokens=tokens,
                                 content_validation='disabled', total_seconds=time.perf_counter() - began))
