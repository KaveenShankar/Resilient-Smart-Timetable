# step 3: stress test the timetable as a game, a disruptor (max) attacks and the scheduler (min) repairs

import math
import time
from dataclasses import dataclass, field

from .constraints import cells, score
from .dfs_repair import repair
from .models import NO_DISRUPTION, Disruption

# damage points, resilience score is 100 minus the worst-case damage
LOST_CLASS = 25.0   # a class that can't be rehomed at all
MOVED_CLASS = 2.0   # every class that had to change its slot or room
SOFT_WEIGHT = 1.0   # each point the soft penalty went up

KINDS = ("room_slot", "room_day", "slot", "faculty_day")


@dataclass
class GameResult:
    value: float
    attack: object = None      # the disruptor's best first move
    reply: object = None       # the scheduler's best answer to it
    depth: int = 2
    alphabeta: bool = True
    nodes: int = 0
    cutoffs: int = 0
    seconds: float = 0.0


@dataclass
class StressReport:
    resilience: float
    average: float
    recovered_pct: float
    rows: list = field(default_factory=list)       # (damage, disruption, plan) worst first
    slot_heat: dict = field(default_factory=dict)  # (day, period) -> worst damage when that slot dies
    room_heat: dict = field(default_factory=dict)  # room -> worst damage when it's down for a day


# every disruption that actually hits at least one class in this timetable
def all_disruptions(problem, tt, kinds=KINDS):
    used_cells, used_room_days, used_slots, fac_days = set(), set(), set(), set()
    for sid, spot in tt.items():
        s = problem.by_id[sid]
        for d, p in cells(s, spot):
            used_cells.add((spot.room, d, p))
            used_slots.add((d, p))
        used_room_days.add((spot.room, spot.day))
        fac_days.add((s.faculty, spot.day))

    out = []
    every_period = range(len(problem.periods))
    if "room_slot" in kinds:
        for room, d, p in sorted(used_cells):
            out.append(Disruption("room_slot", f"{room} out at {problem.when(d, p)}",
                                  dead_rooms=frozenset({(room, d, p)})))
    if "room_day" in kinds:
        for room, d in sorted(used_room_days):
            out.append(Disruption("room_day", f"{room} closed all {problem.days[d]}",
                                  dead_rooms=frozenset((room, d, p) for p in every_period)))
    if "slot" in kinds:
        for d, p in sorted(used_slots):
            out.append(Disruption("slot", f"no classes at {problem.when(d, p)} (event)",
                                  dead_rooms=frozenset((r, d, p) for r in problem.rooms)))
    if "faculty_day" in kinds:
        for f, d in sorted(fac_days):
            name = problem.faculty[f].name
            out.append(Disruption("faculty_day", f"{name} on leave {problem.days[d]}",
                                  dead_faculty=frozenset((f, d, p) for p in every_period)))
    return out


# damage of a repair compared to the timetable before the hit
def damage(problem, before_tt, before_score, plan):
    lost = len(plan.unplaced)
    moved = len([sid for sid in plan.moved(before_tt) if sid not in plan.unplaced])
    soft = max(0.0, plan.score - before_score)
    return round(LOST_CLASS * lost + MOVED_CLASS * moved + SOFT_WEIGHT * soft, 3)


# how many classes an attack hits right away, used to order the disruptor's moves
def _hits(problem, tt, dis):
    n = 0
    for sid, spot in tt.items():
        s = problem.by_id[sid]
        for d, p in cells(s, spot):
            if (spot.room, d, p) in dis.dead_rooms or (s.faculty, d, p) in dis.dead_faculty:
                n += 1
                break
    return n


