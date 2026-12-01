from dataclasses import dataclass

from ..model import ContractError, identifier, integer, mapping, sequence, strings
from .contracts import ItemAssessment


@dataclass(frozen=True)
class ClauseVersion:
    active: int
    topic: str
    document_class: str
    needed: frozenset


def settings(raw):
    by_term = {}
    for row in sequence(raw.get('clause_heads',[]),'clause registry',90):
        bill = mapping(row,'clause head')
        code = identifier(bill['ref'],'clause ref') if 'ref' in bill else ''
        if not code or code in by_term:
            raise ContractError('DUPLICATE_CLAUSE_HEAD')
        by_term[code] = ClauseVersion(integer(bill.get('revision'),'clause revision',1),
                                      identifier(bill.get('topic','all'),'topic'),
                                      identifier(bill.get('kind','standard'),'clause class'),
                                      frozenset(strings(bill.get('required_roles',[]),'required roles')))
    return by_term


def chain(first, bindings, request):
    queue = [first]
    visited = set()
    while queue:
        leaf = queue.pop()
        key = identifier(leaf.get('ref'),'referenced clause')
        revision = integer(leaf.get('revision'),'referenced revision',1)
        dependency = bindings.get(key)
        stamp = (key,revision)
        if stamp in visited:
            return False,'REPEATED_CLAUSE_LINK',0
        visited.add(stamp)
        if dependency is None or revision!=dependency.active or not dependency.needed.issubset(request.roles):
            return False,'CLAUSE_LINK_UNAVAILABLE',0
        related = sequence(leaf.get('requires',[]),'clause references',10)
        queue.extend(mapping(item,'linked clause') for item in related)
        if len(visited) > 20:
            return False,'CLAUSE_LINK_LIMIT',0
    return True,'',len(visited)


def reference_window(header, request):
    valid = mapping(header.get('offices',{}),'counter availability')
    offices = valid.get(request.region,valid.get('all'))
    if offices is None:
        return True
    multiple = sequence(offices,'filing windows',30)
    checked = []
    for option in multiple:
        raw = mapping(option,'filing window')
        begin = integer(raw.get('starts'),'clause starts')
        stop = integer(raw.get('ends'),'clause expires')
        if begin>=stop:
            raise ContractError('BAD_CLAUSE_FILING_DATES')
        if begin<=request.at<stop:
            checked.append(identifier(raw.get('desk'),'service desk'))
    return tuple(sorted(set(checked)))


def applies_to_account(declaration, request):
    parties = declaration.get('account_parties')
    if parties is None:
        return True
    if request.actor in strings(parties,'registered parties',35):
        return True
    permits = sequence(declaration.get('delegates',[]),'clause representatives',20)
    for permit in permits:
        holder = mapping(permit,'representative')
        if holder.get('account')!=request.actor:
            continue
        ends = integer(holder.get('valid_until'),'representation expiry')
        badge = holder.get('accepted_role')
        if ends>request.at and badge in request.roles:
            return True
    return False


def emergency_exceptions(memo, request):
    exceptions = sequence(memo.get('temporary_stops',[]),'administrative pauses',30)
    for emergency in exceptions:
        event = mapping(emergency,'pause')
        still_live = integer(event.get('until'),'pause expiry')>request.at
        granted = set(strings(event.get('exempt',[]),'permitted identities'))
        if still_live and request.region==event.get('region') and request.actor not in granted:
            return True
    return False


def check(row, request, policy, lane):
    attrs = row['attributes']
    source = attrs.get('clause')
    if source is None:
        return ItemAssessment(details={'support':'standalone_clause'})
    memo = mapping(source,'clause source')
    if not applies_to_account(memo,request):
        return ItemAssessment.refuse('CLAUSE_LINK_UNAVAILABLE')
    if emergency_exceptions(memo,request):
        return ItemAssessment.refuse('CLAUSE_LINK_UNAVAILABLE')
    desks = reference_window(memo,request)
    if not desks:
        return ItemAssessment.refuse('CLAUSE_FILING_WINDOW_CLOSED')
    ref = identifier(memo.get('ref'),'clause reference')
    declaration = policy.get(ref)
    if declaration is None or declaration.active!=row['revision']:
        return ItemAssessment.refuse('CLAUSE_LINK_UNAVAILABLE')
    topic = request.facets.get('lease_topic')
    if topic and declaration.topic not in (topic,'all'):
        return ItemAssessment.refuse('CLAUSE_TOPIC_DIFFERS')
    valid, reason, chain_size = chain(memo | {'revision':row['revision']},policy,request)
    if not valid:
        return ItemAssessment.refuse(reason)
    authority = {'amendment':1.16,'standard':1.0,'guidance':.83}.get(declaration.document_class,.85)
    return ItemAssessment(authority,{'support':'version_checked','referenced_count':chain_size,
                                     'clause_kind':declaration.document_class,'filing_desks':list(desks) if isinstance(desks,tuple) else []})
