# shared test fixtures: both datasets, built and polished once per test run

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from timetable.csp import solve  # noqa: E402
from timetable.hill_climb import climb_with_restarts  # noqa: E402
from timetable.loader import load_problem  # noqa: E402


@pytest.fixture(scope="session", params=["sample_college.json", "tight_college.json"])
def problem(request):
    return load_problem(ROOT / "data" / request.param)


@pytest.fixture(scope="session")
def sample():
    return load_problem(ROOT / "data" / "sample_college.json")


# a polished timetable for the sample data, reused by the slow tests
@pytest.fixture(scope="session")
def sample_tt(sample):
    tt, _ = solve(sample, seed=1)
    return climb_with_restarts(sample, tt, restarts=2, seed=1).timetable
