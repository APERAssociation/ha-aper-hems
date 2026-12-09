"""The configuration the APER proposes: checked, compared with the one of the home, applied only where the member accepted it.

Without Home Assistant (dicts in, dicts out), so that each safeguard is tested on its own. The site is not trusted: whatever it sends,
only the fields below are read, each value is checked as if it had been typed in the screens of the plugin, the control of the
battery and of the stations is never touched, nothing is ever removed, and the API key stays.
"""
from __future__ import annotations

import math

from .const import CHARGER_BRANDS, PHASES_MONO, PHASES_SWITCHABLE, PHASES_TRI
from .entities import domain, words

# The screens that can be proposed, in their order. Not the planning, not the control: those are the member's alone
SECTIONS = ("base", "grid", "consumers", "chargers", "cars", "batteries", "solar_fields")
LISTS = ("consumers", "chargers", "cars", "batteries", "solar_fields")
TITLES = {"base": "Mesures de la maison", "grid": "Raccordement au réseau", "consumers": "Consommateurs", "chargers": "Bornes de recharge",
          "cars": "Voitures électriques", "batteries": "Batteries solaires", "solar_fields": "Champs solaires"}
MAX_ITEMS = 30
NAME_LENGTH = 100
BRANDS = {label: key for key, label in CHARGER_BRANDS.items()}
PHASES = {"Mono/Tri": PHASES_SWITCHABLE, "Mono": PHASES_MONO, "Triphasé": PHASES_TRI}
CATEGORIES = {"Borne de recharge": "ev_charger", "Pompe à chaleur (PAC)": "heat_pump", "Piscine": "pool", "Chauffe-eau": "hot_water",
              "Électroménager": "appliance", "Autres": "other"}
# The integrations of cars: their switches and numbers command the car itself, never proposed for a station
CAR_PLATFORMS = {"tesla_fleet", "tessie", "teslemetry", "tesla_custom", "tesla", "teslafi", "audiconnect", "volkswagencarnet", "volkswagen_we_connect_id",
                 "myskoda", "skodaconnect", "cupra_we_connect", "seatconnect", "bmw_connected_drive", "cardata", "mercedesme2020", "mbapi2020", "renault",
                 "fordpass", "kia_uvo", "hyundai_kia_connect", "volvo", "volvooncall", "volvo2mqtt", "polestar_api", "nissan_leaf", "mazda", "toyota",
                 "subaru", "stellantis_vehicles", "psa_car_controller", "porscheconnect", "jlrincontrol", "myopel", "saic_mg", "smart_hashtag",
                 "eevee_mobility", "eevee"}
CAR_WORDS = {"tesla", "audi", "volkswagen", "vw", "skoda", "cupra", "seat", "bmw", "mercedes", "renault", "dacia", "ford", "hyundai", "kia", "volvo",
             "polestar", "nissan", "peugeot", "citroen", "opel", "fiat", "porsche", "jaguar", "mini", "smart", "byd", "mg"}
STATION_WORDS = {"wall", "connector", "wallbox", "charger", "borne", "easee", "zaptec", "keba", "evse", "pulsar"}

