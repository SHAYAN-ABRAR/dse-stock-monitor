"""
tests/test_user_data.py
-----------------------
What must hold for a visitor's own data: it comes back from their browser as
it went, a damaged copy can't break the site, and the hit counters count.
"""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import runtime  # noqa: E402
from components import device  # noqa: E402
from user_data import UserData  # noqa: E402


class Saving(unittest.TestCase):
    def test_everything_comes_back(self):
        user = UserData()
        user.select(["GP", "EBL"])
        user.set_conditions("GP", [("above", 250, 250), ("range", 240, 230)])
        user.add_copy("GP")
        user.muted.append("GP#2")
        user.watchlists["Banks"] = ["EBL", "ABBANK"]
        user.theme, user.running, user.refresh_seconds = "dark", False, 90
        user.bulk_ticked.add("ACI")
        user.bulk_downloaded["GP"] = "2026-12-24"
        user.count_hits({"GP": 251})

        back = UserData(user.dump())
        self.assertEqual(back.selected, ["GP", "EBL"])
        self.assertEqual(
            [(e["condition"], e["low"], e["high"], e["hits"])
             for e in back.conditions["GP"]],
            [("above", 250, None, 1), ("range", 230, 240, 0)])
        self.assertEqual(back.copies, {"GP": [2]})
        self.assertEqual(len(back.conditions["GP#2"]), 2)
        self.assertEqual(back.muted, ["GP#2"])
        self.assertEqual(back.watchlists, {"Banks": ["EBL", "ABBANK"]})
        self.assertEqual((back.theme, back.running, back.refresh_seconds),
                         ("dark", False, 90))
        self.assertEqual(back.bulk_ticked, {"ACI"})
        self.assertEqual(back.bulk_downloaded, {"GP": "2026-12-24"})

    def test_two_visitors_do_not_share_anything(self):
        one, other = UserData(), UserData()
        one.select(["GP"])
        one.watchlists["Mine"] = ["GP"]
        one.bulk_ticked.add("GP")
        self.assertEqual((other.selected, other.watchlists, other.bulk_ticked),
                         ([], {}, set()))

    def test_a_damaged_copy_only_costs_the_damaged_part(self):
        for damaged in ("", "null", "[]", "not json", '{"rev": "x"}'):
            self.assertEqual(UserData(damaged).selected, [])
        user = UserData(json.dumps({
            "rev": 5, "selected": ["GP"], "watchlists": {"Banks": [7]},
            "conditions": {"GP": [{"condition": "above", "low": "250"}]},
            "refresh_seconds": True, "theme": "<b>", "unknown": 1}))
        self.assertEqual(user.selected, ["GP"])
        self.assertEqual((user.watchlists, user.conditions), ({}, {}))
        self.assertEqual((user.refresh_seconds, user.theme), (60, "light"))

    def test_a_configured_interval_is_only_where_a_new_visitor_starts(self):
        # REFRESH_INTERVAL_SECONDS; the box on the page allows 30 to 600.
        for configured, saved, expected in ((120, {}, 120), (5, {}, 60),
                                            (120, {"refresh_seconds": 90}, 90)):
            user = UserData(json.dumps({"rev": 1, **saved}) if saved else "{}",
                            refresh_seconds=configured)
            self.assertEqual(user.refresh_seconds, expected)

    def test_the_newer_copy_wins(self):
        # Two tabs: each hears what the other one saved.
        tab, other = UserData(), UserData()
        tab.select(["GP"])
        old = tab.dump()
        other.load(old)
        other.select(["GP", "EBL"])
        new = other.dump()
        tab.load(new)
        self.assertEqual(tab.selected, ["GP", "EBL"])
        tab.load(old)
        self.assertEqual(tab.selected, ["GP", "EBL"])

    def test_a_change_made_here_is_not_lost_to_an_older_save(self):
        # A tab hears of the other tab's save before it has saved its own.
        tab, other = UserData(), UserData()
        other.select(["EBL"])
        saved = other.dump()
        tab.select(["GP"])
        tab.load(saved)
        self.assertEqual(tab.selected, ["GP"])

    def test_nothing_changed_means_nothing_newer(self):
        # Else two tabs would answer each other's saves forever.
        user = UserData()
        user.select(["GP"])
        saved = user.dump()
        self.assertEqual(user.dump(), saved)
        self.assertEqual(UserData(saved).dump(), saved)


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.user = UserData()
        self.user.select(["GP", "EBL", "gp"])

    def hits(self, slot="GP"):
        return [e["hits"] for e in self.user.conditions[slot]]

    def test_a_stock_is_listed_once(self):
        self.assertEqual(self.user.selected, ["GP", "EBL"])

    def test_a_hit_is_a_price_that_arrives_not_one_that_stays(self):
        self.user.set_conditions("GP", [("below", 230, 230)])
        for price in (232, 230, 229, None, 228, 231, 230):
            self.user.count_hits({"GP": price})
        self.assertEqual(self.hits(), [2])

    def test_every_card_counts_for_itself(self):
        self.user.set_conditions("GP", [("above", 240, 240)])
        copy = self.user.add_copy("GP")
        self.user.set_conditions(copy, [("above", 235, 235)])
        self.user.count_hits({"GP": 236, "EBL": 999})
        self.assertEqual((self.hits("GP"), self.hits(copy)), ([0], [1]))

    def test_the_counter_restarts_only_for_a_changed_condition(self):
        self.user.set_conditions("GP", [("above", 230, 230),
                                        ("below", 240, 240)])
        self.user.count_hits({"GP": 235})
        self.user.set_conditions("GP", [("above", 230, 230),
                                        ("below", 239, 239)])
        self.assertEqual(self.hits(), [1, 0])

    def test_removing_a_stock_takes_its_duplicates_along(self):
        self.user.set_conditions("GP", [("above", 240, 240)])
        copy = self.user.add_copy("GP")
        self.user.muted.append(copy)
        self.user.remove_stock("GP")
        self.assertEqual(self.user.selected, ["EBL"])
        self.assertEqual((self.user.copies, self.user.muted), ({}, []))
        # The first card's conditions wait for the stock to come back.
        self.assertEqual(list(self.user.conditions), ["GP"])

    def test_a_removed_stock_does_not_go_on_counting(self):
        self.user.set_conditions("GP", [("above", 240, 240)])
        self.user.remove_stock("GP")
        self.user.count_hits({"GP": 250})
        self.assertEqual(self.hits(), [0])

    def test_watchlist_stocks_are_recorded_too(self):
        self.user.watchlists["Pharma"] = ["ACI", "GP"]
        self.assertEqual(self.user.tracked_codes(), {"GP", "EBL", "ACI"})


class BrowserAnswers(unittest.TestCase):
    def read(self, **answer):
        news = SimpleNamespace(answer=answer or None, stock=None)
        with mock.patch("components.device._reader", return_value=news):
            return device.read("this visit")[0]

    def test_what_it_has_saved(self):
        self.assertIsNone(self.read())
        self.assertEqual(self.read(visit="this visit", saved="{}"), "{}")

    def test_an_answer_from_before_a_reconnection_does_not_count(self):
        # The browser repeats its last answer to a new server. Taken for the
        # current one, it would bring back what was saved much earlier.
        self.assertIsNone(self.read(visit="earlier visit", saved="{}"))

    def test_a_lost_answer_is_asked_for_again(self):
        page = {"_visit": "this visit"}  # empty as long as the server waits
        with mock.patch.object(runtime.st, "session_state", page), \
                mock.patch.object(runtime.st, "rerun") as rerun:
            timer = runtime._ask_again.__wrapped__
            timer()  # at first the answer is still on its way
            rerun.assert_not_called()
            timer()
            rerun.assert_called_once_with()
        self.assertNotIn("_visit", page)  # the browser answers each visit once


if __name__ == "__main__":
    unittest.main()
