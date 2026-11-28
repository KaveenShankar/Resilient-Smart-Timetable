# step 2: polish the timetable with hill climbing (random restarts) and simulated annealing

import math
import random
import time
from dataclasses import dataclass, field

from .constraints import Grid, clash, domain, fits_alone, score
from .csp import solve
from .models import NO_DISRUPTION


@dataclass
class PolishResult:
    method: str
    timetable: dict
    start_score: float
    end_score: float
    evaluations: int = 0
    seconds: float = 0.0
    history: list = field(default_factory=list)   # (evaluations so far, current score)
    restarts: list = field(default_factory=list)  # (start score, end score) per restart


# all legal spots for each session under the current disruption, worked out once
def legal_spots(problem, dis=NO_DISRUPTION):
    return {s.id: domain(problem, s, dis) for s in problem.sessions}


# checks a move keeps every hard rule, move is ("move", sid, spot) or ("swap", a, b)
def is_valid(problem, tt, grid, move, dis=NO_DISRUPTION):
    if move[0] == "move":
        _, sid, spot = move
        if tt[sid] == spot:
            return False
        return grid.is_free(problem.by_id[sid], spot, ignore={sid})
    _, a, b = move
    sa, sb = problem.by_id[a], problem.by_id[b]
    pa, pb = tt[a], tt[b]
    if sa.length != sb.length or sa.course == sb.course:
        return False
    if not fits_alone(problem, sa, pb, dis) or not fits_alone(problem, sb, pa, dis):
        return False
    if clash(sa, pb, sb, pa):
        return False
    return grid.is_free(sa, pb, ignore={a, b}) and grid.is_free(sb, pa, ignore={a, b})


# new timetable dict with the move done (old one is left alone)
def apply_move(tt, move):
    new = dict(tt)
    if move[0] == "move":
        new[move[1]] = move[2]
    else:
        _, a, b = move
        new[a], new[b] = tt[b], tt[a]
    return new


# every possible move and swap from this timetable (not checked yet)
def all_moves(problem, tt, spots):
    moves = [("move", sid, spot) for sid in tt for spot in spots[sid]]
    ids = list(tt)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if problem.by_id[a].length == problem.by_id[b].length:
                moves.append(("swap", a, b))
    return moves


# first-choice hill climbing: take the first improving neighbour, stop at a local optimum
def hill_climb(problem, tt, dis=NO_DISRUPTION, seed=0, max_steps=500, spots=None):
    rng = random.Random(seed)
    spots = spots or legal_spots(problem, dis)
    start = time.perf_counter()
    current = dict(tt)
    cur = score(problem, current)
    res = PolishResult("hill climbing", current, cur, cur, history=[(0, cur)])
    grid = Grid(problem, current)

    for _ in range(max_steps):
        moves = all_moves(problem, current, spots)
        rng.shuffle(moves)
        better = False
        for m in moves:
            if not is_valid(problem, current, grid, m, dis):
                continue
            cand = apply_move(current, m)
            res.evaluations += 1
            sc = score(problem, cand)
            if sc < cur - 1e-9:
                current, cur = cand, sc
                grid = Grid(problem, current)
                res.history.append((res.evaluations, cur))
                better = True
                break
        if not better:
            break

    res.timetable, res.end_score = current, cur
    res.seconds = time.perf_counter() - start
    return res


# hill climbing from several different csp starts, keeps the best one
def climb_with_restarts(problem, start_tt=None, restarts=5, seed=0, dis=NO_DISRUPTION):
    t0 = time.perf_counter()
    spots = legal_spots(problem, dis)
    best = None
    log = []
    total_evals = 0
    history = []
    for r in range(restarts):
        if r == 0 and start_tt is not None:
            init = start_tt
        else:
            init, _ = solve(problem, seed=seed + r + 1, dis=dis)
            if init is None:
                continue
        run = hill_climb(problem, init, dis, seed=seed + r, spots=spots)
        log.append((run.start_score, run.end_score))
        history.extend((total_evals + e, s) for e, s in run.history)
        total_evals += run.evaluations
        if best is None or run.end_score < best.end_score:
            best = run
    best.method = "hill climbing + random restarts"
    best.restarts = log
    best.start_score = log[0][0]
    best.evaluations = total_evals
    best.history = history
    best.seconds = time.perf_counter() - t0
    return best


# simulated annealing: random neighbours, sometimes accepts worse ones while it's still "hot"
def anneal(problem, tt, dis=NO_DISRUPTION, seed=0, steps=15000, t_start=6.0, cooling=0.9996, t_min=0.02):
    rng = random.Random(seed)
    spots = legal_spots(problem, dis)
    start = time.perf_counter()
    current = dict(tt)
    cur = score(problem, current)
    best, best_score = current, cur
    res = PolishResult("simulated annealing", current, cur, cur, history=[(0, cur)])
    grid = Grid(problem, current)
    ids = list(current)
    same_len = {sid: [o for o in ids if o != sid and problem.by_id[o].length == problem.by_id[sid].length]
                for sid in ids}
    temp = t_start

    for _ in range(steps):
        temp = max(t_min, temp * cooling)
        sid = rng.choice(ids)
        if rng.random() < 0.6:
            s = problem.by_id[sid]
            free = [sp for sp in spots[sid] if sp != current[sid] and grid.is_free(s, sp, ignore={sid})]
            if not free:
                continue
            m = ("move", sid, rng.choice(free))
        else:
            if not same_len[sid]:
                continue
            m = ("swap", sid, rng.choice(same_len[sid]))
        if not is_valid(problem, current, grid, m, dis):
            continue
        cand = apply_move(current, m)
        res.evaluations += 1
        sc = score(problem, cand)
        delta = sc - cur
        if delta < 0 or rng.random() < math.exp(-delta / temp):
            current, cur = cand, sc
            grid = Grid(problem, current)
            if cur < best_score - 1e-9:
                best, best_score = current, cur
        if res.evaluations % 25 == 0:
            res.history.append((res.evaluations, cur))

    res.timetable, res.end_score = best, best_score
    res.seconds = time.perf_counter() - start
    return res