# Each field: its kind (entity, entities, number, text, check, choice), then what limits it
E, N, T, C, S = "entity", "number", "text", "check", "choice"
SENSOR = ("sensor",)
FIELDS = {
    "base": {
        "production_entity": (E, "Production solaire", SENSOR, "power"), "grid_entity": (E, "Réseau", SENSOR, "power"),
        "grid_import_positive": (C, "Positif = import réseau"), "battery_entity": (E, "Batterie", SENSOR, "power"),
        "battery_soc_entity": (E, "Batterie, état de charge", SENSOR, "battery"), "meter_production": (E, "Compteur de production", SENSOR, None),
        "meter_import": (E, "Compteur d'achat", SENSOR, None), "meter_export": (E, "Compteur d'injection", SENSOR, None),
        "meter_battery_charge": (E, "Compteur de charge de la batterie", SENSOR, None),
        "meter_battery_discharge": (E, "Compteur de décharge de la batterie", SENSOR, None),
        "battery_charge_positive": (C, "Compteurs batterie dans le bon sens"), "update_interval": (N, "Intervalle de mise à jour", 5, 1440, "min"),
    },
    "grid": {"grid_max_kw": (N, "Puissance maximale", 1, 500, "kW")},
    "consumers": {
        "consumer_entity": (E, "Entité", SENSOR, None), "consumer_name": (T, "Nom"), "consumer_category": (S, "Catégorie", CATEGORIES),
        "consumer_power_entity": (E, "Puissance", SENSOR, "power"), "add_entities": ("entities", "À ajouter", SENSOR, None),
        "subtract_entities": ("entities", "À soustraire", SENSOR, None),
    },
    "chargers": {
        "name": (T, "Nom"), "brand": (S, "Marque", BRANDS), "switch_entity": (E, "Interrupteur", ("switch", "input_boolean"), None),
        "current_entity": (E, "Consigne d'ampérage", ("number", "input_number", "sensor"), None), "phases": (S, "Phases", PHASES),
        "min_current": (N, "Courant minimal", 1, 80, "A"), "max_current": (N, "Courant maximal", 1, 80, "A"),
        "plugged_entity": (E, "Statut", ("binary_sensor", "sensor"), None), "power_entity": (E, "Puissance", SENSOR, "power"),
        "energy_entity": (E, "Compteur d'énergie", SENSOR, "energy"),
    },
    "cars": {
        "name": (T, "Nom"), "brand": (T, "Marque"), "soc_entity": (E, "Niveau", ("sensor", "number"), None),
        "status_entity": (E, "État", ("sensor", "binary_sensor", "device_tracker"), None), "capacity_kwh": (N, "Capacité", 1, 250, "kWh"),
    },
    "batteries": {
        "name": (T, "Nom"), "capacity_kwh": (N, "Capacité", 0.5, 500, "kWh"), "soc_entity": (E, "Niveau", ("sensor", "number"), None),
        "charge_kw": (N, "Puissance de charge", 0.1, 100, "kW"), "discharge_kw": (N, "Puissance de sortie", 0.1, 100, "kW"),
        "min_soc": (N, "Niveau minimal", 0, 100, "%"), "max_soc": (N, "Niveau maximal", 0, 100, "%"),
        "end_soc": (N, "Niveau en fin de journée", 0, 100, "%"), "efficiency": (N, "Rendement", 50, 100, "%"), "wear_ct": (N, "Usure", 0, 50, "ct/kWh"),
    },
    "solar_fields": {"name": (T, "Nom"), "today_entity": (E, "Prévision d'aujourd'hui", SENSOR, None),
                     "tomorrow_entity": (E, "Prévision de demain", SENSOR, None)},
}
REQUIRED = {"base": ("grid_entity",), "grid": ("grid_max_kw",), "consumers": ("consumer_name", "consumer_entity"),
            "chargers": ("name", "switch_entity", "current_entity"), "cars": ("name",), "batteries": ("name", "capacity_kwh"),
            "solar_fields": ("name", "today_entity")}
DEFAULTS = {
    "consumers": {"consumer_category": "other"}, "chargers": {"brand": "other", "phases": PHASES_TRI, "min_current": 6, "max_current": 16},
    "batteries": {"charge_kw": 5.0, "discharge_kw": 5.0, "min_soc": 10.0, "max_soc": 100.0, "end_soc": 30.0, "efficiency": 90.0, "wear_ct": 3.0},
}
INTEGERS = {"update_interval", "min_current", "max_current"}
# The names of the form of a consumer, and those it is kept with
CONSUMER_KEYS = {"consumer_entity": "entity", "consumer_name": "name", "consumer_category": "category"}


def _name_key(section: str) -> str:
    return "consumer_name" if section == "consumers" else "name"


def _name(section: str, item: dict) -> str:
    return str(item.get(_name_key(section)) or "").strip()


def _empty(value) -> bool:
    return value is None or value == "" or value == []


def to_form(section: str, item: dict) -> dict:
    """A thing of the options, with the names of its screen."""
    keys = {kept: form for form, kept in CONSUMER_KEYS.items()} if section == "consumers" else {}
    return {keys.get(k, k): v for k, v in item.items() if keys.get(k, k) in FIELDS[section]}


