"""Pure hourly weather series with linear interpolation to an arbitrary instant."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from .errors import ForecastUnavailable
from .risk import Weather

HOUR_S = 3600
EDGE_TOLERANCE_S = HOUR_S  # how far past the ends of a series a lookup may clamp


@dataclass(frozen=True)
class HourlySeries:
    """Open-Meteo hourly arrays for one location. ``times`` are unix seconds (UTC).

    Precipitation values are preceding-hour sums (in/hr); like every other field they
    are interpolated linearly between the two surrounding hours.
    """

    times: tuple[int, ...]
    wind: tuple[float | None, ...]
    gust: tuple[float | None, ...]
    rain: tuple[float | None, ...]
    snow: tuple[float | None, ...]
    temp: tuple[float | None, ...]
    code: tuple[int | None, ...]

    def at(self, ts: float) -> Weather:
        """Weather at unix time ``ts`` (rounded to display precision so shown == classified)."""
        lo, hi, frac = self._bracket(ts)
        return Weather(
            wind_mph=round(self._lerp(self.wind, lo, hi, frac), 1),
            gust_mph=round(self._lerp(self.gust, lo, hi, frac), 1),
            rain_in_hr=round(self._lerp(self.rain, lo, hi, frac), 3),
            snow_in_hr=round(self._lerp(self.snow, lo, hi, frac), 3),
            temp_f=round(self._lerp(self.temp, lo, hi, frac), 1),
            weather_code=self.code[lo if frac < 0.5 else hi],
        )

    def _bracket(self, ts: float) -> tuple[int, int, float]:
        first, last = self.times[0], self.times[-1]
        if ts < first - EDGE_TOLERANCE_S or ts > last + EDGE_TOLERANCE_S:
            raise ForecastUnavailable("Forecast unavailable that far ahead")
        if ts <= first:
            return 0, 0, 0.0
        if ts >= last:
            n = len(self.times) - 1
            return n, n, 0.0
        lo = bisect_right(self.times, ts) - 1
        frac = (ts - self.times[lo]) / (self.times[lo + 1] - self.times[lo])
        return lo, lo + 1, frac

    @staticmethod
    def _lerp(values: tuple[float | None, ...], lo: int, hi: int, frac: float) -> float:
        a, b = values[lo], values[hi]
        if a is None and b is None:
            raise ForecastUnavailable("Forecast unavailable that far ahead")
        if a is None or b is None:
            return float(a if a is not None else b)  # type: ignore[arg-type]
        return a + (b - a) * frac
