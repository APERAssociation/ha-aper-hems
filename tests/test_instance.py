"""Tests of several installations in one Home Assistant (instance.py), without Home Assistant.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import re
import sys
import types
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems.instance import is_secondary, key, menus, new, options_of  # noqa: E402

REAL = {"planning_entity": "sensor.x", "control_mode_entity": "select.mode", "control_test": False, "chargers_control": True,
        "chargers_control_test": False, "chargers_notify": True, "chargers": [{"name": "Garage"}], "grid_max_kw": 17.0}


class InstanceTests(unittest.TestCase):
    def test_the_only_installation_is_the_main_one(self):
        self.assertFalse(is_secondary("a", [("a", {})]))
        self.assertEqual(new([], {"api_key": "k"}), ("APER HEMS", {"api_key": "k"}))

    def test_the_one_added_is_secondary_for_good(self):
        title, data = new([("a", {})], {"api_key": "k"})
        self.assertEqual(title, "APER HEMS (test)")
        self.assertTrue(is_secondary("b", [("a", {}), ("b", data)]))
        # Loaded first, or left alone when the main one is removed: still secondary
        self.assertTrue(is_secondary("b", [("b", data), ("a", {})]))
        self.assertFalse(is_secondary("a", [("b", data), ("a", {})]))
        self.assertTrue(is_secondary("b", [("b", data)]))

    def test_one_added_by_an_older_version_is_secondary(self):
        both = [("a", {}), ("b", {})]
        self.assertFalse(is_secondary("a", both))
        self.assertTrue(is_secondary("b", both))

    def test_a_secondary_one_writes_and_drives_nothing(self):
        options = options_of(REAL, True)
        self.assertEqual(options["planning_entity"], "")
        self.assertNotIn("control_mode_entity", options)
        self.assertFalse(options["chargers_control"])
        self.assertTrue(options["chargers_control_test"])
        self.assertTrue(options["control_test"])
        self.assertFalse(options["chargers_notify"])
        self.assertEqual(options["chargers"], REAL["chargers"])

    def test_a_secondary_one_without_options_writes_nothing_either(self):
        self.assertEqual(options_of({}, True)["planning_entity"], "")

    def test_the_main_one_works_as_before(self):
        self.assertEqual(options_of(REAL, False), REAL)

    def test_a_secondary_one_has_no_screen_of_the_control(self):
        everything = ["grid", "planning", "control", "chargers_control", "show_entities"]
        self.assertEqual(menus(everything, True), ["grid", "show_entities"])
        self.assertEqual(menus(everything, False), everything)

    def test_each_one_keeps_its_own_things(self):
        self.assertEqual(key("share", "a", False), "share")
        self.assertNotEqual(key("share", "b", True), key("share", "a", False))
        self.assertNotEqual(key("share", "b", True), key("share", "c", True))

    def test_the_plugin_reads_the_control_only_through_this(self):
        source = (PACKAGE / "__init__.py").read_text(encoding="utf-8")
        for name in ("CONF_PLANNING_ENTITY", "CONF_CONTROL_MODE_ENTITY", "CONF_CHARGERS_CONTROL"):
            self.assertNotRegex(source, rf"entry\.options\.get\({name}\b")
        self.assertNotRegex(source, r"entry\.options\.items\(\) if k in C(ONTROL|HARGERS_CONTROL)_DEFAULTS")
        # The alerts of the phones, their buttons and the test of the station: the main one only
        self.assertRegex(source, r"async def _push\([^)]*\)[^:]*:\n(?:\s+\"\"\"[\s\S]*?\"\"\"\n)?\s+if secondary:\n\s+return")
        self.assertEqual(len(re.findall(r"if not secondary:\n\s+hass\.services\.async_register", source)), 1)
        self.assertRegex(source, r"if not secondary:\n\s+entry\.async_on_unload\(hass\.bus\.async_listen\(\"mobile_app_notification_action\"")

    def test_nothing_shared_between_installations_is_kept_under_one_name(self):
        for module in ("__init__.py", "share.py", "propose.py"):
            source = "\n".join(line for line in (PACKAGE / module).read_text(encoding="utf-8").splitlines() if "hass.data" in line)
            for name in ("backfill_failures", "solar_forecast", "share", "proposal", "share_store", "proposal_store"):
                self.assertNotRegex(source, rf"setdefault\(\"{name}\"|\[\"{name}\"\]|get\(\"{name}\"\)|pop\(\"{name}\"", f"{module} {name}")


if __name__ == "__main__":
    unittest.main()
