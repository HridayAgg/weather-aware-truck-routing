"""Pure time-along-route profile and FMCSA Hours-of-Service rest insertion."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

HOUR_S = 3600.0
BREAK_AFTER_DRIVING_S = 8 * HOUR_S  # 30-minute break after 8 h of driving
BREAK_S = 30 * 60.0
RESET_AFTER_DRIVING_S = 11 * HOUR_S  # 10-hour off-duty reset after 11 h of driving
RESET_S = 10 * HOUR_S
EPSILON_S = 1e-6  # absorbs float noise when a checkpoint sits exactly on a rest boundary


@dataclass(frozen=True)
class Segment:
    """``seconds`` spent travelling between two vertex indices of the route shape."""

    begin_index: int
    end_index: int
    seconds: float


class Profile:
    """Monotone (mile, driving-seconds) knots with linear interpolation between them."""

    def __init__(self, miles: list[float], seconds: list[float]) -> None:
        if len(miles) != len(seconds) or not miles:
            raise ValueError("profile needs equally sized, non-empty knot lists")
        self.miles = miles
        self.seconds = seconds

    @property
    def total_miles(self) -> float:
        return self.miles[-1]

    @property
    def total_s(self) -> float:
        return self.seconds[-1]

    @classmethod
    def from_segments(cls, cum: list[float], segments: list[Segment]) -> Profile:
        """Build from timed shape segments (Valhalla maneuvers, OSRM annotations).

        ``cum`` is the cumulative distance at every shape vertex. Inside a segment time
        is spread linearly by distance, so slow city blocks and fast interstate differ.
        """
        miles = [0.0]
        seconds = [0.0]
        for seg in sorted(segments, key=lambda s: (s.begin_index, s.end_index)):
            begin, end = cum[seg.begin_index], cum[seg.end_index]
            if begin > miles[-1]:  # gap between segments: no time recorded for it
                miles.append(begin)
                seconds.append(seconds[-1])
            if end > miles[-1] or seg.seconds:
                miles.append(max(end, miles[-1]))
                seconds.append(seconds[-1] + seg.seconds)
        if cum[-1] > miles[-1]:
            miles.append(cum[-1])
            seconds.append(seconds[-1])
        return cls(miles, seconds)

    def elapsed_at(self, mile: float) -> float:
        """Driving seconds needed to reach ``mile`` (clamped to the route)."""
        return _interpolate(self.miles, self.seconds, mile)

    def mile_at(self, elapsed_s: float) -> float:
        """Inverse of :meth:`elapsed_at`."""
        return _interpolate(self.seconds, self.miles, elapsed_s)


def _interpolate(xs: list[float], ys: list[float], x: float) -> float:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_right(xs, x) - 1
    span = xs[i + 1] - xs[i]
    return ys[i] + (ys[i + 1] - ys[i]) * ((x - xs[i]) / span if span > 0 else 0.0)


@dataclass(frozen=True)
class RestEvent:
    kind: str  # "break" or "reset"
    drive_s: float  # driving seconds completed when the rest starts
    duration_s: float


@dataclass(frozen=True)
class RestStop:
    kind: str
    mile: float
    start_offset_s: float  # seconds after departure the rest begins
    duration_s: float


def rest_events(total_drive_s: float) -> list[RestEvent]:
    """FMCSA rests needed to drive ``total_drive_s`` seconds starting fresh.

    Per 11 h driving cycle: a 30 min break after 8 h, then a 10 h reset after 11 h
    (the reset also restarts the 8 h break clock). A rest at the very end is not needed.
    """
    events: list[RestEvent] = []
    cycle = 0
    while cycle * RESET_AFTER_DRIVING_S < total_drive_s - EPSILON_S:
        base = cycle * RESET_AFTER_DRIVING_S
        for kind, offset, duration in (
            ("break", BREAK_AFTER_DRIVING_S, BREAK_S),
            ("reset", RESET_AFTER_DRIVING_S, RESET_S),
        ):
            if base + offset < total_drive_s - EPSILON_S:
                events.append(RestEvent(kind, base + offset, duration))
        cycle += 1
    return events


class Timeline:
    """Wall-clock seconds-since-departure along a route, optionally with HOS rests."""

    def __init__(self, profile: Profile, hos: bool = False) -> None:
        self.profile = profile
        self.rests = rest_events(profile.total_s) if hos else []

    @property
    def driving_s(self) -> float:
        return self.profile.total_s

    @property
    def total_s(self) -> float:
        return self.driving_s + sum(r.duration_s for r in self.rests)

    def elapsed_at(self, mile: float) -> float:
        """Seconds since departure on arrival at ``mile`` (rests before it included)."""
        drive = self.profile.elapsed_at(mile)
        return drive + sum(r.duration_s for r in self.rests if r.drive_s < drive - EPSILON_S)

    def rest_stops(self) -> list[RestStop]:
        stops: list[RestStop] = []
        waited = 0.0
        for rest in self.rests:
            stops.append(RestStop(rest.kind, self.profile.mile_at(rest.drive_s), rest.drive_s + waited, rest.duration_s))
            waited += rest.duration_s
        return stops
