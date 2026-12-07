"""
dictionary_learning.py - 사용자가 저장한 자막 수정에서 '용어 사전에 추가할 만한' 짧은 교정 쌍을 제안한다.

전체 흐름에서의 위치:
  자막 저장 → 화면(dictionary-learning.js)이 POST /api/videos/{id}/dictionary-candidates 로 후보를 받아 보여 준다
  → 사용자가 고른 쌍만 POST /api/videos/{id}/dictionary-register → TermDictionary.append_pairs 가 CSV 에 추가.
  (두 라우트는 video_routes 에 있고, 요청 본문은 api_models.DictionaryCandidatesBody·DictionaryRegisterBody 다.)
  모델 예측이 아니라 사용자가 직접 고친 내용만 비교한다. 고르지 않으면 사전은 바뀌지 않는다.
  처리 순서(STT → 분할 → 목차 → 요약 → 문제)에는 끼지 않는다. 처리가 끝난 영상의 검토·수정 단계에서만 쓰인다.

왜 따로 있나:
  사용자가 같은 오인식을 영상마다 손으로 고치는 일을 줄이려고, 방금 고친 내용을 사전 등록 후보로 바로 보여 준다.
  DB 의 저장본 이력(revisions)을 읽는 일과 CSV 를 쓰는 일이 섞이므로, 사전 자체(term_dictionary)와 나눠 둔다.

후보를 만드는 규칙(extract_pairs):
  1. 저장 직전 revision 과 현재 저장본을 단어 단위 SequenceMatcher 로 비교해 'replace' 만 본다.
  2. 바뀐 단어가 3개를 넘으면 문장 고쳐 쓰기로 보고 버린다. 2~3단어는 영문 약어·이름일 때만.
  3. 양쪽에 같은 조사·어미가 붙어 있으면 떼어 낸다(줄기가 2자 이상 남을 때).
  4. 2~60자의 한글·영문·숫자 표현이고 보이는 글자가 실제로 달라야 한다.
  병합·분할·시간 변경처럼 구조가 바뀐 자막 행은 오타처럼 보여도 배우지 않는다.

의존: korean_review.comparison_text·KoreanReview.exclusive, term_dictionary(KoreanReview.dictionary),
      errors.DomainError, segment_edits.current_segments·history.ensure_job_visible(함수 안에서 지연 import)
  이 파일을 쓰는 모듈: main(DictionaryLearning 객체 생성), video_routes(두 라우트)
  테스트: tests/test_whitebox_dictionary.py
"""
# 표준 라이브러리:
#   json            - revisions.content(이전 저장본 JSON) 읽기
#   re              - 후보 표현 모양 검사
#   defaultdict     - 오인식 표현 → 올바른 표현 집합 모으기
#   SequenceMatcher - 수정 전후 단어 열의 차이(바뀐 구간) 찾기
import json
import re
from collections import defaultdict
from difflib import SequenceMatcher

# 화면에 그대로 보여 줄 오류(문구 + HTTP 상태)
from .errors import DomainError
# 눈에 보이는 글자만 남긴 비교용 문자열(공백·NFC·폭 없는 문자 차이를 무시)
from .korean_review import comparison_text

# 수정 전후 양쪽 끝에 똑같이 붙어 있으면 떼어 내는 조사·어미(앞에서부터 처음 맞는 하나만 뗀다).
# 긴 것을 앞에 두어 '에서는'이 '는'보다 먼저 떼어지게 한다. 항목을 늘리면 줄기만 남은 짧은 후보가 늘고,
# 빼면 '써버를→서버를' 같은 후보가 조사째 등록되어, 다른 조사가 붙은 '써버가'는 사전이 찾지 못한다.
# term_dictionary.PARTICLES(찾을 때 허용하는 조사)와는 별개 목록이다.
SUFFIXES = ('입니다', '이었다', '에서는', '에게서', '으로는', '에서', '에게', '으로', '부터', '까지', '처럼', '보다',
            '하고', '이며', '이고', '은', '는', '이', '가', '을', '를', '의', '에', '도', '와', '과', '로', '만')
