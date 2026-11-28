"""Tests of a consumer made of several entities (consumers.py), without Home Assistant: power sensors and energy counters
mixed, in their own units, added and subtracted without counting anything twice.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

# The plugin's package without its __init__.py (which needs Home Assistant)
PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems.consumers import combine, live_power, to_kwh  # noqa: E402

Q1 = "2026-11-28T10:00:00+00:00"
Q2 = "2026-11-28T10:15:00+00:00"


def series(*values):
    return [{"timestamp": moment, "value": value} for moment, value in zip((Q1, Q2), values) if value is not None]


def values(history):
    return [round(point["value"], 5) for point in history]


class ConsumerGroupTests(unittest.TestCase):
    def test_every_unit_becomes_kwh_per_quarter(self):
        # A counter gives what it counted; a power sensor its average power × 15 min
        self.assertEqual(values(to_kwh(series(500), "Wh", True)), [0.5])
        self.assertEqual(values(to_kwh(series(0.5), "kWh", True)), [0.5])
        self.assertEqual(values(to_kwh(series(2000), "W", False)), [0.5])
        self.assertEqual(values(to_kwh(series(2), "kW", False)), [0.5])
        # A unit not known yet: kWh for a counter, W for a power sensor
        self.assertEqual(values(to_kwh(series(0.5), "", True)), [0.5])
        self.assertEqual(values(to_kwh(series(2000), "", False)), [0.5])

    def test_a_group_mixes_power_and_energy_without_counting_twice(self):
        # Heat pump = compressor (counter in kWh) + backup heater (power in W), minus the hot water already counted
        # elsewhere (counter in Wh)
        compressor = to_kwh(series(0.6, 0.4), "kWh", True)
        backup = to_kwh(series(2000, 0), "W", False)
        hot_water = to_kwh(series(300, 100), "Wh", True)

        self.assertEqual(values(combine(compressor, [backup], [hot_water])), [0.8, 0.3])

    def test_never_below_zero_and_a_subtracted_entity_adds_no_quarter(self):
        main = series(0.2, None)
        self.assertEqual(combine(main, [], [series(0.5, 0.5)]), [{"timestamp": Q1, "value": 0.0}])

    def test_a_quarter_missing_in_one_entity_counts_zero_there(self):
        self.assertEqual(values(combine(series(0.2, None), [series(None, 0.3)], [])), [0.2, 0.3])

    def test_live_adds_and_subtracts_power_sensors(self):
        self.assertEqual(live_power(1500, [500, None], [300]), 1700)
        # Main entity a counter (not live): the added power sensors still give the group's power
        self.assertEqual(live_power(None, [800], []), 800)
        # Nothing to start from: no live value
        self.assertIsNone(live_power(None, [None], [200]))
        self.assertEqual(live_power(100, [], [300]), 0)


if __name__ == "__main__":
    unittest.main()
