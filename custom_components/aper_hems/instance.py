"""Several installations of the plugin in one Home Assistant (another member's key, to try it): the first one only plans, drives and
alerts. The others read and send; nothing they do reaches the home. Without Home Assistant, so that it is tested on its own.
"""
from __future__ import annotations

SECONDARY = "secondary"
TITLE = "APER HEMS"
TITLE_SECONDARY = "APER HEMS (test)"
# The screens a secondary installation does not have: it neither writes a planning nor drives anything
# The page of the plugin in Home Assistant, opened by a touch on the link of a notification
PAGE = "/config/integrations/integration/aper_hems"
MAIN_ONLY_MENUS = ("planning", "control", "chargers_control")


def is_secondary(entry_id: str, entries: list[tuple[str, dict]]) -> bool:
    """entries: (id, data) of all the installations, the oldest first. Marked as such when it was added beside another one, for good: it
    does not become the main one when the main one is removed. One that is not marked (added by an older version) is secondary when
    another unmarked one is older."""
    data = next((d for i, d in entries if i == entry_id), {})
    if data.get(SECONDARY):
        return True
    first = next((i for i, d in entries if not d.get(SECONDARY)), entry_id)
    return first != entry_id


def new(entries: list[tuple[str, dict]], data: dict) -> tuple[str, dict]:
    """The title and the data of an installation being added."""
    return (TITLE_SECONDARY, {**data, SECONDARY: True}) if entries else (TITLE, dict(data))


def options_of(options: dict, secondary: bool) -> dict:
    """The options the plugin works with: whatever they say, a secondary installation writes no planning, drives nothing, notifies of
    nothing."""
    if not secondary:
        return dict(options)
    return {**{k: v for k, v in options.items() if k != "control_mode_entity"}, "planning_entity": "", "control_test": True,
            "chargers_control": False, "chargers_control_test": True, "chargers_notify": False}


def menus(all_menus: list[str], secondary: bool) -> list[str]:
    return [m for m in all_menus if not secondary or m not in MAIN_ONLY_MENUS]


def key(name: str, entry_id: str, secondary: bool) -> str:
    """The name of what an installation keeps (its storage, its notifications): its own, the main one's unchanged."""
    return f"{name}.{entry_id}" if secondary else name
