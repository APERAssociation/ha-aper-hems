"""Tests of the entities a member shows to the APER (entities.py), without Home Assistant: what leaves the home, what never does.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import json
import sys
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems.entities import CHUNK, MAX_ENTITIES, SHARE_HOURS, catalogue, item, messages, restored, share_end, shown  # noqa: E402


def entity(eid, state="1", **more):
    return {"id": eid, "state": state, **more}


def ids(entities, **options):
    return {e["id"] for e in shown(entities, **options)}


class EntitySharingTests(unittest.TestCase):
    def test_the_entities_of_energy_are_shown(self):
        home = [
            entity("sensor.compteur_puissance", "812", unit="W", deviceClass="power"),
            entity("sensor.penthaz_energy_total", "10009", unit="kWh", device="Kostal"),
            entity("sensor.easee_status", "awaiting_start", device="Easee", deviceClass="enum"),
            entity("sensor.easee_power", "0", unit="kW", device="Easee"),
            entity("switch.easee_is_enabled", "on", device="Easee"),
            entity("sensor.id3_battery_level", "64", unit="%", deviceClass="battery", device="ID.3"),
            entity("binary_sensor.id3_plug", "on", deviceClass="plug", device="ID.3"),
            entity("input_select.mode_batterie", "Autoconsommation"),
            entity("sensor.energy_production_today", "12.4", unit="kWh", forecast=True, platform="forecast_solar"),
        ]
        self.assertEqual(ids(home), {e["id"] for e in home})

    def test_what_is_personal_never_leaves_the_home(self):
        home = [
            entity("person.marc", "home"),
            entity("device_tracker.telephone", "home"),
            entity("camera.entree", "idle"),
            entity("lock.porte", "locked"),
            entity("alarm_control_panel.maison", "armed"),
            entity("calendar.famille", "on"),
            entity("sensor.pixel_battery_level", "80", unit="%", deviceClass="battery", platform="mobile_app"),
            entity("sensor.id3_parking_address", "Chemin du Lac 1", device="ID.3"),
            entity("sensor.id3_vin", "WVWZZZ", device="ID.3"),
            entity("sensor.id3_battery", "64", unit="kWh", device="ID.3"),
            entity("sensor.bureau_humidite", "45", unit="%", deviceClass="humidity"),
            entity("binary_sensor.salon_motion", "on", deviceClass="motion"),
            entity("input_select.qui_est_la", "Marc"),
            entity("sensor.dernier_message", "Bonjour"),
            entity("switch.arrosage", "off"),
        ]
        self.assertEqual(ids(home), {"sensor.id3_battery"})

    def test_a_secret_is_left_out_even_on_a_device_of_energy(self):
        home = [entity("sensor.wallbox_power", "0", unit="W", device="Wallbox")] + [
            entity(f"{d}.wallbox_{w}", "x", device="Wallbox", name="Wallbox status")
            for d in ("sensor", "select", "switch") for w in ("password", "token", "pin", "ip", "serial")]
        self.assertEqual(ids(home), {"sensor.wallbox_power"})

    def test_the_member_adds_and_removes_entities(self):
        home = [entity("sensor.compteur", "5", unit="W"), entity("switch.boiler", "off"), entity("sensor.four", "0", unit="W")]
        self.assertEqual(ids(home, extra=["switch.boiler"], excluded=["sensor.four"]), {"sensor.compteur", "switch.boiler"})

    def test_a_phone_or_a_camera_cannot_even_be_added(self):
        home = [entity("camera.entree", "idle"), entity("person.marc", "home"),
                entity("sensor.pixel_battery_level", "80", unit="%", platform="mobile_app")]
        self.assertEqual(ids(home, extra=[e["id"] for e in home]), set())

    def test_removed_wins_over_added(self):
        self.assertEqual(ids([entity("sensor.a", "1", unit="W")], extra=["sensor.a"], excluded=["sensor.a"]), set())

    HOME = [entity("sensor.compteur", "5", unit="W"), entity("sensor.salon_temperature", "21", unit="°C"),
            entity("switch.arrosage", "off"), entity("camera.entree", "idle"), entity("binary_sensor.salon", "on", deviceClass="motion"),
            entity("sensor.pixel_battery_level", "80", unit="%", platform="mobile_app")]

    def test_the_others_are_sent_by_name_only(self):
        sent = catalogue(self.HOME)
        self.assertEqual(sent, {"sensor.compteur": {"id": "sensor.compteur", "state": "5", "unit": "W"},
                                "sensor.salon_temperature": {"id": "sensor.salon_temperature", "unit": "°C", "other": True},
                                "switch.arrosage": {"id": "switch.arrosage", "other": True}})

    def test_the_value_of_another_one_only_when_asked_for(self):
        sent = catalogue(self.HOME, asked=["switch.arrosage"])
        self.assertEqual(sent["switch.arrosage"]["state"], "off")
        self.assertNotIn("state", sent["sensor.salon_temperature"])

    def test_asking_never_reveals_what_is_personal_or_removed(self):
        asked = [e["id"] for e in self.HOME]
        sent = catalogue(self.HOME, excluded=["switch.arrosage"], asked=asked)
        self.assertEqual(set(sent), {"sensor.compteur", "sensor.salon_temperature"})

    def test_the_modes_of_a_list_go_with_it_only_when_its_value_does(self):
        home = [entity("select.batterie_mode", "Auto", options=["Auto", "Charge"]), entity("select.chanson", "A", options=["A", "B"]),
                entity("sensor.batterie_power", "1", unit="W", options=["x"])]
        sent = catalogue(home)
        self.assertEqual(sent["select.batterie_mode"]["options"], ["Auto", "Charge"])
        self.assertNotIn("options", sent["select.chanson"])
        self.assertNotIn("options", sent["sensor.batterie_power"])
        self.assertEqual(catalogue(home, asked=["select.chanson"])["select.chanson"]["options"], ["A", "B"])

    def test_the_messages_hold_in_the_live_connection(self):
        home = [entity(f"sensor.appareil_{i:04}_" + "x" * 200, "é" * 300, name="é" * 300, unit="W", device="é" * 300, brand="é" * 300)
                for i in range(MAX_ENTITIES + 50)]
        sent = messages([item(e) for e in shown(home)], "2026-12-01T20:00:00+00:00", True)
        self.assertEqual([m["full"] for m in sent], [True] + [False] * (len(sent) - 1))
        self.assertEqual(sum(len(m["items"]) for m in sent), MAX_ENTITIES)
        self.assertTrue(all(len(m["items"]) <= CHUNK for m in sent))
        self.assertTrue(all(len(json.dumps(m).encode()) < 64 * 1024 for m in sent))

    def test_a_home_of_five_thousand_entities_is_sorted_fast(self):
        home = []
        for i in range(1250):
            home += [entity(f"sensor.appareil_{i}_puissance", "12", unit="W", deviceClass="power", device=f"Appareil {i}", name=f"Appareil {i} puissance"),
                     entity(f"sensor.piece_{i}_temperature", "21", unit="°C", deviceClass="temperature", device=f"Piece {i}"),
                     entity(f"light.lampe_{i}", "on"), entity(f"binary_sensor.porte_{i}", "off", deviceClass="door")]
        start = time.perf_counter()
        result = shown(home)
        self.assertLess(time.perf_counter() - start, 3)
        self.assertEqual(len(result), 1250)

    def test_only_what_is_useful_is_sent_of_an_entity(self):
        sent = messages([item(entity("sensor.a", "1", unit="W", attributes={"address": "chez moi"}, latitude=46.5))], "t", False)
        self.assertEqual(sent, [{"type": "entities", "until": "t", "full": False, "items": [{"id": "sensor.a", "state": "1", "unit": "W"}]}])

    NOW = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)

    def test_the_member_chooses_how_long_up_to_a_day(self):
        self.assertEqual([share_end(str(h), self.NOW) - self.NOW for h in SHARE_HOURS], [timedelta(hours=h) for h in (1, 4, 12, 24)])
        for wrong in (None, "", "x", "48", -1, 1000):
            self.assertEqual(share_end(wrong, self.NOW), self.NOW + timedelta(hours=1))

    def test_a_sharing_goes_on_after_a_restart(self):
        kept = {"until": (self.NOW + timedelta(hours=20)).isoformat(), "extra": ["sensor.a"], "excluded": ["sensor.b"]}
        self.assertEqual(restored(kept, self.NOW), {"until": self.NOW + timedelta(hours=20), "config": False, "extra": ["sensor.a"], "excluded": ["sensor.b"]})

    def test_a_sharing_over_or_too_far_does_not_start_again(self):
        for until in (self.NOW - timedelta(seconds=1), self.NOW, self.NOW + timedelta(hours=25)):
            kept = restored({"until": until.isoformat(), "excluded": ["sensor.b"]}, self.NOW)
            self.assertIsNone(kept["until"])
            self.assertEqual(kept["excluded"], ["sensor.b"])

    def test_the_configuration_is_shown_only_when_the_member_agreed(self):
        self.assertTrue(restored({"config": True}, self.NOW)["config"])
        for value in (None, False, "true", 1):
            self.assertFalse(restored({"config": value}, self.NOW)["config"])

    def test_an_unreadable_sharing_is_not_one(self):
        for data in (None, [], {}, {"until": None}, {"until": "x"}, {"until": 5}, {"until": "2026-12-01T21:00:00", "extra": "x"}):
            self.assertEqual(restored(data, self.NOW), {"until": None, "config": False, "extra": [], "excluded": []})

    def test_nothing_to_show_still_answers(self):
        self.assertEqual(messages([], "t", True), [{"type": "entities", "until": "t", "full": True, "items": []}])


if __name__ == "__main__":
    unittest.main()
