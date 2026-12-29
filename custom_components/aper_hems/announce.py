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


def car_level(state: str | None, unit: str | None) -> tuple[float | None, str | None]:
    """(level in %, what the sensor gives when it is not a level): the range of a car ("331 km") is not a level, even under 100;
    (None, None) without a value."""
    try:
        value = float(state)
    except (TypeError, ValueError):
        return None, None
    unit = (unit or "").strip()
    if value != value or value in (float("inf"), float("-inf")):
        return None, None
    if unit not in ("", "%") or not 0 <= value <= 100:
        return None, f"{value:g} {unit}".strip()
    return value, None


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

def refused_message(car: str | None, soc: float | None) -> tuple[str, str]:
    """(title, message) of a car that does not take the charge started for it: its own limit of charge (set in the car or its app)
    is very likely reached."""
    car = car or "La voiture"
    level = f" ({soc:.0f} %)" if soc is not None else ""
    return (f"APER HEMS · {car} ne prend pas la charge",
            f"{car} ne prend pas la charge{level} : sa limite de charge, réglée dans la voiture ou son application, est sans doute "
            "atteinte. Rien ne sera retenté avant le débranchement.")

# The modes of the charge, as in the Cockpit ("Comment la charger ?"), in the order of the buttons: the first three are the only
# ones an Android phone shows, with the price
MODES = {"solar_only": "Seulement au soleil", "solar_first": "Surtout au soleil", "best_price": "Au meilleur prix",
         "immediate": "Tout de suite", "auto": "Auto"}
MODE_ACTION = "APER_HEMS_MODE_"
# A departure offered ("Auto"): this, then its time (UTC, ISO)
DEPARTURE_ACTION = "APER_HEMS_DEP_"
# The button that opens a field (the highest price; in "Auto" the time of the departure): Android only offers a field on an action
# named REPLY
PRICE_ACTION = "REPLY"
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def day_words(moment: datetime, now: datetime, local: Callable[[datetime], datetime]) -> str:
    """A time in words for the alert: "aujourd'hui 18:00", "demain 7:20", "lundi 7:20"."""
    at, today = local(moment), local(now).date()
    if at.date() == today:
        day = "aujourd'hui"
    elif at.date() == today + timedelta(days=1):
        day = "demain"
    else:
        day = WEEKDAYS[at.weekday()]
    return f"{day} {at:%H:%M}"


def option_words(option: dict | None, chosen: str | None = "auto", target: float | None = None, now: datetime | None = None,
                 local: Callable[[datetime], datetime] | None = None) -> str:
    """What a mode would give, for the title of its button: in "Auto" (chosen), by the departure (" · ≈ 3,20 CHF",
    " · pas prête, 50 %"); otherwise the whole charge, the modes going on after the departure (" · 90 % à 15:30, ≈ 0,83 CHF",
    " · 54 %, gratuit")."""
    if not option:
        return ""
    parts = []
    if chosen != "auto":
        ready = parse_time(option.get("readyAt"))
        if ready is not None and target is not None and now is not None and local is not None:
            parts.append(f"{target:.0f} % {day_words(ready, now, local)}")
        elif target is not None and float(option.get("socEnd") or 0) < target - 1:
            parts.append(f"{float(option.get('socEnd') or 0):.0f} %")
        cost = option.get("totalCostChf")
        if cost is not None:
            parts.append("gratuit" if cost < 0.005 else f"≈ {cost:.2f} CHF".replace(".", ","))
        return " · " + ", ".join(parts) if parts else ""
    if not option.get("ready", True):
        parts.append(f"pas prête, {float(option.get('socAtDeparture') or 0):.0f} %")
    cost = option.get("costChf")
    if cost is not None:
        parts.append("gratuit" if cost < 0.005 else f"≈ {cost:.2f} CHF".replace(".", ","))
    return " · " + ", ".join(parts) if parts else ""


def price_words(max_price_ct: float | None) -> str:
    """The highest grid price in words: "27,5 ct" or "sans limite"."""
    if max_price_ct is None:
        return "sans limite"
    return f"{max_price_ct:g} ct".replace(".", ",")


