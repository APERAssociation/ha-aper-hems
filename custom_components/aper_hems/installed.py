"""What the member has already installed in Home Assistant, among the devices of the page "Mes appareils" of the Cockpit, so that they do
not have to say it. Only the names of this list leave the home, with whether each one works, and those of the entities the member has chosen
in the options (a make added to the page later is then found without a new version of the plugin). Without Home Assistant, so that it is tested
on its own. The list must hold every domain, "also" and "maker" of cockpit/devices.json of the site (test_installed.py).
"""
from __future__ import annotations

import re

INTEGRATIONS = (
    "enphase_envoy", "fronius", "sma", "solaredge", "solaredge_modbus_multi", "solaredge_modbus", "huawei_solar", "kostal_plenticore",
    "growatt_server", "goodwe", "sungrow", "victron_gx", "victron", "victron_mqtt", "easee", "ocpp", "zaptec", "goecharger_api2",
    "goecharger", "keba", "tesla_wall_connector", "audiconnect", "volkswagencarnet", "myskoda", "tesla_fleet", "tessie", "teslemetry",
    "tesla_custom", "renault", "kia_uvo", "mbapi2020", "polestar_api", "volvo", "fordpass", "cardata", "homewizard", "shelly", "mystrom", "vicare",
    "daikin", "open_meteo_solar_forecast", "forecast_solar",
)
# Devices that come through MQTT or another general integration: found by their maker
MAKERS = ("whatwatt", "keba", "sungrow", "victron")
WORKS = {"loaded"}
FAILS = {"setup_error", "setup_retry", "migration_error"}


def integrations(entries: list[tuple[str, str]], used=()) -> dict[str, str]:
    """entries: (domain, state) of the active installations; used: the integrations of the entities of the options. "ok" when one of them works, "error" when none does; one that is only
    starting is left out."""
    found: dict[str, str] = {}
    for domain, state in entries:
        if domain not in INTEGRATIONS and domain not in used:
            continue
        if state in WORKS:
            found[domain] = "ok"
        elif state in FAILS:
            found.setdefault(domain, "error")
    return found


def entity_ids(value) -> set[str]:
    """Every text of the options that looks like an entity, however deep: the consumers, the stations, the solar fields…"""
    if isinstance(value, str):
        return {value} if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", value) else set()
    if isinstance(value, dict):
        value = list(value.values())
    return set().union(*(entity_ids(v) for v in value)) if isinstance(value, (list, tuple)) else set()


def makers(texts: list[str | None], used=()) -> list[str]:
    """texts: the makers, models and names of the devices; used: the makers of those of the options (their first word)."""
    known = " ".join(t for t in texts if t).lower()
    found = [maker for maker in MAKERS if maker in known]
    words = {m.group(0).lower() for t in used if t and (m := re.search(r"[A-Za-z]+", t))}
    return found + sorted(words - set(found))
