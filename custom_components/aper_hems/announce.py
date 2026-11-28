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
