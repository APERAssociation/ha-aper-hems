"""Tests of the notifications of the APER (news.py), without Home Assistant: which ones a plugin shows.

    python -m unittest discover -s homeassistant/tests -v
"""

from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "aper_hems"
if "aper_hems" not in sys.modules:
    package = types.ModuleType("aper_hems")
    package.__path__ = [str(PACKAGE)]
    sys.modules["aper_hems"] = package

from aper_hems.news import news_url, to_show  # noqa: E402


class NewsTests(unittest.TestCase):
    def test_a_new_installation_shows_nothing_and_notes_the_last_one(self):
        shown, last = to_show(None, {"latestId": 7, "items": [{"id": 7, "title": "Nouveau", "message": "Ancien message"}]})
        self.assertEqual([], shown)
        self.assertEqual(7, last)
        self.assertEqual("https://x/api", news_url(None, "https://x/api"))
        self.assertEqual("https://x/api?after=7", news_url(7, "https://x/api"))

    def test_shows_the_new_ones_oldest_first_once(self):
        answer = {"latestId": 9, "items": [{"id": 9, "title": "", "message": "Deux"}, {"id": 8, "title": "Nouveautés", "message": "Un"},
                                           {"id": 5, "title": "Vieux", "message": "Déjà vu"}, {"id": 10, "message": "  "}, "bizarre"]}
        shown, last = to_show(7, answer)
        self.assertEqual([("Nouveautés", "Un"), ("APER HEMS", "Deux")], [(i["title"], i["message"]) for i in shown])
        self.assertEqual(9, last)
        # Read again: nothing more
        self.assertEqual([], to_show(last, answer)[0])

    def test_a_strange_answer_changes_nothing(self):
        self.assertEqual(([], 4), to_show(4, None))
        self.assertEqual(([], 4), to_show(4, {"items": []}))


if __name__ == "__main__":
    unittest.main()
