import pytest

from routing.services.errors import ForecastUnavailable
from routing.services.series import HourlySeries

T0 = 1_800_000_000


def series(wind=(10.0, 20.0, 30.0), rain=(0.0, 0.2, 0.4), snow=(0.0, 0.0, 1.0), temp=(30.0, 32.0, 34.0), code=(1, 2, 3), gust=None):
    n = len(wind)
    return HourlySeries(
        times=tuple(T0 + 3600 * i for i in range(n)),
        wind=tuple(wind),
        gust=tuple(gust or [None if w is None else w + 10 for w in wind]),
        rain=tuple(rain),
        snow=tuple(snow),
        temp=tuple(temp),
        code=tuple(code),
    )


def test_exact_hour_returns_recorded_values():
    w = series().at(T0 + 3600)
    assert (w.wind_mph, w.gust_mph, w.rain_in_hr, w.snow_in_hr, w.temp_f, w.weather_code) == (20.0, 30.0, 0.2, 0.0, 32.0, 2)


def test_linear_interpolation_between_hours_for_every_field():
    w = series().at(T0 + 3600 + 1800)  # halfway between hour 1 and 2
    assert w.wind_mph == 25.0
    assert w.gust_mph == 35.0
    assert w.rain_in_hr == pytest.approx(0.3)
    assert w.snow_in_hr == pytest.approx(0.5)
    assert w.temp_f == 33.0


def test_interpolation_quarter_point():
    assert series().at(T0 + 900).wind_mph == 12.5


def test_weather_code_uses_nearest_hour():
    s = series()
    assert s.at(T0 + 3600 * 0.4).weather_code == 1
    assert s.at(T0 + 3600 * 0.6).weather_code == 2


def test_values_are_rounded_for_display_and_classification():
    w = series(wind=(10.0, 10.1, 10.2)).at(T0 + 1234)
    assert w.wind_mph == round(w.wind_mph, 1)


def test_lookup_clamps_within_one_hour_of_the_ends_and_raises_beyond():
    s = series()
    assert s.at(T0 - 1800).wind_mph == 10.0
    assert s.at(T0 + 2 * 3600 + 3000).wind_mph == 30.0
    with pytest.raises(ForecastUnavailable):
        s.at(T0 - 3601)
    with pytest.raises(ForecastUnavailable):
        s.at(T0 + 2 * 3600 + 3601)


def test_missing_values_fall_back_to_the_neighbour():
    s = series(wind=(10.0, None, 30.0))
    assert s.at(T0 + 1800).wind_mph == 10.0
    assert s.at(T0 + 3600 + 1800).wind_mph == 30.0


def test_both_neighbours_missing_means_forecast_unavailable():
    with pytest.raises(ForecastUnavailable):
        series(wind=(None, None, None)).at(T0 + 1800)


def test_single_point_series():
    s = series(wind=(7.0,), rain=(0.0,), snow=(0.0,), temp=(1.0,), code=(0,))
    assert s.at(T0).wind_mph == 7.0
