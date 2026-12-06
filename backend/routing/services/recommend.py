"""Pure route summaries, ranking, plain-English reasons, advisory and departure advisor.

Ranking is lexicographic on ``(no_travel_miles, severe_miles, high_miles, avg_risk, duration_s)``.
The brief orders Severe -> High -> average risk -> time; No-Travel is strictly worse than
Severe, so it leads as an explicit guard. Miles compare at 0.1 mi and risk at 0.01 so
float noise never decides a tie.
"""
from __future__ import annotations

from dataclasses import dataclass

from .risk import Level

SortKey = tuple[float, float, float, float, int]

# (label used in sentences, index into the sort key)
_TIER_LABELS = ("No-Travel", "Severe", "High", "average risk", "travel time")


@dataclass(frozen=True)
class RouteSummary:
    miles_by_level: dict[str, float]
    avg_risk: float
    max_level: Level
    worst_checkpoint_index: int
    duration_s: int

    @property
    def sort_key(self) -> SortKey:
        miles = self.miles_by_level
        return (
            miles[Level.NO_TRAVEL.name],
            miles[Level.SEVERE.name],
            miles[Level.HIGH.name],
            self.avg_risk,
            self.duration_s,
        )


@dataclass(frozen=True)
class DepartureOption:
    offset_h: int
    route_id: str
    summary: RouteSummary


def summarize(levels: list[Level], owned_miles: list[float], duration_s: float) -> RouteSummary:
    """Summarise checkpoint levels, each applying to the miles that checkpoint owns."""
    miles = {level.name: 0.0 for level in Level}
    weighted = 0.0
    for level, owned in zip(levels, owned_miles):
        miles[level.name] += owned
        weighted += int(level) * owned
    total = sum(owned_miles)
    max_level = max(levels)
    return RouteSummary(
        miles_by_level={name: round(value, 1) for name, value in miles.items()},
        avg_risk=round(weighted / total, 2) if total > 0 else 0.0,
        max_level=max_level,
        worst_checkpoint_index=levels.index(max_level),
        duration_s=round(duration_s),
    )


def rank_routes(summaries: list[RouteSummary]) -> list[int]:
    """Indices of ``summaries`` best-first; exact ties keep their original order."""
    return sorted(range(len(summaries)), key=lambda i: summaries[i].sort_key)


def best_departure(options: list[DepartureOption]) -> DepartureOption:
    """The earliest option whose best route has the minimal sort key."""
    return min(options, key=lambda option: option.summary.sort_key)


# --------------------------------------------------------------------------- wording


def format_miles(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def format_duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def build_reasons(ranked: list[tuple[str, RouteSummary]]) -> list[str]:
    """Explain a recommendation. ``ranked`` is best-first as ``(route_id, summary)`` pairs."""
    winner_id, winner = ranked[0]
    if len(ranked) == 1:
        return [f"Route {winner_id} is the only route available.", _profile_line(winner_id, winner)]

    runner_id, runner = ranked[1]
    keys = [summary.sort_key for _, summary in ranked]
    decisive = next((t for t in range(5) if keys[0][t] != keys[1][t]), None)
    if decisive is None:
        return [
            f"All routes tie on every criterion; Route {winner_id} is listed first.",
            _profile_line(winner_id, winner),
        ]

    # An all-zero No-Travel guard is not worth mentioning, so skip it unless it is non-zero.
    tied = [t for t in range(decisive) if t >= 1 or keys[0][0] > 0]
    prefix = ""
    if tied:
        parts = []
        mile_names = [_TIER_LABELS[t] for t in tied if t < 3]
        if mile_names:
            parts.append(_join(mile_names) + " miles")
        if 3 in tied:
            parts.append("average risk")
        phrase = " and ".join(parts)
        everyone = all(key[t] == keys[0][t] for key in keys for t in tied)
        prefix = f"All routes tie on {phrase}; " if everyone else f"Route {winner_id} ties Route {runner_id} on {phrase}; "

    w, o = keys[0][decisive], keys[1][decisive]
    if decisive <= 2:
        sentence = f"Route {winner_id} has {format_miles(w)} {_TIER_LABELS[decisive]} miles vs {format_miles(o)} on Route {runner_id}."
    elif decisive == 3:
        sentence = f"Route {winner_id} has the lowest average risk ({w:.2f} vs {o:.2f} on Route {runner_id})."
    else:
        sentence = f"Route {winner_id} is the fastest ({format_duration(w)} vs {format_duration(o)} on Route {runner_id})."
    return [prefix + sentence, _profile_line(winner_id, winner)]


def _profile_line(route_id: str, summary: RouteSummary) -> str:
    miles = summary.miles_by_level
    return (
        f"Route {route_id}: {format_miles(miles['SEVERE'])} Severe and {format_miles(miles['HIGH'])} High miles, "
        f"average risk {summary.avg_risk:.2f}, {format_duration(summary.duration_s)} driving time."
    )


def build_advisory(route_id: str, summary: RouteSummary) -> dict[str, str]:
    miles = summary.miles_by_level
    if miles["NO_TRAVEL"] > 0:
        return {
            "level": "no_travel",
            "message": (
                f"Route {route_id}, the best option, still has {format_miles(miles['NO_TRAVEL'])} miles of "
                "No-Travel conditions for this load. Do not dispatch at this departure time."
            ),
        }
    if miles["SEVERE"] > 0:
        return {
            "level": "caution",
            "message": (
                f"Route {route_id} has {format_miles(miles['SEVERE'])} miles of Severe conditions. "
                "Proceed with caution and consider a different departure time."
            ),
        }
    return {"level": "clear", "message": f"No Severe or No-Travel conditions are forecast along Route {route_id}."}
