"""Tests of the alert sent to the phones when a car is plugged in (announce.py), without Home Assistant: when its next charge
is planned, in words, from the planning of the site.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

# The plugin's package without its __init__.py (which needs Home Assistant)
PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems.announce import (MissingCar, PlugAlert, auto_message, car_level, charge_actions, charged_message,  # noqa: E402
                                missing_car_actions, missing_car_message, next_charge_message, parse_car_action,
                                parse_departure, parse_price, read_state, refused_message, says_plugged)

# The states of the car integrations (Tesla, Audi / VW, BMW, Renault, Ford, a plug sensor…): the same table in the tests of
# the site (VehicleServiceTests.ReadState_UnderstandsTheCarIntegrations)
STATES = [
        ("Disconnected", "unplugged"),
        ("Stopped", "plugged"),
        ("Charging", "charging"),
        ("Complete", "plugged"),
        ("Starting", "plugged"),
        ("NoPower", "plugged"),
        ("no_power", "plugged"),
        ("connected", "plugged"),
        ("disconnected", "unplugged"),
        ("readyForCharging", "charging"),
        ("notReadyForCharging", "unknown"),
        ("chargePurposeReachedAndConservation", "plugged"),
        ("PLUGGED_IN", "plugged"),
        ("WAITING_FOR_CHARGING", "charging"),
        ("FINISHED_FULLY_CHARGED", "plugged"),
        ("NOT_CHARGING", "unknown"),
        ("TARGET_REACHED", "plugged"),
        ("plugged", "plugged"),
        ("unplugged", "unplugged"),
        ("charge_in_progress", "charging"),
        ("charge_ended", "plugged"),
        ("not_in_charge", "unknown"),
        ("CONNECTED", "plugged"),
        ("DISCONNECTED", "unplugged"),
        ("ChargeTargetReached", "plugged"),
        ("on", "plugged"),
        ("off", "unplugged"),
        ("not_home", "away"),
        ("home", "home"),
        ("unavailable", "unknown"),
]

# Saturday 28 November 2026, 18:00 in Switzerland (17:00 UTC)
NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)
SWISS = timezone(timedelta(hours=1))


def local(moment: datetime) -> datetime:
    return moment.astimezone(SWISS)


def planning(charges: dict[int, tuple[float, str]], car="Model X Nico") -> dict:
    """The quarters from midnight UTC today to tomorrow evening; charges: quarter index -> (kW, carSource)."""
    start = datetime(2026, 11, 28, tzinfo=timezone.utc)
    quarters = []
    for i in range(2 * 96):
        kw, source = charges.get(i, (0.0, "none"))
        quarters.append({"start": (start + timedelta(minutes=15 * i)).isoformat().replace("+00:00", "Z"),
                         "car": "charge" if kw else "wait", "carSource": source, "carKw": kw})
    return {"carName": car, "quarters": quarters}


class AnnounceTests(unittest.TestCase):
    def test_says_when_the_night_charge_begins_and_ends(self):
        # From 22:00 to 05:30 Swiss time at 11 kW (21:00 to 04:30 UTC: quarters 84 to 113)
        data = planning({i: (11.0, "grid") for i in range(84, 114)})
        title, message = next_charge_message(data, NOW, local)
        self.assertEqual(title, "APER HEMS · Model X Nico branchée")
        self.assertEqual(message, "Model X Nico est branchée. Recharge prévue aujourd'hui à 22:00 jusqu'à demain 05:30, environ 82 kWh.")

    def test_a_charge_on_the_sun_tomorrow(self):
        # Tomorrow from 11:00 to 14:00 Swiss time on the sun, 1.4 kW
        data = planning({i: (1.4, "solar") for i in range(96 + 40, 96 + 52)})
        _, message = next_charge_message(data, NOW, local)
        self.assertEqual(message, "Model X Nico est branchée. Recharge prévue demain à 11:00 jusqu'à 14:00, environ 4,2 kWh au soleil.")

    def test_only_the_first_charge_until_a_pause_of_more_than_two_hours(self):
        # 22:00-23:00, a pause of 1 hour, 00:00-01:00: one charge; then 05:00-06:00, after 4 hours: not in it
        charges = {i: (4.0, "grid") for i in [*range(84, 88), *range(92, 96), *range(112, 116)]}
        _, message = next_charge_message(planning(charges), NOW, local)
        self.assertIn("aujourd'hui à 22:00 jusqu'à demain 01:00", message)

    def test_already_charging_and_nothing_planned(self):
        _, message = next_charge_message(planning({68: (3.0, "grid"), 69: (3.0, "grid")}), NOW, local)
        self.assertIn("Recharge prévue maintenant jusqu'à 18:30", message)
        _, message = next_charge_message(planning({}), NOW, local)
        self.assertIn("Pas de recharge prévue pour l'instant", message)
        self.assertIsNone(next_charge_message(None, NOW, local))

    def test_reads_whether_a_car_says_it_is_plugged_in(self):
        # As the site (VehicleService.ReadState, the same table in its tests): the car that turns to plugged or charging is the
        # one on the station, and the alert waits for it
        for state, expected in STATES:
            self.assertEqual(read_state(state), expected, state)
            self.assertEqual(says_plugged(state), expected in ("plugged", "charging"), state)
        self.assertFalse(says_plugged(None))

    def test_the_buttons_change_the_mode_and_show_the_current_price(self):
        # "Au meilleur prix" at 27.5 ct: the price first (its current value in the title and the field's hint), then the other modes
        # in the order of the Cockpit; "Auto" only with a departure known
        actions = charge_actions("best_price", 27.5)
        titles = [a["title"] for a in actions]
        self.assertEqual(titles, ["Prix max (27,5 ct)…", "Seulement au soleil", "Surtout au soleil", "Tout de suite"])
        price = actions[0]
        self.assertEqual(price["action"], "REPLY")
        self.assertEqual(price["behavior"], "textInput")
        self.assertIn("Actuel : 27,5 ct", price["textInputPlaceholder"])
        self.assertEqual(actions[1]["action"], "APER_HEMS_MODE_solar_only")
        # Without limit; and "Tout de suite" and "Seulement au soleil" have no price
        self.assertIn("Prix max (sans limite)…", [a["title"] for a in charge_actions("solar_first", None)])
        self.assertNotIn("REPLY", [a["action"] for a in charge_actions("immediate", 20)])
        self.assertNotIn("REPLY", [a["action"] for a in charge_actions("solar_only", 20)])

    def test_each_mode_has_its_alert_with_what_the_others_would_give(self):
        # Saturday 18:00: the departure learned is Sunday 7:20, the other habit 13:00
        options = {"departure": {"at": "2026-11-29T06:20:00Z", "source": "habit", "others": ["2026-11-29T12:00:00Z"]},
                   "targetSoc": 80,
                   "modes": [{"mode": "solar_only", "ready": False, "socAtDeparture": 50, "costChf": 0, "socEnd": 54, "totalCostChf": 0},
                             {"mode": "solar_first", "ready": False, "socAtDeparture": 61, "costChf": 2.1,
                              "readyAt": "2026-11-29T14:30:00Z", "socEnd": 80, "totalCostChf": 0.83},
                             {"mode": "best_price", "ready": True, "costChf": 3.2, "readyAt": "2026-11-29T03:15:00Z", "socEnd": 80,
                              "totalCostChf": 3.2},
                             {"mode": "immediate", "ready": True, "costChf": 7.9, "readyAt": "2026-11-28T19:00:00Z", "socEnd": 80,
                              "totalCostChf": 7.9},
                             {"mode": "auto", "ready": True, "costChf": 3.2, "readyAt": "2026-11-29T03:15:00Z", "socEnd": 80,
                              "totalCostChf": 3.2}]}
        # Another mode chosen: the whole charge of each (it goes on after the departure), when it reaches 80 % or how far it goes
        titles = [a["title"] for a in charge_actions("best_price", 27.5, options, NOW, local)]
        self.assertEqual(titles, ["Prix max (27,5 ct)…", "Seulement au soleil · 54 %, gratuit",
                                  "Surtout au soleil · 80 % demain 15:30, ≈ 0,83 CHF", "Tout de suite · 80 % aujourd'hui 20:00, ≈ 7,90 CHF",
                                  "Auto, départ demain 07:20 · 80 % demain 04:15, ≈ 3,20 CHF"])
        # "Auto": another time, the other habit, then the modes
        auto = charge_actions("auto", None, options, NOW, local)
        self.assertEqual([a["title"] for a in auto][:3], ["Autre heure…", "Demain 13:00", "Seulement au soleil · pas prête, 50 %, gratuit"])
        self.assertEqual(auto[1]["action"], "APER_HEMS_DEP_2026-11-29T12:00:00Z")
        title, message = auto_message("Audi Q4", options, "Audi Q4 est branchée. Recharge prévue demain à 02:00 jusqu'à 04:15, environ 25 kWh.",
                                      NOW, local)
        self.assertEqual(title, "APER HEMS · Audi Q4 branchée · départ demain 07:20 ?")
        self.assertEqual(message, "Prête demain 07:20 au coût le plus bas (≈ 3,20 CHF). Recharge prévue demain à 02:00 jusqu'à 04:15, "
                                  "environ 25 kWh. Rien à faire si c'est juste.")

    def test_reads_the_departure_typed(self):
        # Saturday 28 November 2026, 18:00 Swiss time
        now = local(NOW)
        self.assertEqual(parse_departure("6:45", now), now.replace(day=29, hour=6, minute=45))
        self.assertEqual(parse_departure("19h", now), now.replace(hour=19, minute=0))
        self.assertEqual(parse_departure("6 h 45", now), now.replace(day=29, hour=6, minute=45))
        self.assertEqual(parse_departure("demain 7h", now), now.replace(day=29, hour=7, minute=0))
        self.assertEqual(parse_departure("lundi 8h", now), now.replace(day=30, hour=8, minute=0))
        self.assertEqual(parse_departure("samedi 7h", now), now.replace(day=28, hour=7) + timedelta(days=7))
        for wrong in ("bientôt", "", "25h", "mardoi 8h"):
            with self.assertRaises(ValueError, msg=wrong):
                parse_departure(wrong, now)

    def test_reads_the_price_typed(self):
        self.assertEqual(parse_price("22"), 22)
        self.assertEqual(parse_price(" 18,5 ct "), 18.5)
        self.assertEqual(parse_price("25 ct/kWh"), 25)
        self.assertIsNone(parse_price("0"))
        self.assertIsNone(parse_price("Sans limite"))
        for wrong in ("beaucoup", "", "150", "-3"):
            with self.assertRaises(ValueError, msg=wrong):
                parse_price(wrong)

    def test_says_a_charge_is_over_not_a_pause(self):
        start, end = datetime(2026, 11, 29, 21, 0, tzinfo=timezone.utc), datetime(2026, 11, 30, 0, 30, tzinfo=timezone.utc)
        # Reached the level wanted in the Cockpit
        title, message = charged_message("Audi Q4", 80, 80, start, end, False, local)
        self.assertEqual(title, "APER HEMS · Audi Q4 chargée")
        self.assertEqual(message, "Audi Q4 a fini de charger à 80 %. Recharge de 29.11 22:00 à 30.11 01:30.")
        # The car asks for nothing more (its own limit)
        _, message = charged_message("Audi Q4", 70, 100, start, start + timedelta(hours=1), True, local)
        self.assertEqual(message, "Audi Q4 a fini de charger à 70 % : elle ne demande plus d'énergie. Recharge de 22:00 à 23:00.")
        # A pause: under its level and still asking
        self.assertIsNone(charged_message("Audi Q4", 55, 80, start, end, False, local))

    def test_a_range_in_km_is_not_a_level(self):
        self.assertEqual((72.0, None), car_level("72", "%"))
        self.assertEqual((72.0, None), car_level("72.0", None))
        self.assertEqual((None, "331 km"), car_level("331", "km"))
        self.assertEqual((None, "72 km"), car_level("72", "km"))
        self.assertEqual((None, "331"), car_level("331", None))
        self.assertEqual((None, None), car_level("unavailable", "%"))
        self.assertEqual((None, None), car_level("nan", "%"))

    def test_the_alert_waits_for_a_car_that_says_it_is_plugged_in(self):
        alert = PlugAlert()
        # The Q4 unplugged, the A6 plugged in: the station alone tells nothing (the Q4 still said "on")
        self.assertFalse(alert.station_plugged(NOW, True))
        # The A6 says "on" 8 minutes later: told, once
        self.assertTrue(alert.car_on(NOW + timedelta(minutes=8), True))
        alert.sent()
        self.assertFalse(alert.car_on(NOW + timedelta(minutes=9), True))
        # Plugged in again, no car changing: nothing; a car saying so more than an hour after: nothing
        self.assertFalse(alert.station_plugged(NOW + timedelta(hours=2), True))
        self.assertFalse(alert.car_on(NOW + timedelta(hours=3, minutes=1), True))
        # The car's data first, the station 5 minutes after: told at the station
        self.assertTrue(alert.station_plugged(NOW + timedelta(hours=3, minutes=6), True))
        # No station in use: a car saying "on" elsewhere tells nothing
        fresh = PlugAlert()
        self.assertFalse(fresh.car_on(NOW, False))
        # No status of a car in the options: told when the station is plugged in
        self.assertTrue(PlugAlert().station_plugged(NOW, False))

    def test_says_a_car_refuses_the_charge(self):
        title, message = refused_message("Audi A6 Marc", 84)
        self.assertEqual(title, "APER HEMS · Audi A6 Marc ne prend pas la charge")
        self.assertTrue(message.startswith("Audi A6 Marc ne prend pas la charge (84 %) : sa limite de charge"))


    def test_asks_which_car_when_none_is_known_after_30_minutes(self):
        missing = MissingCar()
        plugged = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
        stations = {"Wallbox": plugged}
        # Not before 30 minutes; never when the planning has a car on it, or a car says it is plugged in
        self.assertEqual(missing.due(plugged + timedelta(minutes=29), stations, None, 0), [])
        self.assertEqual(missing.due(plugged + timedelta(minutes=40), stations, "Wallbox", 0), [])
        self.assertEqual(missing.due(plugged + timedelta(minutes=40), stations, None, 1), [])
        # No car known: asked once per plugging
        self.assertEqual(missing.due(plugged + timedelta(minutes=30), stations, None, 0), ["Wallbox"])
        self.assertEqual(missing.due(plugged + timedelta(minutes=45), stations, None, 0), [])
        # Unplugged, then plugged in again: asked again
        self.assertEqual(missing.due(plugged + timedelta(hours=1), {"Wallbox": None}, None, 0), [])
        again = plugged + timedelta(hours=2)
        self.assertEqual(missing.due(again + timedelta(minutes=30), {"Wallbox": again}, None, 0), ["Wallbox"])
        # Two stations, one car on the first: the second asked about
        other = MissingCar()
        both = {"Wallbox": plugged, "Easee": plugged}
        self.assertEqual(other.due(plugged + timedelta(minutes=31), both, "Wallbox", 1), ["Easee"])
        title, message = missing_car_message("Wallbox")
        self.assertEqual(title, "APER HEMS · Renseigner véhicule pour charge")
        self.assertIn("Wallbox", message)

    def test_a_button_per_car_says_which_car_is_on_which_station(self):
        cars = ["Audi Q4 Mélanie", "Audi A6 Marc"]
        actions = missing_car_actions(1, cars)
        self.assertEqual([a["title"] for a in actions], cars)
        self.assertEqual(parse_car_action(actions[1]["action"], ["Wallbox", "Easee"], cars), ("Easee", "Audi A6 Marc"))
        self.assertIsNone(parse_car_action("APER_HEMS_CAR_5_0", ["Wallbox"], cars))
        self.assertIsNone(parse_car_action("APER_HEMS_MODE_auto", ["Wallbox"], cars))
        self.assertIsNone(parse_car_action("APER_HEMS_CAR_x", ["Wallbox"], cars))


if __name__ == "__main__":
    unittest.main()