# 후보 표현 양 끝에서 떼어 내는 문장 부호·따옴표·괄호(str.strip 에 넘기는 문자 집합).
PUNCTUATION = '.,!?;:…。！？“”‘’\"\'()[]{}<>「」'
# 아래 상한은 경험적으로 정한 값이다(검증: tests/test_whitebox_dictionary.py).
# MAX_CHANGED_WORDS 를 늘리면 문장 고쳐 쓰기까지 후보로 올라와 사전이 지저분해지고, 줄이면 영문 약어·이름 구 후보가 빠진다.
# TERM_LENGTH_RANGE 의 최소 2자는 한 글자 오인식('이'→'의' 등)이 사전에 들어가 모든 자막에 밑줄이 생기는 것을 막는다.
# 최대 60자는 term_dictionary.MAX_TERM_CHARACTERS(100자)보다 작아, 후보가 사전 검증에서 길이로 떨어지지 않는다.
MAX_TEXT_CHARACTERS = 2000     # 이보다 긴 자막은 비교하지 않는다
MAX_CHANGED_WORDS = 3          # 한 번에 바뀐 단어 수 상한
TERM_LENGTH_RANGE = (2, 60)    # 후보 표현 길이(글자)
MIN_STEM_CHARACTERS = 2        # 조사를 뗀 뒤 남아야 하는 줄기 길이
EXAMPLE_CHARACTERS = 180       # 화면에 보여 줄 수정 전후 예문 길이
MAX_CANDIDATES = 50            # 한 번에 보여 줄 후보 수
# 후보 표현 전체가 한글 완성형·영문·숫자·공백·밑줄·하이픈으로만 되어 있어야 한다(fullmatch 로 쓴다).
# 문장 부호·기호·자모 낱자가 섞인 수정은 용어 교정이 아니라고 보고 버린다.
TERM_PATTERN = re.compile(r'[가-힣A-Za-z0-9 _-]+')
# 글자(한글·영문)가 하나는 있어야 한다. 숫자만 바뀐 수정('3'→'4')은 오인식 용어가 아니다.
LETTER = re.compile('[가-힣A-Za-z]')
# 영문이 있는지. 2~3단어 수정은 양쪽 모두 영문이 있을 때만(약어·이름 구) 후보로 낸다.
LATIN = re.compile('[A-Za-z]')


def extract_pairs(before, after):
    """수정 전 문장 before 와 수정 후 after 에서 (오인식, 올바른 표현) 후보 쌍 목록을 뽑는다.

    호출: DictionaryLearning.saved_edits(저장본 줄마다, 그리고 excluded 문장 쌍을 단어 쌍으로 펼칠 때)
    입력: before·after - 자막 한 줄의 수정 전·후 문구
    출력: [(오인식, 올바른 표현)] (나온 순서, 중복 가능). 같은 문장이거나 어느 쪽이든 2,000자를 넘으면 빈 목록.
    왜 단어 단위인가: 띄어쓰기로 나눈 어절을 비교해야 한 글자 수정이 앞뒤 어절 전체를 끌고 오지 않는다.
    """
    if before == after or len(before) > MAX_TEXT_CHARACTERS or len(after) > MAX_TEXT_CHARACTERS:
        return []
    left, right = before.split(), after.split()
    result = []
    low, high = TERM_LENGTH_RANGE
    # autojunk=False: 긴 문장에서 자주 나오는 어절을 '잡음'으로 빼는 휴리스틱을 끈다(바뀐 위치가 어긋나지 않게).
    # opcodes 의 'replace' 만 본다. 어절을 넣거나 지운 수정('insert'·'delete')은 교정 쌍이 아니다.
    matcher = SequenceMatcher(None, left, right, autojunk=False)
    for operation, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        changed = max(left_end - left_start, right_end - right_start)
        if operation != 'replace' or changed > MAX_CHANGED_WORDS:
            continue
        wrong = ' '.join(left[left_start:left_end]).strip(PUNCTUATION)
        correct = ' '.join(right[right_start:right_end]).strip(PUNCTUATION)
        # 여러 단어 수정은 짧은 약어·이름 구(영문 포함)일 때만 후보로 낸다.
        if changed > 1 and not (LATIN.search(wrong) and LATIN.search(correct)):
            continue
        # 양쪽에 같은 조사가 붙었고, 떼어도 짧은 쪽에 2자 이상 남을 때만 뗀다.
        for suffix in SUFFIXES:
            if (wrong.endswith(suffix) and correct.endswith(suffix)
                    and min(len(wrong), len(correct)) - len(suffix) >= MIN_STEM_CHARACTERS):
                wrong, correct = wrong[:-len(suffix)], correct[:-len(suffix)]
                break
        # 버리는 경우: 길이 범위 밖 / 허용 문자 밖 / 글자 없음 / 공백·정규화만 다르고 보이는 글자가 같음
        if (not low <= len(wrong) <= high or not low <= len(correct) <= high
                or not TERM_PATTERN.fullmatch(wrong) or not TERM_PATTERN.fullmatch(correct)
                or not LETTER.search(wrong) or not LETTER.search(correct)
                or comparison_text(wrong).replace(' ', '') == comparison_text(correct).replace(' ', '')):
            continue
        result.append((wrong, correct))
    return result


