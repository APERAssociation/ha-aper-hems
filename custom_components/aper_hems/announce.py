"""The alert sent to the phones when a car is plugged in: when its next charge is planned, in words, from the planning of the
HEMS. Without Home Assistant, to be tested.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Callable

from .drivers.control import parse_time

# A charge goes on across a pause of 2 hours at most (as the next charge of the Cockpit)
PAUSE_QUARTERS = 8

# The words of the site (VehicleService.ReadState), the same table of states tested on both sides
_PLUGGED_WORDS = ("connect", "branch", "plug", "prepar", "wait", "attente", "pause", "suspend", "schedul", "programm", "stop",
                  "start", "lock", "verrouill", "no power", "nopower")
_DONE_WORDS = ("complete", "termin", "full", "plein", "finish", "fini", "reached", "ended")
_UNPLUGGED_WORDS = ("disconnect", "déconnect", "deconnect", "unplug", "débranch", "debranch", "available", "disponible")


def read_state(raw: str | None) -> str:
    """What the status of a car says, as the site reads it: charging, plugged, unplugged, home, away or unknown."""
    state = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", (raw or "").strip()).lower().replace("_", " ")
    if state in ("", "unknown", "unavailable", "inconnu"):
        return "unknown"
    if state in ("home", "maison", "à la maison"):
        return "home"
    if state in ("not home", "away", "absent") or "driving" in state or "en route" in state:
        return "away"
    if state in ("off", "false", "no", "none", "idle", "ready") or any(w in state for w in _UNPLUGGED_WORDS):
        return "unplugged"
    # "not charging": plugged or not, it does not say
    if state.startswith(("not ", "non ", "pas ")):
        return "unplugged" if any(w in state for w in ("connect", "plug", "branch")) else "unknown"
    # A charge that is over: still plugged
    if any(w in state for w in _DONE_WORDS):
        return "plugged"
    if "charg" in state and "discharg" not in state and "décharg" not in state:
        return "charging"
    if state in ("on", "true", "yes") or any(w in state for w in _PLUGGED_WORDS):
        return "plugged"
    return "unknown"


def says_plugged(state: str | None) -> bool:
    """Whether the status of a car says it is plugged in (or charging)."""
    return read_state(state) in ("plugged", "charging")


def next_charge_message(data: dict | None, now: datetime, local: Callable[[datetime], datetime]) -> tuple[str, str] | None:
    """(title, message) of the next charge planned for the car plugged in, from now; None without a planning.

    data: the planning of the site (quarters with "start" in UTC, "car" = charge / wait / none, "carSource", "carKw");
    local: UTC to the local time of Home Assistant.
    """
    if not data or not data.get("quarters"):
        return None
    car = data.get("carName") or "La voiture"
    title = f"APER HEMS · {car} branchée"
    quarters = []
    for quarter in data["quarters"]:
        start = parse_time(quarter.get("start"))
        if start is not None and start + timedelta(minutes=15) > now:
            quarters.append((start, quarter))
    charging = [i for i, (_, q) in enumerate(quarters) if q.get("car") == "charge"]
    if not charging:
        return title, (f"{car} est branchée. Pas de recharge prévue pour l'instant : elle est déjà chargée, ou attend le soleil "
                       "ou un prix plus bas. Le planning est revu chaque quart d'heure.")
    # The first charge, until a pause of more than 2 hours
    block = [charging[0]]
    for i in charging[1:]:
        if i - block[-1] > PAUSE_QUARTERS:
            break
        block.append(i)
    first, last = quarters[block[0]][0], quarters[block[-1]][0] + timedelta(minutes=15)
    kwh = sum(float(quarters[i][1].get("carKw") or 0) * 0.25 for i in block)
    sun = all(quarters[i][1].get("carSource") == "solar" for i in block)
    today = local(now).date()

    def day(moment: datetime) -> str:
        date = local(moment).date()
        return "aujourd'hui" if date == today else "demain" if date == today + timedelta(days=1) else f"le {date:%d.%m}"

    begin = "maintenant" if first <= now else f"{day(first)} à {local(first):%H:%M}"
    until = f"{local(last):%H:%M}" if local(last).date() == local(first).date() else f"{day(last)} {local(last):%H:%M}"
    message = f"{car} est branchée. Recharge prévue {begin} jusqu'à {until}"
    if kwh >= 0.1:
        message += f", environ {kwh:.0f} kWh" if kwh >= 10 else f", environ {kwh:.1f} kWh".replace(".", ",")
    message += " au soleil." if sun else "."
    return title, message


def charged_message(car: str | None, soc: float | None, target: float | None, started: datetime, ended: datetime,
                    done: bool, local: Callable[[datetime], datetime]) -> tuple[str, str] | None:
    """(title, message) of a charge that is over: the car asks for nothing more (done), or it reached the level wanted in the
    Cockpit (target); None for a pause (a cloud, a price waited for: neither)."""
    reached = soc is not None and target is not None and soc >= target - 1
    if not done and not reached:
        return None
    car = car or "La voiture"
    level = f" à {soc:.0f} %" if soc is not None else ""
    begin, end = local(started), local(ended)
    span = f"de {begin:%H:%M} à {end:%H:%M}" if begin.date() == end.date() else f"de {begin:%d.%m %H:%M} à {end:%d.%m %H:%M}"
    why = "" if reached else " : elle ne demande plus d'énergie"
    return f"APER HEMS · {car} chargée", f"{car} a fini de charger{level}{why}. Recharge {span}."

# The modes of the charge, as in the Cockpit ("Comment la charger ?"), in the order of the buttons: the first three are the only
# ones an Android phone shows, with the price
MODES = {"immediate": "Tout de suite", "best_price": "Au meilleur prix", "solar_first": "Surtout au soleil",
         "solar_only": "Seulement au soleil"}
MODE_ACTION = "APER_HEMS_MODE_"
# The button that opens a field to type the highest price: Android only offers a field on an action named REPLY
PRICE_ACTION = "REPLY"


def price_words(max_price_ct: float | None) -> str:
    """The highest grid price in words: "27,5 ct" or "sans limite"."""
    if max_price_ct is None:
        return "sans limite"
    return f"{max_price_ct:g} ct".replace(".", ",")


def charge_actions(mode: str | None, max_price_ct: float | None) -> list[dict]:
    """The buttons of the alert: the other modes, and the highest price (the current one in its title and in the field's hint:
    the app cannot fill the field itself); not for "Tout de suite", which has no price."""
    actions = [{"action": MODE_ACTION + key, "title": label} for key, label in MODES.items() if key != mode][:2]
    if mode != "immediate":
        now = price_words(max_price_ct)
        actions.append({"action": PRICE_ACTION, "title": f"Prix max ({now})…", "behavior": "textInput",
                        "textInputButtonTitle": "Enregistrer",
                        "textInputPlaceholder": f"Actuel : {now}. En ct/kWh, 0 = sans limite"})
    actions += [{"action": MODE_ACTION + key, "title": label} for key, label in MODES.items()
                if key != mode and MODE_ACTION + key not in [a["action"] for a in actions]]
    return actions


def parse_price(text: str | None) -> float | None:
    """The highest price typed in the field, in ct/kWh: None = without limit ("0", "sans limite", "aucun"); ValueError when it
    is not one (or not between 0 and 100)."""
    words = (text or "").strip().lower().replace("ct/kwh", "").replace("ct", "").replace(",", ".").strip()
    if words in ("0", "sans limite", "sans", "aucun", "aucune", "illimité", "auto"):
        return None
    value = float(words)
    if not 0 < value <= 100:
        raise ValueError(words)
    return round(value, 1)
