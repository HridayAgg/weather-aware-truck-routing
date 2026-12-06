import pytest

from routing.services.risk import (
    Level,
    Weather,
    apply_load_rules,
    classify,
    rain_level,
    snow_level,
    wind_level,
    worst_level,
)

L, M, H, S, N = Level.LOW, Level.MODERATE, Level.HIGH, Level.SEVERE, Level.NO_TRAVEL


@pytest.mark.parametrize(
    "wind, expected",
    [
        (0, L), (24.99, L), (25, M), (34.99, M), (35, H), (44.99, H),
        (45, S), (54.99, S), (55, N), (55.01, N), (120, N),
    ],
)
def test_wind_boundaries(wind, expected):
    assert wind_level(wind) == expected


@pytest.mark.parametrize(
    "rain, expected",
    [
        (0, L), (0.0999, L), (0.10, M), (0.2499, M), (0.25, H), (0.4999, H),
        (0.50, S), (0.75, S), (1.00, S), (1.0001, N), (3.0, N),
    ],
)
def test_rain_boundaries(rain, expected):
    assert rain_level(rain) == expected


@pytest.mark.parametrize(
    "snow, expected",
    [
        (0, L), (0.4999, L), (0.5, M), (0.9999, M), (1.0, H), (1.9999, H),
        (2.0, S), (2.5, S), (3.0, S), (3.0001, N), (6.0, N),
    ],
)
def test_snow_boundaries(snow, expected):
    assert snow_level(snow) == expected


@pytest.mark.parametrize(
    "wind, load, expected_level, rule_applies",
    [
        # 45 <= wind < 55 and load > 30,000 -> No Travel
        (45, 30_000, S, False),
        (45, 30_001, N, True),
        (54.99, 30_000, S, False),
        (54.99, 30_001, N, True),
        (44.99, 30_001, H, False),  # below the band: heavy but not heavy enough for rule 3
        # 35 <= wind < 45 and load > 40,000 -> Severe
        (35, 40_000, H, False),
        (35, 40_001, S, True),
        (44.99, 40_000, H, False),
        (44.99, 40_001, S, True),
        (34.99, 80_000, M, False),
        # >= 55 is No Travel for any load, already by the table
        (55, 0, N, False),
        (55, 80_000, N, False),
        # light loads never trigger the rules
        (50, 10_000, S, False),
        (40, 10_000, H, False),
    ],
)
def test_load_rules(wind, load, expected_level, rule_applies):
    level, rule = apply_load_rules(wind, wind_level(wind), load)
    assert level == expected_level
    assert (rule is not None) == rule_applies


def test_load_rule_never_lowers_a_level():
    # base level already above what the rule would give
    assert apply_load_rules(50, N, 35_000) == (N, None)


def test_load_rule_message():
    risk = classify(Weather(wind_mph=47), load_lb=34_000)
    assert risk.load_rule_applied == "Wind 47 mph + 34,000 lb load → No Travel"
    assert risk.level == N
    assert risk.factors["wind"] == N
    assert risk.explanation[0] == "Wind 47 mph: Severe"  # explanation shows the base level first
    assert risk.explanation[-1] == risk.load_rule_applied


def test_classify_takes_worst_factor_and_keeps_each_factor():
    risk = classify(Weather(wind_mph=10, rain_in_hr=0.3, snow_in_hr=0.6), load_lb=10_000)
    assert risk.level == H
    assert risk.factors == {"wind": L, "rain": H, "snow": M}
    assert risk.explanation == ["Wind 10 mph: Low", "Rain 0.30 in/hr: High", "Snow 0.60 in/hr: Moderate"]
    assert risk.load_rule_applied is None


def test_classify_dry_calm():
    risk = classify(Weather(wind_mph=12.3, gust_mph=20.1), load_lb=0)
    assert risk.level == L
    assert risk.explanation == ["Wind 12 mph: Low", "No precipitation"]


@pytest.mark.parametrize("snow, level", [(3.0, S), (3.01, N)])
def test_classify_snow_dominates(snow, level):
    assert classify(Weather(wind_mph=5, snow_in_hr=snow), 0).level == level


def test_level_ordering_and_labels():
    assert [int(x) for x in Level] == [0, 1, 2, 3, 4]
    assert Level.NO_TRAVEL.label == "No Travel"
    assert max(L, N, S) == N


@pytest.mark.parametrize(
    "weather, load",
    [
        (Weather(wind_mph=47), 34_000),
        (Weather(wind_mph=40), 45_000),
        (Weather(wind_mph=5, rain_in_hr=1.2), 0),
        (Weather(wind_mph=30, snow_in_hr=2.2), 80_000),
        (Weather(wind_mph=2), 80_000),
    ],
)
def test_worst_level_matches_classify(weather, load):
    assert worst_level(weather, load) == classify(weather, load).level
