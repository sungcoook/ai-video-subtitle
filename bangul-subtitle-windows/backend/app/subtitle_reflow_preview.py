"""
subtitle_reflow_preview.py - 검토 화면 '자막 자동 정리'의 미리보기. 현재 초안을 다시 묶은 결과를 저장 없이 돌려준다.

전체 흐름에서의 위치:
  POST /api/videos/{id}/reflow (video_routes) → preview_reflow() → 화면이 미리보기를 보여 주고,
  사용자가 '확인하고 초안에 적용'하면 초안이 되며, 저장은 일반 구조 편집 저장(revision 충돌 검사)을 거친다.
  요청 본문은 api_models.ReflowBody(revision, mode, segments)이고, 화면(frontend/segment-editor.js)은
  mode='adaptive' 로 부른다. 응답의 report.applied 가 0 이면 화면은 안내 문구만 보여 준다.

핵심 원칙:
  1. DB 에 쓰지 않는다. 읽기만 하고 결과는 응답으로만 나간다.
  2. 입력은 '인식 원본'이 아니라 사용자가 고쳤을 수 있는 '현재 초안'이다. 초안 문구를 원문으로 삼아
     readable_regroup 의 원문 보존 계약(문자 빠짐·중복·변형 없음)을 그대로 적용한다.
  3. 시각은 초(float) 그대로 주고받는다. ms 로 바꾸지 않는다.

원리:
  1. store.preview 로 화면 초안(items)을 검증된 자막 행으로 만든다(revision 이 다르면 거부).
  2. 초안 행 중 인식 원본과 시작·끝·문구가 정확히 같은 행에만 원본 단어 시각을 붙인다
     (사용자가 고친 행은 단어 시각을 믿을 수 없으므로 통째로 다룬다).
  3. readable_regroup 으로 다시 묶고, 바뀌지 않은 행은 원래 ID 를, 새로 생긴 행은 draft: ID 를 준다.
     source_ids 로 불변 원본과의 연결을 이어 간다(원본 비교 화면이 쓴다).

의존:
    subtitle_reflow - readable_regroup
    store           - preview, connection (import 하지 않고 호출자가 Store 객체를 넘긴다)
    errors          - DomainError (화면용 한글 오류)
    이 파일을 쓰는 모듈: video_routes (지연 import)
    테스트: tests/test_readable_cues.py, tests/test_whitebox_text.py
    처리 순서에서는 영상 처리가 끝난 뒤의 '검토·수정' 단계에 속한다(2단계 자막 분할 규칙을 초안에 다시 적용).
"""
# 표준 라이브러리: json - recognition_originals.content(JSON) 읽기, uuid - 새 초안 행 ID(draft:<32자리 hex>)
import json
import uuid

# 화면에 그대로 보여 줄 오류(문구·HTTP 상태)
from .errors import DomainError
# 실제 재구성. STT 직후 자동 분할과 같은 함수·같은 계약을 쓴다
from .subtitle_reflow import readable_regroup

# 초안 전체 문구(saved_text) 글자 수의 합에 거는 상한이다. 넘으면 DomainError 로 거부한다.
# 행 수(최대 100,000)·행당 글자 수(최대 10,000) 제한은 각각 api_models.ReflowBody 와 segment_edits 가 따로 건다.
MAX_PREVIEW_CHARS = 1_000_000   # 한 번에 정리할 수 있는 자막 총 글자 수(경험적으로 정한 상한)


