# step 4: fix a timetable after a disruption by searching chains of moves with dfs / iddfs

import time
from dataclasses import dataclass, field

from .constraints import Grid, domain, fits_alone, score

BUMP_COST = 3.0  # makes the search prefer a free spot over kicking someone out, all else equal


@dataclass
class Step:
    sid: str
    old: object  # Spot or None
    new: object  # Spot or None
    why: str     # "displaced", "bumped" or "no room left"


@dataclass
class RepairPlan:
    method: str
    found: bool                 # true if every hit session got a new home
    timetable: dict
    steps: list = field(default_factory=list)
    unplaced: list = field(default_factory=list)
    hit: list = field(default_factory=list)
    bumps: int = 0
    nodes: int = 0
    seconds: float = 0.0
    score: float = 0.0

    # sessions that ended up somewhere different from the original timetable
    def moved(self, original):
        return [sid for sid, spot in original.items() if self.timetable.get(sid) != spot]


class _Budget(Exception):
    pass


# sessions that can't stay where they are because of the disruption
def hit_sessions(problem, tt, dis):
    return [sid for sid, spot in tt.items() if not fits_alone(problem, problem.by_id[sid], spot, dis)]


class _Search:
    # holds the state shared by one repair search
    def __init__(self, problem, tt, dis, max_branch, node_limit, plain_order):
        self.problem = problem
        self.tt = dict(tt)
        self.grid = Grid(problem, self.tt)
        self.dis = dis
        self.max_branch = max_branch
        self.node_limit = node_limit
        self.plain_order = plain_order
        self.nodes = 0
        self.spots = {}

    # legal spots of a session under the disruption (cached)
    def spots_for(self, sid):
        if sid not in self.spots:
            self.spots[sid] = domain(self.problem, self.problem.by_id[sid], self.dis)
        return self.spots[sid]

    # possible next steps for a homeless session: free spots and spots that need one bump
    def options(self, sid, moved, allow_bump):
        s = self.problem.by_id[sid]
        free, bumpy = [], []
        for spot in self.spots_for(sid):
            who = self.grid.blockers(s, spot)
            if not who:
                free.append((spot, None))
            elif allow_bump and len(who) == 1:
                victim = next(iter(who))
                if victim not in moved:
                    bumpy.append((spot, victim))
        if self.plain_order:
            # plain dfs just walks the spots in calendar order, free or not
            opts = free + bumpy[: self.max_branch]
            opts.sort(key=lambda o: (o[0].day, o[0].period, o[0].room))
            return opts
        bumpy = bumpy[: self.max_branch * 2]
        return sorted(free + bumpy, key=lambda o: self.rank(sid, o))

    # how good a step looks: resulting soft score, plus a cost for bumping
    def rank(self, sid, option):
        spot, victim = option
        cand = dict(self.tt)
        if victim is not None:
            del cand[victim]
        cand[sid] = spot
        return score(self.problem, cand) + (BUMP_COST if victim else 0.0)

    # depth first search, yields (timetable, steps) for every full repair it finds
    def dfs(self, homeless, bumps_left, moved, steps):
        if not homeless:
            yield dict(self.tt), list(steps)
            return
        self.nodes += 1
        if self.nodes > self.node_limit:
            raise _Budget
        sid, rest = homeless[0], homeless[1:]
        s = self.problem.by_id[sid]
        for spot, victim in self.options(sid, moved, bumps_left > 0):
            if victim is not None:
                vs = self.problem.by_id[victim]
                vspot = self.tt.pop(victim)
                self.grid.remove(vs, vspot)
            self.tt[sid] = spot
            self.grid.place(s, spot)
            steps.append(Step(sid, None, spot, ""))
            if victim is not None:
                steps.append(Step(victim, vspot, None, "bumped"))
                nxt = rest + [victim]
                yield from self.dfs(nxt, bumps_left - 1, moved | {sid, victim}, steps)
            else:
                yield from self.dfs(rest, bumps_left, moved | {sid}, steps)
            steps.pop()
            if victim is not None:
                steps.pop()
            self.grid.remove(s, spot)
            del self.tt[sid]
            if victim is not None:
                self.tt[victim] = vspot
                self.grid.place(vs, vspot)


# turn the raw search steps into readable steps with the right "from" spots
def _tidy_steps(original, raw, hit):
    out = []
    where = dict(original)
    for st in raw:
        if st.why == "bumped":
            continue
        old = where.get(st.sid)
        why = "displaced" if st.sid in hit else "bumped"
        out.append(Step(st.sid, old, st.new, why))
        where[st.sid] = st.new
    return out


# collect up to max_plans full repairs; iddfs only keeps plans with the fewest bumps
def find_plans(problem, tt, dis, method="iddfs", max_bumps=3, max_plans=1,
               max_branch=8, node_limit=3000):
    start = time.perf_counter()
    hit = hit_sessions(problem, tt, dis)
    base = {sid: spot for sid, spot in tt.items() if sid not in hit}
    plans = []
    nodes = 0

    limits = range(max_bumps + 1) if method == "iddfs" else [max_bumps]
    for limit in limits:
        search = _Search(problem, base, dis, max_branch, node_limit, plain_order=(method == "dfs"))
        try:
            for new_tt, raw in search.dfs(list(hit), limit, frozenset(), []):
                steps = _tidy_steps(tt, raw, set(hit))
                bumps = sum(1 for st in steps if st.why == "bumped")
                plans.append(RepairPlan(method, True, new_tt, steps, [], hit, bumps))
                if len(plans) >= max_plans:
                    break
        except _Budget:
            pass
        nodes += search.nodes
        if plans:
            break

    secs = time.perf_counter() - start
    for pl in plans:
        pl.nodes, pl.seconds = nodes, secs
        pl.score = score(problem, pl.timetable)
    return plans, nodes, hit


# best effort repair: try to fix everything, otherwise fix what it can one session at a time
def repair(problem, tt, dis, method="iddfs", max_bumps=3, max_plans=1, **kw):
    start = time.perf_counter()
    plans, nodes, hit = find_plans(problem, tt, dis, method, max_bumps, max_plans, **kw)
    if plans:
        return plans

    # no full repair, so place sessions one by one and give up on the ones that won't fit
    current = {sid: spot for sid, spot in tt.items() if sid not in hit}
    steps, unplaced = [], []
    for sid in hit:
        trial = dict(current)
        trial[sid] = tt[sid]
        part, n, _ = find_plans(problem, trial, dis, method, max_bumps, 1, **kw)
        nodes += n
        if part:
            current = part[0].timetable
            steps.extend(st for st in part[0].steps)
        else:
            unplaced.append(sid)
            steps.append(Step(sid, tt[sid], None, "no room left"))
    bumps = sum(1 for st in steps if st.why == "bumped")
    plan = RepairPlan(method, False, current, steps, unplaced, hit, bumps, nodes,
                      time.perf_counter() - start, score(problem, current))
    return [plan]


# the single best plan (lowest soft score) for a disruption
def best_repair(problem, tt, dis, method="iddfs", **kw):
    plans = repair(problem, tt, dis, method, **kw)
    return min(plans, key=lambda p: (len(p.unplaced), p.score))
