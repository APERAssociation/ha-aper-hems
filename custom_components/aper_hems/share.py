"""The sharing of the entities with the APER: started and stopped by the member in the options, kept in memory only (a restart of
Home Assistant ends it), read by the live connection (__init__.py). What is sent: entities.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import entities
from .const import DOMAIN, SOLAR_FORECAST_ATTRIBUTE

NOTIFICATION = "aper_hems_share"


def start(hass: HomeAssistant, extra=(), excluded=()) -> datetime:
    until = dt_util.utcnow() + timedelta(minutes=entities.SHARE_MINUTES)
    hass.data.setdefault(DOMAIN, {})["share"] = {"until": until, "extra": list(extra), "excluded": list(excluded)}
    persistent_notification.async_create(
        hass, f"L'APER peut lire la liste de vos entités d'énergie et leurs valeurs, en lecture seule, jusqu'à "
              f"{dt_util.as_local(until):%H:%M}. Pour arrêter avant : APER HEMS › Configurer › Montrer mes entités à l'APER.",
        title="APER HEMS : entités montrées à l'APER", notification_id=NOTIFICATION)
    return until


def stop(hass: HomeAssistant) -> None:
    hass.data.get(DOMAIN, {}).pop("share", None)
    persistent_notification.async_dismiss(hass, NOTIFICATION)


def until(hass: HomeAssistant) -> datetime | None:
    """Until when they are shared, None when they are not (any more)."""
    current = hass.data.get(DOMAIN, {}).get("share")
    if current is None:
        return None
    if dt_util.utcnow() >= current["until"]:
        stop(hass)
        return None
    return current["until"]


def read(hass: HomeAssistant) -> list[dict]:
    """The entities of Home Assistant, as entities.py takes them."""
    registry, devices = er.async_get(hass), dr.async_get(hass)
    result = []
    for state in hass.states.async_all():
        known = registry.async_get(state.entity_id)
        device = devices.async_get(known.device_id) if known and known.device_id else None
        result.append({
            "id": state.entity_id,
            "name": state.attributes.get("friendly_name"),
            "state": state.state,
            "unit": state.attributes.get("unit_of_measurement"),
            "deviceClass": state.attributes.get("device_class"),
            "device": (device.name_by_user or device.name) if device else None,
            "brand": " ".join(t for t in (device.manufacturer, device.model) if t) if device else None,
            "platform": known.platform if known else None,
            "options": state.attributes.get("options"),
            "forecast": isinstance(state.attributes.get(SOLAR_FORECAST_ATTRIBUTE), dict) or None,
        })
    return result


async def chosen(hass: HomeAssistant, asked=()) -> dict[str, dict]:
    """What is sent while it is shared; chosen out of the event loop: a home may have thousands of entities."""
    current = hass.data.get(DOMAIN, {}).get("share") or {}
    return await hass.async_add_executor_job(entities.catalogue, read(hass), current.get("extra", []), current.get("excluded", []), list(asked))


async def shown(hass: HomeAssistant, extra=(), excluded=()) -> tuple[list[dict], list[dict]]:
    """Those shown and the others, before anything is shared; chosen out of the event loop: a home may have thousands of entities."""
    home = read(hass)

    def choose():
        live = entities.shown(home, extra, excluded)
        return live, entities.others(home, [e["id"] for e in live], excluded)

    return await hass.async_add_executor_job(choose)