class StressGame:
    # set up the game on a finished timetable
    def __init__(self, problem, tt, depth=2, alphabeta=True, attack_width=None,
                 reply_width=3, kinds=KINDS, method="iddfs"):
        self.problem = problem
        self.tt = tt
        self.depth = depth
        self.alphabeta = alphabeta
        self.attack_width = attack_width
        self.reply_width = reply_width
        self.kinds = kinds
        self.method = method
        self.nodes = 0
        self.cutoffs = 0
        self._plans = {}

    # disruptor's options at a state, strongest-looking first (and trimmed if a width is set)
    def attacks(self, tt, so_far):
        opts = [d for d in all_disruptions(self.problem, tt, self.kinds)
                if not (d.dead_rooms <= so_far.dead_rooms and d.dead_faculty <= so_far.dead_faculty)]
        opts.sort(key=lambda d: -_hits(self.problem, tt, d))
        if self.attack_width:
            opts = opts[: self.attack_width]
        return opts

    # scheduler's options: a few repair plans for this hit, cheapest first (cached)
    def replies(self, tt, dis):
        key = (frozenset(tt.items()), dis.dead_rooms, dis.dead_faculty)
        if key not in self._plans:
            plans = repair(self.problem, tt, dis, self.method, max_plans=self.reply_width)
            before = score(self.problem, tt)
            scored = sorted(((damage(self.problem, tt, before, p), p) for p in plans),
                            key=lambda x: x[0])
            self._plans[key] = scored
        return self._plans[key]

    # max node: the disruptor picks the attack that hurts most
    def max_value(self, tt, so_far, depth, alpha, beta):
        self.nodes += 1
        options = self.attacks(tt, so_far)
        if depth <= 0 or not options:
            return 0.0, None, None
        best, best_attack, best_reply = -math.inf, None, None
        for attack in options:
            combined = attack if so_far is NO_DISRUPTION else so_far.plus(attack)
            val, reply = self.min_value(tt, combined, depth - 1, alpha, beta)
            if val > best:
                best, best_attack, best_reply = val, attack, reply
            if self.alphabeta:
                alpha = max(alpha, best)
                if alpha >= beta:
                    self.cutoffs += 1
                    break
        return best, best_attack, best_reply

    # min node: the scheduler picks the repair that hurts least (counting later rounds too)
    def min_value(self, tt, dis, depth, alpha, beta):
        self.nodes += 1
        best, best_plan = math.inf, None
        for dmg, plan in self.replies(tt, dis):
            if depth - 1 > 0:
                later, _, _ = self.max_value(plan.timetable, dis, depth - 1, alpha - dmg, beta - dmg)
                val = dmg + later
            else:
                self.nodes += 1
                val = dmg
            if val < best:
                best, best_plan = val, plan
            if self.alphabeta:
                beta = min(beta, best)
                if alpha >= beta:
                    self.cutoffs += 1
                    break
        return best, best_plan

    # run the whole search from the starting timetable
    def run(self):
        start = time.perf_counter()
        value, attack, reply = self.max_value(self.tt, NO_DISRUPTION, self.depth, -math.inf, math.inf)
        return GameResult(value, attack, reply, self.depth, self.alphabeta,
                          self.nodes, self.cutoffs, time.perf_counter() - start)


# try every single disruption, rank them, and work out the resilience score and weak spots
def stress_report(problem, tt, kinds=KINDS, method="iddfs"):
    before = score(problem, tt)
    rows = []
    for dis in all_disruptions(problem, tt, kinds):
        plans = repair(problem, tt, dis, method, max_plans=3)
        dmg, plan = min(((damage(problem, tt, before, p), p) for p in plans), key=lambda x: x[0])
        rows.append((dmg, dis, plan))
    rows.sort(key=lambda r: -r[0])

    slot_heat, room_heat = {}, {}
    for dmg, dis, _ in rows:
        if dis.kind == "slot":
            (_, d, p) = next(iter(dis.dead_rooms))
            slot_heat[(d, p)] = max(slot_heat.get((d, p), 0.0), dmg)
        elif dis.kind == "room_day":
            room = next(iter(dis.dead_rooms))[0]
            room_heat[room] = max(room_heat.get(room, 0.0), dmg)

    worst = rows[0][0] if rows else 0.0
    avg = sum(r[0] for r in rows) / len(rows) if rows else 0.0
    recovered = 100.0 * sum(1 for r in rows if r[2].found) / len(rows) if rows else 100.0
    return StressReport(max(0.0, round(100 - worst, 1)), max(0.0, round(100 - avg, 1)),
                        round(recovered, 1), rows, slot_heat, room_heat)
