"""The sharing of the entities with the APER: started and stopped by the member in the options, kept across a
restart of Home Assistant (its storage, not the options), read by the live connection (__init__.py). What is sent: entities.py.
"""
from __future__ import annotations

from datetime import datetime

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import entities, instance
from .const import DOMAIN, SOLAR_FORECAST_ATTRIBUTE

NOTIFICATION = "aper_hems_share"


def secondary(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Whether another installation is the main one of this home (instance.py)."""
    # Marked: known even once Home Assistant has taken it off its list (being removed)
    if entry.data.get(instance.SECONDARY):
        return True
    # The oldest first (Home Assistant keeps them in the order they were added)
    return instance.is_secondary(entry.entry_id, [(e.entry_id, dict(e.data)) for e in hass.config_entries.async_entries(DOMAIN)])


def own(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """What an installation keeps in memory, its own."""
    return hass.data.setdefault(DOMAIN, {}).setdefault(f"own_{entry.entry_id}", {})


def own_key(hass: HomeAssistant, entry: ConfigEntry, name: str) -> str:
    return instance.key(name, entry.entry_id, secondary(hass, entry))


def own_store(hass: HomeAssistant, entry: ConfigEntry, name: str) -> Store:
    kept = own(hass, entry)
    if f"{name}_store" not in kept:
        kept[f"{name}_store"] = Store(hass, 1, own_key(hass, entry, f"{DOMAIN}.{name}"))
    return kept[f"{name}_store"]


def current(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    return own(hass, entry).get("share") or {"until": None, "config": False, "extra": [], "excluded": []}


async def _keep(hass: HomeAssistant, entry: ConfigEntry, value: dict) -> None:
    own(hass, entry)["share"] = value
    await own_store(hass, entry, "share").async_save({**value, "until": value["until"].isoformat() if value["until"] else None})


def _notify(hass: HomeAssistant, entry: ConfigEntry, end: datetime) -> None:
    persistent_notification.async_create(
        hass, f"L'APER peut lire la liste de vos entités d'énergie et leurs valeurs, en lecture seule, jusqu'au "
              f"{dt_util.as_local(end):%d.%m à %H:%M}. Rien à faire ici. Pour arrêter avant : [ouvrir APER HEMS]({instance.PAGE}), puis sur la ligne « {entry.title} », "
              "⚙ › Montrer mes entités à l'APER.",
        title=f"{entry.title} : entités montrées à l'APER", notification_id=own_key(hass, entry, NOTIFICATION))


async def start(hass: HomeAssistant, entry: ConfigEntry, hours, extra=(), excluded=(), config=False) -> datetime:
    end = entities.share_end(hours, dt_util.utcnow())
    await _keep(hass, entry, {"until": end, "config": config is True, "extra": list(extra), "excluded": list(excluded)})
    _notify(hass, entry, end)
    return end


async def stop(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """What the member added and removed is kept for the next time."""
    await _keep(hass, entry, {**current(hass, entry), "until": None, "config": False})
    persistent_notification.async_dismiss(hass, own_key(hass, entry, NOTIFICATION))


async def restore(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """After a restart of Home Assistant, a sharing that is not over goes on; a reload of the plugin changes nothing."""
    if "share" in own(hass, entry):
        return
    value = entities.restored(await own_store(hass, entry, "share").async_load(), dt_util.utcnow())
    own(hass, entry)["share"] = value
    if value["until"]:
        _notify(hass, entry, value["until"])


async def forget(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The plugin is removed: nothing is shared nor kept."""
    own(hass, entry).pop("share", None)
    persistent_notification.async_dismiss(hass, own_key(hass, entry, NOTIFICATION))
    await own_store(hass, entry, "share").async_remove()


def until(hass: HomeAssistant, entry: ConfigEntry) -> datetime | None:
    """Until when they are shared, None when they are not (any more)."""
    end = current(hass, entry)["until"]
    if end is None or dt_util.utcnow() < end:
        return end
    own(hass, entry)["share"] = {**current(hass, entry), "until": None}
    persistent_notification.async_dismiss(hass, own_key(hass, entry, NOTIFICATION))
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


def registry_home(hass: HomeAssistant, ids) -> dict[str, dict]:
    """These entities as read() gives them, from the registries only: known at the start, before the integrations of the cars have
    loaded their states."""
    registry, devices = er.async_get(hass), dr.async_get(hass)
    result = {}
    for eid in ids:
        known = registry.async_get(eid)
        device = devices.async_get(known.device_id) if known and known.device_id else None
        result[eid] = {"id": eid, "platform": known.platform if known else None,
                       "device": (device.name_by_user or device.name) if device else None,
                       "brand": " ".join(t for t in (device.manufacturer, device.model) if t) if device else None}
    return result


async def chosen(hass: HomeAssistant, entry: ConfigEntry, asked=()) -> dict[str, dict]:
    """What is sent while it is shared; chosen out of the event loop: a home may have thousands of entities."""
    value = current(hass, entry)
    return await hass.async_add_executor_job(entities.catalogue, read(hass), value["extra"], value["excluded"], list(asked))


async def shown(hass: HomeAssistant, extra=(), excluded=()) -> tuple[list[dict], list[dict]]:
    """Those shown and the others, before anything is shared; chosen out of the event loop: a home may have thousands of entities."""
    home = read(hass)

    def choose():
        live = entities.shown(home, extra, excluded)
        return live, entities.others(home, [e["id"] for e in live], excluded)

    return await hass.async_add_executor_job(choose)
