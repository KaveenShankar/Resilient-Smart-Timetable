# reads the college json file and turns it into a Problem

import json
from pathlib import Path

from .models import Course, Faculty, Problem, Room, Section, Session

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data" / "sample_college.json"


# load a dataset from json, check it makes sense, and expand courses into sessions
def load_problem(path=DEFAULT_DATA):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    days = raw["days"]
    periods = raw["periods"]
    lunch_after = raw.get("lunch_after", -1)

    rooms = {r["id"]: Room(r["id"], int(r["capacity"]), r["kind"]) for r in raw["rooms"]}
    sections = {s["id"]: Section(s["id"], int(s["size"])) for s in raw["sections"]}

    faculty = {}
    for f in raw["faculty"]:
        off = set()
        for d in f.get("unavailable_days", []):
            di = days.index(d)
            off.update((di, p) for p in range(len(periods)))
        for d, p in f.get("unavailable_slots", []):
            off.add((days.index(d), int(p)))
        faculty[f["id"]] = Faculty(f["id"], f["name"], frozenset(off))

    courses = {}
    raw_fixed = {}
    for c in raw["courses"]:
        if c.get("fixed"):
            raw_fixed[c["id"]] = c["fixed"]
        course = Course(c["id"], c["name"], c["section"], c["faculty"], c["kind"], int(c["per_week"]))
        if course.section not in sections:
            raise ValueError(f"course {course.id} has unknown section {course.section}")
        if course.faculty not in faculty:
            raise ValueError(f"course {course.id} has unknown faculty {course.faculty}")
        if course.kind not in ("theory", "lab"):
            raise ValueError(f"course {course.id} kind must be theory or lab")
        courses[course.id] = course

    sessions = []
    for c in courses.values():
        size = sections[c.section].size
        length = 2 if c.kind == "lab" else 1
        fixed = [(days.index(d), int(p)) for d, p in raw_fixed.get(c.id, [])]
        for k in range(1, c.per_week + 1):
            pin = fixed[k - 1] if k <= len(fixed) else None
            sessions.append(Session(f"{c.id}-{k}", c.id, c.section, c.faculty, c.kind, length, size, pin))

    return Problem(days, periods, lunch_after, rooms, sections, faculty, courses, sessions)
