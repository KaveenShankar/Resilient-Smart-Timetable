# hard rules (must never break) and soft penalties (nice to avoid), shared by all four steps

from collections import defaultdict

from .models import NO_DISRUPTION, Spot

# soft penalty weights, tweak these to change what "a nice timetable" means
WEIGHTS = {
    "early": 2.0,        # class in the first period of the day
    "section_gap": 3.0,  # free hour stuck between two classes for a section
    "faculty_gap": 1.0,  # same thing but for a teacher
    "lopsided": 1.0,     # uneven number of classes across the week
    "repeat": 4.0,       # same course twice on one day
}


# list of (day, period) cells a session covers if it starts at this spot
def cells(session, spot):
    return [(spot.day, spot.period + i) for i in range(session.length)]


# checks every rule that only depends on this one session (room type, size, teacher free, lab block, disruption)
def fits_alone(problem, session, spot, dis=NO_DISRUPTION):
    room = problem.rooms.get(spot.room)
    if room is None:
        return False
    if session.kind == "lab" and room.kind != "lab":
        return False
    if session.kind == "theory" and room.kind != "lecture":
        return False
    if room.capacity < session.size:
        return False
    if spot.period + session.length > len(problem.periods):
        return False
    if session.pinned is not None and (spot.day, spot.period) != tuple(session.pinned):
        return False
    # a lab block can't be split by lunch
    if session.length > 1 and spot.period <= problem.lunch_after < spot.period + session.length - 1:
        return False
    off = problem.faculty[session.faculty].off
    for d, p in cells(session, spot):
        if (d, p) in off:
            return False
        if (spot.room, d, p) in dis.dead_rooms:
            return False
        if (session.faculty, d, p) in dis.dead_faculty:
            return False
    return True


# every spot a session could legally take if nothing else existed
def domain(problem, session, dis=NO_DISRUPTION):
    out = []
    for d in range(len(problem.days)):
        for p in range(len(problem.periods)):
            for r in problem.rooms:
                spot = Spot(d, p, r)
                if fits_alone(problem, session, spot, dis):
                    out.append(spot)
    return out


# true if the two placed sessions would clash (same time and share a room, teacher or section)
def clash(a, spot_a, b, spot_b):
    if spot_a.day != spot_b.day:
        return False
    a_end = spot_a.period + a.length
    b_end = spot_b.period + b.length
    if a_end <= spot_b.period or b_end <= spot_a.period:
        return False
    return spot_a.room == spot_b.room or a.faculty == b.faculty or a.section == b.section


# keeps track of who is using which room / teacher / section at each cell
class Grid:
    # build the occupancy maps from a timetable dict
    def __init__(self, problem, timetable=None):
        self.problem = problem
        self.rooms = {}
        self.teachers = {}
        self.groups = {}
        for sid, spot in (timetable or {}).items():
            self.place(problem.by_id[sid], spot)

    # the three keys a session uses at one cell
    @staticmethod
    def _keys(session, room, d, p):
        return (room, d, p), (session.faculty, d, p), (session.section, d, p)

    # mark a session as sitting at a spot
    def place(self, session, spot):
        for d, p in cells(session, spot):
            rk, fk, sk = self._keys(session, spot.room, d, p)
            self.rooms[rk] = session.id
            self.teachers[fk] = session.id
            self.groups[sk] = session.id

    # take a session off the grid
    def remove(self, session, spot):
        for d, p in cells(session, spot):
            rk, fk, sk = self._keys(session, spot.room, d, p)
            if self.rooms.get(rk) == session.id:
                del self.rooms[rk]
            if self.teachers.get(fk) == session.id:
                del self.teachers[fk]
            if self.groups.get(sk) == session.id:
                del self.groups[sk]

    # ids of sessions that are in the way of putting this session here
    def blockers(self, session, spot, ignore=()):
        found = set()
        for d, p in cells(session, spot):
            for table, key in zip((self.rooms, self.teachers, self.groups),
                                  self._keys(session, spot.room, d, p)):
                who = table.get(key)
                if who is not None and who != session.id and who not in ignore:
                    found.add(who)
        return found

    # true if nothing is in the way
    def is_free(self, session, spot, ignore=()):
        for d, p in cells(session, spot):
            for table, key in zip((self.rooms, self.teachers, self.groups),
                                  self._keys(session, spot.room, d, p)):
                who = table.get(key)
                if who is not None and who != session.id and who not in ignore:
                    return False
        return True


# list every broken hard rule in a timetable (empty list means it's valid)
def hard_violations(problem, timetable, dis=NO_DISRUPTION, need_all=True):
    issues = []
    if need_all:
        for s in problem.sessions:
            if s.id not in timetable:
                issues.append(f"{s.id} is not scheduled")
    for sid, spot in timetable.items():
        s = problem.by_id[sid]
        if not fits_alone(problem, s, spot, dis):
            issues.append(f"{sid} can't be at {problem.spot_text(spot)}")
    seen = {}
    for sid, spot in timetable.items():
        s = problem.by_id[sid]
        for d, p in cells(s, spot):
            for key, what in (((spot.room, d, p), "room"), ((s.faculty, d, p), "teacher"),
                              ((s.section, d, p), "section")):
                if key in seen and seen[key] != sid:
                    issues.append(f"{what} clash: {seen[key]} and {sid} at {problem.when(d, p)}")
                seen[key] = sid
    return issues


# total soft penalty plus a breakdown by type (lower is better)
def penalty(problem, timetable):
    parts = {k: 0.0 for k in WEIGHTS}
    sec_day = defaultdict(list)
    fac_day = defaultdict(list)
    course_day = defaultdict(int)
    load = defaultdict(lambda: [0] * len(problem.days))

    for sid, spot in timetable.items():
        s = problem.by_id[sid]
        if spot.period == 0:
            parts["early"] += 1
        for d, p in cells(s, spot):
            sec_day[(s.section, d)].append(p)
            fac_day[(s.faculty, d)].append(p)
        load[s.section][spot.day] += s.length
        course_day[(s.course, spot.day)] += 1

    for ps in sec_day.values():
        parts["section_gap"] += (max(ps) - min(ps) + 1) - len(set(ps))
    for ps in fac_day.values():
        parts["faculty_gap"] += (max(ps) - min(ps) + 1) - len(set(ps))
    for per_day in load.values():
        mean = sum(per_day) / len(per_day)
        parts["lopsided"] += sum((x - mean) ** 2 for x in per_day)
    for n in course_day.values():
        if n > 1:
            parts["repeat"] += n - 1

    weighted = {k: v * WEIGHTS[k] for k, v in parts.items()}
    return round(sum(weighted.values()), 3), weighted


# just the number, for when the breakdown isn't needed
def score(problem, timetable):
    return penalty(problem, timetable)[0]
