import pytest

from routing.services.recommend import (
    DepartureOption,
    RouteSummary,
    best_departure,
    build_advisory,
    build_reasons,
    format_duration,
    format_miles,
    rank_routes,
    summarize,
)
from routing.services.risk import Level

L, M, H, S, N = Level.LOW, Level.MODERATE, Level.HIGH, Level.SEVERE, Level.NO_TRAVEL


def summary(no_travel=0.0, severe=0.0, high=0.0, avg=0.0, duration=36000):
    return RouteSummary(
        miles_by_level={"LOW": 100.0, "MODERATE": 0.0, "HIGH": high, "SEVERE": severe, "NO_TRAVEL": no_travel},
        avg_risk=avg,
        max_level=Level.LOW,
        worst_checkpoint_index=0,
        duration_s=duration,
    )


# ------------------------------------------------------------------ summarize


def test_summarize_weights_levels_by_owned_miles():
    s = summarize([L, M, H, S, N], [10, 20, 30, 40, 50], duration_s=7200.4)
    assert s.miles_by_level == {"LOW": 10, "MODERATE": 20, "HIGH": 30, "SEVERE": 40, "NO_TRAVEL": 50}
    assert s.avg_risk == pytest.approx((0 * 10 + 1 * 20 + 2 * 30 + 3 * 40 + 4 * 50) / 150, abs=0.005)
    assert s.max_level == N
    assert s.worst_checkpoint_index == 4
    assert s.duration_s == 7200


def test_summarize_miles_sum_to_total_and_round_to_tenths():
    owned = [12.34, 25.0, 25.0, 3.33]
    s = summarize([L, L, M, H], owned, 100)
    assert sum(s.miles_by_level.values()) == pytest.approx(sum(owned), abs=0.15)
    assert s.miles_by_level["LOW"] == 37.3


def test_summarize_first_checkpoint_of_the_worst_level_is_reported():
    assert summarize([L, S, M, S], [1, 1, 1, 1], 1).worst_checkpoint_index == 1


def test_summarize_all_low():
    s = summarize([L, L], [5, 5], 60)
    assert (s.avg_risk, s.max_level, s.worst_checkpoint_index) == (0.0, L, 0)


def test_sort_key_order_and_shape():
    s = summarize([N, S, H, M, L], [1, 2, 3, 4, 5], 600)
    assert s.sort_key == (1.0, 2.0, 3.0, s.avg_risk, 600)


# ------------------------------------------------------------------ ranking (one test per tie-break level)


def order(*summaries):
    return rank_routes(list(summaries))


def test_no_travel_guard_beats_severe_miles():
    five_no_travel = summary(no_travel=5, severe=0)
    one_severe = summary(no_travel=0, severe=1)
    assert order(five_no_travel, one_severe) == [1, 0]  # without the guard route 0 would win


def test_severe_miles_decide_before_high_miles():
    assert order(summary(severe=2, high=0), summary(severe=1, high=90)) == [1, 0]


def test_high_miles_decide_when_severe_ties():
    assert order(summary(high=30), summary(high=5.1), summary(high=5.2)) == [1, 2, 0]


def test_average_risk_decides_when_miles_tie():
    assert order(summary(avg=0.40), summary(avg=0.31), summary(avg=0.35)) == [1, 2, 0]


def test_duration_decides_last():
    assert order(summary(duration=5000), summary(duration=4000)) == [1, 0]


def test_exact_ties_keep_input_order():
    assert order(summary(), summary(), summary()) == [0, 1, 2]


def test_lexicographic_not_weighted():
    # a route with huge average risk but fewer severe miles still wins
    assert order(summary(severe=1, avg=0.01), summary(severe=0, avg=3.9, duration=999999)) == [1, 0]


def test_float_noise_below_tolerance_is_a_tie():
    a = summarize([L, S], [50.0, 0.04], 1000)  # 0.04 mi of severe rounds to 0.0
    b = summarize([L, L], [50.0, 0.04], 1000)
    assert a.sort_key[1] == b.sort_key[1] == 0.0
    assert order(a, b) == [0, 1]


# ------------------------------------------------------------------ reasons


def reasons(*pairs):
    ranked = sorted(pairs, key=lambda p: p[1].sort_key)
    return build_reasons(ranked)


def test_reason_names_no_travel_guard():
    r = reasons(("A", summary(no_travel=5.0)), ("B", summary(severe=1.0)))
    assert r[0] == "Route B has 0 No-Travel miles vs 5 on Route A."


