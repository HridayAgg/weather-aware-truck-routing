import pytest

from routing.services.checkpoints import build_checkpoints, owned_miles, sample_miles
from routing.services.geometry import cumulative_miles, scale_cumulative
from routing.services.profile import Profile, Segment, Timeline


@pytest.mark.parametrize(
    "total, interval, expected",
    [
        (100, 25, [0, 25, 50, 75, 100]),  # destination lands exactly on a multiple
        (110, 25, [0, 25, 50, 75, 100, 110]),  # short final segment is kept
        (101, 50, [0, 50, 100, 101]),  # even a 1 mile tail gets its own checkpoint
        (10, 25, [0, 10]),  # shorter than one interval
        (25, 25, [0, 25]),
        (26, 25, [0, 25, 26]),
        (95, 10, [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95]),
        (100.02, 25, [0, 25, 50, 75, 100.02]),  # a sliver is merged rather than duplicated
    ],
)
def test_sample_miles(total, interval, expected):
    assert sample_miles(total, interval) == pytest.approx(expected)


def test_sample_miles_starts_at_origin_and_ends_at_destination():
    miles = sample_miles(1018.4, 25)
    assert miles[0] == 0 and miles[-1] == 1018.4
    assert miles == sorted(miles) and len(set(miles)) == len(miles)


@pytest.mark.parametrize("total, interval", [(100, 25), (110, 25), (1018.4, 50), (10, 25), (3.2, 10)])
def test_owned_miles_sum_to_route_length(total, interval):
    owned = owned_miles(sample_miles(total, interval))
    assert sum(owned) == pytest.approx(total)
    assert all(o > 0 for o in owned)


def test_owned_miles_midpoint_rule():
    owned = owned_miles([0, 25, 50, 60])
    assert owned == pytest.approx([12.5, 25.0, 17.5, 5.0])  # half segments at both ends


def test_owned_miles_single_checkpoint_edge():
    assert owned_miles([0.0]) == [0.0]


def build(points, total_s, interval):
    cum = scale_cumulative(cumulative_miles(points), cumulative_miles(points)[-1])
    profile = Profile.from_segments(cum, [Segment(0, len(points) - 1, total_s)])
    return cum, build_checkpoints(points, cum, Timeline(profile), interval)


def test_build_checkpoints_positions_and_eta():
    points = [(0.0, 40.0), (1.0, 40.0)]  # ~53 miles east
    cum, cps = build(points, 3600.0, 25)
    assert [c.index for c in cps] == [0, 1, 2, 3]
    assert [c.mile for c in cps] == pytest.approx([0, 25, 50, cum[-1]])
    assert (cps[0].lon, cps[0].lat) == (0.0, 40.0)
    assert (cps[-1].lon, cps[-1].lat) == (1.0, 40.0)
    assert cps[1].lon == pytest.approx(25 / cum[-1])
    assert cps[0].elapsed_s == 0
    assert cps[1].elapsed_s == pytest.approx(3600 * 25 / cum[-1])  # ETA interpolated by distance
    assert cps[-1].elapsed_s == pytest.approx(3600)
    assert sum(c.owned_miles for c in cps) == pytest.approx(cum[-1])


def test_build_checkpoints_eta_follows_profile_not_average_speed():
    points = [(0.0, 40.0), (0.5, 40.0), (1.0, 40.0)]
    cum = cumulative_miles(points)
    profile = Profile.from_segments(cum, [Segment(0, 1, 3000), Segment(1, 2, 600)])  # slow then fast
    cps = build_checkpoints(points, cum, Timeline(profile), 10)
    assert cps[1].elapsed_s > 10 / cum[-1] * 3600  # slower than the average pace
    assert cps[-1].elapsed_s == pytest.approx(3600)
