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

from aper_hems.announce import next_charge_message, read_state, says_plugged  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