def preview_reflow(store, job_id, revision, items, mode='adaptive'):
    """초안 자막을 다시 묶은 미리보기 {'revision', 'segments', 'report', 'note'} 를 돌려준다.

    입력: revision - 화면이 보고 있는 저장 revision, items - 화면 초안 전체, mode - 'adaptive'·'auto'
    출력: segments 각 행에 _changed(새로 묶였는지)·source_ids·sequence 를 붙인다. DB 에는 쓰지 않는다.

    호출: video_routes 의 POST /api/videos/{id}/reflow
    입력 상세: job_id - 영상 ID, items - [{'id','start': 초,'end': 초,'text','source_ids'}] (SegmentEdit 를 사전으로 바꾼 것)
    출력 상세: revision - 받은 값 그대로(화면이 응답이 낡았는지 확인한다)
              segments - 바뀌지 않은 행은 초안 행 그대로(같은 id), 새로 묶인 행은 id 가 'draft:' + 32자리 16진수
              report   - readable_regroup 의 audit v2 (applied·needs_review·before/after·decisions)
              note     - 화면 안내 문구. 바꿀 것이 없으면 '현재 자막은 추가 정리가 필요하지 않습니다.'
    실패: 완료되지 않은 영상·revision 불일치는 store.preview 가 409, 초안이 잘못되면 DomainError,
          초안 시간표(겹침·0초·영상 길이 초과)는 store.preview(segment_edits)가 먼저 400 으로 거른다.
          그래서 readable_regroup 의 ValueError 가 여기까지 오면 입력 문제가 아니라 재구성 결과의 내부 오류이고,
          main 의 일반 예외 처리기가 500 으로 바꾼다(tests/test_readable_cues.py ReflowRouteTests 가 400 경로를 고정).
    주의: 'draft:' ID 는 segment_edits.DRAFT_ID 와 같은 모양이어야 나중에 저장할 때 받아들여진다.
    """
    # ── 1. 초안 검증과 원본 단어 시각 붙이기 ──
    rows = store.preview(job_id, revision, [], segments=items)
    if sum(len(row['saved_text']) for row in rows) > MAX_PREVIEW_CHARS:
        raise DomainError('한 번에 정리할 수 있는 자막 분량을 초과했습니다.')
    with store.connection() as db:
        job = db.execute('SELECT duration FROM jobs WHERE id=?', (job_id,)).fetchone()
        original = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
    raw = json.loads(original['content']) if original else []
    # (시작, 끝, 문구) → 인식 원본의 단어 시각. 셋이 정확히 같은 초안 행만 단어 시각을 물려받는다.
    timed = {(segment['start'], segment['end'], segment['text']): segment.get('words')
             for segment in raw if segment.get('words')}
    sources = []
    for row in rows:
        cue = dict(start=row['start'], end=row['end'], text=row['saved_text'])
        words = timed.get((cue['start'], cue['end'], cue['text']))
        if words:
            cue['words'] = words
        sources.append(cue)
    # (시작, 끝, 문구) → 초안 행 번호. 시간표 계약상 두 행의 시각이 같을 수 없어 키가 겹치지 않는다.
    source_keys = {(source['start'], source['end'], source['text']): index
                   for index, source in enumerate(sources)}

    # ── 2. 다시 묶기 ──
    report = {}
    cues, _, note = readable_regroup(sources, job['duration'], report, mode=mode)

    # ── 3. 화면 행으로 되돌리기 ──
    output = []
    for number, cue in enumerate(cues, 1):
        key = (cue['start'], cue['end'], cue['text'])
        spans = cue.get('source_spans')
        if spans is None:
            # 바뀌지 않은 원본은 순서대로 나오므로 정확한 시각·문구로 찾는다.
            indices = [source_keys[key]]
        else:
            indices = list(dict.fromkeys(span['source_index'] for span in spans))
        first = sources[indices[0]]
        # same: 초안 행 하나를 시각·문구 그대로 덮는 결과면 바뀌지 않은 행으로 보고 원래 행(id 포함)을 쓴다.
        # owners: 이 결과 행이 이어받는 불변 원본 ID들. 초안 행의 source_ids(없으면 자기 id)를 순서대로 중복 없이 모은다.
        same = len(indices) == 1 and key == (first['start'], first['end'], first['text'])
        owners = list(dict.fromkeys(owner for index in indices
                                    for owner in rows[index].get('source_ids', [rows[index]['id']])))
        if same:
            item = dict(rows[indices[0]])
        else:
            item = dict(id='draft:' + uuid.uuid4().hex,
                        original_text=' '.join(rows[index]['original_text'] for index in indices))
        item.update(sequence=number, start=cue['start'], end=cue['end'], saved_text=cue['text'],
                    source_ids=owners, _changed=not same)
        output.append(item)
    return dict(revision=revision, segments=output, report=report,
                note=note or '현재 자막은 추가 정리가 필요하지 않습니다.')
