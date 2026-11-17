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

주의:
  - fingerprint 는 PIPELINE·모델 지문·SAMPLING·프롬프트·스키마를 해시한다. 바꾸면 저장된 모든 요약이 "갱신 필요"가 된다.
  - 목차별 구간 요약이 비어 있으면(대체 제목만 있는 구간) 제목만 넣는다.

의존:
    analysis_model      - SUMMARY_SYSTEM_PROMPT (지문에 포함)
    analysis_schema     - snapshot_hash, validate_source
    summary_context     - prepare_chapters, chapter_digest
    json_text           - compact_json (지문)
"""
import hashlib
import time

from .analysis_model import SUMMARY_SYSTEM_PROMPT
from .analysis_schema import snapshot_hash, validate_source
from .analysis_validation import fail
from .json_text import compact_json
from .summary_context import prepare_chapters, chapter_digest
from .summary_style import SENTENCE_END, clip_sentences, tidy

# ---------------------------------------------------------------------------
# 지문에 들어가는 고정 문자열 (한 글자라도 바꾸면 모든 저장 요약이 낡은 것으로 표시된다)
# ---------------------------------------------------------------------------

PIPELINE = 'qwen35-4b-reference-cascade-v11'   # v9: 요약 문체 보정(summary_style.tidy, 2026-11-13), v10: 강사 주어 제거, v11: 300자 목표·문장 단위 자르기
SAMPLING = dict(temperature=.2, top_p=.8, presence_penalty=.2)
INSTRUCTION = (
    '당신은 강의·발표·회의 콘텐츠 요약 전문가입니다. 구간별 분석 결과(제목 + 요약)를 바탕으로 전체 내용을 요약하고 '
    '태그를 추출해 JSON 으로만 응답하세요.\n'
    '규칙: summary 는 3~4문장, 300자 이내의 자연스러운 한 문단이며, 구간 목차의 흐름을 따라 내용을 직접 서술합니다'
    '("영상은 ~한다" 같은 제3자 묘사 금지). 단순 나열이 아니라 전체 흐름의 핵심 맥락을 하나의 일관된 문단으로 씁니다. '
    '자료 밖의 사실을 더하지 않습니다. tags 는 영상 주제를 가장 잘 나타내는 명사·키워드 5~10개입니다.\n\n'
    '[구간별 분석 결과 (제목 + 요약)]\n{cascade}\n\n전체 영상 길이: {duration}')
# 목차가 많아 INSTRUCTION 한 번에 들어가지 않을 때만 쓴다: 목차를 시간 순서 묶음으로 나눠 INSTRUCTION 으로
# 부분 요약을 받고, 이 프롬프트로 합친다. 구간 요약을 잘라 넣지 않으려고(품질 유지) 호출을 나눈다.
MERGE_INSTRUCTION = (
    '당신은 강의·발표·회의 콘텐츠 요약 전문가입니다. 영상이 길어 목차를 시간 순서대로 몇 부분으로 나눠 요약했습니다. '
    '부분 요약을 합쳐 영상 전체의 요약과 태그를 JSON 으로만 응답하세요.\n'
    '규칙: summary 는 3~4문장, 300자 이내의 자연스러운 한 문단이며, 부분들의 흐름을 따라 내용을 직접 서술합니다'
    '("영상은 ~한다" 같은 제3자 묘사 금지). 단순 나열이 아니라 전체 흐름의 핵심 맥락을 하나의 일관된 문단으로 씁니다. '
    '자료 밖의 사실을 더하지 않습니다. tags 는 영상 주제를 가장 잘 나타내는 명사·키워드 5~10개이며, '
    '부분 태그 후보 가운데 영상 전체를 대표하는 것을 고릅니다.\n\n'
    '[부분 요약 (시간 순서)]\n{parts}\n\n[부분 태그 후보]\n{tags}\n\n전체 영상 길이: {duration}')
SCHEMA = dict(type='object', properties=dict(
    summary=dict(type='string', minLength=1),
    tags=dict(type='array', minItems=1, maxItems=10, items=dict(type='string', minLength=1))),
    required=['summary', 'tags'], additionalProperties=False)
# 전체 요약 글자 상한. 넘으면 문장 단위로 줄인다(summary_style.clip_sentences). 4B 모델은 글자 수 지시를 자주 넘긴다:
# 이 PC 의 CPU 결과 31건 중 26건이 350자를 넘었고(최대 1,075자, 지시는 200~500자) GPU 실행은 890자였다(2026-11-17 사용자 보고).
# 지시(300자)를 조금 넘는 마지막 문장은 남기도록 여유를 둔다.
SUMMARY_CHARS = 350


def fingerprint(model):
    """요약 설정 지문. summary_runs.config_fingerprint 에 저장되어 같은 설정인지 가른다."""
    return hashlib.sha256(compact_json([PIPELINE, model.fingerprint, SAMPLING, SUMMARY_SYSTEM_PROMPT,
                                        INSTRUCTION, SCHEMA, SUMMARY_CHARS]).encode()).hexdigest()


def sentence_count(text):
    """문장 수(진단용 측정치일 뿐 합격 기준이 아니다)."""
    return len(SENTENCE_END.findall(text))


def hhmmss(ms):
    t = ms // 1000
    return f'{t // 3600:02}:{(t % 3600) // 60:02}:{t % 60:02}'


def cascade(chapters, first=1):
    """'i. [시작 ~ 끝] 제목' + 다음 줄에 구간 요약(있으면) 목록. first 는 첫 번호(묶음으로 나눌 때 전체 번호를 잇는다)."""
    lines = []
    for index, chapter in enumerate(chapters, first):
        line = f"{index}. [{hhmmss(chapter['start_ms'])} ~ {hhmmss(chapter['end_ms'])}] {chapter['title']}"
        lines.append(line + ('\n   ' + chapter['summary'] if chapter.get('summary') else ''))
    return '\n'.join(lines)


def validate_output(value):
    """전송 형식만 검사한다: summary 비지 않은 문자열, tags 비지 않은 문자열 목록. 어휘·문체는 채점하지 않는다."""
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
    """
    began = time.perf_counter()
    source = validate_source(source, require_text=True)
    chapters = prepare_chapters(source, chapters)
    binding = chapter_digest(chapters)
    if checkpoint and (checkpoint.get('fingerprint') != fingerprint(model)
                       or checkpoint.get('snapshot_hash') != snapshot_hash(source)
                       or checkpoint.get('chapter_hash') != binding):
        fail('CHECKPOINT_INCOMPATIBLE', '전체 요약의 저장 자막·목차·설정이 변경됐습니다.')

    def notify(stage, **details):
        check()
        if phase:
            phase(stage)
        if progress:
            progress(dict(stage=stage, chapter_count=len(chapters), **details))

    notify('loading')
    model.start(check)
    duration = hhmmss(source.media.duration_ms)
    prompt = INSTRUCTION.format(cascade=cascade(chapters), duration=duration)
    spec = model.spec
    count = getattr(model, 'summary_prompt_tokens', None) or getattr(model, 'prompt_tokens', None)
    cap = spec.context_tokens - spec.max_output_tokens - spec.safety_tokens

    def measure(text):
        return count(text) if count else model.token_count(text) + 256

    def too_long(tokens):
        fail('SUMMARY_INPUT_TOO_LONG', '전체 요약의 입력을 문맥 한도에 맞추지 못했습니다.',
             details=dict(chapter_count=len(chapters), prompt_tokens=tokens))

    ask = getattr(model, 'generate_summary', model.generate)
    tokens = measure(prompt)
    groups = [chapters]
    if tokens <= cap:
        notify('summary')
        summary, tags = validate_output(ask(prompt, SCHEMA, check))
    else:
        # ── 넘치면 2단계: 시간 순서 묶음마다 부분 요약 → 부분 요약들을 합친 최종 요약(구간 요약은 자르지 않는다) ──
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
        partials, offset = [], 1
        for index, group in enumerate(groups, 1):
            notify('summary', part=index, part_count=len(groups))
            partials.append((group, *validate_output(ask(INSTRUCTION.format(cascade=cascade(group, offset),
                                                                            duration=duration), SCHEMA, check))))
            offset += len(group)
        parts = '\n'.join(f"{i}. [{hhmmss(group[0]['start_ms'])} ~ {hhmmss(group[-1]['end_ms'])}] {text}"
                          for i, (group, text, _) in enumerate(partials, 1))
        candidates = ', '.join(dict.fromkeys(tag for _, _, part_tags in partials for tag in part_tags))
        merge = MERGE_INSTRUCTION.format(parts=parts, tags=candidates or '(없음)', duration=duration)
        if measure(merge) > cap:
            too_long(tokens)
        notify('summary', part=len(groups) + 1, part_count=len(groups))
        summary, tags = validate_output(ask(merge, SCHEMA, check))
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