def from_form(section: str, item: dict) -> dict:
    """The same, with the names it is kept with."""
    return {(CONSUMER_KEYS.get(k, k) if section == "consumers" else k): v for k, v in item.items()}


def current(data: dict, options: dict) -> dict:
    """The configuration of the home, screen by screen (neither the API key nor the control)."""
    result = {"base": {k: data.get(k) for k in FIELDS["base"] if not _empty(data.get(k))},
              "grid": {"grid_max_kw": options["grid_max_kw"]} if options.get("grid_max_kw") else {}}
    for section in LISTS:
        result[section] = [to_form(section, item) for item in options.get(section, []) or [] if isinstance(item, dict)]
    return result


def export(data: dict, options: dict) -> dict:
    """The same with the words of the screens, for the APER, when the member agreed: what the page "Entités" starts from."""
    result = {}
    for section, value in current(data, options).items():
        items = value if isinstance(value, list) else [value]
        said = [{k: _said(FIELDS[section][k], v) for k, v in item.items()} for item in items]
        result[section] = said if isinstance(value, list) else [said[0]]
    return result


def _said(field, value):
    if field[0] == S:
        return next((label for label, kept in field[2].items() if kept == value), value)
    return value


class Invalid(Exception):
    """A value that the screens of the plugin would not take."""


def is_of_a_car(eid: str, home: dict, car_devices: set[str]) -> bool:
    """Whether an entity commands a car: of the integration of a car, of the device of a car of the configuration, or of a device that
    has the name of a brand of cars and not the one of a station."""
    entity = home.get(eid) or {}
    if entity.get("platform") in CAR_PLATFORMS or (entity.get("device") and entity["device"] in car_devices):
        return True
    said = words(entity.get("device"), entity.get("brand"))
    return bool(said & CAR_WORDS) and not said & STATION_WORDS


def car_devices_of(cars: list, home: dict) -> set[str]:
    """The devices of the cars of the configuration (those of their level and state sensors)."""
    return {(home.get(c.get(key)) or {}).get("device") for c in cars if isinstance(c, dict)
            for key in ("soc_entity", "status_entity") if isinstance(c.get(key), str)} - {None}


def car_commands(charger: dict, cars: list, home: dict) -> list[str]:
    """The entities a station would be commanded through that command a car: never driven (the HEMS commands the station only,
    never the car; the insurance of the association covers it so)."""
    devices = car_devices_of(cars, home)
    return [charger[key] for key in ("switch_entity", "current_entity")
            if isinstance(charger.get(key), str) and is_of_a_car(charger[key], home, devices)]


def _check(key: str, field, value, home: dict):
    kind, label = field[0], field[1]
    if kind == "entities":
        if not isinstance(value, list) or len(value) > MAX_ITEMS:
            raise Invalid(f"{label} : illisible")
        return [_check(key, (E, *field[1:]), one, home) for one in value]
    if kind == E:
        if not isinstance(value, str) or value not in home:
            raise Invalid(f"{label} : {str(value)[:80]} n'existe pas dans votre Home Assistant")
        if domain(value) not in field[2]:
            raise Invalid(f"{label} : {value} n'est pas du bon genre")
        if field[3] and home[value].get("deviceClass") != field[3]:
            raise Invalid(f"{label} : {value} ne mesure pas ce qu'il faut")
        return value
    if kind == N:
        try:
            if isinstance(value, bool):
                raise ValueError
            number = float(value)
        except (TypeError, ValueError):
            raise Invalid(f"{label} : illisible") from None
        if not math.isfinite(number) or not field[2] <= number <= field[3] or (key in INTEGERS and number != int(number)):
            raise Invalid(f"{label} : {str(value)[:20]} hors limite")
        return int(number) if key in INTEGERS else number
    if kind == C:
        if not isinstance(value, bool):
            raise Invalid(f"{label} : illisible")
        return value
    if kind == S:
        if value in field[2]:
            return field[2][value]
        if value in field[2].values():
            return value
        raise Invalid(f"{label} : choix inconnu")
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > NAME_LENGTH:
        raise Invalid(f"{label} : illisible")
    return value.strip()


