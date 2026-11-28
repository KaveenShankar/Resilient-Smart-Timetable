# basic data types used everywhere: rooms, faculty, sessions, spots and disruptions

from dataclasses import dataclass, field
from typing import NamedTuple


class Spot(NamedTuple):
    day: int
    period: int
    room: str


@dataclass(frozen=True)
class Room:
    id: str
    capacity: int
    kind: str  # "lecture" or "lab"


@dataclass(frozen=True)
class Faculty:
    id: str
    name: str
    off: frozenset  # set of (day, period) the teacher can't take


@dataclass(frozen=True)
class Section:
    id: str
    size: int


@dataclass(frozen=True)
class Course:
    id: str
    name: str
    section: str
    faculty: str
    kind: str  # "theory" or "lab"
    per_week: int


@dataclass(frozen=True)
class Session:
    id: str
    course: str
    section: str
    faculty: str
    kind: str
    length: int  # 1 period for theory, 2 back to back for a lab
    size: int
    pinned: tuple = None  # (day, period) if the college fixed this class in advance


@dataclass
class Problem:
    days: list
    periods: list
    lunch_after: int
    rooms: dict
    sections: dict
    faculty: dict
    courses: dict
    sessions: list
    by_id: dict = field(default_factory=dict)

    def __post_init__(self):
        self.by_id = {s.id: s for s in self.sessions}

    # nice label like "Mon 10:00" for a day/period pair
    def when(self, day, period):
        return f"{self.days[day]} {self.periods[period]}"

    # human readable text for a spot
    def spot_text(self, spot):
        if spot is None:
            return "unplaced"
        return f"{self.when(spot.day, spot.period)} {spot.room}"


@dataclass(frozen=True)
class Disruption:
    kind: str  # room_slot, room_day, slot, faculty_day
    label: str
    dead_rooms: frozenset = frozenset()    # (room, day, period) cells that can't be used
    dead_faculty: frozenset = frozenset()  # (faculty, day, period) cells where teacher is away

    # merge two disruptions into one (used when the disruptor hits twice)
    def plus(self, other):
        return Disruption(
            kind=f"{self.kind}+{other.kind}",
            label=f"{self.label} AND {other.label}",
            dead_rooms=self.dead_rooms | other.dead_rooms,
            dead_faculty=self.dead_faculty | other.dead_faculty,
        )


NO_DISRUPTION = Disruption(kind="none", label="no disruption")
