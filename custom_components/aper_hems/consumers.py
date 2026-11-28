"""A consumer made of several entities: its main entity, entities added to it (a group) and entities subtracted from it
(counted elsewhere), each one a power sensor (W, kW) or an energy counter (Wh, kWh, MWh), freely mixed.

Every entity is first turned into kWh per quarter of an hour, in its own kind, then they are added and subtracted:
the consumer = main + added − subtracted, never below 0. Without Home Assistant, to be tested.
"""

from __future__ import annotations

QUARTER_HOURS = 0.25


def to_kwh(history: list[dict], unit: str, is_counter: bool) -> list[dict]:
    """One entity's history per quarter of an hour in kWh.

    A counter gives what it counted in each quarter (Wh, kWh, MWh); a power sensor its average power (W, kW) × 15 min.
    A unit not known: kWh for a counter, W for a power sensor, as the plugin always did.
    """
    unit = (unit or "").strip().lower()
    if is_counter:
        factor = {"wh": 0.001, "mwh": 1000.0}.get(unit, 1.0)
    else:
        factor = (1.0 if unit == "kw" else 0.001) * QUARTER_HOURS
    return [{"timestamp": point["timestamp"], "value": point["value"] * factor} for point in history]


def combine(main: list[dict], added: list[list[dict]], subtracted: list[list[dict]]) -> list[dict]:
    """The consumer in kWh per quarter of an hour: main + added − subtracted, never below 0.

    Its quarters are those of the main entity and of the added ones (one missing there counts 0); a subtracted entity only
    takes away, it never makes a quarter appear.
    """
    totals: dict[str, float] = {}
    for history in [main, *added]:
        for point in history:
            totals[point["timestamp"]] = totals.get(point["timestamp"], 0.0) + point["value"]
    for history in subtracted:
        for point in history:
            if point["timestamp"] in totals:
                totals[point["timestamp"]] -= point["value"]
    return [{"timestamp": moment, "value": round(max(0.0, value), 5)} for moment, value in sorted(totals.items())]


def live_power(main_w: float | None, added_w: list[float | None], subtracted_w: list[float | None]) -> float | None:
    """The consumer's live power in W: main + added − subtracted, never below 0; None without any power to start from.

    Only power sensors are live: a counter (or an entity not read) counts 0.
    """
    if main_w is None and all(w is None for w in added_w):
        return None
    total = (main_w or 0.0) + sum(w or 0.0 for w in added_w) - sum(w or 0.0 for w in subtracted_w)
    return round(max(0.0, total), 1)
