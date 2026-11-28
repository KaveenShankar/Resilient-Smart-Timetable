# step 1: build a clash-free timetable with backtracking (mrv + lcv + forward checking) and ac-3

import random
import time
from collections import Counter, deque
from dataclasses import dataclass

from .constraints import cells, clash, domain
from .models import NO_DISRUPTION


@dataclass
class CspStats:
    nodes: int = 0
    backtracks: int = 0
    ac3_removed: int = 0
    seconds: float = 0.0
    solved: bool = False
    gave_up: bool = False


class _TooManyNodes(Exception):
    pass


# for each session, the other sessions it can never overlap with (same teacher or same section)
def neighbours(problem):
    nbrs = {s.id: set() for s in problem.sessions}
    for a in problem.sessions:
        for b in problem.sessions:
            if a.id != b.id and (a.faculty == b.faculty or a.section == b.section):
                nbrs[a.id].add(b.id)
    return nbrs


# remove values of a that have no compatible value left in b, returns how many went
def revise(problem, domains, a, b):
    sa, sb = problem.by_id[a], problem.by_id[b]
    keep = [va for va in domains[a] if any(not clash(sa, va, sb, vb) for vb in domains[b])]
    removed = len(domains[a]) - len(keep)
    if removed:
        domains[a] = keep
    return removed


# ac-3 arc consistency over the teacher/section clash arcs, returns (still_solvable, values_removed)
def ac3(problem, domains, nbrs):
    queue = deque((a, b) for a in nbrs for b in nbrs[a])
    total = 0
    while queue:
        a, b = queue.popleft()
        gone = revise(problem, domains, a, b)
        if gone:
            total += gone
            if not domains[a]:
                return False, total
            for c in nbrs[a]:
                if c != b:
                    queue.append((c, a))
    return True, total


# mrv: pick the unassigned session with the fewest options left (ties: most neighbours)
def pick_variable(order, domains, assigned, nbrs, use_mrv):
    free = [sid for sid in order if sid not in assigned]
    if not use_mrv:
        return free[0]
    return min(free, key=lambda sid: (len(domains[sid]), -len(nbrs[sid])))


# lcv: try first the spots that knock out the fewest options for neighbours
def order_values(problem, var, domains, assigned, nbrs, use_lcv):
    values = domains[var]
    if not use_lcv:
        return list(values)
    usage = []
    for u in nbrs[var]:
        if u in assigned:
            continue
        su = problem.by_id[u]
        count = Counter()
        for v in domains[u]:
            count.update(cells(su, v))
        usage.append(count)
    s = problem.by_id[var]

    def cost(spot):
        return sum(c[cell] for c in usage for cell in cells(s, spot))

    return sorted(values, key=cost)


# after placing var at value, drop clashing values from everyone unassigned; None if someone runs dry
def forward_check(problem, var, value, domains, assigned):
    s = problem.by_id[var]
    new = dict(domains)
    new[var] = [value]
    for sid, vals in domains.items():
        if sid == var or sid in assigned:
            continue
        other = problem.by_id[sid]
        kept = [v for v in vals if not clash(other, v, s, value)]
        if not kept:
            return None
        if len(kept) != len(vals):
            new[sid] = kept
    return new


# solve the timetable csp, returns (timetable dict or None, stats)
def solve(problem, seed=None, use_ac3=True, use_mrv=True, use_lcv=True, use_fc=True,
          dis=NO_DISRUPTION, node_limit=50000):
    stats = CspStats()
    start = time.perf_counter()
    rng = random.Random(seed)

    order = [s.id for s in problem.sessions]
    domains = {s.id: domain(problem, s, dis) for s in problem.sessions}
    if seed is not None:
        rng.shuffle(order)
        for vals in domains.values():
            rng.shuffle(vals)
    nbrs = neighbours(problem)

    if any(not vals for vals in domains.values()):
        stats.seconds = time.perf_counter() - start
        return None, stats

    if use_ac3:
        ok, stats.ac3_removed = ac3(problem, domains, nbrs)
        if not ok:
            stats.seconds = time.perf_counter() - start
            return None, stats

    assigned = {}

    # plain recursive backtracking over the current domains
    def backtrack(doms):
        if len(assigned) == len(order):
            return dict(assigned)
        stats.nodes += 1
        if stats.nodes > node_limit:
            raise _TooManyNodes
        var = pick_variable(order, doms, assigned, nbrs, use_mrv)
        for value in order_values(problem, var, doms, assigned, nbrs, use_lcv):
            if use_fc:
                pruned = forward_check(problem, var, value, doms, assigned)
                if pruned is None:
                    continue
            else:
                s = problem.by_id[var]
                if any(clash(s, value, problem.by_id[a], v) for a, v in assigned.items()):
                    continue
                pruned = doms
            assigned[var] = value
            found = backtrack(pruned)
            if found:
                return found
            del assigned[var]
            stats.backtracks += 1
        return None

    try:
        result = backtrack(domains)
    except _TooManyNodes:
        result = None
        stats.gave_up = True

    stats.solved = result is not None
    stats.seconds = time.perf_counter() - start
    return result, stats
