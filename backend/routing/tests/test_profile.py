import pytest

from routing.services.geometry import cumulative_miles
from routing.services.profile import (
    BREAK_S,
    HOUR_S,
    RESET_S,
    Profile,
    RestEvent,
    Segment,
    Timeline,
    rest_events,
)


def straight_cum(n_segments, miles_each=10.0):
    return [i * miles_each for i in range(n_segments + 1)]


# ------------------------------------------------------------------ profile


def test_profile_interpolates_linearly_inside_a_segment():
    cum = [0, 10, 20, 30]
    profile = Profile.from_segments(cum, [Segment(0, 1, 600), Segment(1, 3, 600)])
    assert profile.total_s == 1200 and profile.total_miles == 30
    assert profile.elapsed_at(5) == pytest.approx(300)  # slow first segment: 10 mi in 10 min
    assert profile.elapsed_at(10) == pytest.approx(600)
    assert profile.elapsed_at(20) == pytest.approx(900)  # fast second segment: 20 mi in 10 min
    assert profile.elapsed_at(30) == pytest.approx(1200)


def test_profile_reflects_varying_speeds_not_an_average():
    # 10 slow city miles (1 h) followed by 90 interstate miles (1 h): average pace would say 5.5 h/100 mi.
    profile = Profile.from_segments([0, 10, 100], [Segment(0, 1, 3600), Segment(1, 2, 3600)])
    average_pace_eta = 10 / 100 * profile.total_s
    assert average_pace_eta == pytest.approx(720)
    assert profile.elapsed_at(10) == pytest.approx(3600)
    assert profile.elapsed_at(55) == pytest.approx(3600 + 1800)


def test_profile_clamps_outside_the_route():
    profile = Profile.from_segments([0, 10], [Segment(0, 1, 100)])
    assert profile.elapsed_at(-3) == 0
    assert profile.elapsed_at(99) == 100


def test_profile_inverse():
    profile = Profile.from_segments([0, 10, 20], [Segment(0, 1, 600), Segment(1, 2, 300)])
    for mile in (0, 2.5, 10, 14, 20):
        assert profile.mile_at(profile.elapsed_at(mile)) == pytest.approx(mile)


def test_profile_fills_gaps_and_tail_without_time():
    # segments cover only miles 10-20 of a 30 mile shape
    profile = Profile.from_segments([0, 10, 20, 30], [Segment(1, 2, 600)])
    assert profile.elapsed_at(10) == 0
    assert profile.elapsed_at(20) == 600
    assert profile.elapsed_at(30) == 600


def test_profile_handles_zero_length_arrive_maneuver_and_unsorted_input():
    cum = [0, 10, 10]
    profile = Profile.from_segments(cum, [Segment(2, 2, 0), Segment(0, 1, 300)])
    assert profile.total_s == 300
    assert profile.elapsed_at(10) == 300


def test_profile_from_real_shape_scales_to_total():
    pts = [(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]
    cum = cumulative_miles(pts)
    profile = Profile.from_segments(cum, [Segment(0, 1, 100), Segment(1, 2, 300)])
    assert profile.total_miles == pytest.approx(cum[-1])


def test_profile_rejects_bad_knots():
    with pytest.raises(ValueError):
        Profile([], [])
    with pytest.raises(ValueError):
        Profile([0.0, 1.0], [0.0])


# ------------------------------------------------------------------ hours of service


def test_no_rest_for_short_drives():
    assert rest_events(0) == []
    assert rest_events(8 * HOUR_S) == []  # exactly 8 h: no break needed yet


def test_break_after_eight_hours_of_driving():
    events = rest_events(8 * HOUR_S + 1)
    assert events == [RestEvent("break", 8 * HOUR_S, BREAK_S)]


def test_reset_after_eleven_hours_and_not_at_the_very_end():
    assert [e.kind for e in rest_events(11 * HOUR_S)] == ["break"]
    events = rest_events(11 * HOUR_S + 1)
    assert [(e.kind, e.drive_s, e.duration_s) for e in events] == [
        ("break", 8 * HOUR_S, BREAK_S),
        ("reset", 11 * HOUR_S, RESET_S),
    ]


def test_second_cycle_restarts_the_break_clock():
    events = rest_events(30 * HOUR_S)
    kinds = [(e.kind, e.drive_s / HOUR_S) for e in events]
    assert kinds == [("break", 8), ("reset", 11), ("break", 19), ("reset", 22)]


def test_timeline_without_hos_is_just_driving_time():
    profile = Profile.from_segments([0, 100], [Segment(0, 1, 20 * HOUR_S)])
    timeline = Timeline(profile, hos=False)
    assert timeline.rests == [] and timeline.rest_stops() == []
    assert timeline.total_s == 20 * HOUR_S
    assert timeline.elapsed_at(100) == 20 * HOUR_S


def test_timeline_inserts_rest_and_shifts_later_etas():
    # 100 miles driven at constant speed over 12 h
    profile = Profile.from_segments([0, 100], [Segment(0, 1, 12 * HOUR_S)])
    timeline = Timeline(profile, hos=True)
    assert timeline.driving_s == 12 * HOUR_S
    assert timeline.total_s == 12 * HOUR_S + BREAK_S + RESET_S

    # before the 8 h break: unchanged. at exactly the break point the driver has not rested yet.
    break_mile = 100 * 8 / 12
    assert timeline.elapsed_at(break_mile - 1) == pytest.approx(profile.elapsed_at(break_mile - 1))
    assert timeline.elapsed_at(break_mile) == pytest.approx(8 * HOUR_S)
    # after the break: +30 min
    assert timeline.elapsed_at(break_mile + 1) == pytest.approx(profile.elapsed_at(break_mile + 1) + BREAK_S)
    # after the 11 h reset: +30 min + 10 h
    reset_mile = 100 * 11 / 12
    assert timeline.elapsed_at(reset_mile + 1) == pytest.approx(profile.elapsed_at(reset_mile + 1) + BREAK_S + RESET_S)
    assert timeline.elapsed_at(100) == pytest.approx(timeline.total_s)


def test_rest_stops_report_location_and_wall_clock_start():
    profile = Profile.from_segments([0, 100], [Segment(0, 1, 12 * HOUR_S)])
    stops = Timeline(profile, hos=True).rest_stops()
    assert [s.kind for s in stops] == ["break", "reset"]
    assert stops[0].mile == pytest.approx(100 * 8 / 12)
    assert stops[0].start_offset_s == pytest.approx(8 * HOUR_S)
    assert stops[1].mile == pytest.approx(100 * 11 / 12)
    assert stops[1].start_offset_s == pytest.approx(11 * HOUR_S + BREAK_S)  # shifted by the earlier break
    assert stops[1].duration_s == RESET_S
