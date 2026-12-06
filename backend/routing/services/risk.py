"""Pure risk classification: weather + load -> risk level (no IO).

Band edges are *inclusive on the low side*: a value that sits exactly on a shared
endpoint belongs to the higher band. The two explicit "greater than" thresholds
(rain > 1.00, snow > 3.0) are the exception: exactly 1.00 / 3.0 stay Severe.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class Level(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


# Upper bounds (exclusive) for LOW, MODERATE, HIGH, SEVERE; anything >= the last is NO_TRAVEL.
WIND_EDGES = (25.0, 35.0, 45.0, 55.0)
RAIN_EDGES = (0.10, 0.25, 0.50)  # at/above the last edge: SEVERE, until > 1.00
RAIN_NO_TRAVEL_ABOVE = 1.00
SNOW_EDGES = (0.5, 1.0, 2.0)  # at/above the last edge: SEVERE, until > 3.0
SNOW_NO_TRAVEL_ABOVE = 3.0

HEAVY_LOAD_LB = 30_000  # > this + wind 45..<55 -> No Travel
VERY_HEAVY_LOAD_LB = 40_000  # > this + wind 35..<45 -> at least Severe


@dataclass(frozen=True)
class Weather:
    """Weather at one place and time (interpolated to the ETA)."""

    wind_mph: float
    gust_mph: float = 0.0
    rain_in_hr: float = 0.0
    snow_in_hr: float = 0.0
    temp_f: float | None = None
    weather_code: int | None = None


@dataclass(frozen=True)
class CheckpointRisk:
    level: Level
    factors: dict[str, Level]  # per-factor level (wind is *after* the load rules)
    explanation: list[str]
    load_rule_applied: str | None


def _band(value: float, edges: tuple[float, ...]) -> Level:
    """Level for ``value`` given ascending exclusive upper bounds of the lower bands."""
    for level, edge in enumerate(edges):
        if value < edge:
            return Level(level)
    return Level(len(edges))


def wind_level(wind_mph: float) -> Level:
    """Base wind level before load rules: [<25, 25-35, 35-45, 45-55, >=55]."""
    return _band(wind_mph, WIND_EDGES)


def rain_level(rain_in_hr: float) -> Level:
    """[<0.10, 0.10-0.25, 0.25-0.50, 0.50-1.00 inclusive, >1.00]."""
    if rain_in_hr > RAIN_NO_TRAVEL_ABOVE:
        return Level.NO_TRAVEL
    return _band(rain_in_hr, RAIN_EDGES)


def snow_level(snow_in_hr: float) -> Level:
    """[<0.5, 0.5-1.0, 1.0-2.0, 2.0-3.0 inclusive, >3.0]."""
    if snow_in_hr > SNOW_NO_TRAVEL_ABOVE:
        return Level.NO_TRAVEL
    return _band(snow_in_hr, SNOW_EDGES)


def apply_load_rules(wind_mph: float, base: Level, load_lb: float) -> tuple[Level, str | None]:
    """Raise a wind level for heavy loads. Never lowers it.

    Returns the new level and a human description when a rule actually raised it.
    """
    level = base
    if 45 <= wind_mph < 55 and load_lb > HEAVY_LOAD_LB:
        level = max(level, Level.NO_TRAVEL)
    elif 35 <= wind_mph < 45 and load_lb > VERY_HEAVY_LOAD_LB:
        level = max(level, Level.SEVERE)
    if level == base:
        return base, None
    return level, f"Wind {wind_mph:.0f} mph + {load_lb:,.0f} lb load → {level.label}"


def worst_level(weather: Weather, load_lb: float) -> Level:
    """Just the overall level (cheap; used for the heatmap grid)."""
    wind, _ = apply_load_rules(weather.wind_mph, wind_level(weather.wind_mph), load_lb)
    return max(wind, rain_level(weather.rain_in_hr), snow_level(weather.snow_in_hr))


def classify(weather: Weather, load_lb: float) -> CheckpointRisk:
    """Classify one checkpoint: the worst of wind (with load rules), rain and snow."""
    base_wind = wind_level(weather.wind_mph)
    wind, rule = apply_load_rules(weather.wind_mph, base_wind, load_lb)
    rain = rain_level(weather.rain_in_hr)
    snow = snow_level(weather.snow_in_hr)

    explanation = [f"Wind {weather.wind_mph:.0f} mph: {base_wind.label}"]
    if weather.rain_in_hr > 0:
        explanation.append(f"Rain {weather.rain_in_hr:.2f} in/hr: {rain.label}")
    if weather.snow_in_hr > 0:
        explanation.append(f"Snow {weather.snow_in_hr:.2f} in/hr: {snow.label}")
    if weather.rain_in_hr <= 0 and weather.snow_in_hr <= 0:
        explanation.append("No precipitation")
    if rule:
        explanation.append(rule)

    return CheckpointRisk(
        level=max(wind, rain, snow),
        factors={"wind": wind, "rain": rain, "snow": snow},
        explanation=explanation,
        load_rule_applied=rule,
    )
