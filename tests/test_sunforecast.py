"""Tests of the solar forecast of the panels drawn in the Cockpit (sunforecast.py), without Home Assistant nor Internet.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems.sunforecast import day_kwh, face_watts, faces_of, learn, produced, question, together, without_day  # noqa: E402

NOON = datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc)
QUARTER = timedelta(minutes=15)


def answer(sun, air):
    return {"minutely_15": {"time": [int((NOON + i * QUARTER).timestamp()) for i in range(len(sun))],
                            "global_tilted_irradiance": sun, "temperature_2m": air}}


class SunForecastTests(unittest.TestCase):
    def test_the_same_power_as_open_meteo_solar_forecast(self):
        # Worked out by the library open-meteo-solar-forecast 0.1.32 itself, with this sun and these temperatures, for 8.8 kWp
        watts = face_watts(answer([780, 800, 820, 0], [24, 25, 26, 26]), 8.8)
        self.assertEqual([NOON, NOON + QUARTER, NOON + 2 * QUARTER], list(watts))
        self.assertEqual([6284, 6392, 0], [round(w) for w in watts.values()])

    def test_the_question_says_only_the_region_the_slope_and_the_orientation(self):
        asked = question(46.51234, 6.63456, {"slope": 32, "azimuth": 90, "kwp": 8.8})
        self.assertEqual(("46.51", "6.63", "32", "-90"), (asked["latitude"], asked["longitude"], asked["tilt"], asked["azimuth"]))
        self.assertNotIn("8.8", asked.values())

    def test_the_faces_of_the_site_strange_ones_left_out(self):
        faces, inverter = faces_of({"faces": [{"slope": 30, "azimuth": 180, "kwp": 4}, {"slope": 30, "azimuth": 180, "kwp": 2.5},
                                              {"slope": 95, "azimuth": 180, "kwp": 4}, {"slope": 10, "azimuth": 360, "kwp": 1},
                                              {"slope": True, "azimuth": 0, "kwp": 1}, "x"], "inverterKw": 5})
        self.assertEqual([{"slope": 30, "azimuth": 180, "kwp": 6.5}, {"slope": 10, "azimuth": 0, "kwp": 1.0}], faces)
        self.assertEqual(5, inverter)
        self.assertEqual(([], None), faces_of(None))
        self.assertEqual(([], None), faces_of({"faces": [], "inverterKw": None}))

    def test_the_faces_added_up_never_above_the_inverter(self):
        one = {NOON: 3000.0, NOON + QUARTER: 1000.0}
        two = {NOON: 2500.0, NOON + QUARTER: 500.0, NOON + 2 * QUARTER: 400.0}
        self.assertEqual({NOON: 5000, NOON + QUARTER: 1500}, together([one, two], 5))
        self.assertEqual(5500, together([one, two])[NOON])
        self.assertEqual({}, together([]))

    def test_an_answer_without_the_sun_gives_no_forecast(self):
        self.assertEqual({}, face_watts({"error": True}, 5))
        self.assertEqual({}, face_watts(None, 5))
        self.assertEqual(1, len(face_watts(answer([500, None, 600, 700], [20, 20, 20, 20]), 5)) - 1)

    def test_the_energy_of_a_day(self):
        watts = {NOON + i * QUARTER: 2000.0 for i in range(-4, 8)}
        self.assertEqual(4.0, day_kwh(watts, NOON, NOON + timedelta(hours=2)))

    @staticmethod
    def weeks(share, days=30):
        """8 kWp under 4 kW of possible sun from 6 to 18 h UTC; share(age in days, hour): the part really given."""
        expected, real, now = {}, {}, datetime(2026, 6, 30, 3, 0, tzinfo=timezone.utc)
        for age in range(1, days + 1):
            for hour in range(24):
                at = now.replace(hour=hour) - timedelta(days=age)
                sun = 4000.0 if 6 <= hour < 18 else 0.0
                expected.update({at + i * QUARTER: sun for i in range(4)})
                real[at] = sun / 1000 * share(age, hour)
        return learn(expected, real, 8.0, now)

    def test_nothing_measured_yet_counts_the_usual_losses(self):
        learned = learn({}, {}, 8.0, NOON)
        self.assertEqual((80, 0), (learned["percent"], learned["days"]))
        self.assertAlmostEqual(4000, together([{NOON: 5000.0}], None, learned)[NOON])

    def test_the_losses_are_learned_and_follow_the_season(self):
        self.assertAlmostEqual(75, self.weeks(lambda age, hour: 0.75)["percent"], delta=1)
        # 90 % three weeks ago, 60 % for ten days: the last days count more
        self.assertLess(self.weeks(lambda age, hour: 0.6 if age <= 10 else 0.9)["percent"], 75)

    def test_a_shadow_in_the_morning_lowers_only_the_morning(self):
        hours = self.weeks(lambda age, hour: 0.3 if hour < 9 else 0.8)["hours"]
        self.assertLess(hours[6], 0.4)
        self.assertGreater(hours[13], 0.75)

    def test_snow_or_a_stopped_inverter_teaches_nothing(self):
        learned = self.weeks(lambda age, hour: 0.0 if age <= 5 else 0.8)
        self.assertEqual(25, learned["days"])
        self.assertAlmostEqual(80, learned["percent"], delta=1)
        self.assertEqual((80, 0), (self.weeks(lambda age, hour: 0.0)["percent"], self.weeks(lambda age, hour: 0.0)["days"]))
        # Never beyond what is possible, whatever the sensor says
        self.assertLessEqual(max(self.weeks(lambda age, hour: 50)["hours"]), 1.3)

    def test_the_production_of_the_site_strange_hours_left_out(self):
        hours = [{"start": "2026-06-21T12:00:00Z", "kwh": 4.2}, {"start": "x", "kwh": 1}, {"start": "2026-06-21T13:00:00Z", "kwh": -1}, 7]
        self.assertEqual({NOON: 4.2}, produced({"hours": hours}))
        self.assertEqual({}, produced(None))

    def test_a_sensor_without_the_forecast_of_the_day_is_refused(self):
        states = {"today_entity": ("250", {"unit_of_measurement": "W"}), "tomorrow_entity": ("4.5", {"watts": {}})}
        self.assertEqual(["today_entity"], without_day(states))
        self.assertEqual([], without_day({"today_entity": ("unavailable", {}), "tomorrow_entity": None}))


if __name__ == "__main__":
    unittest.main()
