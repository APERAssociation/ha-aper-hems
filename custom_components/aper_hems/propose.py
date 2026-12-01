"""The configuration proposed by the APER, in Home Assistant: fetched, announced, applied once the member accepted it (the screens:
config_flow.py; what may be changed and how it is checked: proposal.py), and undone. Nothing is ever applied by itself.
"""
from __future__ import annotations

import asyncio
import logging

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from . import drivers, proposal, share
from .const import CONF_API_KEY, CONF_CHARGER_BRAND, CONF_CHARGER_PLUGGED_ENTITY, CONF_CHARGER_POWER_ENTITY, CONF_CHARGERS, PROPOSAL_API_URL

_LOGGER = logging.getLogger(__name__)
NOTIFICATION = "aper_hems_proposal"
MAX_ANSWERS = 10


async def _kept(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """What is kept across a restart: the configuration before the last proposal, and the answers the site has not received yet."""
    kept = await share.own_store(hass, entry, "proposal").async_load()
    return kept if isinstance(kept, dict) else {}


async def _keep(hass: HomeAssistant, entry: ConfigEntry, **changes) -> None:
    await share.own_store(hass, entry, "proposal").async_save({**await _kept(hass, entry), **changes})


def _headers(entry: ConfigEntry) -> dict:
    return {"Authorization": f"Bearer {entry.data[CONF_API_KEY]}"}


def pending(hass: HomeAssistant, entry: ConfigEntry) -> dict | None:
    return share.own(hass, entry).get("proposal")


async def fetch(hass: HomeAssistant, entry: ConfigEntry, seconds: int = 20) -> dict | None:
    """The proposal waiting on the site, None without one; raises when the site does not answer."""
    async with async_get_clientsession(hass).get(PROPOSAL_API_URL, headers=_headers(entry), timeout=aiohttp.ClientTimeout(total=seconds)) as resp:
        if resp.status == 204 or resp.status == 404:
            found = None
        elif resp.status == 200:
            found = await resp.json()
            if not isinstance(found, dict) or not isinstance(found.get("id"), int) or not isinstance(found.get("proposal"), dict):
                found = None
        else:
            raise aiohttp.ClientError(f"HTTP {resp.status}")
    before = pending(hass, entry)
    share.own(hass, entry)["proposal"] = found
    if found is None:
        persistent_notification.async_dismiss(hass, share.own_key(hass, entry, NOTIFICATION))
    elif before is None or before["id"] != found["id"]:
        persistent_notification.async_create(
            hass, "L'APER vous propose une configuration. **Rien n'est changé** : ouvrez Paramètres › Appareils et services › APER HEMS, "
                  f"sur la ligne « {entry.title} » touchez ⚙, puis « Nouveau : configuration proposée par l'APER », pour la vérifier et l'accepter ou la refuser.",
            title=f"{entry.title} : configuration proposée", notification_id=share.own_key(hass, entry, NOTIFICATION))
    return found


async def check(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The answers the site has not received yet, then the proposal waiting."""
    try:
        answers = (await _kept(hass, entry)).get("answers") or []
        while answers:
            answer = answers[0]
            async with async_get_clientsession(hass).post(
                f"{PROPOSAL_API_URL}/{int(answer['id'])}", json={"status": answer["status"], "screens": answer["screens"]},
                headers=_headers(entry), timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                # Not taken by the site (cancelled meanwhile): told once, not again; a site in trouble: later
                if resp.status >= 500 or resp.status in (401, 429):
                    break
            answers = answers[1:]
            await _keep(hass, entry, answers=answers)
        if not answers:
            await fetch(hass, entry)
    except asyncio.CancelledError:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
        _LOGGER.debug("Proposal: %s", type(err).__name__)


async def answer(hass: HomeAssistant, entry: ConfigEntry, proposal_id: int, status: str, screens: list[str]) -> None:
    """Kept first: the answer reaches the site even if it does not answer now."""
    answers = [*((await _kept(hass, entry)).get("answers") or []), {"id": proposal_id, "status": status, "screens": list(screens)}]
    await _keep(hass, entry, answers=answers[-MAX_ANSWERS:])
    share.own(hass, entry)["proposal"] = None
    persistent_notification.async_dismiss(hass, share.own_key(hass, entry, NOTIFICATION))


def home(hass: HomeAssistant) -> dict[str, dict]:
    return {e["id"]: e for e in share.read(hass)}


def charging(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """A charge in progress: applying a configuration reloads the plugin, which would forget what it does with the station."""
    for charger in entry.options.get(CONF_CHARGERS, []):
        driver = drivers.driver_for(hass, charger, charger.get(CONF_CHARGER_BRAND))
        status = hass.states.get(charger.get(CONF_CHARGER_PLUGGED_ENTITY) or "")
        if (driver is not None and driver.RUNNING_STATUSES and driver.is_running()) or (status and status.state.lower() == "charging"):
            return True
        power = hass.states.get(charger.get(CONF_CHARGER_POWER_ENTITY) or "")
        try:
            watts = float(power.state) * (1000 if (power.attributes.get("unit_of_measurement") or "").lower() == "kw" else 1) if power else 0
        except (TypeError, ValueError):
            watts = 0
        if watts >= 100:
            return True
    return False


async def apply(hass: HomeAssistant, entry: ConfigEntry, found: dict, accepted: list[str], proposal_id: int) -> bool:
    """The screens accepted; the configuration before is kept first. False when nothing changed."""
    data, options = proposal.apply(found, accepted, dict(entry.data), dict(entry.options))
    if data == dict(entry.data) and options == dict(entry.options):
        return False
    await _keep(hass, entry, backup=proposal.backup(dict(entry.data), dict(entry.options)), applied_at=dt_util.utcnow().isoformat())
    await answer(hass, entry, proposal_id, "accepted", accepted)
    # The plugin is loaded again by the change (its update listener), and tells the site
    hass.config_entries.async_update_entry(entry, data=data, options=options)
    return True


async def backup_at(hass: HomeAssistant, entry: ConfigEntry):
    """When the configuration before was replaced, None without one to go back to."""
    kept = await _kept(hass, entry)
    return dt_util.parse_datetime(kept["applied_at"]) if kept.get("backup") and isinstance(kept.get("applied_at"), str) else None


async def undo(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    before = proposal.undo((await _kept(hass, entry)).get("backup"), dict(entry.data), dict(entry.options))
    if before is None:
        return False
    await _keep(hass, entry, backup=None, applied_at=None)
    hass.config_entries.async_update_entry(entry, data=before[0], options=before[1])
    return True


async def forget(hass: HomeAssistant, entry: ConfigEntry) -> None:
    share.own(hass, entry).pop("proposal", None)
    persistent_notification.async_dismiss(hass, share.own_key(hass, entry, NOTIFICATION))
    await share.own_store(hass, entry, "proposal").async_remove()
