"""The alert sent to the phones when a car is plugged in: when its next charge is planned, in words, from the planning of the
HEMS. Without Home Assistant, to be tested.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from .drivers.control import parse_time

# A charge goes on across a pause of 2 hours at most (as the next charge of the Cockpit)
PAUSE_QUARTERS = 8

_PLUGGED_WORDS = ("plug", "connect", "branch", "charg")
_UNPLUGGED_WORDS = ("unplug", "disconnect", "déconnect", "deconnect", "débranch", "debranch", "not ", "non ", "pas ", "discharg",
                    "décharg", "not_")


def says_plugged(state: str | None) -> bool:
    """Whether the status of a car says it is plugged in (or charging), as the site reads it: "on", "plugged", "Charging"…"""
    text = (state or "").strip().lower()
    if text in ("on", "true", "yes"):
        return True
    if text in ("", "off", "false", "no", "unknown", "unavailable") or any(w in text for w in _UNPLUGGED_WORDS):
        return False
    return any(w in text for w in _PLUGGED_WORDS)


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
