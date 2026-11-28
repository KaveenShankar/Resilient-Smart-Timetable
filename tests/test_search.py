# tests for hill climbing, annealing, dfs repair and the minimax stress test

from timetable.constraints import cells, hard_violations, score
from timetable.csp import solve
from timetable.dfs_repair import hit_sessions, repair
from timetable.hill_climb import anneal, climb_with_restarts, hill_climb
from timetable.minimax import StressGame, all_disruptions, damage, stress_report


def test_hill_climb_only_goes_down_and_stays_valid(problem):
    tt, _ = solve(problem, seed=2)
    res = hill_climb(problem, tt, seed=2)
    scores = [s for _, s in res.history]
    assert all(b < a for a, b in zip(scores, scores[1:]))
    assert res.end_score <= res.start_score
    assert hard_violations(problem, res.timetable) == []


def test_restarts_keep_the_best(sample):
    tt, _ = solve(sample, seed=4)
    res = climb_with_restarts(sample, tt, restarts=3, seed=4)
    assert res.end_score == min(end for _, end in res.restarts)
    assert hard_violations(sample, res.timetable) == []


def test_annealing_stays_valid(problem):
    tt, _ = solve(problem, seed=3)
    res = anneal(problem, tt, seed=3, steps=3000)
    assert res.end_score <= res.start_score
    assert hard_violations(problem, res.timetable) == []
    assert score(problem, res.timetable) == res.end_score


def test_every_repair_is_valid(sample, sample_tt):
    for dis in all_disruptions(sample, sample_tt):
        plan = repair(sample, sample_tt, dis, "iddfs")[0]
        assert hard_violations(sample, plan.timetable, dis, need_all=False) == []
        placed = set(plan.timetable) | set(plan.unplaced)
        assert placed == set(sample_tt)
        # nothing still sits on a dead cell
        for sid, spot in plan.timetable.items():
            s = sample.by_id[sid]
            for d, p in cells(s, spot):
                assert (spot.room, d, p) not in dis.dead_rooms
                assert (s.faculty, d, p) not in dis.dead_faculty


def test_untouched_classes_dont_move_without_reason(sample, sample_tt):
    dis = all_disruptions(sample, sample_tt, kinds=("room_slot",))[0]
    plan = repair(sample, sample_tt, dis, "iddfs")[0]
    hit = set(hit_sessions(sample, sample_tt, dis))
    bumped = {st.sid for st in plan.steps if st.why == "bumped"}
    assert set(plan.moved(sample_tt)) <= hit | bumped


def test_iddfs_never_uses_more_bumps_than_dfs(sample, sample_tt):
    for dis in all_disruptions(sample, sample_tt)[:60]:
        a = repair(sample, sample_tt, dis, "dfs")[0]
        b = repair(sample, sample_tt, dis, "iddfs")[0]
        if a.found and b.found:
            assert b.bumps <= a.bumps


def test_repair_works_on_tight_data():
    from pathlib import Path
    from timetable.loader import load_problem
    p = load_problem(Path(__file__).resolve().parent.parent / "data" / "tight_college.json")
    tt, _ = solve(p)
    diss = all_disruptions(p, tt)
    for dis in diss[::7]:
        plan = repair(p, tt, dis, "iddfs")[0]
        assert hard_violations(p, plan.timetable, dis, need_all=False) == []
        assert set(plan.timetable) | set(plan.unplaced) == set(tt)


def test_alphabeta_matches_plain_minimax(sample, sample_tt):
    plain = StressGame(sample, sample_tt, depth=2, alphabeta=False).run()
    pruned = StressGame(sample, sample_tt, depth=2, alphabeta=True).run()
    assert plain.value == pruned.value
    assert pruned.nodes <= plain.nodes


def test_alphabeta_matches_plain_minimax_two_attacks(sample, sample_tt):
    plain = StressGame(sample, sample_tt, depth=4, alphabeta=False, attack_width=4).run()
    pruned = StressGame(sample, sample_tt, depth=4, alphabeta=True, attack_width=4).run()
    assert plain.value == pruned.value
    assert pruned.nodes <= plain.nodes


def test_minimax_worst_case_matches_full_scan(sample, sample_tt):
    rep = stress_report(sample, sample_tt)
    game = StressGame(sample, sample_tt, depth=2).run()
    assert game.value == rep.rows[0][0]
    assert 0 <= rep.resilience <= 100
    assert rep.resilience <= rep.average


def test_damage_is_zero_when_nothing_moves(sample, sample_tt):
    from timetable.dfs_repair import RepairPlan
    plan = RepairPlan("x", True, dict(sample_tt), score=score(sample, sample_tt))
    assert damage(sample, sample_tt, score(sample, sample_tt), plan) == 0
