from .contracts import DisplayPolicy, demand_limit, surviving
from .continuation import issue, offset_for
from .quotes import configure, decide


def validate(policy):
    return configure(DisplayPolicy.load(policy))


def choose(snapshot, request, cohort, candidates):
    plan = DisplayPolicy.load(snapshot.policy)
    policy = configure(plan)
    eligible = surviving(candidates, plan)
    limit = demand_limit(request, plan)
    offset = offset_for(request, snapshot, policy)
    out = decide(snapshot, request, cohort, eligible, limit, policy, offset)
    following = out.pop('next_offset')
    out['continuation'] = issue(request, snapshot, following) if following is not None and policy.pageable else None
    out['below_floor'] = len(candidates)-len(eligible)
    out.setdefault('status', 'ready' if out['items'] else 'no_match')
    return out


def choose_with_metrics(snapshot, request, cohort, candidates):
    from .contracts import selection_metrics
    decision = choose(snapshot, request, cohort, candidates)
    groups = selection_metrics(surviving(candidates, DisplayPolicy.load(snapshot.policy)), decision['items'])
    return decision | {'selection_metrics': groups}