def charge_actions(mode: str | None, max_price_ct: float | None, options: dict | None = None, now: datetime | None = None,
                   local: Callable[[datetime], datetime] | None = None) -> list[dict]:
    """The buttons of the alert, for the mode chosen: its own setting first (the highest price in "Surtout au soleil" and "Au
    meilleur prix", its current value in the title and the field's hint: the app cannot fill the field itself; in "Auto", another
    time and the other habits), then the other modes in the order of the Cockpit, with what each would give by the departure
    (options: /api/energydata/charge-options); "Auto" only with a departure known."""
    by_mode = {o.get("mode"): o for o in (options or {}).get("modes", [])}
    departure = (options or {}).get("departure") or {}
    actions = []
    if mode in ("solar_first", "best_price"):
        current = price_words(max_price_ct)
        actions.append({"action": PRICE_ACTION, "title": f"Prix max ({current})…", "behavior": "textInput",
                        "textInputButtonTitle": "Enregistrer",
                        "textInputPlaceholder": f"Actuel : {current}. En ct/kWh, 0 = sans limite"})
    if mode == "auto":
        actions.append({"action": PRICE_ACTION, "title": "Autre heure…", "behavior": "textInput",
                        "textInputButtonTitle": "OK", "textInputPlaceholder": "Ex. 6:45, demain 7h, lundi 8h"})
        if now is not None and local is not None:
            for other in departure.get("others") or []:
                at = parse_time(other)
                if at is not None:
                    actions.append({"action": DEPARTURE_ACTION + other, "title": day_words(at, now, local).capitalize()})
    for key, label in MODES.items():
        if key == mode:
            continue
        if key == "auto":
            at = parse_time(departure.get("at"))
            if at is None or now is None or local is None:
                continue
            label = f"Auto, départ {day_words(at, now, local)}"
        actions.append({"action": MODE_ACTION + key, "title": label + option_words(by_mode.get(key), mode, (options or {}).get("targetSoc"),
                                                                                    now, local)})
    return actions


def auto_message(car: str | None, options: dict, base: str, now: datetime, local: Callable[[datetime], datetime]) -> tuple[str, str]:
    """(title, message) in "Auto": the departure aimed at as a question (nothing to do if it is right), when it charges (base: the
    message of the next charge) and what it costs."""
    car = car or "La voiture"
    departure = options.get("departure") or {}
    at = parse_time(departure.get("at"))
    when = day_words(at, now, local) if at is not None else "au prochain départ"
    auto = next((o for o in options.get("modes", []) if o.get("mode") == "auto"), None)
    cost = option_words(auto).removeprefix(" · ")
    plan = base.split(". ", 1)[1] if ". " in base else base
    message = f"Prête {when} au coût le plus bas" + (f" ({cost})" if cost else "") + f". {plan}"
    message += " Rien à faire si c'est juste." if departure.get("source") != "member" else ""
    return f"APER HEMS · {car} branchée · départ {when} ?", message


def parse_departure(text: str | None, now: datetime) -> datetime:
    """The departure typed in the alert, in the local time of now: "6:45", "6h45", "7h", "demain 7h", "lundi 8h"; without a
    day, the next time it comes (at least 30 minutes from now). ValueError when it is not one."""
    words = (text or "").strip().lower()
    match = re.search(r"(\d{1,2})\s*(?:[h:.]\s*(\d{2})?)?\s*$", words)
    if not match:
        raise ValueError(words)
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    if hour > 23 or minute > 59:
        raise ValueError(words)
    day_part = words[:match.start()].strip()
    if day_part in ("", "à", "a"):
        offset = None
    elif day_part.startswith(("aujourd", "ce soir", "ce matin", "auj")):
        offset = 0
    elif day_part.startswith("demain"):
        offset = 1
    else:
        day = next((i for i, name in enumerate(WEEKDAYS) if len(day_part) >= 3 and name.startswith(day_part.rstrip('.'))), None)
        if day is None:
            raise ValueError(words)
        offset = (day - now.weekday()) % 7
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=offset or 0)
    if offset is None and candidate < now + timedelta(minutes=30):
        candidate += timedelta(days=1)
    elif offset is not None and day_part not in ("",) and not day_part.startswith(("aujourd", "ce ", "auj", "demain")) \
            and candidate < now + timedelta(minutes=30):
        candidate += timedelta(days=7)
    if candidate < now + timedelta(minutes=30):
        raise ValueError(words)
    return candidate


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


