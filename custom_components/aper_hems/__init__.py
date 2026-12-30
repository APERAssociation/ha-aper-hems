"""APER HEMS: sends the member's measurements to aper-association.ch, per quarter of an hour.

Adapted from ha-pilote-com 1.28.0. The server stores the measurements in the "Datas" table
(production, grid, battery) and the consumers in the "CourbesCharge" table.
Live values go through a WebSocket while a cockpit is open; the cars and charging stations configured in the options are
sent with the state of their entities. The battery and the charging stations follow the planning of the HEMS (drivers/).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.history import state_changes_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.loader import async_get_integration
from homeassistant.helpers.event import (async_call_later, async_track_state_change_event, async_track_time_change,
                                         async_track_time_interval)
from homeassistant.util import dt as dt_util

from . import consumers as consumer_math
from . import entities as entity_share
from . import installed, instance, network, news, proposal, propose, sensor, share, sunforecast
from .announce import (DEPARTURE_ACTION, MODE_ACTION, MODES, PRICE_ACTION, MissingCar, PlugAlert, missing_car_actions, missing_car_message,
                       parse_car_action, auto_message, car_level, charge_actions, charged_message, day_words,
                       next_charge_message, parse_departure, parse_price, price_words, refused_message, says_plugged)
from . import drivers
from .drivers.check import run_check
from .drivers.control import ChargerControl, forget_phases
from .const import (
    SOLAR_FORECAST_ATTRIBUTE,
    SOLAR_FORECAST_KEEP_HOURS,
    SOLAR_FORECAST_MAX_GAP_MINUTES,
    API_URL,
    BACKFILL_DAYS,
    BACKFILL_INTERVAL_HOURS,
    BACKFILL_MAX_RETRIES,
    CONF_API_KEY,
    CONF_GRID_MAX_KW,
    CONF_SHARE_DEVICES,
    DEVICES_SHARE_DEFAULTS,
    FORMER_PLANNING_ENTITY,
    PLATFORMS,
    CONF_CONTROL_MODE_ENTITY,
    CONF_CONTROL_CHARGE_GRID,
    CONF_CONTROL_GRID_ONLY,
    CONF_CONTROL_AUTO,
    CONF_CONTROL_TEST,
    CONTROL_DEFAULTS,
    CONTROL_MAX_PLANNING_AGE_MINUTES,
    PILOTE_ACTIONS,
    CHARGERS_CONTROL_DEFAULTS,
    CONF_CHARGERS_CONTROL,
    CONF_CHARGERS_CONTROL_TEST,
    CONF_CHARGERS_NOTIFY,
    GRID_PROTECT_SECONDS,
    DEFAULT_MAX_CURRENT,
    DEFAULT_MIN_CURRENT,
    PHASES_MONO,
    PHASES_SWITCHABLE,
    PLANNING_API_URL,
    CHARGE_SETTINGS_API_URL,
    CHARGE_OPTIONS_API_URL,
    DEPARTURE_API_URL,
    PLUGGED_CAR_API_URL,
    PANELS_API_URL,
    PANELS_CHECK_MINUTES,
    PANELS_FORECAST_MINUTES,
    PANELS_LEARN_AGAIN_MINUTES,
    PANELS_LEARN_MINUTES,
    PANELS_READ_MINUTES,
    PRODUCTION_API_URL,
    PROPOSAL_CHECK_MINUTES,
    NEWS_API_URL,
    NEWS_CHECK_MINUTES,
    COCKPIT_NEWS_URL,
    COCKPIT_CARS_URL,
    CONF_BATTERIES,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_LEVEL_ENTITY,
    BATTERY_DEFAULTS,
    CONF_BATTERY_CHARGE_POSITIVE,
    CONF_BATTERY_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CAR_BRAND,
    CONF_CAR_CAPACITY,
    CONF_CAR_SOC_ENTITY,
    CONF_CAR_STATUS_ENTITY,
    CONF_CARS,
    CONF_CHARGER_CURRENT_ENTITY,
    CONF_CHARGER_BRAND,
    CONF_CHARGER_ENERGY_ENTITY,
    CONF_CHARGER_MAX_CURRENT,
    CONF_CHARGER_MIN_CURRENT,
    CONF_CHARGER_PHASES,
    CONF_CHARGER_PLUGGED_ENTITY,
    CONF_CHARGER_POWER_ENTITY,
    CONF_CHARGER_SWITCH_ENTITY,
    CONF_CHARGERS,
    CONF_CONSUMER_POWER_ENTITY,
    CONF_CONSUMERS,
    CONF_GRID_ENTITY,
    CONF_GRID_IMPORT_POSITIVE,
    CONF_METER_BATTERY_CHARGE,
    CONF_METER_BATTERY_DISCHARGE,
    CONF_METER_EXPORT,
    CONF_METER_IMPORT,
    CONF_METER_PRODUCTION,
    CONF_NAME,
    CONF_PRODUCTION_ENTITY,
    CONF_FORECAST_TODAY_ENTITY,
    CONF_FORECAST_TOMORROW_ENTITY,
    CONF_SOLAR_FIELDS,
    CONF_SOLAR_FORECAST,
    CONF_SUBTRACT_ENTITIES,
    CONF_ADD_ENTITIES,
    PLUG_PLANNING_SECONDS,
    CONF_UPDATE_INTERVAL,
    CONSUMER_NAME_LENGTH,
    COVERAGE_API_URL,
    DEVICES_API_URL,
    DEVICES_HEARTBEAT_SECONDS,
    DEVICES_MIN_SECONDS,
    LOGS_API_URL,
    LOGS_MAX_WAITING,
    DOMAIN,
    LIVE_HEARTBEAT_SECONDS,
    LIVE_RECONNECT_MAX_SECONDS,
    LIVE_RECONNECT_MIN_SECONDS,
    LIVE_WS_URL,
    SLOT_FORMAT,
    WEATHER_API_URL,
    WEATHER_MAX_PAST_DAYS,
    WEATHER_VARIABLES,
)

_LOGGER = logging.getLogger(__name__)

BUCKET_MINUTES = 15

AperHemsConfigEntry = ConfigEntry


def _bucket_start(dt: datetime) -> datetime:
    return dt.replace(minute=(dt.minute // BUCKET_MINUTES) * BUCKET_MINUTES, second=0, microsecond=0)


def _aggregate_15min(states: list, period_start: datetime, period_end: datetime) -> list[dict]:
    """Time-weighted average of a power sensor per 15-min bucket."""
    samples = []
    for state in states:
        if state.state in ("unavailable", "unknown"):
            continue
        try:
            value = float(state.state)
        except ValueError:
            continue
        samples.append((state.last_updated, value))

    if not samples:
        return []

    samples.sort(key=lambda s: s[0])

    buckets = {}
    bucket_dt = _bucket_start(period_start)
    while bucket_dt < period_end:
        buckets[bucket_dt] = {"weighted_sum": 0.0, "total_seconds": 0.0}
        bucket_dt += timedelta(minutes=BUCKET_MINUTES)

    for bucket_dt in sorted(buckets.keys()):
        bucket_end = bucket_dt + timedelta(minutes=BUCKET_MINUTES)

        relevant = []
        last_before = None
        for ts, val in samples:
            if ts < bucket_dt:
                last_before = val
            elif ts < bucket_end:
                relevant.append((ts, val))

        if not relevant and last_before is None:
            del buckets[bucket_dt]
            continue

        current_val = last_before if last_before is not None else relevant[0][1]
        cursor = bucket_dt

        for ts, val in relevant:
            dt_seconds = (ts - cursor).total_seconds()
            if dt_seconds > 0:
                buckets[bucket_dt]["weighted_sum"] += current_val * dt_seconds
                buckets[bucket_dt]["total_seconds"] += dt_seconds
            current_val = val
            cursor = ts

        dt_seconds = (bucket_end - cursor).total_seconds()
        if dt_seconds > 0:
            buckets[bucket_dt]["weighted_sum"] += current_val * dt_seconds
            buckets[bucket_dt]["total_seconds"] += dt_seconds

    result = []
    for bucket_dt in sorted(buckets.keys()):
        b = buckets[bucket_dt]
        if b["total_seconds"] > 0:
            result.append({
                "timestamp": bucket_dt.isoformat(),
                "value": round(b["weighted_sum"] / b["total_seconds"], 1),
            })

    return result


def _delta_15min(states: list, period_start: datetime, period_end: datetime) -> list[dict]:
    """Calculate energy deltas per 15-min bucket for cumulative counters (total_increasing)."""
    samples = []
    for state in states:
        if state.state in ("unavailable", "unknown"):
            continue
        try:
            value = float(state.state)
        except ValueError:
            continue
        if value < 0.001:
            continue
        samples.append((state.last_updated, value))

    if not samples:
        return []

    samples.sort(key=lambda s: s[0])

    def value_at(t):
        v = None
        for ts, val in samples:
            if ts <= t:
                v = val
            else:
                break
        return v

    result = []
    bucket_dt = _bucket_start(period_start)
    while bucket_dt < period_end:
        bucket_end = bucket_dt + timedelta(minutes=BUCKET_MINUTES)
        v_start = value_at(bucket_dt)
        v_end = value_at(bucket_end)
        if v_start is not None and v_end is not None:
            result.append({
                "timestamp": bucket_dt.isoformat(),
                "value": round(max(v_end - v_start, 0), 5),
            })
        bucket_dt += timedelta(minutes=BUCKET_MINUTES)

    return result


def _split_signed(history: list[dict]) -> tuple[list[dict], list[dict]]:
    """Signed power into two positive series: (positive part, negative part)."""
    positive = []
    negative = []
    for point in history:
        ts = point["timestamp"]
        val = point["value"]
        positive.append({"timestamp": ts, "value": max(val, 0.0)})
        negative.append({"timestamp": ts, "value": abs(min(val, 0.0))})
    return positive, negative


async def _get_history(hass, start, end, entity_id, use_delta=False):
    query_start = start - timedelta(minutes=BUCKET_MINUTES) if use_delta else start
    states = await get_instance(hass).async_add_executor_job(
        state_changes_during_period,
        hass,
        query_start,
        end,
        entity_id,
    )
    raw = states.get(entity_id, [])
    if use_delta:
        return _delta_15min(raw, start, end)
    return _aggregate_15min(raw, start, end)


def _weather_15min(data: dict, period_start: datetime, period_end: datetime) -> list[dict]:
    """Open-Meteo "minutely_15" answer (GMT) -> one point per 15-min bucket.

    Values at the start of the bucket; rain over the hour that ends with the bucket
    (Open-Meteo gives the rain of the 15 minutes BEFORE each time).
    """
    series = data.get("minutely_15") or {}
    index = {t: i for i, t in enumerate(series.get("time") or [])}

    def value(name, i):
        values = series.get(name) or []
        return values[i] if i is not None and i < len(values) else None

    result = []
    bucket_dt = _bucket_start(period_start)
    while bucket_dt < period_end:
        i = index.get(bucket_dt.strftime("%Y-%m-%dT%H:%M"))
        if i is not None:
            rain = None
            for minutes in (-30, -15, 0, 15):
                j = index.get((bucket_dt + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M"))
                mm = value("precipitation", j)
                if mm is not None:
                    rain = (rain or 0) + mm
            result.append({
                "timestamp": bucket_dt.isoformat(),
                "temperature": value("temperature_2m", i),
                "feelsLike": value("apparent_temperature", i),
                "windSpeed": value("wind_speed_10m", i),
                "uvIndex": value("uv_index", i),
                "humidity": value("relative_humidity_2m", i),
                "pressure": value("surface_pressure", i),
                "precipitationLastHour": round(rain, 2) if rain is not None else None,
                "cloudCover": value("cloud_cover", i),
                "weatherCode": int(value("weather_code", i)) if value("weather_code", i) is not None else None,
            })
        bucket_dt += timedelta(minutes=BUCKET_MINUTES)
    return result


def _forecast_watts(hass, entity_ids: list[str]) -> dict[datetime, float]:
    """The solar forecast of each quarter of an hour (UTC start -> W), all the sensors added up.

    Each sensor (Open-Meteo Solar Forecast, Forecast.Solar) gives in its "watts" attribute the power expected at each time,
    with its time zone; points further apart than 15 minutes are interpolated (up to 2 hours apart).
    """
    total: dict[datetime, float] = {}
    for entity_id in entity_ids:
        state = hass.states.get(entity_id)
        watts = state.attributes.get(SOLAR_FORECAST_ATTRIBUTE) if state else None
        if not isinstance(watts, dict):
            continue
        points = []
        for key, value in watts.items():
            moment = key if isinstance(key, datetime) else dt_util.parse_datetime(str(key))
            try:
                power = float(value)
            except (TypeError, ValueError):
                continue
            if moment is None:
                continue
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
            points.append((dt_util.as_utc(moment), max(0.0, power)))
        points.sort()
        for i, (moment, power) in enumerate(points):
            bucket = _bucket_start(moment)
            total[bucket] = total.get(bucket, 0.0) + power
            if i + 1 < len(points):
                following, following_power = points[i + 1]
                gap = (following - moment).total_seconds()
                if 0 < gap <= SOLAR_FORECAST_MAX_GAP_MINUTES * 60:
                    step = bucket + timedelta(minutes=BUCKET_MINUTES)
                    while step < following:
                        share = (step - moment).total_seconds() / gap
                        total[step] = total.get(step, 0.0) + power + (following_power - power) * share
                        step += timedelta(minutes=BUCKET_MINUTES)
    return total


def _unit(hass, entity_id, default=""):
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        return default
    return state.attributes.get("unit_of_measurement", "") or default


def _consumer_name(name: str) -> str:
    """Same rule as the server: trimmed, 100 characters at most."""
    return (name or "").strip()[:CONSUMER_NAME_LENGTH]


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _detect_counter(hass, entity_id, name):
    """Detect if entity is a cumulative counter. Result is cached in hass.data."""
    cache = hass.data.setdefault(DOMAIN, {}).setdefault("counter_cache", {})

    c_state = hass.states.get(entity_id)
    if not c_state:
        if cache.get(entity_id):
            _LOGGER.debug("Consumer %s: entity unavailable, using cached counter=True", name)
            return True, "", "", ""
        return None, "", "", ""

    sc = c_state.attributes.get("state_class", "")
    dc = c_state.attributes.get("device_class", "")
    unit = c_state.attributes.get("unit_of_measurement", "")

    if not unit and not sc and not dc:
        if cache.get(entity_id):
            _LOGGER.debug("Consumer %s: attributes empty, using cached counter=True", name)
            return True, sc, dc, unit
        _LOGGER.debug("Consumer %s: attributes not loaded, skipping", name)
        return None, sc, dc, unit

    is_counter = (
        sc in ("total_increasing", "total")
        or dc == "energy"
        or unit.lower().strip() in ("kwh", "wh")
    )

    if not is_counter and cache.get(entity_id):
        _LOGGER.warning(
            "Consumer %s: attributes say not counter (sc=%r dc=%r unit=%r) but cache says counter — forcing delta",
            name, sc, dc, unit,
        )
        is_counter = True

    if is_counter:
        cache[entity_id] = True

    return is_counter, sc, dc, unit


async def async_setup_entry(hass: HomeAssistant, entry: AperHemsConfigEntry) -> bool:
    # Reloading the integration (after a change of settings, or to resend data) tries every gap again: the failures
    # counted by the backfill are forgotten, otherwise only a restart of Home Assistant would clear them
    share.own(hass, entry)["failures"] = {}
    # Another installation is the main one of this home: this one reads and sends, nothing it does reaches the home (instance.py).
    # Marked for good: it does not become the main one when the other is removed
    secondary = share.secondary(hass, entry)
    if secondary and not entry.data.get(instance.SECONDARY):
        hass.config_entries.async_update_entry(entry, data={**entry.data, instance.SECONDARY: True},
                                               title=instance.TITLE_SECONDARY if entry.title == instance.TITLE else entry.title)
    options = instance.options_of(dict(entry.options), secondary)
    await share.restore(hass, entry)
    # Its sensors, none for a second installation. The name chosen for the one of the planning before 1.27, a free text, is only its
    # first entity id: Home Assistant keeps it from then on, and never gives it the one of another integration
    former = str(entry.options.get(FORMER_PLANNING_ENTITY) or "")
    sensors = {} if secondary else sensor.create(entry, former if re.fullmatch(r"sensor\.[a-z0-9_]+", former) else None)
    share.own(hass, entry)["sensors"] = sensors
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if FORMER_PLANNING_ENTITY in entry.options:
        hass.config_entries.async_update_entry(entry, options={k: v for k, v in entry.options.items() if k != FORMER_PLANNING_ENTITY})
    production_entity = entry.data.get(CONF_PRODUCTION_ENTITY, "")
    grid_entity = entry.data[CONF_GRID_ENTITY]
    grid_import_positive = entry.data.get(CONF_GRID_IMPORT_POSITIVE, True)
    battery_entity = entry.data.get(CONF_BATTERY_ENTITY, "")
    battery_soc_entity = entry.data.get(CONF_BATTERY_SOC_ENTITY, "")
    meter_production = entry.data.get(CONF_METER_PRODUCTION, "")
    meter_import = entry.data.get(CONF_METER_IMPORT, "")
    meter_export = entry.data.get(CONF_METER_EXPORT, "")
    meter_battery_charge = entry.data.get(CONF_METER_BATTERY_CHARGE, "")
    meter_battery_discharge = entry.data.get(CONF_METER_BATTERY_DISCHARGE, "")
    battery_charge_positive = entry.data.get(CONF_BATTERY_CHARGE_POSITIVE, True)
    interval_td = timedelta(minutes=int(entry.data[CONF_UPDATE_INTERVAL]))
    api_key = entry.data[CONF_API_KEY]

    session = async_get_clientsession(hass)
    # The version of the plugin with each request: the admins see which member runs which version
    version = str((await async_get_integration(hass, DOMAIN)).version or "")
    headers = {"Authorization": f"Bearer {api_key}", "X-Aper-Plugin": version}

    async def _get_weather(start: datetime, end: datetime) -> list[dict]:
        """Weather at the home from Open-Meteo, per quarter of an hour. Without it the measurements are still sent.

        Only the location rounded to about 1 km leaves Home Assistant, and only towards Open-Meteo.
        """
        latitude, longitude = hass.config.latitude, hass.config.longitude
        if latitude is None or longitude is None:
            return []
        start = max(start, dt_util.utcnow() - timedelta(days=WEATHER_MAX_PAST_DAYS))
        if start >= end:
            return []
        params = {
            "latitude": f"{latitude:.2f}",
            "longitude": f"{longitude:.2f}",
            "minutely_15": WEATHER_VARIABLES,
            "timezone": "GMT",
            # One hour earlier for the rain of the last hour
            "start_date": (start - timedelta(hours=1)).strftime("%Y-%m-%d"),
            "end_date": (end + timedelta(minutes=BUCKET_MINUTES)).strftime("%Y-%m-%d"),
        }
        try:
            async with session.get(
                WEATHER_API_URL, params=params, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("Open-Meteo error %s", resp.status)
                    return []
                data = await resp.json()
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            _LOGGER.warning("Open-Meteo unreachable: %s", type(err).__name__)
            return []
        return _weather_15min(data, start, end)

    # The forecast of the panels drawn in the Cockpit (sunforecast.py), for the homes without the sensors of a forecast integration
    panels = {"faces": [], "inverter": None, "watts": {}, "source": None, "loaded": False, "busy": False,
              "read_at": float("-inf"), "asked_at": float("-inf"), "learned": None, "learn_at": float("-inf")}

    def _sensors_forecast() -> dict[datetime, float]:
        """The forecast of the sensors chosen in the options, as always."""
        entities = [
            field.get(key) for field in entry.options.get(CONF_SOLAR_FIELDS, [])
            for key in (CONF_FORECAST_TODAY_ENTITY, CONF_FORECAST_TOMORROW_ENTITY) if field.get(key)
        ] or list(entry.options.get(CONF_SOLAR_FORECAST, []))  # the first version's list, until fields are configured
        return _forecast_watts(hass, entities)

    def _solar_forecast() -> dict[datetime, float]:
        """The sensors chosen by the member first; the panels drawn when there is none, or when they give nothing."""
        chosen = _sensors_forecast()
        panels["source"] = "sensors" if chosen else "aper" if panels["watts"] else None
        return chosen or panels["watts"]

    def _forecast_report() -> dict | None:
        """The energy expected today and tomorrow by each forecast, to be compared in the Cockpit."""
        chosen = _sensors_forecast()
        if not chosen and not panels["watts"]:
            return None
        today = dt_util.start_of_local_day()
        days = [today, dt_util.start_of_local_day(today + timedelta(hours=36)), dt_util.start_of_local_day(today + timedelta(hours=60))]
        of = lambda watts: [sunforecast.day_kwh(watts, a, b) for a, b in zip(days, days[1:])] if watts else None  # noqa: E731
        return {"source": "sensors" if chosen else "aper", "sensors": of(chosen), "aper": of(panels["watts"]),
                "learned": {k: panels["learned"][k] for k in ("days", "percent")} if panels["learned"] else None}

    async def _panels_sun(face: dict, past: bool = False) -> dict[datetime, float]:
        """What one face would give without any loss, in the days to come or in the last weeks."""
        asked = sunforecast.question(hass.config.latitude, hass.config.longitude, face, past)
        async with session.get(WEATHER_API_URL, params=asked, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                raise ValueError(f"HTTP {resp.status}")
            return sunforecast.face_watts(await resp.json(), face["kwp"])

    async def _panels_learn():
        """Once a day: what these panels really gave in the last weeks, against the sun they received."""
        if not panels["faces"] or hass.config.latitude is None or hass.config.longitude is None or hass.loop.time() < panels["learn_at"]:
            return
        # Tried again in an hour when something fails; what was learned before is kept
        panels["learn_at"] = hass.loop.time() + PANELS_LEARN_AGAIN_MINUTES * 60
        async with session.get(PRODUCTION_API_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
            if resp.status != 200:
                return
            real = sunforecast.produced(await resp.json())
        past = sunforecast.together([await _panels_sun(face, past=True) for face in panels["faces"]])
        panels["learned"] = sunforecast.learn(past, real, sum(f["kwp"] for f in panels["faces"]), dt_util.utcnow())
        panels["learn_at"] = hass.loop.time() + PANELS_LEARN_MINUTES * 60
        panels["asked_at"] = float("-inf")

    async def _panels_tick(_now=None):
        """Reads the panels drawn (at the start, when the site says they changed, now and then), then the sun they will receive."""
        if panels["busy"]:
            return
        panels["busy"] = True
        try:
            store, clock = share.own_store(hass, entry, "panels"), hass.loop.time()
            if not panels["loaded"]:
                # Kept in Home Assistant: the forecast goes on without the site
                panels["faces"], panels["inverter"] = sunforecast.faces_of(await store.async_load())
                panels["loaded"] = True
            if clock - panels["read_at"] >= PANELS_READ_MINUTES * 60:
                async with session.get(PANELS_API_URL, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    if resp.status == 200:
                        faces, inverter = sunforecast.faces_of(await resp.json())
                        panels["read_at"] = clock
                        if (faces, inverter) != (panels["faces"], panels["inverter"]):
                            panels.update(faces=faces, inverter=inverter, watts={}, asked_at=float("-inf"), learned=None, learn_at=float("-inf"))
                            await store.async_save({"faces": faces, "inverterKw": inverter})
                            devices["dirty"] = True
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            _LOGGER.debug("Panels not read: %s", type(err).__name__)
        try:
            await _panels_learn()
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            _LOGGER.debug("Panels not learned: %s", type(err).__name__)
        try:
            # Too old to be trusted (Open-Meteo not reached for a day): no forecast rather than a wrong one
            if panels["watts"] and hass.loop.time() - panels["asked_at"] > 86400:
                panels["watts"] = {}
            latitude, longitude = hass.config.latitude, hass.config.longitude
            if (panels["faces"] and latitude is not None and longitude is not None
                    and hass.loop.time() - panels["asked_at"] >= PANELS_FORECAST_MINUTES * 60):
                answers = []
                for face in panels["faces"]:
                    answers.append(await _panels_sun(face))
                learned = panels["learned"] or sunforecast.learn({}, {}, sum(f["kwp"] for f in panels["faces"]), dt_util.utcnow())
                if watts := sunforecast.together(answers, panels["inverter"], learned):
                    panels["watts"], panels["asked_at"] = watts, hass.loop.time()
                    devices["dirty"] = True
            report = _forecast_report()
            if report and not secondary:
                used = report[report["source"]]
                sensors[sensor.FORECAST].show(used[0], {
                    "tomorrow_kwh": used[1],
                    "source": "Capteurs choisis dans le plugin" if report["source"] == "sensors" else "Panneaux dessinés dans le Cockpit",
                    "aper_kwh": report["aper"],
                    "sensors_kwh": report["sensors"],
                })
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            _LOGGER.debug("Sun of the panels not read: %s", err)
        finally:
            panels["busy"] = False

    async def _collect(start: datetime, end: datetime) -> dict:
        """Measurements between two UTC dates, per quarter of an hour, in the format of /api/energydata.

        The server computes the house consumption: production + import - export + battery balance.
        """
        import_history = []
        export_history = []
        grid_unit = ""
        if meter_import and meter_export:
            import_history = await _get_history(hass, start, end, meter_import, use_delta=True)
            export_history = await _get_history(hass, start, end, meter_export, use_delta=True)
            if import_history or export_history:
                grid_unit = _unit(hass, meter_import, "kWh")
        if not import_history and not export_history:
            grid_history = await _get_history(hass, start, end, grid_entity)
            if not grid_import_positive:
                for pt in grid_history:
                    pt["value"] = -pt["value"]
            import_history, export_history = _split_signed(grid_history)
            grid_unit = _unit(hass, grid_entity)

        prod_history = []
        prod_unit = ""
        if meter_production:
            prod_history = await _get_history(hass, start, end, meter_production, use_delta=True)
            if prod_history:
                prod_unit = _unit(hass, meter_production, "kWh")
        if not prod_history and production_entity:
            prod_history = await _get_history(hass, start, end, production_entity)
            prod_unit = _unit(hass, production_entity)

        add_bat_history = []
        out_bat_history = []
        bat_unit = ""
        if meter_battery_charge and meter_battery_discharge:
            ch_history = await _get_history(hass, start, end, meter_battery_charge, use_delta=True)
            dis_history = await _get_history(hass, start, end, meter_battery_discharge, use_delta=True)
            if ch_history or dis_history:
                if battery_charge_positive:
                    add_bat_history, out_bat_history = ch_history, dis_history
                else:
                    add_bat_history, out_bat_history = dis_history, ch_history
                bat_unit = _unit(hass, meter_battery_charge, "kWh")
        if not add_bat_history and not out_bat_history and battery_entity:
            # Signed battery power: positive = charge, negative = discharge
            bat_history = await _get_history(hass, start, end, battery_entity)
            add_bat_history, out_bat_history = _split_signed(bat_history)
            bat_unit = _unit(hass, battery_entity)

        soc_history = []
        if battery_soc_entity:
            soc_history = await _get_history(hass, start, end, battery_soc_entity)

        # The solar forecast: read now, and kept for the quarters sent later (the sensors only give today and tomorrow); sent
        # from the start of the period, the future included, for the planning of the next day
        forecasts = share.own(hass, entry).setdefault("forecasts", {})
        forecasts.update(_solar_forecast())
        oldest = dt_util.utcnow() - timedelta(hours=SOLAR_FORECAST_KEEP_HOURS)
        for moment in [m for m in forecasts if m < oldest]:
            del forecasts[moment]
        forecast_history = [
            {"timestamp": moment.isoformat(), "value": round(power, 1)}
            for moment, power in sorted(forecasts.items())
            if moment >= start
        ]

        payload = {
            "productionForecast": forecast_history,
            "weatherHistory": await _get_weather(start, end),
            "productionUnit": prod_unit,
            "productionHistory": prod_history,
            "importUnit": grid_unit,
            "importHistory": import_history,
            "exportUnit": grid_unit,
            "exportHistory": export_history,
            "addBatteryUnit": bat_unit,
            "addBatteryHistory": add_bat_history,
            "outBatteryUnit": bat_unit,
            "outBatteryHistory": out_bat_history,
            "socHistory": soc_history,
            "consumers": [],
        }

        for consumer in entry.options.get(CONF_CONSUMERS, []):
            entity_id = consumer["entity"]
            name = consumer["name"]
            is_counter, sc, dc, unit = _detect_counter(hass, entity_id, name)
            if is_counter is None:
                continue
            c_history = await _get_history(hass, start, end, entity_id, use_delta=is_counter)
            # A counter whose unit is not loaded yet (cache): kWh, as for the meters
            c_unit = unit or ("kWh" if is_counter else "")
            added_ids = consumer.get(CONF_ADD_ENTITIES, [])
            subtract_ids = consumer.get(CONF_SUBTRACT_ENTITIES, [])
            if added_ids or subtract_ids:
                # A group, or entities counted elsewhere: each entity read in its own kind (power or energy), in kWh per
                # quarter of an hour, then main + added - subtracted
                async def _kwh_of(eid: str) -> list[dict] | None:
                    counter, _sc, _dc, eid_unit = _detect_counter(hass, eid, f"{name}:{eid}")
                    if counter is None:
                        return None
                    history = await _get_history(hass, start, end, eid, use_delta=counter)
                    return consumer_math.to_kwh(history, eid_unit or _unit(hass, eid), counter)

                added = [h for h in [await _kwh_of(eid) for eid in added_ids] if h is not None]
                subtracted = [h for h in [await _kwh_of(eid) for eid in subtract_ids] if h is not None]
                c_history = consumer_math.combine(consumer_math.to_kwh(c_history, c_unit, is_counter), added, subtracted)
                c_unit = "kWh"
            _LOGGER.debug(
                "Consumer %s: sc=%r dc=%r unit=%r counter=%s pts=%d adds=%d subs=%d",
                name, sc, dc, unit, is_counter, len(c_history), len(added_ids), len(subtract_ids),
            )
            payload["consumers"].append({
                "name": name,
                "unit": c_unit,
                "category": consumer.get("category", "other"),
                "history": c_history,
            })

        return payload

    async def _post(payload: dict) -> bool:
        try:
            async with session.post(
                API_URL, json=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=60)
            ) as resp:
                if resp.status == 200:
                    return True
                if resp.status == 401:
                    _LOGGER.error("APER : clé API refusée, demandez-en une nouvelle à l'APER")
                else:
                    _LOGGER.error("API error %s: %s", resp.status, await resp.text())
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            _LOGGER.error("Failed to send data: %s", type(err).__name__)
        return False

    async def _send_data(_now=None):
        # Not set up yet (only its entities shown to the APER): nothing measured
        if not grid_entity:
            return
        if not hass.states.get(grid_entity):
            _LOGGER.warning("Grid entity not available")
            return

        now = dt_util.utcnow()
        # The last quarter of an hour is still running: it is sent again, complete, next time
        payload = await _collect(_bucket_start(now - interval_td), now)
        if await _post(payload):
            _LOGGER.debug(
                "History sent: %d prod, %d imp, %d exp, %d bat, %d consumers",
                len(payload["productionHistory"]),
                len(payload["importHistory"]),
                len(payload["exportHistory"]),
                len(payload["addBatteryHistory"]) + len(payload["outBatteryHistory"]),
                len(payload["consumers"]),
            )

    async def _backfill(_now=None):
        """Combler les trous des derniers jours depuis le recorder HA."""
        if not grid_entity:
            return
        failures = share.own(hass, entry).setdefault("failures", {})

        now = dt_util.utcnow()
        start = _bucket_start(now - timedelta(days=BACKFILL_DAYS))
        current = _bucket_start(now)

        try:
            async with session.get(
                COVERAGE_API_URL,
                params={"from": start.strftime(SLOT_FORMAT), "to": current.strftime(SLOT_FORMAT)},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("Coverage API error: %s", resp.status)
                    return
                coverage = await resp.json()
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            _LOGGER.warning("Coverage API unreachable: %s", type(err).__name__)
            return

        existing = set(coverage.get("slots", []))
        # The server compares consumer names without case
        consumer_existing = {
            name.lower(): set(slots) for name, slots in coverage.get("consumerSlots", {}).items()
        }

        expected = set()
        bucket = start
        while bucket < current:
            expected.add(bucket.strftime(SLOT_FORMAT))
            bucket += timedelta(minutes=BUCKET_MINUTES)

        missing = expected - existing

        for consumer in entry.options.get(CONF_CONSUMERS, []):
            c_name = _consumer_name(consumer["name"])
            c_missing = expected - consumer_existing.get(c_name.lower(), set())
            if c_missing:
                _LOGGER.info("Backfill: consommateur '%s' manque %d slots", c_name, len(c_missing))
            missing |= c_missing

        if not missing:
            _LOGGER.debug("Backfill: aucun trou détecté")
            return

        actionable = sorted(s for s in missing if failures.get(s, 0) < BACKFILL_MAX_RETRIES)
        if not actionable:
            _LOGGER.debug("Backfill: tous les trous ont atteint le max de tentatives")
            return

        _LOGGER.info("Backfill: %d trous, %d à traiter", len(missing), len(actionable))

        # Consecutive quarters of an hour grouped into ranges of 24 h at most
        ranges = []
        for slot_str in actionable:
            slot_dt = datetime.strptime(slot_str, SLOT_FORMAT).replace(tzinfo=dt_util.UTC)
            slot_end = slot_dt + timedelta(minutes=BUCKET_MINUTES)
            if ranges and ranges[-1][1] == slot_dt and slot_end - ranges[-1][0] <= timedelta(hours=24):
                ranges[-1][1] = slot_end
            else:
                ranges.append([slot_dt, slot_end])

        _LOGGER.info("Backfill: %d tranches à envoyer", len(ranges))

        for idx, (r_start, r_end) in enumerate(ranges):
            if idx > 0:
                await asyncio.sleep(5)

            range_slots = []
            s = r_start
            while s < r_end:
                range_slots.append(s.strftime(SLOT_FORMAT))
                s += timedelta(minutes=BUCKET_MINUTES)

            try:
                payload = await _collect(r_start, r_end)

                has_main = bool(payload["importHistory"] or payload["exportHistory"])
                has_consumers = any(c["history"] for c in payload["consumers"])
                if not has_main and not has_consumers:
                    for sl in range_slots:
                        failures[sl] = failures.get(sl, 0) + 1
                    _LOGGER.info("Backfill: pas de données recorder pour %s→%s", r_start, r_end)
                    continue

                # Sent again until it is complete, but only a few times: without weather (Open-Meteo
                # unavailable, no location in Home Assistant) the server keeps asking for these slots
                if not await _post(payload) or not payload["weatherHistory"]:
                    for sl in range_slots:
                        failures[sl] = failures.get(sl, 0) + 1
                else:
                    _LOGGER.info("Backfill OK: %s → %s (%d points)", r_start, r_end,
                                 len(payload["productionHistory"]))

            except Exception as err:  # noqa: BLE001 - one bad range must not stop the others
                _LOGGER.error("Backfill error %s→%s: %s", r_start, r_end, err)

    def _read_number(entity_id):
        """Current value of an entity, or None if unknown."""
        state = hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in ("unavailable", "unknown", ""):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    def _read_power_w(entity_id):
        """Current power of an entity in watts, or None."""
        value = _read_number(entity_id)
        if value is None:
            return None
        unit = (hass.states.get(entity_id).attributes.get("unit_of_measurement") or "").lower().strip()
        return value * 1000 if unit == "kw" else value

    def _charger_stopped(power_eid: str) -> bool:
        """Whether the station of this power sensor (the one that has it as its power, or the only one) says, by its status,
        that it does not charge; False when unknown."""
        chargers = entry.options.get(CONF_CHARGERS, [])
        charger = next((c for c in chargers if c.get(CONF_CHARGER_POWER_ENTITY) == power_eid), None)
        if charger is None and len(chargers) == 1:
            charger = chargers[0]
        driver = drivers.driver_for(hass, charger, charger.get(CONF_CHARGER_BRAND)) if charger else None
        # Paused (SuspendedEVSE after a stop), waiting for the car (SuspendedEV), finished: it takes nothing
        if driver is None or not driver.RUNNING_STATUSES or driver.status() is None:
            return False
        return not driver.is_running()

    def _live_values() -> dict:
        """Instantaneous values, in W: grid positive = import, battery positive = charge."""
        grid = _read_power_w(grid_entity)
        if grid is not None and not grid_import_positive:
            grid = -grid

        consumers_live = []
        for consumer in entry.options.get(CONF_CONSUMERS, []):
            power_eid = consumer.get(CONF_CONSUMER_POWER_ENTITY)
            if not power_eid:
                # The main entity is used when it is a power sensor, not an energy counter
                if _detect_counter(hass, consumer["entity"], consumer["name"])[0] is False:
                    power_eid = consumer["entity"]
            main_w = _read_power_w(power_eid) if power_eid else None
            # A station whose status says it no longer charges: 0 W at once (its power sensor, from the cloud or the meter
            # values of OCPP, is a minute or so late)
            if main_w is not None and consumer.get("category") == "ev_charger" and _charger_stopped(power_eid):
                main_w = 0

            def _powers(ids: list[str], label: str) -> list[float | None]:
                # Only power sensors are live: an energy counter counts 0
                return [_read_power_w(eid) if _detect_counter(hass, eid, f"{label}:{eid}")[0] is False else None for eid in ids]

            power_w = consumer_math.live_power(main_w, _powers(consumer.get(CONF_ADD_ENTITIES, []), consumer["name"]),
                                               _powers(consumer.get(CONF_SUBTRACT_ENTITIES, []), consumer["name"]))
            if power_w is None:
                continue
            consumers_live.append({
                "name": consumer["name"],
                "category": consumer.get("category", "other"),
                "power": power_w,
            })

        return {
            "grid": grid,
            "production": _read_power_w(production_entity),
            "battery": _read_power_w(battery_entity),
            "batterySoc": _read_number(battery_soc_entity),
            "consumers": consumers_live,
        }

    # Live: WebSocket kept open to the site. The site says when one of the member's cockpits is open;
    # values are then sent at each change of a sensor (at most once a second) and every 10 s anyway.
    live = {"ws": None, "watching": False, "dirty": False, "busy": False, "last_sent": 0.0}
    # The entities shown to the APER, only while the member shares them and an admin looks: all of them, then those that changed
    showing = {"on": False, "sent": None, "until": None, "chosen_at": 0.0, "asked": [], "config": False, "busy": False}

    async def _live_connection():
        delay = LIVE_RECONNECT_MIN_SECONDS
        interrupted = False
        while True:
            try:
                async with session.ws_connect(LIVE_WS_URL, headers=headers, heartbeat=30) as ws:
                    live["ws"] = ws
                    delay = LIVE_RECONNECT_MIN_SECONDS
                    if interrupted:
                        _LOGGER.info("Live : connexion rétablie")
                        interrupted = False
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            message = json.loads(msg.data)
                        except ValueError:
                            continue
                        if message.get("type") == "watch":
                            live["watching"] = bool(message.get("on"))
                            live["dirty"] = live["watching"]
                        elif message.get("type") == "entities":
                            was, showing["on"] = showing["on"], bool(message.get("on"))
                            # The values asked for among the others, chosen again at once
                            showing["asked"] = [e for e in message.get("asked") or [] if isinstance(e, str)]
                            showing["chosen_at"] = float("-inf")
                            showing["config"] = message.get("config") is True
                            if not was:
                                showing["sent"] = None
                        elif message.get("type") == "proposal":
                            hass.async_create_task(_proposal_check())
                        elif message.get("type") == "news":
                            hass.async_create_task(_news_check())
                        elif message.get("type") == "panels":
                            panels["read_at"] = float("-inf")
                            hass.async_create_task(_panels_tick())
                        elif message.get("type") == "planning":
                            # A setting of the charge changed in the Cockpit: the planning asked again at once, not at the next
                            # quarter of an hour (a charge "Tout de suite" turned back to "Auto" ran on up to 15 minutes)
                            planning["quarter"] = None
                            hass.async_create_task(_planning_tick())
            except asyncio.CancelledError:
                raise
            except aiohttp.WSServerHandshakeError as err:
                if err.status == 401:
                    _LOGGER.error("APER : clé API refusée pour le live")
                    delay = LIVE_RECONNECT_MAX_SECONDS
                elif not interrupted:
                    _LOGGER.info("Live interrompu (HTTP %s), reprise automatique", err.status)
                interrupted = True
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
                # Said once: during an Internet outage this would otherwise fill the log
                if not interrupted:
                    _LOGGER.info("Live interrompu (%s), reprise automatique", type(err).__name__)
                interrupted = True
            finally:
                live["ws"] = None
                live["watching"] = False
                showing["on"] = False
            if not interrupted:
                # Closed by the site (restart, update): it is usually back within seconds
                interrupted = True
            await asyncio.sleep(delay)
            delay = min(delay * 2, LIVE_RECONNECT_MAX_SECONDS)

    @callback
    def _live_changed(_event: Event) -> None:
        live["dirty"] = True

    async def _live_tick(_now=None):
        ws = live["ws"]
        if ws is None or ws.closed or not live["watching"] or live["busy"]:
            return
        now = hass.loop.time()
        if not live["dirty"] and now - live["last_sent"] < LIVE_HEARTBEAT_SECONDS:
            return
        live["busy"] = True
        live["dirty"] = False
        live["last_sent"] = now
        try:
            await ws.send_json(_live_values())
        except (aiohttp.ClientError, ConnectionResetError, RuntimeError):
            # The connection loop notices the closing and reconnects
            pass
        finally:
            live["busy"] = False

    # A configuration proposed by the APER: only announced (propose.py), the member accepts it or not in the options
    async def _proposal_check(_now=None):
        await propose.check(hass, entry)

    # The notifications of the APER (news.py): in Home Assistant and on every phone of its app; a touch opens "Nouveautés"
    news_state = {"busy": False}

    async def _news_check(_now=None):
        if secondary or news_state["busy"]:
            return
        news_state["busy"] = True
        try:
            store = share.own_store(hass, entry, "news")
            known = (await store.async_load() or {}).get("last")
            async with session.get(news.news_url(known, NEWS_API_URL), headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    return
                answer = await resp.json()
            shown, last = news.to_show(known if isinstance(known, int) else None, answer)
            for item in shown:
                tag = f"{DOMAIN}_news_{item['id']}"
                persistent_notification.async_create(hass, f"{item['message']}\n\n[Voir les nouveautés]({COCKPIT_NEWS_URL})", item["title"], tag)
                payload = {"title": item["title"], "message": item["message"],
                           "data": {"url": COCKPIT_NEWS_URL, "clickAction": COCKPIT_NEWS_URL, "tag": tag}}
                for service in hass.services.async_services().get("notify", {}):
                    if service.startswith("mobile_app_"):
                        try:
                            await hass.services.async_call("notify", service, payload, blocking=False)
                        except Exception as err:  # noqa: BLE001 - one phone not reached must not stop the others
                            _LOGGER.warning("Notification of the APER not sent to %s: %s", service, err)
            if last != known:
                await store.async_save({"last": last})
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            _LOGGER.debug("Notifications of the APER not read: %s", err)
        finally:
            news_state["busy"] = False

    async def _showing_tick(_now=None):
        ws = live["ws"]
        if ws is None or ws.closed or not showing["on"] or showing["busy"]:
            return
        showing["busy"] = True
        try:
            until = share.until(hass, entry)
            if until is None:
                # Not shared, or no longer: said once, then nothing more is sent
                showing["on"] = False
                await ws.send_json({"type": "entities", "until": None, "full": True, "items": []})
                return
            before, full = showing["sent"], False
            if before is None or showing["until"] != until or hass.loop.time() - showing["chosen_at"] >= entity_share.CHOOSE_SECONDS:
                chosen = await share.chosen(hass, entry, showing["asked"])
                # Started again, or an entity that came or went: all of them
                full = showing["sent"] is None or before.keys() != chosen.keys() or showing["until"] != until
                showing["sent"], showing["until"], showing["chosen_at"] = chosen, until, hass.loop.time()
                changed = list(chosen.values()) if full else [e for eid, e in chosen.items() if e != before[eid]]
            else:
                # Only the values of those chosen, not all the entities of the home every second
                changed = []
                for eid, sent in before.items():
                    # One of the others, by its name only
                    if "state" not in sent:
                        continue
                    state = hass.states.get(eid)
                    value = entity_share.item({"id": eid, "state": state.state if state else "unavailable"}).get("state")
                    if value != sent.get("state"):
                        before[eid] = {**sent, "state": value}
                        changed.append(before[eid])
            # The configuration as it is, to start from: only when the member agreed, never its key
            if full and showing["config"]:
                config = proposal.export(dict(entry.data), dict(entry.options)) if share.current(hass, entry)["config"] else None
                await ws.send_json({"type": "entities_config", "config": config})
            if changed or full:
                for message in entity_share.messages(changed, until.isoformat(), full):
                    await ws.send_json(message)
        except (aiohttp.ClientError, ConnectionResetError, RuntimeError):
            showing["sent"] = None
        finally:
            showing["busy"] = False

    def _read_state(entity_id):
        """Current state of an entity as Home Assistant gives it, or None if unknown."""
        state = hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in ("unavailable", "unknown", ""):
            return None
        return state.state

    def _device_class(entity_id):
        state = hass.states.get(entity_id) if entity_id else None
        return state.attributes.get("device_class") if state is not None else None

    def _read_energy_kwh(entity_id):
        value = _read_number(entity_id)
        if value is None:
            return None
        unit = (hass.states.get(entity_id).attributes.get("unit_of_measurement") or "").lower().strip()
        return value / 1000 if unit == "wh" else value

    def _car_level(car: dict) -> tuple[float | None, str | None]:
        """The level of a car, or what its sensor gives when it is not a percentage (announce.car_level); said once to the member."""
        entity = car.get(CONF_CAR_SOC_ENTITY)
        state = hass.states.get(entity) if entity else None
        level, wrong = car_level(state.state, state.attributes.get("unit_of_measurement")) if state is not None else (None, None)
        if wrong is not None and entity not in wrong_levels and not secondary:
            wrong_levels.add(entity)
            persistent_notification.async_create(
                hass, f"Le capteur choisi pour le niveau ({entity}) donne « {wrong} » : ce n'est pas un pourcentage, il n'est pas utilisé. "
                "Choisissez celui en % dans APER HEMS › Configurer › Voitures électriques.",
                f"APER HEMS · niveau de {car[CONF_NAME]}", f"{DOMAIN}_level_{entity}")
        return level, wrong

    wrong_levels: set[str] = set()

    def _devices() -> dict:
        """The cars, charging stations and solar batteries of the options, with the state of their entities (read by the site)."""
        cars = [{
            "name": car[CONF_NAME],
            "brand": car.get(CONF_CAR_BRAND),
            "capacityKwh": car.get(CONF_CAR_CAPACITY),
            "soc": _car_level(car)[0],
            "wrongLevel": _car_level(car)[1],
            "status": _read_state(car.get(CONF_CAR_STATUS_ENTITY)),
            # What the status measures (Home Assistant's device class): "plug" says plugged in or not, "battery_charging" only
            # whether it charges (its "off" says nothing of the cable)
            "statusClass": _device_class(car.get(CONF_CAR_STATUS_ENTITY)),
        } for car in entry.options.get(CONF_CARS, [])]
        chargers = []
        for charger in entry.options.get(CONF_CHARGERS, []):
            switch = _read_state(charger.get(CONF_CHARGER_SWITCH_ENTITY))
            chargers.append({
                "name": charger[CONF_NAME],
                "brand": charger.get(CONF_CHARGER_BRAND, "other"),
                "switchOn": None if switch is None else switch == "on",
                "currentA": _read_number(charger.get(CONF_CHARGER_CURRENT_ENTITY)),
                "plugged": _read_state(charger.get(CONF_CHARGER_PLUGGED_ENTITY)),
                "powerW": _read_power_w(charger.get(CONF_CHARGER_POWER_ENTITY)),
                "energyKwh": _read_energy_kwh(charger.get(CONF_CHARGER_ENERGY_ENTITY)),
                "phases": charger.get(CONF_CHARGER_PHASES),
                "minCurrentA": charger.get(CONF_CHARGER_MIN_CURRENT),
                "maxCurrentA": charger.get(CONF_CHARGER_MAX_CURRENT),
            })
        batteries = [{
            "name": battery[CONF_NAME],
            "capacityKwh": battery.get(CONF_BATTERY_CAPACITY),
            "soc": _read_number(battery.get(CONF_BATTERY_LEVEL_ENTITY)),
            "chargeKw": battery.get("charge_kw", BATTERY_DEFAULTS["charge_kw"]),
            "dischargeKw": battery.get("discharge_kw", BATTERY_DEFAULTS["discharge_kw"]),
            "minSoc": battery.get("min_soc", BATTERY_DEFAULTS["min_soc"]),
            "maxSoc": battery.get("max_soc", BATTERY_DEFAULTS["max_soc"]),
            "efficiency": battery.get("efficiency", BATTERY_DEFAULTS["efficiency"]),
            "wearCt": battery.get("wear_ct", BATTERY_DEFAULTS["wear_ct"]),
            "endSoc": battery.get("end_soc", BATTERY_DEFAULTS["end_soc"]),
        } for battery in entry.options.get(CONF_BATTERIES, [])]
        return {"cars": cars, "chargers": chargers, "batteries": batteries, "gridMaxKw": entry.options.get(CONF_GRID_MAX_KW),
                "forecast": _forecast_report(), **({"network": found_network["addresses"], **_installed()} if share_devices else {})}

    def _installed() -> dict:
        """What is already installed, among the devices of "Mes appareils" (installed.py: nothing else leaves the home)."""
        try:
            entities, home = er.async_get(hass), dr.async_get(hass)
            chosen = [e for i in installed.entity_ids([dict(entry.data), dict(entry.options)]) if (e := entities.async_get(i))]
            used = {e.platform for e in chosen} - {DOMAIN}
            brands = [d.manufacturer for e in chosen if e.device_id and (d := home.async_get(e.device_id))]
            entries = [(e.domain, str(e.state.value)) for domain in {*installed.INTEGRATIONS, *used}
                       for e in hass.config_entries.async_entries(domain) if e.disabled_by is None and e.source != "ignore"]
            # Walked through, never used as a mapping (deprecated); the versions of Home Assistant before gave the ids, not the devices
            known = [home.async_get(d) if isinstance(d, str) else d for d in home.devices]
            texts = [t for d in known if d is not None for t in (d.manufacturer, d.model, d.name)]
            return {"integrations": installed.integrations(entries, used), "makers": installed.makers(texts, brands)}
        except Exception:  # noqa: BLE001 - never stops the cars and the stations from being sent
            _LOGGER.debug("Installed integrations not read", exc_info=True)
            return {}

    # What is installed and the addresses of the devices leave the home only when the member ticked it ("Mes appareils" of the options)
    share_devices = bool(options.get(CONF_SHARE_DEVICES, DEVICES_SHARE_DEFAULTS[CONF_SHARE_DEVICES]))
    # The addresses of the devices of "Mes appareils" (network.py); None until read once
    found_network: dict = {"addresses": None}

    async def _read_network() -> None:
        """From what Home Assistant already knows of the network: each source may be missing, the others are then enough."""
        hosts, heard = [], []
        try:
            from homeassistant.components.dhcp import async_discovered_service_info  # noqa: PLC0415

            hosts = [(d.ip, d.hostname, d.macaddress) for d in async_discovered_service_info(hass)]
        except Exception:  # noqa: BLE001 - not loaded, or changed by a version of Home Assistant
            _LOGGER.debug("Network: no list of the hosts", exc_info=True)
        try:
            known = {str(mac).replace(":", "").lower() for _, _, mac in hosts}
            table = await hass.async_add_executor_job(lambda: Path("/proc/net/arp").read_text(encoding="ascii"))
            hosts += [h for h in network.neighbours(table) if h[2].replace(":", "").lower() not in known]
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Network: no neighbours", exc_info=True)
        try:
            from homeassistant.components.zeroconf import async_get_instance  # noqa: PLC0415

            heard = network.services(await async_get_instance(hass))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Network: nothing announced", exc_info=True)
        found_network["addresses"] = network.find(hosts, heard)

    devices = {"dirty": True, "busy": False, "last_sent": 0.0}

    # A car or a station that says it is plugged in or not: sent at once, not at the next tick (the site gives the station to
    # the car that said it last)
    plug_states = {e for e in [*(c.get(CONF_CAR_STATUS_ENTITY) for c in entry.options.get(CONF_CARS, [])),
                               *(c.get(CONF_CHARGER_PLUGGED_ENTITY) for c in entry.options.get(CONF_CHARGERS, []))] if e}

    @callback
    def _devices_changed(event: Event) -> None:
        devices["dirty"] = True
        if event.data.get("entity_id") in plug_states and not devices["busy"]:
            hass.async_create_task(_devices_tick())

    async def _devices_tick(_now=None):
        if devices["busy"]:
            return
        now = hass.loop.time()
        # Even without any car or station: the site forgets the removed ones, and sees what a new member installs
        if not devices["dirty"] and now - devices["last_sent"] < DEVICES_HEARTBEAT_SECONDS:
            return
        devices["busy"] = True
        devices["dirty"] = False
        devices["last_sent"] = now
        try:
            if share_devices and (found_network["addresses"] is None or now - devices.get("network", 0.0) >= DEVICES_HEARTBEAT_SECONDS):
                devices["network"] = now
                await _read_network()
            async with session.post(
                DEVICES_API_URL, json=_devices(), headers=headers, timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status != 200:
                    _LOGGER.debug("Devices: HTTP %s", resp.status)
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            # Tried again in a minute
            devices["last_sent"] = now - DEVICES_HEARTBEAT_SECONDS + 60
            _LOGGER.debug("Devices not sent: %s", type(err).__name__)
        finally:
            devices["busy"] = False

    device_entities = []
    for car in entry.options.get(CONF_CARS, []):
        device_entities.extend(car.get(key) for key in (CONF_CAR_SOC_ENTITY, CONF_CAR_STATUS_ENTITY))
    for charger in entry.options.get(CONF_CHARGERS, []):
        device_entities.extend(charger.get(key) for key in (
            CONF_CHARGER_SWITCH_ENTITY, CONF_CHARGER_CURRENT_ENTITY, CONF_CHARGER_PLUGGED_ENTITY,
            CONF_CHARGER_POWER_ENTITY, CONF_CHARGER_ENERGY_ENTITY))
    device_entities.extend(battery.get(CONF_BATTERY_LEVEL_ENTITY) for battery in entry.options.get(CONF_BATTERIES, []))
    device_entities = sorted({eid for eid in device_entities if eid})
    if device_entities:
        entry.async_on_unload(async_track_state_change_event(hass, device_entities, _devices_changed))
    entry.async_on_unload(async_track_time_interval(hass, _devices_tick, timedelta(seconds=DEVICES_MIN_SECONDS)))

    # The planning of the HEMS: fetched every quarter of an hour, shown every minute in its sensors (sensor.py): where the home takes its
    # energy in the current quarter of an hour, and what the car does
    planning = {"data": None, "quarter": None, "busy": False, "received": None}

    def _planning_write() -> None:
        data = planning["data"]
        if not data or secondary:
            return
        now = dt_util.utcnow()
        quarters = []
        for quarter in data.get("quarters", []):
            start = dt_util.parse_datetime(quarter["start"])
            if start is not None:
                quarters.append((start, quarter))
        current = next((q for start, q in reversed(quarters) if start <= now), None)
        coming = [(start, q) for start, q in quarters if start + timedelta(minutes=15) > now]
        if current is None:
            return
        # When the source and the car change next
        next_source = next((start for start, q in coming if q["source"] != current["source"]), None)
        next_car = next((start for start, q in coming if q["car"] != current["car"]), None)
        local = lambda dt: dt_util.as_local(dt).isoformat() if dt else None
        generated = dt_util.parse_datetime(data.get("generatedAt") or "")
        common = {
            "car_name": data.get("carName"),
            # How old the planning is: above 30 minutes it should not be followed any more
            "age_minutes": round((now - generated).total_seconds() / 60) if generated else None,
            "battery_soc": current.get("batterySoc"),
            "planned_soc": current.get("plannedSoc"),
            "price": current.get("price"),
            "generated_at": data.get("generatedAt"),
        }
        sensors[sensor.PLANNING].show(current["source"], {
            "label": current.get("sourceLabel"),
            "next_change": local(next_source),
            **common,
            # The next 24 hours from the quarter of an hour in progress (more would be too big for the recorder)
            "planning": [{
                "start": local(start), "source": q["source"], "car": q["car"], "car_current_a": q.get("carCurrentA", 0),
                "car_source": q.get("carSource", "none"),
                "battery_soc": q.get("batterySoc"), "planned_soc": q.get("plannedSoc"), "price": q.get("price"),
            } for start, q in coming[:96]],
        })
        # As sensor.action_energie_actuelle of the Pilote project: Charging, Discharging, Consommation sur le Grid
        sensors[sensor.ACTION].show(PILOTE_ACTIONS.get(current["source"], "none"), {
            "source": current["source"],
            "next_change": local(next_source),
            "generated_at": data.get("generatedAt"),
        })
        sensors[sensor.CAR].show(current["car"], {
            "label": current.get("carLabel"),
            "current_a": current.get("carCurrentA", 0),
            "phases": current.get("carPhases", 0),
            # As sensor.ve_charging_slot of the Pilote project
            "slot": current["car"] == "charge",
            # Where its energy comes from: solar (planned on the surplus by "Solaire d'abord": follow it), grid (at the current
            # planned, the battery does not give to it), battery
            "source": current.get("carSource", "none"),
            # Its charge mode, and whether an unexpected solar surplus may go into it ("Solaire d'abord", in its ranges, not full)
            "mode": data.get("carMode"),
            "solar_allowed": current.get("solarAllowed", False),
            "next_change": local(next_car),
            **common,
        })

    # The log of the HEMS: each command (stations, battery) with its reason and the live figures of that moment, sent to the
    # site every minute (kept a year there, for the admins: to understand its decisions)
    hems_logs: list[dict] = []
    hems_logs_state = {"busy": False}

    def _hems_log(category: str, action: str, reason: str | None, device: str | None = None, test: bool = False,
                  **details) -> None:
        values = _live_values()
        figures = {
            "productionW": values.get("production"),
            "gridW": values.get("grid"),
            "batteryW": values.get("battery"),
            "batterySoc": values.get("batterySoc"),
        }
        figures.update({key: value for key, value in details.items() if value is not None})
        figures = {key: (round(value, 1) if isinstance(value, float) else value) for key, value in figures.items() if value is not None}
        hems_logs.append({"at": dt_util.utcnow().isoformat(), "category": category, "action": action, "device": device,
                          "reason": reason, "test": test, "details": figures})
        del hems_logs[:-LOGS_MAX_WAITING]

    async def _send_hems_logs() -> None:
        if not hems_logs or hems_logs_state["busy"]:
            return
        hems_logs_state["busy"] = True
        batch = hems_logs[:]
        try:
            async with session.post(LOGS_API_URL, json=batch, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    del hems_logs[:len(batch)]
                else:
                    _LOGGER.debug("Logs: HTTP %s", resp.status)
                    # An old site without the log: nothing kept
                    if resp.status in (404, 405):
                        del hems_logs[:len(batch)]
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            # Tried again in a minute
            _LOGGER.debug("Logs not sent: %s", type(err).__name__)
        finally:
            hems_logs_state["busy"] = False

    # The control of the battery: the mode entity set to the option of the source of the quarter of an hour in progress, only
    # when it changes (a manual change holds until the next one); in test mode, only written into the commands sensor
    control = {**CONTROL_DEFAULTS, **{k: v for k, v in options.items() if k in CONTROL_DEFAULTS or k == CONF_CONTROL_MODE_ENTITY}}
    control_entity = control.get(CONF_CONTROL_MODE_ENTITY)
    control_options = {
        "charge_grid": control[CONF_CONTROL_CHARGE_GRID],
        "grid_only": control[CONF_CONTROL_GRID_ONLY],
        "solar": control[CONF_CONTROL_AUTO],
        "discharge": control[CONF_CONTROL_AUTO],
    }
    control_state = {"last": None}

    def _batteries_full() -> bool:
        levels = [(_read_number(battery.get(CONF_BATTERY_LEVEL_ENTITY)), battery.get("max_soc", BATTERY_DEFAULTS["max_soc"]))
                  for battery in entry.options.get(CONF_BATTERIES, [])]
        known = [(soc, top) for soc, top in levels if soc is not None]
        return bool(known) and all(soc >= top - 0.5 for soc, top in known)

    async def _control() -> None:
        if not control_entity:
            return
        data = planning["data"] or {}
        generated = dt_util.parse_datetime(data.get("generatedAt") or "")
        now = dt_util.utcnow()
        source, reason = None, None
        if generated is None or now - generated > timedelta(minutes=CONTROL_MAX_PLANNING_AGE_MINUTES):
            # No recent planning: self-consumption
            source, reason = "solar", "planning trop ancien"
        else:
            for quarter in data.get("quarters", []):
                start = dt_util.parse_datetime(quarter["start"])
                if start is not None and start <= now < start + timedelta(minutes=15):
                    source, reason = quarter["source"], quarter.get("sourceLabel")
        # The batteries full (live level at their highest): no charge from the grid, whatever the planning says, until the end
        # of this quarter of an hour (once full, its level drops a little and it would charge again: a change every minute).
        # It keeps its energy ("Consommer sur le grid"): the planning charged it because the grid is cheap now, not to give it
        quarter_end = (now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % 15) + timedelta(minutes=15))
        if source == "charge_grid" and (control_state.get("full_until") == quarter_end or _batteries_full()):
            control_state["full_until"] = quarter_end
            source, reason = "grid_only", "Batterie pleine : elle garde son énergie jusqu'au prochain quart d'heure"
        # A car charging on the sun above the house's base load: the battery gives it the difference only when it is well ahead
        # of the planning, otherwise it keeps its energy (the grid gives what the sun does not)
        if source in ("solar", "discharge", "grid_only") and chargers_control[CONF_CHARGERS_CONTROL] and not testing["on"]:
            override = charger_control.battery_source(data, now)
            if override is not None:
                source, reason = override
        option = control_options.get(source)
        if not option or option == control_state["last"]:
            return
        planned = next((q.get("sourceLabel") for q in data.get("quarters", [])
                        if (start := dt_util.parse_datetime(q["start"])) is not None and start <= now < start + timedelta(minutes=15)), None)
        advance = charger_control.battery_advance_kwh(data, now) if data else None
        control_state["last"] = option
        test = bool(control[CONF_CONTROL_TEST])
        if not test:
            domain = control_entity.split(".")[0]
            try:
                await hass.services.async_call(domain, "select_option", {"entity_id": control_entity, "option": option}, blocking=True)
            except Exception as err:  # noqa: BLE001 - an unknown option or a missing entity must not stop the plugin
                control_state["last"] = None
                _LOGGER.warning("Battery control: %s not set to %s: %s", control_entity, option, err)
                _hems_log("battery", f"{option} refusé", str(err) or type(err).__name__, control_entity, test, source=source)
                return
        _hems_log("battery", option, reason, control_entity, test, source=source, planned=planned,
                  advanceKwh=round(advance, 2) if advance is not None else None)
        sensors[sensor.COMMANDS].show(option, {
            "entity": control_entity,
            "source": source,
            "reason": reason,
            "test": test,
            "sent_at": dt_util.as_local(now).isoformat(),
        })

    # The control of the charging stations: the station of the car the planning charges (its name in the planning), through
    # the driver of its brand (decisions in drivers/control.py)
    chargers_control = {**CHARGERS_CONTROL_DEFAULTS, **{k: v for k, v in options.items() if k in CHARGERS_CONTROL_DEFAULTS}}

    def _charger_log(name: str, command: str, reason: str, test: bool, **extra) -> None:
        _hems_log("ev", command, reason, name, test, status=extra.get("status"), currentA=extra.get("current_a"),
                  phases=extra.get("phases"), surplusW=extra.get("surplus_w"))
        sensors[sensor.CHARGER_COMMANDS].show(command, {
            "charger": name,
            "reason": reason,
            "test": test,
            "sent_at": dt_util.as_local(dt_util.utcnow()).isoformat(),
            **extra,
        })
        # A notification for what matters to follow it (not the current, set every minute): one per event, kept
        if chargers_control.get(CONF_CHARGERS_NOTIFY) and not command.endswith(" A"):
            at = dt_util.as_local(dt_util.utcnow())
            status = extra.get("status")
            message = f"{at:%H:%M:%S} · {command}{' (test)' if test else ''}\n\n{reason}"
            if status:
                message += f"\n\nStatut de la borne : {status}"
            persistent_notification.async_create(hass, message, f"APER HEMS · {name}", f"{DOMAIN}_charger_{at:%Y%m%d%H%M%S%f}")

    # A station set with a command of the car itself (the switch or the current of its integration): never driven, the HEMS commands
    # the station only, never the car (the insurance of the association covers it so); the member is told
    car_driven = {}
    if not secondary:
        stations, cars = entry.options.get(CONF_CHARGERS, []), entry.options.get(CONF_CARS, [])
        car_home = share.registry_home(hass, {e for c in [*stations, *cars] for e in (
            c.get(CONF_CHARGER_SWITCH_ENTITY), c.get(CONF_CHARGER_CURRENT_ENTITY), c.get(CONF_CAR_SOC_ENTITY), c.get(CONF_CAR_STATUS_ENTITY)) if e})
        car_driven = {c.get(CONF_NAME): found for c in stations if (found := proposal.car_commands(c, cars, car_home))}
        for name, found in car_driven.items():
            reason = (f"{', '.join(found)} commande la voiture, pas la borne : la borne n'est pas pilotée. Dans les options du plugin, "
                      "« Bornes de recharge », choisissez l'interrupteur et la consigne d'ampérage de la borne elle-même.")
            _LOGGER.error("Borne %s : %s", name, reason)
            _hems_log("ev", "Pas pilotée", reason, name)
            persistent_notification.async_create(hass, reason, f"APER HEMS · {name}", f"{DOMAIN}_car_command_{name}")

    # The phase mode each station had before the first change, kept across a restart until it is put back
    phases_store = share.own_store(hass, entry, "phases")

    async def _keep_phases(modes: dict[str, str]) -> None:
        await phases_store.async_save(dict(modes))

    grid_max_kw = entry.options.get(CONF_GRID_MAX_KW)
    charger_control = ChargerControl(
        hass, [c for c in entry.options.get(CONF_CHARGERS, []) if c.get(CONF_NAME) not in car_driven], _live_values, lambda: _read_power_w(production_entity),
        _charger_log, _LOGGER.warning, grid_max_w=float(grid_max_kw) * 1000 if grid_max_kw else None,
        phase_modes=await phases_store.async_load(), keep_phase_modes=_keep_phases)
    protect = {"last": 0.0, "busy": False}

    async def _protect() -> None:
        try:
            await charger_control.protect(planning["data"], dt_util.utcnow(), bool(chargers_control[CONF_CHARGERS_CONTROL_TEST]))
        finally:
            protect["busy"] = False

    @callback
    def _grid_changed(_event: Event) -> None:
        # The connection's limit: looked at, at most, every few seconds as the grid changes
        if not chargers_control[CONF_CHARGERS_CONTROL] or testing["on"] or protect["busy"]:
            return
        now = hass.loop.time()
        if now - protect["last"] < GRID_PROTECT_SECONDS:
            return
        protect["last"] = now
        protect["busy"] = True
        entry.async_create_background_task(hass, _protect(), f"{DOMAIN}_grid_protect")

    if grid_max_kw and grid_entity:
        entry.async_on_unload(async_track_state_change_event(hass, [grid_entity], _grid_changed))

    # The commands in progress, waited for when the plugin is removed
    driving = share.own(hass, entry).setdefault("driving", set())

    async def _drive_chargers() -> None:
        mine = object()
        driving.add(mine)
        try:
            await _drive()
        finally:
            driving.discard(mine)

    async def _drive() -> None:
        now = dt_util.utcnow()
        if not chargers_control[CONF_CHARGERS_CONTROL] or testing["on"]:
            # Not driven: only a car plugged in seen, for the alert of its next charge
            plugged = charger_control.watch_plugs(now)
            # The control turned off since: the phases it changed are put back
            if not testing["on"]:
                await charger_control.release_phases()
        else:
            plugged = await charger_control.tick(planning["data"], now, bool(chargers_control[CONF_CHARGERS_CONTROL_TEST]))
        if plugged:
            _plugged_in(now)
        await _tell_ends(now)
        await _ask_missing_car(now)

    missing_car = MissingCar()

    async def _ask_missing_car(now) -> None:
        """A station plugged in for 30 minutes with no car known on it (the car's status never said so: its wifi off): the phones
        asked which car it is, a button per car; nothing is charged for a car the site does not know."""
        received = planning["received"]
        if testing["on"] or secondary or received is None or now - received > timedelta(minutes=20):
            return
        cars = [c.get(CONF_NAME) for c in entry.options.get(CONF_CARS, []) if c.get(CONF_NAME)]
        if not cars:
            return
        plugged_at = {name: plug.get("plugged_at") if plug.get("unplugged") is False else None
                      for name, plug in charger_control.plugs.items()}
        data = planning["data"] or {}
        planned = data.get("chargerName") if data.get("carName") else None
        saying = sum(1 for name in car_status if _car_says_plugged(name))
        stations = [c.get(CONF_NAME) for c in entry.options.get(CONF_CHARGERS, [])]
        for station in missing_car.due(now, plugged_at, planned, saying):
            _alert_log("Alerte : aucune voiture", f"{station} branchée depuis 30 minutes sans voiture connue : choix de la voiture demandé")
            title, message = missing_car_message(station)
            index = stations.index(station) if station in stations else -1
            await _push(title, message, missing_car_actions(index, cars) if index >= 0 else None, tag=f"{DOMAIN}_missing_car")

    async def _set_plugged_car(station: str, car: str) -> None:
        """The car chosen from the alert of a station without car, given to the site (as « Voiture : » in the Cockpit, until it
        is unplugged), then the planning asked again and the alert of its next charge sent."""
        try:
            async with session.put(PLUGGED_CAR_API_URL, json={"charger": station, "car": car}, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    await _push("APER HEMS", f"La voiture n'a pas été enregistrée (HTTP {resp.status}).")
                    return
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            await _push("APER HEMS", f"La voiture n'a pas été enregistrée ({type(err).__name__}).")
            return
        _alert_log("Alerte : voiture renseignée", f"{car} sur {station}, choisie depuis la notification", car=car)
        now = dt_util.utcnow()
        announce["since"] = now - timedelta(seconds=PLUG_PLANNING_SECONDS)
        announce["chosen"] = car
        announce["note"] = f"Voiture renseignée : {car}."
        announce["note_shown"] = announce["note"]
        planning["quarter"] = None
        await _planning_tick()

    async def _tell_ends(now) -> None:
        """A charge that is over, the car still plugged in: the phones told, once until it is unplugged (not for a pause)."""
        if testing["on"]:
            return
        data = planning["data"] or {}
        stations = entry.options.get(CONF_CHARGERS, [])
        for name, done, started, ended in charger_control.watch_ends(now):
            car = data.get("carName") if data.get("chargerName") == name or len(stations) == 1 else None
            soc = next((_car_level(c)[0] for c in entry.options.get(CONF_CARS, []) if c.get(CONF_NAME) == car), None)
            said = (refused_message(car, soc) if started is None
                    else charged_message(car, soc, data.get("carTargetSoc") if car else None, started, ended, done, dt_util.as_local))
            if said is not None:
                charger_control.told_end(name)
                await _push(*said)

    def _plugged_in(now) -> None:
        """A car just plugged in: the planning asked again once the site knows it (the devices are sent within 10 s), the station
        started then if it charges (a station in OCPP mode waits for that order, and a car waiting too long says the charge
        failed); the phones told when a car says it is plugged in (PlugAlert)."""
        planning["quarter"] = None
        if plug_alert.station_plugged(now, bool(car_status)):
            _alert_log("Alerte : borne branchée", "une voiture venait de passer à « on » : alerte dès que le planning la connaît"
                       if car_status else "pas de capteur d'état de voiture : alerte au branchement de la borne")
            _alert_soon(now)
        else:
            _alert_log("Alerte : borne branchée", "en attente d'une voiture qui passe à « on » (une heure au plus)")
        _planning_soon()

    def _alert_soon(now) -> None:
        """The alert of the next charge sent once the planning asked again knows the car."""
        planning["quarter"] = None
        announce["since"] = now
        announce["note"] = None
        _planning_soon()

    # The timers still waiting, cancelled when the plugin is unloaded: the settings of before must not command anything any more
    waiting_timers: set = set()
    unloaded = {"on": False}

    @callback
    def _planning_soon() -> None:
        async def _due(now) -> None:
            waiting_timers.discard(cancel)
            await _planning_tick(now)

        cancel = async_call_later(hass, PLUG_PLANNING_SECONDS, _due)
        waiting_timers.add(cancel)

    @callback
    def _stop_timers() -> None:
        unloaded["on"] = True
        while waiting_timers:
            waiting_timers.pop()()

    entry.async_on_unload(_stop_timers)

    plug_alert = PlugAlert()

    def _alert_log(action: str, reason: str, **details) -> None:
        # Each step of the alert of a car plugged in, in the log of the site: why it was sent, or kept back
        _hems_log("ev", action, reason, device="Alerte", **details)

    @callback
    def _plug_changed(_event: Event) -> None:
        # The status of a station changed: a car plugged in seen at once, not at the next minute
        if testing["on"]:
            return
        now = dt_util.utcnow()
        if charger_control.watch_plugs(now):
            _plugged_in(now)

    plug_entities = sorted({c.get(CONF_CHARGER_PLUGGED_ENTITY) for c in entry.options.get(CONF_CHARGERS, [])
                            if c.get(CONF_CHARGER_PLUGGED_ENTITY)})
    # Not for a second installation: it drives nothing, has no sensors and sends no alert
    if plug_entities and not secondary:
        entry.async_on_unload(async_track_state_change_event(hass, plug_entities, _plug_changed))

    # The status entity of each car (name → entity): the car that says it is plugged in is the one on the station
    car_status = {c.get(CONF_NAME): c.get(CONF_CAR_STATUS_ENTITY) for c in entry.options.get(CONF_CARS, [])
                  if c.get(CONF_NAME) and c.get(CONF_CAR_STATUS_ENTITY)}

    def _car_says_plugged(name: str | None) -> bool:
        entity = car_status.get(name)
        state = hass.states.get(entity) if entity else None
        return entity is None or (state is not None and says_plugged(state.state))

    @callback
    def _car_changed(event: Event) -> None:
        # A car that now says it is plugged in, a station in use: the planning asked again (the site gives the station to the car
        # that said it last) and the phones told, once, with that car (its data often comes after the station's)
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if testing["on"] or new is None:
            return
        name = next((n for n, e in car_status.items() if e == event.data.get("entity_id")), None)
        was = old.state if old is not None else None
        if not says_plugged(new.state) or says_plugged(was):
            if says_plugged(was) != says_plugged(new.state):
                _alert_log("Alerte : voiture", f"{name} : « {was} » → « {new.state} »")
            return
        # From unavailable or unknown (Home Assistant starting, the car's integration back): not a car plugged in
        if was is None or was in ("unavailable", "unknown"):
            _alert_log("Alerte : voiture", f"{name} : « {was} » → « {new.state} », pas compté (Home Assistant qui démarre)")
            return
        now = dt_util.utcnow()
        in_use = charger_control.any_plugged()
        if plug_alert.car_on(now, in_use):
            _alert_log("Alerte : voiture branchée", f"{name} passe à « {new.state} » : alerte dès que le planning la connaît")
            _alert_soon(now)
        else:
            why = ("aucune borne branchée" if not in_use else "alerte déjà envoyée pour ce branchement" if plug_alert.told
                   else "borne branchée il y a plus d'une heure ou pas vue")
            _alert_log("Alerte : voiture branchée", f"{name} passe à « {new.state} », pas d'alerte : {why}")

    if car_status and not secondary:
        entry.async_on_unload(async_track_state_change_event(hass, sorted(set(car_status.values())), _car_changed))

    # The alert of the next charge, sent once the planning knows the car just plugged in (asked for after it: received
    # PLUG_PLANNING_SECONDS after it at least, by the clock of Home Assistant, not the site's) and that
    # car says it is plugged in (its data may come later than the station's: waited 5 minutes at most); forgotten after 5
    # minutes without such a planning
    announce = {"since": None, "said": None, "note": None, "sent": None, "reply": "price", "car": None}

    async def _announce() -> None:
        since = announce["since"]
        if since is None:
            return
        now = dt_util.utcnow()
        received = planning["received"]
        late = now - since > timedelta(minutes=5)
        if received is None or received < since + timedelta(seconds=PLUG_PLANNING_SECONDS - 1):
            if late:
                announce["since"] = None
            return
        car = (planning["data"] or {}).get("carName")
        if not late and car is not None and car != announce.get("chosen") and not _car_says_plugged(car):
            if announce.get("waiting") != car:
                announce["waiting"] = car
                _alert_log("Alerte : en attente", f"le planning a {car}, qui ne se dit pas branchée (5 minutes au plus)")
            return
        announce["waiting"] = None
        announce["since"] = None
        announce["chosen"] = None
        said = next_charge_message(planning["data"], now, dt_util.as_local)
        if said is None:
            _alert_log("Alerte : pas envoyée", "le planning n'a aucun quart d'heure")
            return
        announce["said"] = (car, now)
        plug_alert.sent()
        try:
            await _send_alert(car, said, now)
        except Exception as err:  # noqa: BLE001 - the alert sent plain rather than not at all, the error in the log of the site
            _LOGGER.exception("Alert of the next charge")
            _alert_log("Alerte : erreur", f"{type(err).__name__} : {err} (envoyée sans les boutons)")
            await _push(*said)

    async def _send_alert(car: str | None, said: tuple[str, str], now) -> None:
        """The alert of the car plugged in: its next charge in words, the mode chosen, the buttons of the other modes."""
        title, message = said
        if announce["note"]:
            message = f"{announce['note']} {message}"
            announce["note"] = None
        data = planning["data"] or {}
        mode = data.get("carMode")
        # What each mode would give by the departure (the titles of the buttons; "Auto": its departure)
        options = await _charge_options(car)
        if mode == "auto" and options:
            title, message = auto_message(car, options, said[1], now, dt_util.as_local)
            if announce.get("note_shown"):
                message = f"{announce['note_shown']} {message}"
        elif mode in MODES:
            message += f" Mode : {MODES[mode]}" + ("" if mode == "immediate" else f", prix max. {price_words(data.get('carMaxPriceCt'))}") + "."
        announce["note_shown"] = None
        announce["sent"] = now
        announce["reply"] = "departure" if mode == "auto" else "price"
        announce["car"] = car
        await _push(title, message, charge_actions(mode, data.get("carMaxPriceCt"), options, now, dt_util.as_local)
                    if mode in MODES else None)
        _alert_log("Alerte envoyée", title, car=car)

    async def _charge_options(car: str | None) -> dict | None:
        """What each mode would give the car plugged in by its next departure (None when the site does not answer)."""
        try:
            async with session.get(CHARGE_OPTIONS_API_URL, params={"car": car} if car else None, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=30)) as resp:
                return await resp.json() if resp.status == 200 else None
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return None

    async def _change_departure(car: str | None, at, note: str) -> None:
        """The departure of the car plugged in chosen from the alert ("Auto"), then the planning asked again and the alert sent
        again."""
        try:
            async with session.put(DEPARTURE_API_URL, json={"carName": car or "", "departureAt": at.isoformat() if at else None},
                                   headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    await _push("APER HEMS", f"Le départ n'a pas été enregistré (HTTP {resp.status}).")
                    return
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            await _push("APER HEMS", f"Le départ n'a pas été enregistré ({type(err).__name__}).")
            return
        now = dt_util.utcnow()
        announce["since"] = now - timedelta(seconds=PLUG_PLANNING_SECONDS)
        announce["note_shown"] = note
        planning["quarter"] = None
        await _planning_tick()

    async def _push(title: str, message: str, actions: list[dict] | None = None, tag: str = f"{DOMAIN}_next_charge") -> None:
        """In Home Assistant, and on every phone of its app (the notify services mobile_app_…), with the buttons that change
        the settings of the charge (actions) on the phones."""
        if secondary:
            return
        persistent_notification.async_create(hass, message, title, tag)
        # A touch opens the Cockpit on the card of the cars (url: iPhone, clickAction: Android): the alert is not lost, every choice
        # is there; the buttons stay for a long press
        payload = {"title": title, "message": message, "data": {"url": COCKPIT_CARS_URL, "clickAction": COCKPIT_CARS_URL}}
        if actions:
            payload["data"].update(actions=actions, tag=tag)
        for service in hass.services.async_services().get("notify", {}):
            if not service.startswith("mobile_app_"):
                continue
            try:
                await hass.services.async_call("notify", service, payload, blocking=False)
            except Exception as err:  # noqa: BLE001 - one phone not reached must not stop the others
                _LOGGER.warning("Alert of the next charge not sent to %s: %s", service, err)

    async def _change_charge(mode: str, max_price_ct: float | None, note: str) -> None:
        """The mode and the highest price of the charge sent to the site (for all the cars, as in the Cockpit), then the planning
        asked again and the alert sent again with what it now plans."""
        try:
            async with session.put(CHARGE_SETTINGS_API_URL, json={"mode": mode, "maxPriceCt": max_price_ct}, headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    await _push("APER HEMS", f"Le réglage de la recharge n'a pas été enregistré (HTTP {resp.status}).")
                    return
        except asyncio.CancelledError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            await _push("APER HEMS", f"Le réglage de la recharge n'a pas été enregistré ({type(err).__name__}).")
            return
        now = dt_util.utcnow()
        # The planning made again with it, the alert sent once it is received (asked for after this time)
        announce["since"] = now - timedelta(seconds=PLUG_PLANNING_SECONDS)
        announce["note"] = note
        announce["note_shown"] = note
        planning["quarter"] = None
        await _planning_tick()

    @callback
    def _notification_action(event: Event) -> None:
        # A button of the alert of a car plugged in; the field of the price (REPLY: the only name Android allows for a field,
        # other apps may use it: only within 30 minutes after our alert)
        action = event.data.get("action") or ""
        chosen_car = parse_car_action(action, [c.get(CONF_NAME) for c in entry.options.get(CONF_CHARGERS, [])],
                                      [c.get(CONF_NAME) for c in entry.options.get(CONF_CARS, []) if c.get(CONF_NAME)])
        if chosen_car is not None:
            hass.async_create_task(_set_plugged_car(*chosen_car))
            return
        data = planning["data"] or {}
        mode = data.get("carMode") if data.get("carMode") in MODES else "solar_first"
        price = data.get("carMaxPriceCt")
        if action.startswith(MODE_ACTION) and action[len(MODE_ACTION):] in MODES:
            chosen = action[len(MODE_ACTION):]
            hass.async_create_task(_change_charge(chosen, price, f"Réglage changé : {MODES[chosen]}."))
            return
        now = dt_util.utcnow()
        if action.startswith(DEPARTURE_ACTION):
            at = dt_util.parse_datetime(action[len(DEPARTURE_ACTION):])
            if at is not None:
                hass.async_create_task(_change_departure(announce["car"], at, f"Départ changé : {day_words(at, now, dt_util.as_local)}."))
            return
        sent = announce["sent"]
        if action != PRICE_ACTION or sent is None or now - sent > timedelta(minutes=30):
            return
        text = event.data.get("reply_text") or event.data.get("textInput") or ""
        if announce["reply"] == "departure":
            try:
                at = dt_util.as_utc(parse_departure(text, dt_util.as_local(now)))
            except ValueError:
                hass.async_create_task(_push("APER HEMS", f"« {text} » n'est pas une heure : tapez par exemple 6:45, demain 7h ou lundi 8h."))
                return
            hass.async_create_task(_change_departure(announce["car"], at, f"Départ changé : {day_words(at, now, dt_util.as_local)}."))
            return
        try:
            typed = parse_price(text)
        except ValueError:
            hass.async_create_task(_push("APER HEMS", f"« {text} » n'est pas un prix : tapez-le en ct/kWh, par exemple 22, ou 0 pour sans limite."))
            return
        hass.async_create_task(_change_charge(mode, typed, f"Prix max. changé : {price_words(typed)}."))

    if not secondary:
        entry.async_on_unload(hass.bus.async_listen("mobile_app_notification_action", _notification_action))

    # The test of a station (action aper_hems.test_charger): the real station driven step by step, the report in a
    # notification; the control waits meanwhile
    testing = {"on": False}

    async def _test_charger(call: ServiceCall) -> None:
        wanted = (call.data.get("charger") or "").strip()
        configured = entry.options.get(CONF_CHARGERS, [])
        charger = next((c for c in configured if not wanted or c.get(CONF_NAME) == wanted), None)
        title = "Test de la borne"
        if charger is None:
            names = ", ".join(c.get(CONF_NAME, "") for c in configured) or "aucune"
            persistent_notification.async_create(hass, f"Borne « {wanted} » introuvable. Bornes du plugin : {names}.", title,
                                                 f"{DOMAIN}_test_charger")
            return
        name = charger.get(CONF_NAME)
        if name in car_driven:
            persistent_notification.async_create(hass, f"{name} : {', '.join(car_driven[name])} commande la voiture, pas la borne. "
                                                 "Le test ne la pilote pas.", title, f"{DOMAIN}_test_charger")
            return
        driver = drivers.driver_for(hass, charger, charger.get(CONF_CHARGER_BRAND))
        if driver is None:
            persistent_notification.async_create(hass, f"{name} : pas de pilote pour la marque "
                                                 f"« {charger.get(CONF_CHARGER_BRAND)} », ou pas d'interrupteur marche/arrêt.",
                                                 title, f"{DOMAIN}_test_charger")
            return
        if testing["on"]:
            return
        testing["on"] = True
        persistent_notification.async_create(hass, f"{name} : test en cours (2 à 6 minutes, jusqu'à 12 pour une borne Mono/Tri)…", title, f"{DOMAIN}_test_charger")
        entry.async_create_background_task(hass, _run_test(charger, name, driver, title), f"{DOMAIN}_test_charger")

    async def _run_test(charger: dict, name: str, driver, title: str) -> None:
        low = int(charger.get(CONF_CHARGER_MIN_CURRENT, DEFAULT_MIN_CURRENT))
        high = min(int(charger.get(CONF_CHARGER_MAX_CURRENT, DEFAULT_MAX_CURRENT)), low + 4)
        phases = 1 if charger.get(CONF_CHARGER_PHASES) == PHASES_MONO else 3
        switchable = charger.get(CONF_CHARGER_PHASES) == PHASES_SWITCHABLE and driver.SWITCHES_PHASES
        try:
            # A station that switches between one and three phases: tested on both, when its phase mode can be put back afterwards
            if switchable:
                await charger_control.remember_phases(name, driver)
            steps = await run_check(hass, driver, name, low, high, phases,
                                    lambda: _read_power_w(charger.get(CONF_CHARGER_POWER_ENTITY)),
                                    switchable=switchable, phase_mode=charger_control.phase_modes.get(name))
        finally:
            testing["on"] = False
            await charger_control.release_phases()
            # The control starts again from what the planning says now
            charger_control.forget(name)
        passed = all(ok is not False for ok, _ in steps)
        icon = {True: "✅", False: "❌", None: "ℹ️"}
        message = ("**Tout fonctionne.**" if passed else "**Le test s'est arrêté à l'étape en ❌.**") + "\n\n" + "\n".join(
            f"{icon[ok]} {text}" for ok, text in steps)
        persistent_notification.async_create(hass, message, f"{title} : {name}", f"{DOMAIN}_test_charger")

    if not secondary:
        hass.services.async_register(DOMAIN, "test_charger", _test_charger)
        entry.async_on_unload(lambda: hass.services.async_remove(DOMAIN, "test_charger"))

    async def _planning_tick(_now=None):
        if secondary or unloaded["on"]:
            return
        # A new planning at the start of each quarter of an hour, from the conditions of that moment (the level of the battery,
        # the sun, the house), then kept until the next one: the battery does not change its mind within a quarter of an hour;
        # not received: tried again at the next minute
        utc = dt_util.utcnow()
        quarter = utc.replace(minute=utc.minute - utc.minute % 15, second=0, microsecond=0)
        if not planning["busy"] and planning["quarter"] != quarter:
            planning["busy"] = True
            try:
                # With the values of the moment: the quarter of an hour in progress planned on the sun and the house as they are
                # now (not only on the forecasts); a site that does not take them yet answers the plain request
                timeout = aiohttp.ClientTimeout(total=60)
                async with session.post(PLANNING_API_URL, headers=headers, json=_live_values(), timeout=timeout) as resp:
                    status = resp.status
                    if status == 200:
                        planning["data"] = await resp.json()
                        planning["quarter"] = quarter
                        planning["received"] = dt_util.utcnow()
                if status == 405:
                    async with session.get(PLANNING_API_URL, headers=headers, timeout=timeout) as resp:
                        status = resp.status
                        if status == 200:
                            planning["data"] = await resp.json()
                            planning["quarter"] = quarter
                            planning["received"] = dt_util.utcnow()
                if status != 200:
                    _LOGGER.debug("Planning: HTTP %s", status)
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
                # Tried again in a minute
                _LOGGER.debug("Planning not received: %s", type(err).__name__)
            finally:
                planning["busy"] = False
        # Unloaded while the planning was asked for: nothing is commanded with the settings of before
        if unloaded["on"]:
            return
        _planning_write()
        await _announce()
        # The stations first: what the battery does follows a charge on the sun
        await _drive_chargers()
        await _control()
        await _send_hems_logs()

    entry.async_on_unload(async_track_time_interval(hass, _planning_tick, timedelta(minutes=1)))
    # Right at the start of each quarter of an hour (a few seconds after, the live values of that moment)
    entry.async_on_unload(async_track_time_change(hass, _planning_tick, minute=[0, 15, 30, 45], second=5))

    live_entities = [eid for eid in (grid_entity, production_entity, battery_entity, battery_soc_entity) if eid]
    for consumer in entry.options.get(CONF_CONSUMERS, []):
        live_entities.append(consumer.get(CONF_CONSUMER_POWER_ENTITY) or consumer["entity"])
        live_entities.extend(consumer.get(CONF_ADD_ENTITIES, []))
        live_entities.extend(consumer.get(CONF_SUBTRACT_ENTITIES, []))
    entry.async_on_unload(async_track_state_change_event(hass, sorted(set(live_entities)), _live_changed))
    entry.async_on_unload(async_track_time_interval(hass, _live_tick, timedelta(seconds=1)))
    entry.async_on_unload(async_track_time_interval(hass, _showing_tick, timedelta(seconds=1)))
    entry.async_on_unload(async_track_time_interval(hass, _proposal_check, timedelta(minutes=PROPOSAL_CHECK_MINUTES)))
    entry.async_on_unload(async_track_time_interval(hass, _news_check, timedelta(minutes=NEWS_CHECK_MINUTES)))
    entry.async_on_unload(async_track_time_interval(hass, _panels_tick, timedelta(minutes=PANELS_CHECK_MINUTES)))
    entry.async_create_background_task(hass, _live_connection(), f"{DOMAIN}_live")
    entry.async_on_unload(async_track_time_interval(hass, _send_data, interval_td))
    entry.async_on_unload(async_track_time_interval(hass, _backfill, timedelta(hours=BACKFILL_INTERVAL_HOURS)))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    # Home Assistant that stops and starts again, in the log of the site with the status of each station: a charge cut around a
    # restart is then understood (was it already paused before the stop, or found paused at the start?)
    def _stations_log(action: str, reason: str) -> None:
        stations = entry.options.get(CONF_CHARGERS, [])
        if not stations:
            _hems_log("ha", action, reason, device="Home Assistant")
        for charger in stations:
            _hems_log("ha", action, reason, device=charger[CONF_NAME],
                      status=_read_state(charger.get(CONF_CHARGER_PLUGGED_ENTITY)) or "inconnu",
                      currentA=_read_number(charger.get(CONF_CHARGER_CURRENT_ENTITY)))

    async def _ha_stops(_event: Event) -> None:
        _stations_log("Arrêt", "Home Assistant s'arrête")
        # Sent right away: the minute of the next sending will not come
        await _send_hems_logs()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _ha_stops))

    # The statuses read once Home Assistant has started (the entities of the stations are there), or now if it already runs
    async def _ha_started(_hass: HomeAssistant) -> None:
        _stations_log("Démarrage", f"Home Assistant démarre (ou le plugin est rechargé), plugin {version}")

    entry.async_on_unload(async_at_started(hass, _ha_started))

    async def _delayed_start():
        await _planning_tick()
        await _proposal_check()
        await _news_check()
        await _panels_tick()
        await asyncio.sleep(60)
        await _send_data()
        await _backfill()

    entry.async_create_background_task(hass, _delayed_start(), f"{DOMAIN}_start")

    return True


async def async_unload_entry(hass: HomeAssistant, entry: AperHemsConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: AperHemsConfigEntry) -> None:
    # First: the phases changed for a charge, put back as they were, then their store removed
    left = await forget_phases(hass, entry.options.get(CONF_CHARGERS, []), share.own_store(hass, entry, "phases"),
                               share.own(hass, entry).get("driving", set()), _LOGGER.warning)
    if left:
        words = {"1_phase": "verrouillée sur 1 phase", "3_phase": "verrouillée sur 3 phases"}
        persistent_notification.async_create(
            hass, "Avant le HEMS, le réglage des phases était : " + ", ".join(f"{n}, {words.get(m, 'automatique')}" for n, m in left.items())
            + ". Il n'a pas pu être remis : remettez-le dans l'application de la borne.", "APER HEMS supprimé", f"{DOMAIN}_phases")
    await share.own_store(hass, entry, "panels").async_remove()
    await share.own_store(hass, entry, "news").async_remove()
    await share.forget(hass, entry)
    await propose.forget(hass, entry)
    hass.data.get(DOMAIN, {}).pop(f"own_{entry.entry_id}", None)
