"""The entities a member shows to the APER, live, to be told which one goes where (menu "Montrer mes entités à l'APER").

Read only, started by the member, stopped by itself after the time they chose (SHARE_HOURS). The filter is here, in the member's home: what it leaves
out never leaves it. Without Home Assistant (dicts in, dicts out), so that it is tested on its own.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta

# How long the member may share, the first one by default, never longer than the last one
SHARE_HOURS = (1, 4, 12, 24)
# At most this many entities, sent this many per message (a message of the live connection holds 64 KB)
MAX_ENTITIES = 3000
# Chosen again this often (an entity that comes or goes); in between, only the values of those chosen are read
CHOOSE_SECONDS = 60
CHUNK = 15
TEXT_LENGTH = 80

# The only kinds the plugin asks for in its screens
DOMAINS = {"sensor", "binary_sensor", "number", "input_number", "switch", "input_boolean", "select", "input_select"}
# Phones and people: never
PRIVATE_PLATFORMS = {"mobile_app", "person", "zone", "geocoded", "proximity", "calendar", "todo", "imap", "google", "icloud", "life360",
                     "backup", "hassio", "systemmonitor", "unifi", "fritz", "ping", "nmap_tracker", "alarmo", "aper_hems"}
PRIVATE_CLASSES = {"motion", "moving", "occupancy", "presence", "door", "garage_door", "window", "opening", "lock", "safety", "sound", "tamper"}
ENERGY_UNITS = {"w", "kw", "mw", "gw", "wh", "kwh", "mwh", "va", "kva", "var", "a", "ma", "v"}
ENERGY_CLASSES = {"power", "energy", "energy_storage", "current", "voltage", "apparent_power", "reactive_power", "power_factor"}
# Where someone is, who they are, what opens a door: words that leave an entity out, whatever its kind
PRIVATE_WORDS = {"address", "adresse", "location", "localisation", "position", "latitude", "longitude", "gps", "geocoded", "parking",
                 "lieu", "place", "presence", "occupancy", "occupation", "motion", "mouvement", "door", "porte", "window", "fenetre",
                 "lock", "serrure", "verrou", "alarm", "alarme", "camera", "ssid", "bssid", "ip", "mac", "token", "password", "passwort",
                 "mot_de_passe", "secret", "pin", "vin", "serial", "serie", "phone", "telephone", "sms", "mail", "email", "calendar", "agenda",
                 "person", "personne", "home_zone"}
# What says the state of a station, a car or a battery, and what sets them
STATE_WORDS = {"status", "statut", "state", "etat", "charge", "charging", "charger", "chargeur", "recharge", "plug", "plugged", "cable",
               "branche", "branchee", "connected", "connector", "mode", "ocpp"}
CONTROL_WORDS = {"charge", "charging", "charger", "chargeur", "recharge", "borne", "wallbox", "easee", "battery", "batterie", "onduleur",
                 "inverter", "solar", "solaire", "pv", "hems", "current", "courant", "ampere", "amperage", "evse", "ocpp", "phase", "phases",
                 "grid", "reseau"}


def share_end(hours, now: datetime) -> datetime:
    """The end of a sharing started now; a time that is not one of those offered is the shortest one."""
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        hours = SHARE_HOURS[0]
    return now + timedelta(hours=hours if hours in SHARE_HOURS else SHARE_HOURS[0])


def restored(data, now: datetime) -> dict:
    """What was kept before a restart: the choices of the member, and the end of the sharing if it is not over (nor further away
    than the longest one, a clock that changed)."""
    data = data if isinstance(data, dict) else {}
    choices = {key: [e for e in data.get(key) or [] if isinstance(e, str)] if isinstance(data.get(key), list) else [] for key in ("extra", "excluded")}
    try:
        until = datetime.fromisoformat(data["until"])
        if until.tzinfo is None or not now < until <= now + timedelta(hours=SHARE_HOURS[-1]):
            until = None
    except (KeyError, TypeError, ValueError):
        until = None
    return {"until": until, "config": data.get("config") is True, **choices}


def words(*texts) -> set[str]:
    """The words of identifiers and names, without case nor accents."""
    text = unicodedata.normalize("NFD", " ".join(t for t in texts if t))
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", "".join(c for c in text if not unicodedata.combining(c)))
    return set(re.split(r"[^a-z0-9]+", text.lower())) - {""}


def domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def is_private(entity: dict) -> bool:
    """Never sent by itself: not a kind the plugin uses, a phone, a place, a presence, a secret."""
    said = words(entity["id"].split(".", 1)[-1], entity.get("name"))
    return (domain(entity["id"]) not in DOMAINS or entity.get("platform") in PRIVATE_PLATFORMS or bool(said & PRIVATE_WORDS)
            or entity.get("deviceClass") in PRIVATE_CLASSES
            or "mot_de_passe" in entity["id"])


def measures_energy(entity: dict) -> bool:
    """A figure of energy: power, energy, current, voltage."""
    return (domain(entity["id"]) in ("sensor", "number", "input_number")
            and ((entity.get("unit") or "").lower().strip() in ENERGY_UNITS or entity.get("deviceClass") in ENERGY_CLASSES))


def _is_number(value) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def shown(entities: list[dict], extra=(), excluded=()) -> list[dict]:
    """The entities sent: those of energy, what says the state of a device of energy and what sets it; plus those the member adds
    (only of the kinds the plugin uses, never a phone), without those they remove."""
    extra, excluded = set(extra), set(excluded)
    allowed = [e for e in entities if not is_private(e)]
    # A device of energy: it measures some
    devices = {e["device"] for e in allowed if e.get("device") and measures_energy(e)}
    result = []
    for entity in entities:
        eid = entity["id"]
        if eid in excluded:
            continue
        if eid in extra and domain(eid) in DOMAINS and entity.get("platform") not in PRIVATE_PLATFORMS:
            result.append(entity)
        elif not is_private(entity) and _wanted(entity, devices):
            result.append(entity)
    return sorted(result, key=lambda e: ((e.get("device") or "~").lower(), e["id"]))[:MAX_ENTITIES]


def others(entities: list[dict], shown_ids, excluded=()) -> list[dict]:
    """The other ones of the kinds the plugin uses, nothing personal: only their names are sent; the value of one only when an
    admin asks for it."""
    left_out = set(shown_ids) | set(excluded)
    result = [e for e in entities if e["id"] not in left_out and not is_private(e)]
    return sorted(result, key=lambda e: ((e.get("device") or "~").lower(), e["id"]))[:MAX_ENTITIES]


def catalogue(entities: list[dict], extra=(), excluded=(), asked=()) -> dict[str, dict]:
    """What is sent: those shown with their values, the others by name, with their value when it was asked for."""
    live = shown(entities, extra, excluded)
    result = {e["id"]: item(e) for e in live}
    asked = set(asked)
    for entity in others(entities, result, excluded):
        sent = {**item(entity), "other": True}
        if entity["id"] not in asked:
            sent.pop("state", None)
            sent.pop("options", None)
        result[entity["id"]] = sent
    return result


def _wanted(entity: dict, devices: set[str]) -> bool:
    if measures_energy(entity):
        return True
    kind, said = domain(entity["id"]), words(entity["id"].split(".", 1)[-1], entity.get("name"))
    of_energy = entity.get("device") in devices and entity.get("device") is not None
    if kind in ("sensor", "number", "input_number") and entity.get("unit") == "%":
        # The level of a battery (a car, a home battery), not the humidity of a room
        return entity.get("deviceClass") == "battery" or bool(said & {"soc", "battery", "batterie", "level", "niveau"})
    if kind == "sensor":
        # A text: only the state of a device of energy, or of something that charges
        state = entity.get("state")
        texts = not _is_number(state) and not entity.get("unit") and entity.get("deviceClass") in (None, "enum")
        return texts and bool(said & STATE_WORDS) and (of_energy or bool(said & {"charge", "charging", "charger", "recharge", "borne", "ev"}))
    if kind == "binary_sensor":
        return entity.get("deviceClass") in ("plug", "battery_charging") or (of_energy and bool(said & STATE_WORDS))
    # What can be set: of a device of energy, or whose name says so
    return of_energy or bool(said & CONTROL_WORDS)


def item(entity: dict) -> dict:
    """What is sent of an entity, short."""
    sent = {key: (value[:TEXT_LENGTH] if isinstance(value, str) and key != "id" else value) for key, value in entity.items()
            if key in ("id", "name", "state", "unit", "deviceClass", "device", "brand", "platform", "forecast") and value not in (None, "")}
    # What a list offers (the modes of a battery)
    if entity.get("options") and domain(entity["id"]) in ("select", "input_select"):
        sent["options"] = [str(o)[:40] for o in list(entity["options"])[:10]]
    return sent


def messages(items: list[dict], until: str, full: bool) -> list[dict]:
    """The messages of the live connection: all the entities (the first one says so), or those that changed."""
    chunks = [items[i:i + CHUNK] for i in range(0, len(items), CHUNK)] or [[]]
    return [{"type": "entities", "until": until, "full": full and i == 0, "items": chunk} for i, chunk in enumerate(chunks)]


def preview(entities: list[dict], at_most: int = 200) -> str:
    """The list shown to the member before anything is sent, by device."""
    lines, device = [], None
    for entity in entities[:at_most]:
        if entity.get("device") != device or not lines:
            device = entity.get("device")
            lines.append(f"\n**{device or 'Sans appareil'}**")
        lines.append(f"- {entity['id']}")
    if len(entities) > at_most:
        lines.append(f"\n… et {len(entities) - at_most} autres")
    return "\n".join(lines)