def _clean(section: str, item, existing: dict, home: dict, car_devices: set[str]) -> dict:
    """A screen proposed, put over what is already there: an empty field changes nothing, an unknown one is not read."""
    if not isinstance(item, dict):
        raise Invalid("illisible")
    proposed = {k: _check(k, FIELDS[section][k], v, home) for k, v in item.items() if k in FIELDS[section] and not _empty(v)}
    result = {**DEFAULTS.get(section, {}), **existing, **proposed}
    missing = [FIELDS[section][k][1] for k in REQUIRED[section] if _empty(result.get(k))]
    if missing:
        raise Invalid(f"il manque : {', '.join(missing)}")
    if section == "chargers":
        if result["min_current"] > result["max_current"]:
            raise Invalid("le courant minimal dépasse le courant maximal")
        for key in ("switch_entity", "current_entity"):
            if is_of_a_car(result[key], home, car_devices):
                raise Invalid(f"{FIELDS[section][key][1]} : {result[key]} est une commande de la voiture, pas de la borne")
    if section == "batteries" and result["min_soc"] >= result["max_soc"]:
        raise Invalid("le niveau minimal dépasse le niveau maximal")
    return result


def review(proposed, data: dict, options: dict, home: dict) -> dict:
    """What the proposal would change, screen by screen: {section: {"after", "changes": [(name, label, before, after)], "errors"}}; a screen
    that changes nothing is left out, one with an error cannot be accepted."""
    proposed = proposed if isinstance(proposed, dict) else {}
    before = current(data, options)
    cars = [c for c in [*before["cars"], *(proposed.get("cars") if isinstance(proposed.get("cars"), list) else [])] if isinstance(c, dict)]
    car_devices = {home[c["soc_entity"]]["device"] for c in cars
                   if isinstance(c.get("soc_entity"), str) and (home.get(c["soc_entity"]) or {}).get("device")}
    result = {}
    for section in SECTIONS:
        items = proposed.get(section)
        if not isinstance(items, list) or not any(isinstance(i, dict) and any(not _empty(v) for v in i.values()) for i in items):
            continue
        entry = {"after": None, "changes": [], "errors": []}
        is_list = section in LISTS
        after = [dict(i) for i in before[section]] if is_list else dict(before[section])
        if len(items) > (MAX_ITEMS if is_list else 1):
            entry["errors"].append("trop d'éléments")
            result[section] = entry
            continue
        seen = set()
        for item in items:
            name = _name(section, item) if is_list and isinstance(item, dict) else ""
            index = next((i for i, kept in enumerate(after) if is_list and _name(section, kept).lower() == name.lower()), None) if is_list else None
            try:
                if is_list and name.lower() in seen:
                    raise Invalid("proposé deux fois")
                seen.add(name.lower())
                existing = after if not is_list else after[index] if index is not None else {}
                cleaned = _clean(section, item, existing, home, car_devices)
            except Invalid as err:
                entry["errors"].append(f"{name + ' : ' if name else ''}{err}")
                continue
            for key, field in FIELDS[section].items():
                was, now = existing.get(key), cleaned.get(key)
                if was != now and not (_empty(was) and _empty(now)):
                    entry["changes"].append((name, key, field, was, now))
            if not is_list:
                after = cleaned
            elif index is None:
                after.append(cleaned)
            else:
                after[index] = cleaned
        entry["after"] = after
        if entry["changes"] or entry["errors"]:
            result[section] = entry
    return result


def _shown(field, value, home: dict) -> str:
    if _empty(value):
        return "vide"
    if field[0] == C:
        return "activé" if value else "désactivé"
    if field[0] == S:
        return str(_said(field, value))
    if field[0] == N:
        return f"{value:g} {field[4]}"
    if field[0] in (E, "entities"):
        ids = value if isinstance(value, list) else [value]
        return ", ".join(f"{i}{_now(home.get(i))}" for i in ids)
    return str(value)


