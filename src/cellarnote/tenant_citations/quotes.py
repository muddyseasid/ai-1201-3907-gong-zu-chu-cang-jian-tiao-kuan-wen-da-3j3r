from dataclasses import dataclass
from hashlib import sha256

from ..model import ContractError, integer, number
from .contracts import canonical_order, render


@dataclass(frozen=True)
class CitationPolicy:
    min_passage: float
    budget: int
    per_doc: int
    requested_characters: int
    minimum_matches: int
    pageable: bool


def configure(rule):
    params = rule.settings
    pageable = params.get('pageable', True)
    if type(pageable) is not bool:
        raise ContractError('pageable: BOOLEAN_REQUIRED')
    return CitationPolicy(number(params.get('min_passage', .08), 'min passage'),
                          integer(params.get('character_budget', 420), 'character budget', 16, 2400),
                          integer(params.get('per_document', 1), 'per_document', 1, 4),
                          integer(params.get('maximum_quote',240),'maximum quote',16,2400),
                          integer(params.get('minimum_overlap',0),'minimum overlap',0,50),
                          pageable)


def claim(row, evidence, current):
    if evidence.get('type') != 'passage':
        return None
    begin, end = evidence['begin'], evidence['end']
    if begin < 0 or begin >= end or end > len(row['body']):
        return None
    fragment = row['body'][begin:end]
    return {'document': row['key'], 'revision': row['revision'], 'version': current,
            'start': begin, 'end': end, 'quote': fragment, 'digest': sha256(fragment.encode()).hexdigest()}


def source_coverage(citations):
    usage = {}
    for quote in citations:
        identity = (quote['document'],quote['revision'])
        record = usage.setdefault(identity, {'id':identity[0],'revision':identity[1], 'used_spans':0,'characters':0})
        record['used_spans'] += 1
        record['characters'] += quote['end']-quote['start']
    return sorted(usage.values(),key=lambda found:(found['id'],found['revision']))


def accept_quote(piece, remaining, rule):
    return (piece.get('match',0)>=rule.min_passage and piece.get('matched_terms',0)>=rule.minimum_matches
            and piece.get('end',0)-piece.get('begin',0)<= min(remaining,rule.requested_characters))


def omitted_reason(item, usage, budget, rule):
    anchors = [crumb for crumb in item.evidence if crumb.get('type')=='passage']
    if not anchors:
        return 'NO_PASSAGE_TRACE'
    if len(usage) >= rule.per_doc:
        return 'CITATION_COUNT_LIMIT'
    if budget < 16:
        return 'REMAINING_BUDGET_LIMIT'
    if not any(accept_quote(crumb,budget,rule) for crumb in anchors):
        return 'INSUFFICIENT_PASSAGE_SUPPORT'
    return 'DUPLICATE_OR_INVALID_PASSAGE'


def citation_focus(quotes):
    if not quotes:
        return {'first_document':None,'distinct_revisions':0,'retained_characters':0,'integrity':None}
    revisions = {(line['document'],line['revision']) for line in quotes}
    stream = sha256()
    for quote in quotes:
        context = f"{quote['document']}:{quote['revision']}:{quote['start']}:{quote['end']}:{quote['digest']}"
        stream.update(context.encode())
        stream.update(b'\x00')
    return {'first_document':quotes[0]['document'],'distinct_revisions':len(revisions),
            'retained_characters':sum(len(line['quote']) for line in quotes),'integrity':stream.hexdigest()}


def decide(snapshot, request, cohort, pool, limit, rule, offset=0):
    # 整轮一次性按规范顺序遍历：字数预算与单篇引文上限在整轮内累计消耗，
    # 原文摘要去重也跨段生效。随后只切出 offset 起的一段，保证各段合起来
    # 不漏条、不重复同一条原文；同一快照下重算结果确定，续答无需保存正文。
    emitted = set()
    remaining = rule.budget
    omitted = {}
    sequence = []
    for hit in canonical_order(pool):
        maximum = rule.per_doc
        own = []
        for piece in hit.evidence:
            if not maximum or not accept_quote(piece,remaining,rule):
                continue
            result = claim(hit.row, piece, snapshot.version)
            if result is None or len(result['quote']) > remaining or result['digest'] in emitted:
                continue
            own.append(result)
            emitted.add(result['digest'])
            remaining -= len(result['quote'])
            maximum -= 1
        if own:
            sequence.append((render(hit), own))
        else:
            cause = omitted_reason(hit,(),remaining,rule)
            omitted[cause] = omitted.get(cause,0)+1
    if offset and offset >= len(sequence):
        raise ContractError('INVALID_CONTINUATION')
    page_end = offset + limit
    page = sequence[offset:page_end]
    matches = [item for item, _ in page]
    citations = [quote for _, quotes in page for quote in quotes]
    consumed_through_page = sum(len(quote['quote']) for _, quotes in sequence[:page_end]
                                for quote in quotes)
    following = page_end if page_end < len(sequence) else None
    rationale = 'EXTRACTED_WITH_CITATIONS' if citations else 'NO_VISIBLE_SUPPORT'
    return {'items': matches, 'citations': citations, 'answer': '\n'.join(hit['quote'] for hit in citations),
            'decision': rationale, 'unused_characters': rule.budget-consumed_through_page,
            'source_coverage':source_coverage(citations),
            'omitted_support': omitted, 'focus':citation_focus(citations),
            'next_offset': following}
