"""Tests of the sensors of the plugin (sensor.py) and of its manners in Home Assistant, without Home Assistant (stubs of what sensor.py uses).

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import json
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package


class Base:
    """The entity of Home Assistant, as far as sensor.py goes."""

    hass = platform = None
    enabled = True
    last = None

    async def async_added_to_hass(self):
        pass

    async def async_get_last_state(self):
        return self.last

    def async_write_ha_state(self):
        self.written = getattr(self, "written", 0) + 1


def load():
    """sensor.py, on stubs that leave no trace for the other tests."""
    names = {
        "homeassistant.components.sensor": {"SensorDeviceClass": types.SimpleNamespace(ENERGY="energy"), "SensorEntity": type("SensorEntity", (), {})},
        "homeassistant.config_entries": {"ConfigEntry": object},
        "homeassistant.const": {"ATTR_FRIENDLY_NAME": "friendly_name", "ATTR_ICON": "icon", "UnitOfEnergy": types.SimpleNamespace(KILO_WATT_HOUR="kWh")},
        "homeassistant.core": {"HomeAssistant": object, "callback": lambda f: f},
        "homeassistant.helpers.device_registry": {"DeviceEntryType": types.SimpleNamespace(SERVICE="service"), "DeviceInfo": dict},
        "homeassistant.helpers.entity_platform": {"AddEntitiesCallback": object},
        "homeassistant.helpers.restore_state": {"RestoreEntity": Base},
        "aper_hems.share": {"own": lambda hass, entry: hass},
    }
    stubs = {name: types.ModuleType(name) for name in ("homeassistant", "homeassistant.components", "homeassistant.helpers", *names)}
    for name, values in names.items():
        for key, value in values.items():
            setattr(stubs[name], key, value)
    sys.modules.pop("aper_hems.sensor", None)
    with mock.patch.dict(sys.modules, stubs), mock.patch.object(sys.modules["aper_hems"], "share", stubs["aper_hems.share"], create=True):
        import aper_hems.sensor as module
    return module


sensor = load()
ENTRY = types.SimpleNamespace(entry_id="abc")


class SensorTests(unittest.IsolatedAsyncioTestCase):
    def test_the_names_the_automations_use_are_kept(self):
        self.assertEqual([s.entity_id for s in sensor.create(ENTRY, None).values()],
                         ["sensor.aper_hems_planning", "sensor.aper_hems_planning_action", "sensor.aper_hems_planning_car",
                          "sensor.aper_hems_commandes", "sensor.aper_hems_commandes_borne", "sensor.aper_hems_prevision_solaire"])
        mine = sensor.create(ENTRY, "sensor.my_planning")
        self.assertEqual([mine[k].entity_id for k in ("planning", "action", "car", "commands")],
                         ["sensor.my_planning", "sensor.my_planning_action", "sensor.my_planning_car", "sensor.aper_hems_commandes"])

    def test_each_one_has_its_own_unique_id(self):
        ids = {s._attr_unique_id for entry in ("a", "b") for s in sensor.create(types.SimpleNamespace(entry_id=entry), None).values()}
        self.assertEqual(len(ids), 12)

    async def test_only_the_last_command_comes_back_after_a_restart(self):
        for key, back in (("commands", "Mode"), ("charger_commands", "Mode"), ("planning", None), ("solar_forecast", None)):
            one = sensor.create(ENTRY, None)[key]
            one.last = types.SimpleNamespace(state="Mode", attributes={"reason": "x", "icon": "mdi:x", "friendly_name": "y"})
            await one.async_added_to_hass()
            self.assertEqual(one._attr_native_value, back)
            self.assertEqual(one._attr_extra_state_attributes, {"reason": "x"} if back else {})

    async def test_a_command_sent_before_is_not_replaced_by_the_old_one(self):
        one = sensor.create(ENTRY, None)["commands"]
        one.show("Nouveau", {})
        self.assertFalse(hasattr(one, "written"))
        one.last = types.SimpleNamespace(state="Ancien", attributes={})
        await one.async_added_to_hass()
        self.assertEqual(one._attr_native_value, "Nouveau")
        one.hass = one.platform = object()
        one.show("Encore", {})
        self.assertEqual((one._attr_native_value, one.written), ("Encore", 1))

    def test_every_sensor_has_a_name_in_every_language(self):
        for file in ("strings.json", "translations/fr.json", "translations/en.json"):
            names = json.loads((PACKAGE / file).read_text(encoding="utf-8"))["entity"]["sensor"]
            self.assertEqual(set(names), set(sensor.SENSORS))


class MannersTests(unittest.TestCase):
    """What the review of the Marketplace of Home Assistant asked for, read in the source."""

    source = (PACKAGE / "__init__.py").read_text(encoding="utf-8")

    def test_no_state_is_written_beside_the_sensors(self):
        for file in PACKAGE.rglob("*.py"):
            self.assertNotIn("states.async_set", file.read_text(encoding="utf-8"), file.name)

    def test_nothing_internal_of_home_assistant_is_used(self):
        self.assertNotIn("_internal", self.source)
        self.assertIn("async_discovered_service_info(hass)", self.source)

    def test_the_devices_are_not_read_as_a_mapping(self):
        for file in PACKAGE.rglob("*.py"):
            self.assertNotRegex(file.read_text(encoding="utf-8"), r"\.devices(\[|\.(values|get|items|keys|get_entry)\()", file.name)

    def test_addresses_and_integrations_leave_only_when_ticked(self):
        const = (PACKAGE / "const.py").read_text(encoding="utf-8")
        self.assertRegex(const, r"CONF_SHARE_DEVICES: False")
        self.assertIn('**({"network": found_network["addresses"], **_installed()} if share_devices else {})', self.source)
        self.assertEqual(self.source.count("_installed()"), 2)
        self.assertRegex(self.source, r"if share_devices and \([^\n]*\n[^\n]*\n\s+await _read_network\(\)")
        self.assertEqual(self.source.count("_read_network()"), 2)
        self.assertNotIn("share_devices", (PACKAGE / "proposal.py").read_text(encoding="utf-8"))

    def test_a_second_installation_does_not_watch_the_stations(self):
        self.assertIn("if plug_entities and not secondary:\n        entry.async_on_unload(async_track_state_change_event(hass, plug_entities, _plug_changed))", self.source)
        self.assertIn("if car_status and not secondary:\n", self.source)
        # Its minute stops before anything that uses the sensors
        self.assertIn("async def _planning_tick(_now=None):\n        if secondary or unloaded", self.source)

    def test_everything_kept_is_removed_with_the_plugin(self):
        removed = self.source[self.source.index("async def async_remove_entry("):]
        for file in PACKAGE.rglob("*.py"):
            for name in re.findall(r'own_store\(hass, entry, "(\w+)"\)', file.read_text(encoding="utf-8")):
                where = {"share": "share.forget(hass, entry)", "proposal": "propose.forget(hass, entry)"}.get(name, f'own_store(hass, entry, "{name}")')
                self.assertIn(where, removed, name)

    def test_every_timer_is_cancelled_when_unloaded(self):
        self.assertEqual(len(re.findall(r"async_call_later\(", self.source)), 1)
        self.assertIn("entry.async_on_unload(_stop_timers)", self.source)


if __name__ == "__main__":
    unittest.main()