def test_reason_severe_miles_matches_spec_wording():
    r = reasons(("A", summary(severe=42.0)), ("B", summary(severe=0.0)))
    assert r[0] == "Route B has 0 Severe miles vs 42 on Route A."


def test_reason_high_miles_notes_tied_severe():
    r = reasons(("A", summary(high=30.0)), ("B", summary(high=4.5)), ("C", summary(high=12.0)))
    assert r[0] == "All routes tie on Severe miles; Route B has 4.5 High miles vs 12 on Route C."


def test_reason_average_risk_all_tie_on_miles():
    r = reasons(("A", summary(avg=0.50)), ("B", summary(avg=0.45)), ("C", summary(avg=0.31)))
    assert r[0] == "All routes tie on Severe and High miles; Route C has the lowest average risk (0.31 vs 0.45 on Route B)."


def test_reason_partial_tie_names_the_runner_up():
    r = reasons(("A", summary(severe=5)), ("B", summary(high=1.0, avg=0.2)), ("C", summary(high=1.0, avg=0.1)))
    assert r[0] == "Route C ties Route B on Severe and High miles; Route C has the lowest average risk (0.10 vs 0.20 on Route B)."


def test_reason_duration_when_everything_else_ties():
    r = reasons(("A", summary(duration=15000)), ("B", summary(duration=14400)))
    assert r[0] == "All routes tie on Severe and High miles and average risk; Route B is the fastest (4h 00m vs 4h 10m on Route A)."


def test_reason_non_zero_no_travel_tie_is_mentioned():
    r = reasons(("A", summary(no_travel=3.0, severe=2.0)), ("B", summary(no_travel=3.0, severe=1.0)))
    assert r[0] == "All routes tie on No-Travel miles; Route B has 1 Severe miles vs 2 on Route A."


def test_reason_total_tie_and_single_route():
    r = reasons(("A", summary()), ("B", summary()))
    assert r[0] == "All routes tie on every criterion; Route A is listed first."
    assert build_reasons([("A", summary())])[0] == "Route A is the only route available."


def test_second_reason_describes_the_winner():
    r = reasons(("A", summary(severe=42.0)), ("B", summary(high=7.5, avg=0.31, duration=3 * 3600 + 5 * 60)))
    assert r[1] == "Route B: 0 Severe and 7.5 High miles, average risk 0.31, 3h 05m driving time."


# ------------------------------------------------------------------ advisory


@pytest.mark.parametrize(
    "kwargs, level",
    [({"no_travel": 0.1}, "no_travel"), ({"no_travel": 0.1, "severe": 9}, "no_travel"), ({"severe": 0.1}, "caution"), ({"high": 50}, "clear"), ({}, "clear")],
)
def test_advisory_level(kwargs, level):
    advisory = build_advisory("B", summary(**kwargs))
    assert advisory["level"] == level
    assert "Route B" in advisory["message"]


def test_advisory_messages_quote_miles():
    assert "5 miles of No-Travel" in build_advisory("A", summary(no_travel=5.0))["message"]
    assert "8.4 miles of Severe" in build_advisory("A", summary(severe=8.4))["message"]


# ------------------------------------------------------------------ departure advisor


def test_best_departure_is_first_minimal_option():
    options = [
        DepartureOption(0, "A", summary(severe=8.4)),
        DepartureOption(2, "B", summary(severe=0.0, high=10)),
        DepartureOption(4, "B", summary(severe=0.0, high=10)),  # equal: the earlier offset wins
        DepartureOption(6, "C", summary(severe=0.0, high=12)),
    ]
    assert best_departure(options).offset_h == 2


def test_best_departure_prefers_no_travel_free():
    options = [DepartureOption(0, "A", summary(no_travel=1)), DepartureOption(2, "A", summary(severe=40))]
    assert best_departure(options).offset_h == 2


# ------------------------------------------------------------------ formatting


@pytest.mark.parametrize("value, text", [(0, "0"), (42.0, "42"), (8.4, "8.4"), (0.04, "0"), (12.55, "12.6"), (100.0, "100")])
def test_format_miles(value, text):
    assert format_miles(value) == text


@pytest.mark.parametrize("seconds, text", [(0, "0h 00m"), (3600, "1h 00m"), (56693, "15h 45m"), (59, "0h 01m")])
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text
