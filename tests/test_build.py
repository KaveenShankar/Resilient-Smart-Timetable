# tests for the loader, the hard rules and the csp solver

import json
from pathlib import Path

from timetable.constraints import Grid, clash, domain, fits_alone, hard_violations, penalty
from timetable.csp import ac3, neighbours, solve
from timetable.loader import load_problem
from timetable.models import Spot

DATA = Path(__file__).resolve().parent.parent / "data"


# write a small custom dataset to a temp file and load it
def make_problem(tmp_path, courses, rooms=None, faculty=None):
    data = {
        "days": ["Mon", "Tue"],
        "periods": ["9", "10", "11", "13"],
        "lunch_after": 2,
        "rooms": rooms or [{"id": "R1", "capacity": 50, "kind": "lecture"},
                           {"id": "L1", "capacity": 50, "kind": "lab"}],
        "sections": [{"id": "S", "size": 40}],
        "faculty": faculty or [{"id": "F", "name": "T"}],
        "courses": courses,
    }
    path = tmp_path / "mini.json"
    path.write_text(json.dumps(data))
    return load_problem(path)


def test_sessions_expanded(sample):
    assert len(sample.sessions) == sum(c.per_week for c in sample.courses.values())
    labs = [s for s in sample.sessions if s.kind == "lab"]
    assert labs and all(s.length == 2 for s in labs)


def test_lab_never_crosses_lunch(sample):
    lab = next(s for s in sample.sessions if s.kind == "lab")
    for spot in domain(sample, lab):
        assert not (spot.period <= sample.lunch_after < spot.period + 1)
        assert sample.rooms[spot.room].kind == "lab"


def test_capacity_and_teacher_off_respected(sample):
    for s in sample.sessions:
        off = sample.faculty[s.faculty].off
        for spot in domain(sample, s):
            assert sample.rooms[spot.room].capacity >= s.size
            assert (spot.day, spot.period) not in off


def test_clash_rules(sample):
    a, b = sample.sessions[0], sample.sessions[1]  # same course, so same section and teacher
    assert clash(a, Spot(0, 1, "R101"), b, Spot(0, 1, "R102"))
    assert not clash(a, Spot(0, 1, "R101"), b, Spot(0, 2, "R101"))
    assert not clash(a, Spot(0, 1, "R101"), b, Spot(1, 1, "R101"))


def test_csp_builds_valid_timetable(problem):
    tt, stats = solve(problem)
    assert stats.solved
    assert hard_violations(problem, tt) == []
    assert len(tt) == len(problem.sessions)


def test_csp_different_seeds_still_valid(sample):
    for seed in range(5):
        tt, _ = solve(sample, seed=seed)
        assert hard_violations(sample, tt) == []


def test_pinned_classes_stay_put():
    tight = load_problem(DATA / "tight_college.json")
    tt, _ = solve(tight)
    for s in tight.sessions:
        if s.pinned:
            assert (tt[s.id].day, tt[s.id].period) == tuple(s.pinned)


def test_impossible_problem_returns_none(tmp_path):
    # 9 one-hour classes for one section but only 8 periods in the week
    p = make_problem(tmp_path, [{"id": "C", "name": "c", "section": "S", "faculty": "F",
                                 "kind": "theory", "per_week": 9}])
    tt, stats = solve(p)
    assert tt is None and not stats.solved


def test_ac3_spots_dead_end(tmp_path):
    # two classes of the same section pinned to the same hour, ac-3 should catch it before searching
    p = make_problem(tmp_path, [
        {"id": "A", "name": "a", "section": "S", "faculty": "F", "kind": "theory", "per_week": 1,
         "fixed": [["Mon", 0]]},
        {"id": "B", "name": "b", "section": "S", "faculty": "F", "kind": "theory", "per_week": 1,
         "fixed": [["Mon", 0]]},
    ])
    doms = {s.id: domain(p, s) for s in p.sessions}
    ok, _ = ac3(p, doms, neighbours(p))
    assert not ok
    tt, stats = solve(p)
    assert tt is None and stats.nodes == 0


def test_ac3_prunes_on_tight_data():
    tight = load_problem(DATA / "tight_college.json")
    _, stats = solve(tight)
    assert stats.ac3_removed > 0


def test_grid_detects_blockers(sample):
    s = sample.sessions[0]
    g = Grid(sample, {s.id: Spot(0, 1, "R101")})
    other = sample.sessions[1]
    assert g.blockers(other, Spot(0, 1, "R102")) == {s.id}
    assert g.is_free(other, Spot(0, 2, "R102"))
    g.remove(s, Spot(0, 1, "R101"))
    assert g.is_free(other, Spot(0, 1, "R102"))


def test_penalty_counts_gaps_and_early(sample):
    a, b = sample.sessions[0], sample.sessions[3]  # different courses, same section
    tt = {a.id: Spot(0, 0, "R101"), b.id: Spot(0, 2, "R101")}
    total, parts = penalty(sample, tt)
    assert parts["early"] > 0
    assert parts["section_gap"] > 0
    assert total == round(sum(parts.values()), 3)


def test_fits_alone_rejects_wrong_room(sample):
    theory = next(s for s in sample.sessions if s.kind == "theory")
    assert not fits_alone(sample, theory, Spot(1, 1, "LAB1"))
