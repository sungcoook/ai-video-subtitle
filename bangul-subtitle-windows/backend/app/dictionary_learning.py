"""Offer small, explicit saved edits for optional dictionary registration."""
import re
from collections import defaultdict
from difflib import SequenceMatcher
import json

from .korean_review import comparison_text
from .errors import DomainError

SUFFIXES = ('입니다','이었다','에서는','에게서','으로는','에서','에게','으로','부터','까지','처럼','보다','하고','이며','이고',
            '은','는','이','가','을','를','의','에','도','와','과','로','만')
PUNCTUATION = '.,!?;:…。！？“”‘’\"\'()[]{}<>「」'


def extract_pairs(before, after):
    """Compare user edits, not model predictions. Skip insertions/long rewrites."""
    if before == after or len(before) > 2000 or len(after) > 2000:
        return []
    left, right = before.split(), after.split()
    result = []
    for op, a, b, c, d in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op != 'replace' or max(b-a,d-c) > 3:
            continue
        wrong, correct = ' '.join(left[a:b]).strip(PUNCTUATION), ' '.join(right[c:d]).strip(PUNCTUATION)
        # Multiword edits are offered only as a short abbreviation/name phrase.
        if max(b-a,d-c) > 1 and not (re.search('[A-Za-z]',wrong) and re.search('[A-Za-z]',correct)):
            continue
        for suffix in SUFFIXES:
            if wrong.endswith(suffix) and correct.endswith(suffix) and min(len(wrong),len(correct))-len(suffix) >= 2:
                wrong, correct = wrong[:-len(suffix)], correct[:-len(suffix)]
                break
        if (not 2 <= len(wrong) <= 60 or not 2 <= len(correct) <= 60
                or not re.fullmatch(r'[가-힣A-Za-z0-9 _-]+',wrong)
                or not re.fullmatch(r'[가-힣A-Za-z0-9 _-]+',correct)
                or not re.search('[가-힣A-Za-z]',wrong) or not re.search('[가-힣A-Za-z]',correct)
                or comparison_text(wrong).replace(' ','') == comparison_text(correct).replace(' ','')):
            continue
        result.append((wrong,correct))
    return result


class DictionaryLearning:
    def __init__(self, review):
        self.review = review

    def saved_edits(self, store, job_id, revision, excluded):
        excluded = excluded | {pair for wrong,correct in excluded for pair in extract_pairs(wrong,correct)}
        with store.connection() as db:
            db.execute('BEGIN')
            from .history import ensure_job_visible
            ensure_job_visible(db, job_id)  # unknown 404, trashed 410
            job = db.execute('SELECT state,revision FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not job or job['state'] != 'completed' or job['revision'] != revision or revision < 1:
                raise DomainError('최신 저장본에서 다시 확인해주세요. 자막 저장 내용은 유지됩니다.',409)
            from .segment_edits import current_segments
            rows = current_segments(db, job_id)
            old = db.execute('SELECT content FROM revisions WHERE job_id=? AND revision=?',(job_id,revision-1)).fetchone()
            # Revision 1 compares with the AI originals, also for a structural first save.
            baseline = [] if old else [{**dict(r),'saved_text':r['original_text']} for r in db.execute(
                'SELECT id,start,end,original_text FROM segments WHERE job_id=?',(job_id,))]
        if revision > 1 and not old:
            raise DomainError('이전 저장본을 확인할 수 없어 사전 후보를 만들지 않았습니다.',409)
        previous_rows = {row['id']:row for row in (json.loads(old['content']) if old else baseline)}
        previous = {sid: row['saved_text'] for sid, row in previous_rows.items()}
        found, examples = defaultdict(set), {}
        for row in rows:
            if 'source_ids' in row:
                before_row = previous_rows.get(row['id'])
                # Never learn a structural operation, even if it resembles a typo.
                if (not before_row or before_row.get('source_ids', [before_row['id']]) != row['source_ids']
                        or before_row['start'] != row['start'] or before_row['end'] != row['end']):
                    continue
            before, after = previous.get(row['id'],row['original_text']),row['saved_text']
            for wrong,correct in extract_pairs(before,after):
                if (wrong,correct) in excluded:
                    continue
                found[wrong].add(correct)
                examples[(wrong,correct)] = {'before':before[:180],'after':after[:180]}
        return [{'incorrect':wrong,'correct':next(iter(corrects)),**examples[(wrong,next(iter(corrects)))]}
                for wrong,corrects in found.items() if len(corrects)==1]

    def candidates(self,store,job_id,revision,excluded):
        if not self.review.lock.acquire(blocking=False):
            raise DomainError('사전 확인 중입니다. 잠시 후 다시 확인해주세요.',429)
        try:
            version = self.review.dictionary.load()
            edits = self.saved_edits(store,job_id,revision,excluded)
            # Use inspect to share the exact registered-expression matching rules.
            correct_terms = {correct for correct,_,_ in self.review.dictionary.entries}
            # A correction that is itself a registered misrecognition cannot be saved.
            filtered = [item for item in edits if item['incorrect'] not in correct_terms
                        and not self.review.dictionary.inspect(item['incorrect'])[0]
                        and not self.review.dictionary.inspect(item['correct'])[0]]
            return {'revision':revision,'dictionary_version':version,'candidates':filtered[:50],
                    'omitted':max(0,len(filtered)-50)}
        finally:
            self.review.lock.release()

    def register(self,store,job_id,revision,version,pairs,excluded):
        if not self.review.lock.acquire(blocking=False):
            raise DomainError('사전 저장 중입니다. 잠시 후 다시 시도해주세요.',429)
        try:
            allowed = {(item['incorrect'],item['correct']) for item in self.saved_edits(store,job_id,revision,excluded)}
            if not pairs or len(set(pairs)) != len(pairs) or any(pair not in allowed for pair in pairs):
                raise DomainError('이번에 저장한 수정 후보만 사전에 추가할 수 있습니다.')
            return self.review.dictionary.append_pairs(pairs,version)
        finally:
            self.review.lock.release()
