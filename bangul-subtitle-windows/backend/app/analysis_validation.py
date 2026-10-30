"""Closed output contracts and mechanical evidence checks, not semantic grading."""
import json
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import Field

from .analysis_schema import FrozenContract, Nonempty
from .errors import DomainError


Ids = Annotated[tuple[Nonempty, ...], Field(min_length=1)]
Short = Annotated[Nonempty, Field(max_length=120)]
Sentence = Annotated[Nonempty, Field(max_length=2000)]


class EvidenceText(FrozenContract):
    text: Sentence
    evidence_ids: Ids


class Subtopic(EvidenceText):
    text: Short


class Fact(EvidenceText):
    priority: Literal['critical', 'normal']


class Topic(FrozenContract):
    end_segment_id: Nonempty
    title: Short
    title_evidence_ids: Ids
    subtopics: Annotated[tuple[Subtopic, ...], Field(min_length=1, max_length=10)]
    summary_claims: Annotated[tuple[EvidenceText, ...], Field(min_length=1, max_length=10)]
    key_facts: Annotated[tuple[Fact, ...], Field(min_length=1, max_length=10)]
    keyword_candidates: Annotated[tuple[Subtopic, ...], Field(min_length=1, max_length=10)]


class TopicBatch(FrozenContract):
    chapters: Annotated[tuple[Topic, ...], Field(min_length=1, max_length=12)]


class CollectedTopics(FrozenContract):
    chapters: Annotated[tuple[Topic, ...], Field(min_length=1)]


class SummaryClaim(EvidenceText):
    chapter_ids: Ids
    fact_ids: Ids


class SummaryBatch(FrozenContract):
    claims: Annotated[tuple[SummaryClaim, ...], Field(min_length=1, max_length=20)]
    keywords: Annotated[tuple[Subtopic, ...], Field(min_length=1, max_length=15)]


class SeamDecision(FrozenContract):
    merge: bool


def fail(code, message, *, details=None):
    error = DomainError(message, 409)
    error.code = code
    if details is not None:
        error.diagnostics = details
    raise error


def closed(model, value):
    try:
        # JSON mode accepts arrays as immutable tuples, with no scalar coercion.
        return model.model_validate_json(json.dumps(value, ensure_ascii=False, allow_nan=False), strict=True)
    except (ValueError, TypeError, OverflowError, RecursionError):
        fail('OUTPUT_INVALID', '모델의 분석 구조·타입을 검증하지 못했습니다.')


NUMBER = re.compile(r'(?<![\d.])\d+(?:,\d{3})*(?:\.\d+)?(?:\s*(?:퍼센트|킬로그램|밀리미터|킬로미터|시간|개월|분|초|년|월|일|명|개|회|배|도|세|원|%|kg|mm|cm|km|mL|ml|mg|℃|°C|m|g|L))?(?!\d)')


def numbers(text):
    return {re.sub(r'\s+', '', match.group()).casefold() for match in NUMBER.finditer(text)}


def check_evidence(text, ids, allowed):
    if len(set(ids)) != len(ids) or any(sid not in allowed for sid in ids):
        fail('EVIDENCE_OUTSIDE', '분석 결과의 원문 근거가 소유 범위와 맞지 않습니다.')
    source = ' '.join(allowed[sid].text for sid in ids)
    generated_han=set(re.findall(r'[\u3400-\u9fff]',text))
    if not generated_han.issubset(set(re.findall(r'[\u3400-\u9fff]',source))):
        fail('UNSUPPORTED_SCRIPT','분석 문구에 원문에서 확인할 수 없는 한자 표기가 있습니다.')
    if not numbers(text).issubset(numbers(source)):
        fail('UNSUPPORTED_NUMBER', '분석 문구의 숫자·단위가 원문 근거와 맞지 않습니다.')


def normalized(text):
    return ' '.join(unicodedata.normalize('NFC', text).split()).casefold()


def deduplicate(entries):
    result = {}
    for entry in entries:
        item = entry.model_dump(mode='json') if hasattr(entry, 'model_dump') else dict(entry)
        key = normalized(item['text'])
        if key in result:
            result[key]['evidence_ids'] = list(dict.fromkeys(result[key]['evidence_ids'] + item['evidence_ids']))
        else:
            result[key] = item
    return list(result.values())


