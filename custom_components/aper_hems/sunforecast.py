"""The solar production expected from the panels drawn in the Cockpit ("Mes panneaux"), without Home Assistant (tested).

The same calculation as the integration "Open-Meteo Solar Forecast" (https://github.com/rany2/open-meteo-solar-forecast, MIT License,
Copyright (c) 2021-2024 Klaas Schoute, Copyright (c) 2024 Rany), with its default settings: Open-Meteo gives the sun received by a roof
of this slope and orientation and the temperature, a panel gives less when it is hot, and the inverter limits the whole.
Then corrected by what the panels of this home really gave: that integration has an efficiency and a damping to be set by hand, here they are
learned every day from the last weeks, hour by hour (losses, shadows, and both change with the seasons). Tried on 304 days of a real home:
the error of a day falls from 32 % to 9 %.
A member who has already chosen the sensors of that integration keeps them: this one is then only shown, to be compared.
Weather data by Open-Meteo.com (CC BY 4.0)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

QUARTER = timedelta(minutes=15)
MAX_FACES = 12
# A panel loses 0.4 % per degree above 25 °C; on a roof it is hotter than the air by 0.0342 °C per W/m² (Ross model)
LOSS_PER_DEGREE, REFERENCE_C, HEAT = -0.004, 25.0, 0.0342
# What is left after the losses (cables, inverter, dirt, usual shadows) as long as nothing is learned
USUAL = 0.8
# Learned from the last 30 days, a day 10 days old counting half as much as yesterday; the usual value weighs as much as this sun (kWh per kWp)
LEARN_DAYS, HALF_LIFE_DAYS, USUAL_WEIGHT, HOUR_WEIGHT = 30, 10, 1.1, 0.35
LOWEST, HIGHEST = 0.05, 1.3


def faces_of(answer: object) -> tuple[list[dict], float | None]:
    """The faces the site gives (slope and azimuth in degrees, 180 = south, power in kWp) and the limit of the inverter; anything
    strange is left out. Two faces alike are one: a single question to Open-Meteo."""
    if not isinstance(answer, dict):
        return [], None

    def number(value: object, low: float, high: float) -> float | None:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
        return float(value) if ok else None

    found: dict[tuple[int, int], float] = {}
    for face in (answer.get("faces") or [])[:MAX_FACES * 2]:
        if not isinstance(face, dict):
            continue
        slope, azimuth, kwp = number(face.get("slope"), 0, 90), number(face.get("azimuth"), 0, 360), number(face.get("kwp"), 0.05, 1000)
        if slope is None or azimuth is None or kwp is None:
            continue
        key = (round(slope), round(azimuth) % 360)
        found[key] = found.get(key, 0.0) + kwp
    faces = [{"slope": s, "azimuth": a, "kwp": round(k, 3)} for (s, a), k in list(found.items())[:MAX_FACES]]
    return faces, number(answer.get("inverterKw"), 0.1, 1000)


def question(latitude: float, longitude: float, face: dict, past: bool = False) -> dict[str, str]:
    """What is asked to Open-Meteo for one face: only the home rounded to about 1 km, the slope and the orientation leave.
    past: the days to learn from instead of the days to come."""
    return {
        "latitude": f"{latitude:.2f}",
        "longitude": f"{longitude:.2f}",
        # Open-Meteo counts from the south: -90 = east, 90 = west
        "azimuth": str(face["azimuth"] - 180),
        "tilt": str(face["slope"]),
        "minutely_15": "temperature_2m,global_tilted_irradiance",
        **({"past_days": str(LEARN_DAYS), "forecast_days": "1"} if past else {"forecast_days": "3"}),
        "timezone": "GMT",
        "timeformat": "unixtime",
    }


def face_watts(answer: object, kwp: float) -> dict[datetime, float]:
    """The mean power of each quarter of an hour (UTC start -> W): Open-Meteo gives the mean of the 15 minutes before each time."""
    data = answer.get("minutely_15") if isinstance(answer, dict) else None
    if not isinstance(data, dict):
        return {}
    times, sun, air = (data.get(k) or [] for k in ("time", "global_tilted_irradiance", "temperature_2m"))
    result = {}
    for i in range(1, min(len(times), len(sun), len(air))):
        if None in (times[i], sun[i], air[i], air[i - 1]):
            continue
        cell = (air[i] + air[i - 1]) / 2 + sun[i] * HEAT
        watts = kwp * 1000 * sun[i] / 1000 * (1 + LOSS_PER_DEGREE * (cell - REFERENCE_C))
        result[datetime.fromtimestamp(times[i], timezone.utc) - QUARTER] = max(0.0, watts)
    return result


def together(faces: Iterable[dict[datetime, float]], inverter_kw: float | None = None, learned: dict | None = None) -> dict[datetime, float]:
    """All the faces added up, with what was learned (learn; None: as without any loss), never above the inverter. Only the quarters every face has: a part would pass for the whole."""
    faces = list(faces)
    if not faces:
        return {}
    limit = inverter_kw * 1000 if inverter_kw else float("inf")
    common = set(faces[0]).intersection(*faces[1:])
    left = learned["hours"] if learned else [1.0] * 24
    return {at: min(sum(face[at] for face in faces) * left[at.hour], limit) for at in sorted(common)}


def produced(answer: object) -> dict[datetime, float]:
    """The energy the panels really gave in each full hour (UTC start -> kWh), from the site; anything strange is left out."""
    result = {}
    for hour in (answer.get("hours") or [] if isinstance(answer, dict) else []):
        try:
            at, kwh = datetime.fromisoformat(str(hour["start"]).replace("Z", "+00:00")), float(hour["kwh"])
        except (KeyError, TypeError, ValueError):
            continue
        if at.tzinfo is not None and 0 <= kwh < 1000:
            result[at.astimezone(timezone.utc)] = kwh
    return result


def learn(expected: dict[datetime, float], real: dict[datetime, float], kwp: float, now: datetime) -> dict:
    """What this home gives of the sun worked out without any loss: hours, its share for each hour of the day (UTC), neighbours helping;
    percent, all together; days, how many were learned from. expected: W of each quarter; real: kWh of each full hour (produced)."""
    sun: dict[datetime, list[float]] = {}
    for at, watts in expected.items():
        sun.setdefault(at.replace(minute=0, second=0, microsecond=0), []).append(watts / 4000)
    days: dict = {}
    for hour, quarters in sun.items():
        if len(quarters) == 4 and hour in real and hour.date() < now.astimezone(timezone.utc).date():
            days.setdefault(hour.date(), []).append((hour.hour, sum(quarters), real[hour]))
    could, gave, count = [0.0] * 24, [0.0] * 24, 0
    for day, hours in days.items():
        age = (now.astimezone(timezone.utc).date() - day).days
        full, had = sum(h[1] for h in hours), sum(h[2] for h in hours)
        # Snow on the panels, an inverter stopped, a sensor that gives nothing: nothing to learn from that day
        if age > LEARN_DAYS or len(hours) < 20 or (full > 0.1 * kwp and had < 0.1 * full):
            continue
        weight, count = 0.5 ** (age / HALF_LIFE_DAYS), count + 1
        for hour, best, was in hours:
            could[hour] += weight * best
            gave[hour] += weight * was
    whole = (sum(gave) + USUAL * USUAL_WEIGHT * kwp) / (sum(could) + USUAL_WEIGHT * kwp)
    whole = min(HIGHEST, max(LOWEST, whole))
    near = ((-1, 0.5), (0, 1.0), (1, 0.5))
    shares = [(sum(c * gave[(h + j) % 24] for j, c in near) + HOUR_WEIGHT * kwp * whole)
              / (sum(c * could[(h + j) % 24] for j, c in near) + HOUR_WEIGHT * kwp) for h in range(24)]
    return {"hours": [min(HIGHEST, max(LOWEST, s)) for s in shares], "percent": round(whole * 100), "days": count}


def without_day(states: dict[str, tuple[str, dict] | None]) -> list[str]:
    """Which of these sensors do not give the forecast of a whole day (field -> state and attributes): "power now", for example, whose face
    would count for nothing. One that answers nothing for now is let through."""
    return [field for field, found in states.items()
            if found and found[0] not in ("unavailable", "unknown") and not isinstance(found[1].get("watts"), dict)]


def day_kwh(watts: dict[datetime, float], start: datetime, end: datetime) -> float:
    return round(sum(w for at, w in watts.items() if start <= at < end) / 4000, 2)