class DictionaryLearning:
    """저장본 수정 → 사전 추가 후보·등록 서비스. KoreanReview 와 잠금·사전을 공유한다.

    호출: main(DictionaryLearning(korean_review)), 영상 라우트 dictionary-candidates·dictionary-register
    상태: review - main 이 만든 KoreanReview 하나. 그 잠금(exclusive)과 사전(dictionary)을 함께 쓰므로
          검토·후보·등록이 동시에 돌지 않는다(겹치면 429).
    """

    def __init__(self, review):
        # review: KoreanReview. 사전 객체를 따로 만들지 않고 빌려 써서, 등록 뒤 검토가 곧바로 새 사전을 읽게 한다.
        self.review = review

    def saved_edits(self, store, job_id, revision, excluded):
        """revision(현재 저장본)과 revision-1 을 비교해 후보 [{'incorrect', 'correct', 'before', 'after'}] 를 만든다.

        입력: excluded - 화면(korean-review.js learningExclusions)이 보낸, 사전 제안으로 이미 고친 (오인식, 올바른 표현) 쌍 집합.
              문장 쌍이 들어 있어도 그 안에서 뽑히는 단어 쌍까지 함께 뺀다.
        출력: 오인식 표현 하나에 올바른 표현이 하나뿐인 경우만(서로 다르게 고친 표현은 애매해서 뺀다).
        실패: 없는 영상(404), 휴지통 영상(410), 최신 저장본이 아님(409), revision>1 인데 이전 저장본이 없음(409).

        호출: candidates(화면에 보여 줄 후보), register(등록 요청이 이번 후보에 드는지 다시 확인)
        입력: store - Store 객체(DB 읽기만, BEGIN 으로 한 시점의 일관된 내용을 읽는다), job_id - 영상 ID,
              revision - 화면이 보고 있는 저장본 번호(1 이상. 0 은 아직 사용자가 저장한 적 없음)
        비교 기준: revision 1 은 revisions 표에 이전 저장본이 없으므로 segments.original_text(인식 원문)와 비교한다.
              revision 2 이상은 revisions 표의 revision-1 내용(JSON)과 비교한다.
        부수효과: 없음(DB·파일에 쓰지 않는다).
        """
        # 문장 쌍으로 들어온 제외 항목도 단어 쌍으로 펼쳐 함께 뺀다.
        excluded = excluded | {pair for wrong, correct in excluded for pair in extract_pairs(wrong, correct)}
        with store.connection() as db:
            db.execute('BEGIN')
            from .history import ensure_job_visible
            ensure_job_visible(db, job_id)  # W14: 없는 영상 404, 휴지통 영상 410
            job = db.execute('SELECT state,revision FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] != 'completed' or job['revision'] != revision or revision < 1:
                raise DomainError('최신 저장본에서 다시 확인해주세요. 자막 저장 내용은 유지됩니다.', 409)
            from .segment_edits import current_segments
            rows = current_segments(db, job_id)
            old = db.execute('SELECT content FROM revisions WHERE job_id=? AND revision=?',
                             (job_id, revision - 1)).fetchone()
            # W10: 리비전 1은 첫 저장이 구조 변경이어도 AI 원본(original_text)과 비교한다
            baseline = [] if old else [{**dict(row), 'saved_text': row['original_text']} for row in db.execute(
                'SELECT id,start,end,original_text FROM segments WHERE job_id=?', (job_id,))]
        if revision > 1 and not old:
            raise DomainError('이전 저장본을 확인할 수 없어 사전 후보를 만들지 않았습니다.', 409)
        # previous_rows: 줄 ID → 이전 저장본의 줄, previous: 줄 ID → 이전 문구
        previous_rows = {row['id']: row for row in (json.loads(old['content']) if old else baseline)}
        previous = {segment_id: row['saved_text'] for segment_id, row in previous_rows.items()}
        # found: 오인식 표현 → 고친 올바른 표현 집합, examples: 쌍 → 화면 예문(같은 쌍이 여러 줄에서 나오면 마지막 줄)
        found, examples = defaultdict(set), {}
        for row in rows:
            # source_ids 가 있는 줄은 구조 편집을 거친 줄이다. 이전 저장본과 원본 연결·시각이 같을 때만 비교한다.
            if 'source_ids' in row:
                before_row = previous_rows.get(row['id'])
                # 병합·분할·시간 변경 같은 구조 수정은 오타처럼 보여도 배우지 않는다.
                if (not before_row or before_row.get('source_ids', [before_row['id']]) != row['source_ids']
                        or before_row['start'] != row['start'] or before_row['end'] != row['end']):
                    continue
            before, after = previous.get(row['id'], row['original_text']), row['saved_text']
            for wrong, correct in extract_pairs(before, after):
                if (wrong, correct) in excluded:
                    continue
                found[wrong].add(correct)
                examples[(wrong, correct)] = {'before': before[:EXAMPLE_CHARACTERS],
                                              'after': after[:EXAMPLE_CHARACTERS]}
        # 같은 오인식을 줄마다 다르게 고쳤으면 어느 쪽이 맞는지 알 수 없으므로 후보로 내지 않는다.
        candidates = []
        for wrong, corrects in found.items():
            if len(corrects) == 1:
                correct = next(iter(corrects))
                candidates.append({'incorrect': wrong, 'correct': correct, **examples[(wrong, correct)]})
        return candidates

    def candidates(self, store, job_id, revision, excluded):
        """화면에 보여 줄 사전 추가 후보(최대 50개)와 사전 버전.

        이미 사전에 있는 표현(올바른 표현이거나, 등록된 오인식 규칙에 걸리는 표현)은 뺀다.
        inspect 를 쓰는 이유: 등록된 표현 판정이 검토 화면과 정확히 같은 정규식 규칙을 따르게 하려고.

        호출: video_routes 의 POST /api/videos/{id}/dictionary-candidates
        입력: revision - 화면이 보고 있는 저장본 번호, excluded - 사전 제안으로 이미 고친 쌍 집합(korean-review.js learningExclusions)
        출력: {'revision', 'dictionary_version': 사전 SHA256(등록 때 되돌려 받아 그사이 사전이 바뀌었는지 본다),
               'candidates': 앞 50개, 'omitted': 50개를 넘어 뺀 수}
        실패: 다른 검토·등록이 잠금을 쥐고 있으면 429, 사전 CSV 오류 503, saved_edits 의 404·409·410.
        """
        with self.review.exclusive('사전 확인 중입니다. 잠시 후 다시 확인해주세요.') as dictionary:
            version = dictionary.load()
            edits = self.saved_edits(store, job_id, revision, excluded)
            correct_terms = dictionary.correct_terms()
            filtered = [item for item in edits if item['incorrect'] not in correct_terms
                        and not dictionary.inspect(item['incorrect'])[0]
                        # W11: 올바른 표현이 이미 등록된 오인식 표현이면 등록이 실패하므로 후보에서 뺀다
                        and not dictionary.inspect(item['correct'])[0]]
            return {'revision': revision, 'dictionary_version': version,
                    'candidates': filtered[:MAX_CANDIDATES], 'omitted': max(0, len(filtered) - MAX_CANDIDATES)}

    def register(self, store, job_id, revision, version, pairs, excluded):
        """사용자가 고른 쌍을 사전에 추가한다. 이번 저장본에서 나온 후보만 허용한다(그 밖은 400).

        호출: video_routes 의 POST /api/videos/{id}/dictionary-register
        입력: version - candidates 가 돌려준 dictionary_version, pairs - [(오인식, 올바른 표현)] (최대 50개),
              excluded - candidates 때와 같은 제외 집합
        출력: TermDictionary.append_pairs 의 {'added', 'already_present'}
        왜 후보를 다시 만드나: 화면이 보낸 쌍을 그대로 믿지 않는다. 지금 저장본에서 실제로 나온 수정만 CSV 에 쓰게 해,
              임의 문자열이 사전에 들어가는 것을 막는다.
        부수효과: 성공하면 CSV 파일이 바뀌고 backups/ 에 이전 사본이 생긴다(append_pairs).
        실패: 빈 목록·중복·이번 후보 밖의 쌍 400, 잠금 429, 버전 불일치·충돌 409, 파일 읽기·쓰기 실패 503.
        """
        with self.review.exclusive('사전 저장 중입니다. 잠시 후 다시 시도해주세요.') as dictionary:
            allowed = {(item['incorrect'], item['correct'])
                       for item in self.saved_edits(store, job_id, revision, excluded)}
            if not pairs or len(set(pairs)) != len(pairs) or any(pair not in allowed for pair in pairs):
                raise DomainError('이번에 저장한 수정 후보만 사전에 추가할 수 있습니다.')
            return dictionary.append_pairs(pairs, version)
