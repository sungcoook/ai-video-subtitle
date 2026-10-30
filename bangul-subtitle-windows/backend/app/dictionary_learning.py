"""
dictionary_learning.py - 사용자가 저장한 자막 수정에서 '용어 사전에 추가할 만한' 짧은 교정 쌍을 제안한다.

전체 흐름에서의 위치:
  자막 저장 → 화면(dictionary-learning.js)이 GET dictionary-candidates 로 후보를 받아 보여 준다
  → 사용자가 고른 쌍만 POST dictionary-register → TermDictionary.append_pairs 가 CSV 에 추가.
  모델 예측이 아니라 사용자가 직접 고친 내용만 비교한다. 고르지 않으면 사전은 바뀌지 않는다.

후보를 만드는 규칙(extract_pairs):
  1. 저장 직전 revision 과 현재 저장본을 단어 단위 SequenceMatcher 로 비교해 'replace' 만 본다.
  2. 바뀐 단어가 3개를 넘으면 문장 고쳐 쓰기로 보고 버린다. 2~3단어는 영문 약어·이름일 때만.
  3. 양쪽에 같은 조사·어미가 붙어 있으면 떼어 낸다(줄기가 2자 이상 남을 때).
  4. 2~60자의 한글·영문·숫자 표현이고 보이는 글자가 실제로 달라야 한다.
  병합·분할·시간 변경처럼 구조가 바뀐 자막 행은 오타처럼 보여도 배우지 않는다.

의존: korean_review.comparison_text·KoreanReview.exclusive, term_dictionary(KoreanReview.dictionary),
      segment_edits.current_segments(지연 import)
"""
import json
import re
from collections import defaultdict
from difflib import SequenceMatcher

from .errors import DomainError
from .korean_review import comparison_text

SUFFIXES = ('입니다', '이었다', '에서는', '에게서', '으로는', '에서', '에게', '으로', '부터', '까지', '처럼', '보다',
            '하고', '이며', '이고', '은', '는', '이', '가', '을', '를', '의', '에', '도', '와', '과', '로', '만')
PUNCTUATION = '.,!?;:…。！？“”‘’\"\'()[]{}<>「」'
# 아래 상한은 경험적으로 정한 값이다.
MAX_TEXT_CHARACTERS = 2000     # 이보다 긴 자막은 비교하지 않는다
MAX_CHANGED_WORDS = 3          # 한 번에 바뀐 단어 수 상한
TERM_LENGTH_RANGE = (2, 60)    # 후보 표현 길이(글자)
MIN_STEM_CHARACTERS = 2        # 조사를 뗀 뒤 남아야 하는 줄기 길이
EXAMPLE_CHARACTERS = 180       # 화면에 보여 줄 수정 전후 예문 길이
MAX_CANDIDATES = 50            # 한 번에 보여 줄 후보 수
TERM_PATTERN = re.compile(r'[가-힣A-Za-z0-9 _-]+')
LETTER = re.compile('[가-힣A-Za-z]')
LATIN = re.compile('[A-Za-z]')


def extract_pairs(before, after):
    """수정 전 문장 before 와 수정 후 after 에서 (오인식, 올바른 표현) 후보 쌍 목록을 뽑는다."""
    if before == after or len(before) > MAX_TEXT_CHARACTERS or len(after) > MAX_TEXT_CHARACTERS:
        return []
    left, right = before.split(), after.split()
    result = []
    low, high = TERM_LENGTH_RANGE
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
        for suffix in SUFFIXES:
            if (wrong.endswith(suffix) and correct.endswith(suffix)
                    and min(len(wrong), len(correct)) - len(suffix) >= MIN_STEM_CHARACTERS):
                wrong, correct = wrong[:-len(suffix)], correct[:-len(suffix)]
                break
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
    """

    def __init__(self, review):
        self.review = review

    def saved_edits(self, store, job_id, revision, excluded):
        """revision(현재 저장본)과 revision-1 을 비교해 후보 [{'incorrect', 'correct', 'before', 'after'}] 를 만든다.

        입력: excluded - 사용자가 '다시 묻지 않음'으로 고른 (오인식, 올바른 표현) 쌍 집합.
              문장 쌍이 들어 있어도 그 안에서 뽑히는 단어 쌍까지 함께 뺀다.
        출력: 오인식 표현 하나에 올바른 표현이 하나뿐인 경우만(서로 다르게 고친 표현은 애매해서 뺀다).
        실패: 없는 영상(404), 휴지통 영상(410), 최신 저장본이 아님(409), revision>1 인데 이전 저장본이 없음(409).
        """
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
        previous_rows = {row['id']: row for row in (json.loads(old['content']) if old else baseline)}
        previous = {segment_id: row['saved_text'] for segment_id, row in previous_rows.items()}
        found, examples = defaultdict(set), {}
        for row in rows:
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
        """사용자가 고른 쌍을 사전에 추가한다. 이번 저장본에서 나온 후보만 허용한다(그 밖은 400)."""
        with self.review.exclusive('사전 저장 중입니다. 잠시 후 다시 시도해주세요.') as dictionary:
            allowed = {(item['incorrect'], item['correct'])
                       for item in self.saved_edits(store, job_id, revision, excluded)}
            if not pairs or len(set(pairs)) != len(pairs) or any(pair not in allowed for pair in pairs):
                raise DomainError('이번에 저장한 수정 후보만 사전에 추가할 수 있습니다.')
            return dictionary.append_pairs(pairs, version)
