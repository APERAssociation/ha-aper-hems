"""Tests of the configuration proposed by the APER (proposal.py), without Home Assistant: each safeguard on its own.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import copy
import sys
import types
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems import proposal  # noqa: E402
from aper_hems.proposal import apply, backup, export, limits, review, text, undo  # noqa: E402


def entity(state="1", unit=None, cls=None, **more):
    return {"state": state, "unit": unit, "deviceClass": cls, **more}


HOME = {
    "sensor.net": entity("812", "W", "power"), "sensor.achat": entity("812", "W", "power"), "sensor.solaire": entity("1520", "W", "power"),
    "sensor.temperature": entity("21", "°C", "temperature"), "sensor.total": entity("54000", "kWh", "energy"),
    "switch.easee": entity("on", device="Easee Garage", brand="Easee", platform="easee"),
    "sensor.easee_limit": entity("16", "A", "current", device="Easee Garage", platform="easee"),
    "switch.twc": entity("on", device="Tesla Wall Connector", brand="Tesla", platform="tesla_wall_connector"),
    "switch.tesla_charge": entity("on", device="Model 3", platform="tessie"), "number.tesla_amps": entity("16", "A", device="Model 3", platform="tessie"),
    "switch.mqtt_charge": entity("on", device="Audi Q4", platform="mqtt"), "switch.q4": entity("on", device="Ma Q4", platform="mqtt"),
    "sensor.q4_soc": entity("64", "%", "battery", device="Ma Q4"), "sensor.today": entity("6.4", "kWh", "energy"),
}
DATA = {"grid_entity": "sensor.achat", "grid_import_positive": True, "battery_charge_positive": True, "production_entity": "", "battery_entity": "",
        "update_interval": 15, "api_key": "secret"}
CHARGER = {"name": "Garage", "brand": "easee", "switch_entity": "switch.easee", "current_entity": "sensor.easee_limit", "phases": "tri",
           "min_current": 6, "max_current": 16}
OPTIONS = {"grid_max_kw": 17.0, "chargers": [CHARGER], "consumers": [{"entity": "sensor.total", "name": "PAC", "category": "heat_pump", "other_key": 1}],
           "chargers_control": True, "chargers_control_test": False, "control_mode_entity": "select.mode", "control_test": False,
           "planning_entity": "sensor.aper_hems_planning"}


def found(**sections):
    return review({k: v if isinstance(v, list) else [v] for k, v in sections.items()}, DATA, OPTIONS, HOME)


def errors(section, value):
    return found(**{section: value})[section]["errors"]


class ProposalTests(unittest.TestCase):
    def test_only_the_screens_accepted_are_applied(self):
        seen = found(base={"grid_entity": "sensor.net"}, grid={"grid_max_kw": 24})
        data, options = apply(seen, {"base"}, DATA, OPTIONS)
        self.assertEqual(data["grid_entity"], "sensor.net")
        self.assertEqual(options["grid_max_kw"], 17.0)

    def test_nothing_accepted_changes_nothing(self):
        seen = found(base={"grid_entity": "sensor.net"}, chargers={"name": "Garage", "max_current": 10})
        self.assertEqual(apply(seen, set(), DATA, OPTIONS), (DATA, OPTIONS))

    def test_the_control_is_never_touched(self):
        seen = review({"control": [{"control_test": False, "control_mode_entity": "select.x"}], "planning": [{"planning_entity": "sensor.x"}],
                       "chargers_control": [{"chargers_control": True, "chargers_control_test": False}],
                       "grid": [{"grid_max_kw": 20, "chargers_control_test": False, "control_test": False, "control_mode_entity": "select.x"}],
                       "base": [{"grid_entity": "sensor.net", "chargers_control": False, "api_key": "vol"}]}, DATA, OPTIONS, HOME)
        self.assertEqual(set(seen), {"grid", "base"})
        data, options = apply(seen, set(proposal.SECTIONS) | {"control", "chargers_control", "planning"}, DATA, OPTIONS)
        for key in ("chargers_control", "chargers_control_test", "control_mode_entity", "control_test", "planning_entity"):
            self.assertEqual(options[key], OPTIONS[key])
        self.assertNotIn("chargers_control", data)

    def test_the_api_key_stays_and_never_leaves(self):
        data, _ = apply(found(base={"grid_entity": "sensor.net", "api_key": "vol"}), {"base"}, DATA, OPTIONS)
        self.assertEqual(data["api_key"], "secret")
        self.assertNotIn("secret", repr(export(DATA, OPTIONS)))
        self.assertNotIn("secret", repr(backup(DATA, OPTIONS)))

    def test_a_station_that_changes_goes_back_in_test_mode(self):
        _, options = apply(found(chargers={"name": "Garage", "max_current": 10}), {"chargers"}, DATA, OPTIONS)
        self.assertEqual(options["chargers"][0]["max_current"], 10)
        self.assertTrue(options["chargers_control_test"])
        self.assertTrue(options["chargers_control"])

    def test_a_control_that_is_off_stays_off(self):
        off = {**OPTIONS, "chargers_control": False, "chargers_control_test": True}
        seen = review({"chargers": [{"name": "Garage", "max_current": 10}]}, DATA, off, HOME)
        _, options = apply(seen, {"chargers"}, DATA, off)
        self.assertFalse(options["chargers_control"])
        self.assertTrue(options["chargers_control_test"])

    def test_a_command_of_the_car_is_refused_for_a_station(self):
        for switch in ("switch.tesla_charge", "switch.mqtt_charge"):
            said = errors("chargers", {"name": "Nouvelle", "switch_entity": switch, "current_entity": "sensor.easee_limit"})
            self.assertIn("commande de la voiture", said[0])
        said = errors("chargers", {"name": "Nouvelle", "switch_entity": "switch.easee", "current_entity": "number.tesla_amps"})
        self.assertIn("commande de la voiture", said[0])

    def test_the_device_of_a_car_proposed_is_refused_for_a_station(self):
        seen = review({"cars": [{"name": "Q4", "soc_entity": "sensor.q4_soc"}],
                       "chargers": [{"name": "Garage", "switch_entity": "switch.q4"}]}, DATA, OPTIONS, HOME)
        self.assertIn("commande de la voiture", seen["chargers"]["errors"][0])

    def test_a_station_set_by_the_member_with_a_command_of_the_car_is_never_driven(self):
        cars = [{"name": "Q4", "soc_entity": "sensor.q4_soc"}]
        self.assertEqual(proposal.car_commands(CHARGER, cars, HOME), [])
        self.assertEqual(proposal.car_commands({**CHARGER, "switch_entity": "switch.tesla_charge"}, cars, HOME), ["switch.tesla_charge"])
        self.assertEqual(proposal.car_commands({**CHARGER, "current_entity": "number.tesla_amps"}, cars, HOME), ["number.tesla_amps"])
        # The device of a car of the configuration, whatever its integration
        self.assertEqual(proposal.car_commands({**CHARGER, "switch_entity": "switch.q4"}, cars, HOME), ["switch.q4"])
        # A Tesla Wall Connector is a station
        self.assertEqual(proposal.car_commands({**CHARGER, "switch_entity": "switch.twc"}, cars, HOME), [])

    def test_a_station_of_a_brand_of_cars_is_accepted(self):
        self.assertEqual(errors("chargers", {"name": "Tesla", "brand": "Tesla Wall Connector", "switch_entity": "switch.twc",
                                             "current_entity": "sensor.easee_limit"}), [])

    def test_an_entity_that_does_not_exist_is_refused(self):
        self.assertIn("n'existe pas", errors("base", {"grid_entity": "sensor.inconnu"})[0])

    def test_an_entity_of_another_kind_is_refused(self):
        self.assertIn("ne mesure pas", errors("base", {"grid_entity": "sensor.temperature"})[0])
        self.assertIn("bon genre", errors("base", {"meter_import": "switch.easee"})[0])

    def test_a_value_out_of_its_limits_is_refused(self):
        for section, value in (("grid", {"grid_max_kw": 0}), ("grid", {"grid_max_kw": 501}), ("grid", {"grid_max_kw": "nan"}),
                               ("grid", {"grid_max_kw": "inf"}), ("grid", {"grid_max_kw": True}), ("grid", {"grid_max_kw": [17]}),
                               ("chargers", {"name": "Garage", "max_current": 81}), ("chargers", {"name": "Garage", "max_current": 10.5}),
                               ("chargers", {"name": "Garage", "min_current": 20}), ("chargers", {"name": "Garage", "phases": "quatre"}),
                               ("batteries", {"name": "B", "capacity_kwh": 10, "min_soc": 90, "max_soc": 20}), ("base", {"grid_import_positive": "oui"})):
            self.assertTrue(errors(section, value), (section, value))

    def test_a_screen_with_an_error_is_never_applied(self):
        seen = found(chargers=[{"name": "Garage", "max_current": 10}, {"name": "Autre", "switch_entity": "switch.tesla_charge"}])
        self.assertTrue(seen["chargers"]["errors"])
        self.assertEqual(apply(seen, {"chargers"}, DATA, OPTIONS), (DATA, OPTIONS))

    def test_what_is_there_is_never_removed(self):
        seen = found(consumers={"consumer_name": "Four", "consumer_entity": "sensor.total"}, base={"grid_entity": "sensor.net", "update_interval": ""})
        data, options = apply(seen, {"consumers", "base"}, DATA, OPTIONS)
        self.assertEqual([c["name"] for c in options["consumers"]], ["PAC", "Four"])
        self.assertEqual(options["consumers"][0], OPTIONS["consumers"][0])
        self.assertEqual(data["update_interval"], 15)

    def test_the_same_name_is_changed_not_added(self):
        seen = found(consumers={"consumer_name": "pac", "consumer_entity": "sensor.solaire"})
        _, options = apply(seen, {"consumers"}, DATA, OPTIONS)
        self.assertEqual(len(options["consumers"]), 1)
        self.assertEqual(options["consumers"][0]["entity"], "sensor.solaire")
        self.assertEqual(options["consumers"][0]["other_key"], 1)

    def test_the_same_thing_twice_is_refused(self):
        self.assertTrue(errors("cars", [{"name": "ID.3"}, {"name": "id.3 "}]))

    def test_a_proposal_like_the_configuration_changes_nothing(self):
        self.assertEqual(review(export(DATA, OPTIONS), DATA, OPTIONS, {**HOME}), {})

    def test_an_unreadable_proposal_changes_nothing(self):
        for proposed in (None, [], "x", 3, {}, {"base": None}, {"base": "x"}, {"base": [None]}, {"chargers": {"name": "x"}}, {"grid": [{}]}):
            self.assertEqual(review(proposed, DATA, OPTIONS, HOME), {})

    def test_too_many_things_are_refused(self):
        self.assertTrue(errors("cars", [{"name": f"Voiture {i}"} for i in range(31)]))

    def test_the_electrical_limits_are_confirmed_apart(self):
        seen = found(grid={"grid_max_kw": 24}, chargers={"name": "Garage", "max_current": 10}, base={"grid_entity": "sensor.net"})
        self.assertEqual(limits(seen, ["base"]), [])
        self.assertEqual(limits(seen, ["grid", "chargers"]), ["Raccordement : 24 kW au maximum", "Borne « Garage » : de 6 à 10 A, Triphasé"])

    def test_the_member_reads_before_after_and_the_value_of_the_moment(self):
        seen = found(base={"grid_entity": "sensor.net"})
        self.assertEqual(text("base", seen["base"], HOME),
                         "**Mesures de la maison**\n- Réseau : sensor.net (812 W maintenant) (avant : sensor.achat)")

    def test_a_refused_screen_says_why(self):
        seen = found(base={"grid_entity": "sensor.inconnu"})
        self.assertIn("Ne peut pas être accepté", text("base", seen["base"], HOME))

    def test_one_goes_back_to_the_configuration_before(self):
        kept = backup(DATA, OPTIONS)
        seen = found(base={"grid_entity": "sensor.net", "production_entity": "sensor.solaire"}, grid={"grid_max_kw": 24},
                     consumers={"consumer_name": "Four", "consumer_entity": "sensor.total"})
        data, options = apply(seen, set(proposal.SECTIONS), DATA, OPTIONS)
        back = undo(kept, data, options)
        self.assertEqual(back[0], {**DATA, "production_entity": ""})
        self.assertEqual(back[1], OPTIONS)

    def test_going_back_never_drives_a_station_again(self):
        kept = backup(DATA, OPTIONS)
        data, options = apply(found(chargers={"name": "Garage", "max_current": 10}), {"chargers"}, DATA, OPTIONS)
        _, back = undo(kept, data, options)
        self.assertEqual(back["chargers"], OPTIONS["chargers"])
        self.assertTrue(back["chargers_control_test"])
        # Really driven again since: test mode all the same
        driven = {**options, "chargers_control_test": False}
        self.assertTrue(undo(kept, data, driven)[1]["chargers_control_test"])
        stopped = {**options, "chargers_control": False}
        self.assertFalse(undo(kept, data, stopped)[1]["chargers_control"])

    def test_going_back_keeps_the_api_key_of_now(self):
        data, _ = undo({"data": {"api_key": "ancienne", "grid_entity": "sensor.net"}, "options": {"chargers_control": True}}, DATA, {})
        self.assertEqual(data["api_key"], "secret")

    def test_an_unreadable_backup_is_not_one(self):
        for kept in (None, [], {}, {"data": 1, "options": {}}, {"data": {}}):
            self.assertIsNone(undo(kept, DATA, OPTIONS))

    def test_the_configuration_given_is_not_changed_in_place(self):
        data, options = copy.deepcopy(DATA), copy.deepcopy(OPTIONS)
        apply(review({"chargers": [{"name": "Garage", "max_current": 10}]}, data, options, HOME), {"chargers"}, data, options)
        self.assertEqual((data, options), (DATA, OPTIONS))

    def test_the_configuration_is_exported_with_the_words_of_the_screens(self):
        said = export(DATA, OPTIONS)
        self.assertEqual(said["chargers"][0]["brand"], "Easee")
        self.assertEqual(said["chargers"][0]["phases"], "Triphasé")
        self.assertEqual(said["consumers"], [{"consumer_entity": "sensor.total", "consumer_name": "PAC", "consumer_category": "Pompe à chaleur (PAC)"}])
        self.assertEqual(said["grid"], [{"grid_max_kw": 17.0}])
        self.assertEqual(set(said), set(proposal.SECTIONS))


if __name__ == "__main__":
    unittest.main()