class PlugAlert:
    """When to tell the phones a car was plugged in: when a car says so (its status turns to plugged), not when the station is
    plugged in (the data of a car come late: an A6 plugged in after a Q4 was taken for the Q4, which still said "on"). Once a
    station plugged in: a car that says so within CAR_LATE_MINUTES after, or at most CAR_FIRST_MINUTES before (its data came
    first); no car changing: nothing. Without any status of a car in the options: when the station is plugged in."""

    CAR_FIRST_MINUTES = 15
    CAR_LATE_MINUTES = 60

    def __init__(self) -> None:
        self.plugged_at: datetime | None = None
        self.car_on_at: datetime | None = None
        self.told = True

    def station_plugged(self, now: datetime, cars_have_status: bool) -> bool:
        """A station just plugged in: whether to tell now (a car said so just before, or no car has a status)."""
        self.plugged_at, self.told = now, False
        return not cars_have_status or (self.car_on_at is not None
                                        and now - self.car_on_at <= timedelta(minutes=self.CAR_FIRST_MINUTES))

    def car_on(self, now: datetime, station_in_use: bool) -> bool:
        """A car just said it is plugged in: whether to tell now (a station plugged in a little before, not told yet)."""
        self.car_on_at = now
        return (station_in_use and not self.told and self.plugged_at is not None
                and now - self.plugged_at <= timedelta(minutes=self.CAR_LATE_MINUTES))

    def sent(self) -> None:
        self.told = True


# A button of the alert of a station without car: this, then the number of the station and of the car in the options ("0_1")
CAR_ACTION = "APER_HEMS_CAR_"


class MissingCar:
    """A station plugged in (unplugged → plugged) with no car known on it after MINUTES (the car's status never said "plugged": its
    wifi off, its app asleep): the phones asked which car it is, once per plugging; nothing is charged for a car the site does not
    know. Known: the planning gives this station a car, or as many cars say they are plugged in as stations are plugged."""

    MINUTES = 30

    def __init__(self) -> None:
        self.told: dict[str, datetime] = {}

    def due(self, now: datetime, plugged_at: dict[str, datetime | None], planned_charger: str | None, cars_saying_plugged: int) -> list[str]:
        """The stations to ask about now. plugged_at: each station → when it was plugged in (None: unplugged or not seen
        plugging in); planned_charger: the station of the car of the planning."""
        in_use = [name for name, at in plugged_at.items() if at is not None]
        for name in list(self.told):
            if plugged_at.get(name) != self.told[name]:
                del self.told[name]
        if cars_saying_plugged >= len(in_use):
            return []
        due = []
        for name in in_use:
            at = plugged_at[name]
            if name == planned_charger or name in self.told or now - at < timedelta(minutes=self.MINUTES):
                continue
            self.told[name] = at
            due.append(name)
        return due


def missing_car_message(station: str) -> tuple[str, str]:
    """(title, message) asking which car is plugged into a station."""
    return ("APER HEMS · Renseigner véhicule pour charge",
            f"Une voiture est branchée sur {station} depuis 30 minutes, mais aucune ne s'est annoncée (Wi-Fi ou application de la "
            "voiture déconnectés ?). Rien n'est chargé tant que la voiture n'est pas connue : choisissez-la ci-dessous, ou dans le Cockpit.")


def missing_car_actions(station_index: int, cars: list[str]) -> list[dict]:
    """One button per car of the options (Android shows 3 at most)."""
    return [{"action": f"{CAR_ACTION}{station_index}_{i}", "title": car} for i, car in enumerate(cars)]


def parse_car_action(action: str, stations: list[str], cars: list[str]) -> tuple[str, str] | None:
    """(station, car) of a button of the alert of a station without car; None when it is not one."""
    if not action.startswith(CAR_ACTION):
        return None
    try:
        station, car = (int(n) for n in action[len(CAR_ACTION):].split("_"))
    except ValueError:
        return None
    if not (0 <= station < len(stations) and 0 <= car < len(cars)):
        return None
    return stations[station], cars[car]