def partition(output, owned, *, aggregate=False):
    """Every nonblank source segment must be owned exactly once, in source order."""
    output = closed(CollectedTopics if aggregate else TopicBatch, output)
    ids = [s.id for s in owned]
    index = {sid: i for i, sid in enumerate(ids)}
    begin, chapters = 0, []
    for part in output.chapters:
        end = index.get(part.end_segment_id, -1) + 1
        if not begin < end <= len(ids):
            fail('PARTITION_INVALID', '목차 경계가 원문 순서와 맞지 않습니다.')
        rows = owned[begin:end]
        allowed = {s.id: s for s in rows}
        check_evidence(part.title, part.title_evidence_ids, allowed)
        for entry in (*part.subtopics, *part.summary_claims, *part.key_facts, *part.keyword_candidates):
            check_evidence(entry.text, entry.evidence_ids, allowed)
        for entry in part.keyword_candidates:
            if normalized(entry.text) not in normalized(' '.join(allowed[sid].text for sid in entry.evidence_ids)):
                fail('UNSUPPORTED_KEYWORD', '키워드 표기를 원문 근거에서 확인하지 못했습니다.')
        value = part.model_dump(mode='json')
        value.update(owned_segment_ids=ids[begin:end], start_ms=rows[0].start_ms,
                     end_ms=rows[-1].end_ms, summary=' '.join(c.text for c in part.summary_claims))
        value['subtopics'] = deduplicate(part.subtopics)
        value['keyword_candidates'] = deduplicate(part.keyword_candidates)
        evidence = list(dict.fromkeys(sid for c in part.summary_claims for sid in c.evidence_ids))
        value['source_segment_ids'] = evidence
        chapters.append(value)
        begin = end
    if begin != len(ids):
        fail('PARTITION_INCOMPLETE', '목차에서 누락된 원문이 있습니다.')
    return chapters


def validate_coverage(chapters, segments):
    expected = [s.id for s in segments if s.text.strip()]
    actual = [sid for chapter in chapters for sid in chapter['owned_segment_ids']]
    if actual != expected:
        fail('PARTITION_INCOMPLETE', '목차의 전체 원문 소유 범위를 검증하지 못했습니다.')
    by_id = {s.id: s for s in segments}
    for chapter in chapters:
        rows = [by_id[sid] for sid in chapter['owned_segment_ids']]
        if not rows or chapter['start_ms'] != rows[0].start_ms or chapter['end_ms'] != rows[-1].end_ms:
            fail('TIME_MISMATCH', '목차 시각이 원문 소유 범위와 맞지 않습니다.')


def validate_summary(value, chapters, segments):
    result = closed(SummaryBatch, value)
    facts = {f['id']: f for c in chapters for f in c['key_facts']}
    chapter_ids = {c['id'] for c in chapters}
    source = {s.id: s for s in segments}
    seen_facts, seen_chapters = set(), set()
    for claim in result.claims:
        if (len(set(claim.fact_ids)) != len(claim.fact_ids)
                or len(set(claim.chapter_ids)) != len(claim.chapter_ids)
                or not set(claim.fact_ids).issubset(facts)
                or not set(claim.chapter_ids).issubset(chapter_ids)):
            fail('SUMMARY_COVERAGE_INVALID', '전체 요약의 목차·사실 대응을 검증하지 못했습니다.')
        # A claim cannot cite facts from an unrelated chapter or invent evidence.
        represented = {c['id'] for c in chapters for f in c['key_facts'] if f['id'] in claim.fact_ids}
        supported_ids = {sid for fid in claim.fact_ids for sid in facts[fid]['evidence_ids']}
        if represented != set(claim.chapter_ids) or not set(claim.evidence_ids).issubset(supported_ids):
            fail('SUMMARY_COVERAGE_INVALID', '전체 요약의 사실·원문 대응이 일치하지 않습니다.')
        check_evidence(claim.text, claim.evidence_ids, source)
        seen_facts.update(claim.fact_ids);seen_chapters.update(claim.chapter_ids)
    if seen_facts != set(facts) or seen_chapters != chapter_ids:
        fail('SUMMARY_INCOMPLETE', '전체 요약에서 빠진 목차·핵심 사실이 있습니다.')
    candidates={normalized(k['text']):k for k in deduplicate([k for c in chapters for k in c['keyword_candidates']])}
    for keyword in result.keywords:
        candidate=candidates.get(normalized(keyword.text))
        if candidate is None or not set(keyword.evidence_ids).issubset(candidate['evidence_ids']):
            fail('UNSUPPORTED_KEYWORD','전체 키워드는 검증된 후보와 같은 원문 근거를 사용해야 합니다.')
        check_evidence(keyword.text,keyword.evidence_ids,source)
    return result