def _now(entity) -> str:
    if not entity or entity.get("state") in (None, "", "unknown", "unavailable"):
        return ""
    return f" ({str(entity['state'])[:30]}{' ' + entity['unit'] if entity.get('unit') else ''} maintenant)"


def text(section: str, entry: dict, home: dict) -> str:
    """What the member reads before accepting a screen: each change, before and after, with the value of the moment."""
    lines = [f"**{TITLES[section]}**"]
    if entry["errors"]:
        return "\n".join(lines + [f"- Ne peut pas être accepté : {e}" for e in entry["errors"]])
    name = None
    for owner, _key, field, was, now in entry["changes"]:
        if owner and owner != name:
            name = owner
            lines.append(f"- {owner}")
        before = "" if _empty(was) else f" (avant : {_shown(field, was, {})})"
        lines.append(f"{'    - ' if owner else '- '}{field[1]} : {_shown(field, now, home)}{before}")
    return "\n".join(lines)


def limits(found: dict, accepted) -> list[str]:
    """The electrical limits that would change, confirmed apart by the member: the connection, and each station."""
    result = []
    for section in accepted:
        entry = found.get(section)
        if not entry or entry["errors"]:
            continue
        if section == "grid":
            result.append(f"Raccordement : {entry['after']['grid_max_kw']:g} kW au maximum")
        if section == "chargers":
            changed = {owner.lower() for owner, *_ in entry["changes"]}
            for charger in entry["after"]:
                if _name(section, charger).lower() in changed:
                    phases = _said(FIELDS["chargers"]["phases"], charger.get("phases"))
                    result.append(f"Borne « {charger['name']} » : de {charger['min_current']} à {charger['max_current']} A, {phases}")
    return result


def apply(found: dict, accepted, data: dict, options: dict) -> tuple[dict, dict]:
    """The new configuration: only the screens accepted, none with an error. A station that changes while the stations are really driven
    puts their control back in test mode; nothing else of the control is ever touched."""
    data, options = dict(data), dict(options)
    for section in SECTIONS:
        entry = found.get(section)
        if section not in accepted or not entry or entry["errors"] or not entry["changes"]:
            continue
        if section == "base":
            data.update({k: entry["after"][k] for k in FIELDS["base"] if k in entry["after"]})
        elif section == "grid":
            options["grid_max_kw"] = entry["after"]["grid_max_kw"]
        else:
            kept = options.get(section, []) or []
            names = {_name(section, to_form(section, i)).lower(): i for i in kept if isinstance(i, dict)}
            # What a screen does not show of a thing already there is kept
            options[section] = [{**names.get(_name(section, i).lower(), {}), **from_form(section, i)} for i in entry["after"]]
        if section == "chargers" and options.get("chargers_control"):
            options["chargers_control_test"] = True
    return data, options


def undo(backup, data: dict, options: dict) -> tuple[dict, dict] | None:
    """The configuration before the last proposal; the API key and the control stay as they are now, and a control that would drive the
    stations again goes back in test mode. None without a backup that can be read."""
    if not isinstance(backup, dict) or not isinstance(backup.get("data"), dict) or not isinstance(backup.get("options"), dict):
        return None
    new_data = {**data, **{k: v for k, v in backup["data"].items() if k in FIELDS["base"]}}
    for key in FIELDS["base"]:
        if key not in backup["data"] and key in data and key != "update_interval":
            new_data[key] = data.get(key) if FIELDS["base"][key][0] == C else ""
    new_options = {k: v for k, v in options.items() if k not in ("grid_max_kw", *LISTS)}
    new_options.update({k: v for k, v in backup["options"].items() if k in ("grid_max_kw", *LISTS)})
    if new_options.get("chargers_control") and new_options.get("chargers") != options.get("chargers"):
        new_options["chargers_control_test"] = True
    return new_data, new_options


def backup(data: dict, options: dict) -> dict:
    """What "Revenir à la configuration précédente" needs: never the API key."""
    return {"data": {k: data[k] for k in FIELDS["base"] if k in data}, "options": {k: options[k] for k in ("grid_max_kw", *LISTS) if k in options}}
