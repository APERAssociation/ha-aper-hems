"""The solar production expected from the panels drawn in the Cockpit ("Mes panneaux"), without Home Assistant (tested).

The same calculation as the integration "Open-Meteo Solar Forecast" (https://github.com/rany2/open-meteo-solar-forecast, MIT License,
Copyright (c) 2021-2024 Klaas Schoute, Copyright (c) 2024 Rany), with its default settings: Open-Meteo gives the sun received by a roof
of this slope and orientation and the temperature, a panel gives less when it is hot, and the inverter limits the whole.
A member who has already chosen the sensors of that integration keeps them: this one is then only shown, to be compared.
Weather data by Open-Meteo.com (CC BY 4.0)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

QUARTER = timedelta(minutes=15)
MAX_FACES = 12
# A panel loses 0.4 % per degree above 25 °C; on a roof it is hotter than the air by 0.0342 °C per W/m² (Ross model)
LOSS_PER_DEGREE, REFERENCE_C, HEAT = -0.004, 25.0, 0.0342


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


def question(latitude: float, longitude: float, face: dict) -> dict[str, str]:
    """What is asked to Open-Meteo for one face: only the home rounded to about 1 km, the slope and the orientation leave."""
    return {
        "latitude": f"{latitude:.2f}",
        "longitude": f"{longitude:.2f}",
        # Open-Meteo counts from the south: -90 = east, 90 = west
        "azimuth": str(face["azimuth"] - 180),
        "tilt": str(face["slope"]),
        "minutely_15": "temperature_2m,global_tilted_irradiance",
        "forecast_days": "3",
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


def together(faces: Iterable[dict[datetime, float]], inverter_kw: float | None = None) -> dict[datetime, float]:
    """All the faces added up, never above the inverter. Only the quarters every face has: a part would pass for the whole."""
    faces = list(faces)
    if not faces:
        return {}
    limit = inverter_kw * 1000 if inverter_kw else float("inf")
    common = set(faces[0]).intersection(*faces[1:])
    return {at: min(sum(face[at] for face in faces), limit) for at in sorted(common)}


def day_kwh(watts: dict[datetime, float], start: datetime, end: datetime) -> float:
    return round(sum(w for at, w in watts.items() if start <= at < end) / 4000, 2)
