"""Compact model-only wire format; canonical clients retain the rich contract."""
from typing import Annotated

from pydantic import Field

from .analysis_schema import FrozenContract,Nonempty
from .analysis_validation import Fact,Subtopic,Short,Ids,SummaryClaim,closed,normalized,fail


class WireSubtopic(Subtopic):
    text: Annotated[Nonempty,Field(max_length=50)]


class WireTopic(FrozenContract):
    end_segment_id: Nonempty
    title: Short
    title_evidence_ids: Ids
    subtopics: Annotated[tuple[WireSubtopic,...],Field(min_length=1,max_length=3)]
    claims: Annotated[tuple[Fact,...],Field(min_length=1,max_length=10)]


class WireBatch(FrozenContract):
    chapters: Annotated[tuple[WireTopic,...],Field(min_length=1,max_length=12)]


class WireSummary(FrozenContract):
    # Claims retain their source/fact ledger; keyword evidence is deterministic.
    claims: Annotated[tuple[SummaryClaim,...],Field(min_length=1,max_length=20)]
    keywords: Annotated[tuple[Short,...],Field(min_length=1,max_length=15)]


def expand_wire(value,owned,vocabulary):
    """Reuse each supported assertion verbatim; derive keyword evidence by span."""
    value=closed(WireBatch,value)
    positions={row.id:i for i,row in enumerate(owned)}
    begin=0;chapters=[]
    for part in value.chapters:
        end=positions.get(part.end_segment_id,-1)+1
        if not begin<end<=len(owned):fail('PARTITION_INVALID','목차 경계가 소유 가능한 원문 순서와 다릅니다.')
        rows=owned[begin:end]
        keywords=[]
        for text in vocabulary(rows):
            evidence=[row.id for row in rows if normalized(text) in normalized(row.text)]
            if not evidence:continue
            keywords.append(dict(text=text,evidence_ids=evidence))
            if len(keywords)==8:break
        if not keywords:fail('NO_SUPPORTED_KEYWORDS','해당 목차에서 원문 키워드 후보를 찾지 못했습니다.')
        facts=[claim.model_dump(mode='json') for claim in part.claims]
        chapters.append(dict(end_segment_id=part.end_segment_id,title=part.title,
            title_evidence_ids=list(part.title_evidence_ids),
            subtopics=[item.model_dump(mode='json') for item in part.subtopics],
            summary_claims=[{key:value for key,value in fact.items() if key!='priority'} for fact in facts],
            key_facts=facts,keyword_candidates=keywords))
        begin=end
    if begin!=len(owned):fail('PARTITION_INCOMPLETE','목차에서 빠진 원문이 있습니다.')
    return dict(chapters=chapters)
