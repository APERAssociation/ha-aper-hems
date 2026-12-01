"""The sharing of the entities with the APER: started and stopped by the member in the options, kept across a
restart of Home Assistant (its storage, not the options), read by the live connection (__init__.py). What is sent: entities.py.
"""
from __future__ import annotations

from datetime import datetime

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import entities
from .const import DOMAIN, SOLAR_FORECAST_ATTRIBUTE

NOTIFICATION = "aper_hems_share"


def _store(hass: HomeAssistant) -> Store:
    return hass.data.setdefault(DOMAIN, {}).setdefault("share_store", Store(hass, 1, f"{DOMAIN}.share"))


def current(hass: HomeAssistant) -> dict:
    return hass.data.get(DOMAIN, {}).get("share") or {"until": None, "config": False, "extra": [], "excluded": []}


async def _keep(hass: HomeAssistant, value: dict) -> None:
    hass.data.setdefault(DOMAIN, {})["share"] = value
    await _store(hass).async_save({**value, "until": value["until"].isoformat() if value["until"] else None})


def _notify(hass: HomeAssistant, end: datetime) -> None:
    persistent_notification.async_create(
        hass, f"L'APER peut lire la liste de vos entités d'énergie et leurs valeurs, en lecture seule, jusqu'au "
              f"{dt_util.as_local(end):%d.%m à %H:%M}. Pour arrêter avant : APER HEMS › Configurer › Montrer mes entités à l'APER.",
        title="APER HEMS : entités montrées à l'APER", notification_id=NOTIFICATION)


async def start(hass: HomeAssistant, hours, extra=(), excluded=(), config=False) -> datetime:
    end = entities.share_end(hours, dt_util.utcnow())
    await _keep(hass, {"until": end, "config": config is True, "extra": list(extra), "excluded": list(excluded)})
    _notify(hass, end)
    return end


async def stop(hass: HomeAssistant) -> None:
    """What the member added and removed is kept for the next time."""
    await _keep(hass, {**current(hass), "until": None, "config": False})
    persistent_notification.async_dismiss(hass, NOTIFICATION)


async def restore(hass: HomeAssistant) -> None:
    """After a restart of Home Assistant, a sharing that is not over goes on; a reload of the plugin changes nothing."""
    if "share" in hass.data.setdefault(DOMAIN, {}):
        return
    value = entities.restored(await _store(hass).async_load(), dt_util.utcnow())
    hass.data[DOMAIN]["share"] = value
    if value["until"]:
        _notify(hass, value["until"])


async def forget(hass: HomeAssistant) -> None:
    """The plugin is removed: nothing is shared nor kept."""
    hass.data.get(DOMAIN, {}).pop("share", None)
    persistent_notification.async_dismiss(hass, NOTIFICATION)
    await _store(hass).async_remove()


def until(hass: HomeAssistant) -> datetime | None:
    """Until when they are shared, None when they are not (any more)."""
    end = current(hass)["until"]
    if end is None or dt_util.utcnow() < end:
        return end
    hass.data[DOMAIN]["share"] = {**current(hass), "until": None}
    persistent_notification.async_dismiss(hass, NOTIFICATION)
    return None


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
    value = current(hass)
    return await hass.async_add_executor_job(entities.catalogue, read(hass), value["extra"], value["excluded"], list(asked))


async def shown(hass: HomeAssistant, extra=(), excluded=()) -> tuple[list[dict], list[dict]]:
    """Those shown and the others, before anything is shared; chosen out of the event loop: a home may have thousands of entities."""
    home = read(hass)

    def choose():
        live = entities.shown(home, extra, excluded)
        return live, entities.others(home, [e["id"] for e in live], excluded)

    return await hass.async_add_executor_job(choose)
