"""
tests/test_market.py
--------------------
What the prices mean: which day they are from, stocks nobody traded, DSE's
own sectors, public holidays, and the daily history behind the charts.
No network.
"""

import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
import company  # noqa: E402
import market_monitor  # noqa: E402
import runtime  # noqa: E402
from components import charts  # noqa: E402
from config import AppConfig  # noqa: E402
from market import MarketScraper, MarketSnapshot  # noqa: E402
from user_data import UserData  # noqa: E402

DHAKA = ZoneInfo("Asia/Dhaka")


def page(when, *rows):
    return f"""
<h2 class="BodyHead topBodyHead">Latest Share Price On {when}</h2>
<table>
<tr><th>#</th><th>TRADING CODE</th><th>LTP*</th><th>HIGH</th><th>LOW</th>
<th>CLOSEP*</th><th>YCP*</th><th>CHANGE</th><th>TRADE</th><th>VALUE (mn)</th>
<th>VOLUME</th></tr>""" + "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row.split()) + "</tr>"
        for row in rows) + "</table>"


# Copied from DSE's page of 23 Dec 2026: a traded stock, one that nobody
# traded that day, and one it had not listed yet.
PAGE = page("Dec 23, 2026 at 3:10 PM",
            "1 EBL 24.5 24.6 24.1 24.5 24.2 0.3 512 12.8 524,000",
            "2 SIBL 0 0 0 3 3 -- 0 0 0",
            "3 NEWCO 10 10 10 10 10 0 1 0.1 100",
            *[f"{n} S{n} 1 1 1 1 1 0 1 1 1" for n in range(4, 12)])
# The next morning, from about 9:30 until the first trades.
MORNING = page("Dec 24, 2026 at 9:49 AM",
               "1 EBL 0 0 0 0 24.5 -- 0 0 0", "2 SIBL 0 0 0 0 3 -- 0 0 0",
               *[f"{n} S{n} 0 0 0 0 1 -- 0 0 0" for n in range(3, 12)])


class Prices(unittest.TestCase):
    def setUp(self):
        self.snap = MarketScraper(AppConfig())._parse(PAGE)
        self.quotes = {q.code: q for q in self.snap.quotes}

    def test_the_page_tells_which_day_its_prices_are_from(self):
        self.assertEqual(self.snap.as_of,
                         datetime(2026, 12, 23, 15, 10, tzinfo=DHAKA))

    def test_a_page_without_that_line_still_gives_the_prices(self):
        snap = MarketScraper(AppConfig())._parse(PAGE.replace("Latest", ""))
        self.assertIsNone(snap.as_of)
        self.assertEqual(snap.count, 11)

    def test_a_stock_nobody_traded_did_not_fall_to_zero(self):
        # DSE prints 0 for it. Taken as a price that was a fall of 100 %, and
        # it set off every "falls to" condition.
        idle = self.quotes["SIBL"]
        self.assertIsNone(idle.ltp)
        self.assertIsNone(idle.change_pct)
        self.assertEqual(idle.price, 3)  # what it last closed at

    def test_the_gauge_shows_the_real_change(self):
        # It stopped at 5 %, but prices can move 10 % in a day.
        gauge = charts.performance_gauge(9.96, "light").data[0]
        self.assertEqual(gauge.value, 9.96)
        self.assertEqual(gauge.gauge.axis.range, (-10, 10))

    def test_sectors_are_the_ones_dse_lists(self):
        self.assertEqual(self.quotes["EBL"].sector, "Bank")
        self.assertEqual(self.quotes["NEWCO"].sector, "Other")


class MarketHours(unittest.TestCase):
    """Thursday 24 Dec 2026; trading runs from 10:00 to 14:30."""

    def status(self, clock, prices_from):
        monitor = market_monitor.MarketMonitor.__new__(
            market_monitor.MarketMonitor)
        monitor.cfg = AppConfig()
        monitor.prices_from = prices_from
        monitor.no_trades_yet = False
        now = datetime(2026, 12, 24, *clock, tzinfo=DHAKA)
        with mock.patch("market_monitor.now_dhaka", return_value=now), \
             mock.patch("utils.now_dhaka", return_value=now):
            return monitor.market_status()[0]

    def test_open_when_dse_shows_todays_prices(self):
        self.assertTrue(self.status(
            (11, 0), datetime(2026, 12, 24, 10, 59, tzinfo=DHAKA)))

    def test_closed_on_a_public_holiday(self):
        self.assertFalse(self.status(
            (11, 0), datetime(2026, 12, 23, 15, 10, tzinfo=DHAKA)))

    def test_first_minutes_of_a_trading_day_are_not_a_holiday(self):
        self.assertTrue(self.status(
            (10, 3), datetime(2026, 12, 23, 15, 10, tzinfo=DHAKA)))

    def test_closed_at_night(self):
        self.assertFalse(self.status(
            (23, 0), datetime(2026, 12, 24, 15, 10, tzinfo=DHAKA)))


class Recording(unittest.TestCase):
    """What a refresh does with the prices, for a visitor with the site open.
    The prices are from Wednesday 23 Dec 2026."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        with mock.patch("market_monitor.MarketMonitor._ensure_thread"):
            self.monitor = market_monitor.MarketMonitor(
                AppConfig(market_db_path=f"{folder.name}/test.db"))
        self.monitor.scraper._get_html = lambda: (PAGE, "")
        self.user = UserData()
        self.user.select(["EBL"])
        self.user.set_conditions("EBL", [("above", 24, 24)])  # it is at 24.5
        self.monitor.add_user(self.user)

    def refresh(self, *now):
        now = datetime(2026, 12, *now, tzinfo=DHAKA)
        with mock.patch("market_monitor.now_dhaka", return_value=now), \
             mock.patch("market_db.now_dhaka", return_value=now), \
             mock.patch("utils.now_dhaka", return_value=now):
            self.monitor._refresh()
        return (self.user.conditions["EBL"][0]["hits"],
                list(self.monitor.repo.get_history("EBL").get("ts", [])))

    def test_new_prices_are_counted_and_recorded_in_dhaka_time(self):
        self.assertEqual(self.refresh(23, 11, 0), (1, ["2026-12-23 11:00:00"]))

    def test_only_trades_of_that_day_are_on_its_chart(self):
        from components.detail import _minutes_of_day
        self.user.select(["EBL", "SIBL"])
        self.monitor.scraper._get_html = lambda: (PAGE.replace("23, 2026", "22, 2026"), "")
        self.refresh(22, 11, 0)
        self.monitor.scraper._get_html = lambda: (PAGE, "")
        self.refresh(23, 11, 0)
        self.refresh(23, 11, 1)
        day = _minutes_of_day(self.monitor, "EBL")
        self.assertEqual([f"{t:%d %H:%M}" for t in day["ts"]],
                         ["23 11:00", "23 11:01"])
        # Shares traded in between, not since the opening.
        self.assertEqual(day["volume"].iloc[1], 0)
        self.assertEqual(len(_minutes_of_day(self.monitor, "SIBL")), 0)

    def test_nothing_is_counted_after_stop(self):
        self.user.running = False
        self.assertEqual(self.refresh(23, 11, 0), (0, []))

    def test_nothing_is_counted_while_the_market_is_closed(self):
        self.assertEqual(self.refresh(23, 16, 0), (0, []))

    def test_yesterdays_prices_are_not_counted_after_the_opening(self):
        self.assertEqual(self.refresh(24, 10, 2), (0, []))

    def test_before_the_first_trades_the_prices_are_yesterdays(self):
        self.refresh(23, 15, 20)
        self.monitor.scraper._get_html = lambda: (MORNING, "")
        self.refresh(24, 9, 50)
        ebl = self.monitor.get_quote("EBL")
        self.assertEqual((ebl.price, ebl.close), (24.5, None))
        with mock.patch("runtime.get_monitor", return_value=self.monitor):
            self.assertEqual(runtime.prices_from().split(),
                             "Prices from Wed 23 Dec 2026, 3:10 PM".split())

    def test_a_server_started_that_morning_does_not_name_a_wrong_day(self):
        self.monitor.scraper._get_html = lambda: (MORNING, "")
        self.refresh(24, 9, 50)
        with mock.patch("runtime.get_monitor", return_value=self.monitor):
            self.assertEqual(runtime.prices_from().split(),
                             ["Last", "closing", "prices"])

    def test_a_day_without_any_trade_is_a_holiday(self):
        # Whatever date DSE's page shows then.
        self.monitor.scraper._get_html = lambda: (MORNING, "")
        for clock, is_open in (((10, 5), True), ((10, 20), False)):
            self.refresh(24, *clock)
            now = datetime(2026, 12, 24, *clock, tzinfo=DHAKA)
            with mock.patch("market_monitor.now_dhaka", return_value=now), \
                 mock.patch("utils.now_dhaka", return_value=now):
                self.assertEqual(self.monitor.market_status()[0], is_open)

    def test_while_dse_is_down_only_the_first_page_waits_for_it(self):
        # Every click did, for 12 seconds. The monitor's thread keeps trying.
        with mock.patch.object(
                self.monitor.scraper, "fetch_all",
                return_value=MarketSnapshot(success=False)) as asked:
            self.monitor.ensure_loaded()
            self.monitor.ensure_loaded()
        self.assertEqual(asked.call_count, 1)


class DailyHistory(unittest.TestCase):
    def test_price_and_volume_of_the_same_day_share_a_row(self):
        graphs = {"price": [("2026-12-22", 232.1), ("2026-12-23", 232.2)],
                  "vol": [("2026-12-23", 39021.0)]}  # DSE left out one day

        def fetch(code, graph_type, name, **_):
            return company.GraphSeries(name, ["Date", name],
                                       graphs[graph_type])

        with mock.patch("company._fetch_graph", fetch):
            days = company.daily_history("GP")
        self.assertEqual([d.date() for d in days["ts"]],
                         [date(2026, 12, 22), date(2026, 12, 23)])
        self.assertEqual(list(days["ltp"]), [232.1, 232.2])
        self.assertEqual(days["volume"].iloc[1], 39021)
        self.assertTrue(days["volume"].isna().iloc[0])

    def test_a_day_without_a_price_is_left_out(self):
        # Nothing to draw, and an all-empty chart would crash the page.
        graphs = {"price": [], "vol": [("2026-12-23", 39021.0)]}
        with mock.patch("company._fetch_graph", lambda code, kind, name, **_:
                        company.GraphSeries(name, [], graphs[kind])):
            self.assertTrue(company.daily_history("GP").empty)

    def test_the_axes_are_labelled_in_the_colour_of_the_page(self):
        # Streamlit's own chart colours are for a dark page only.
        days = pd.DataFrame({"ts": pd.to_datetime(["2026-12-22", "2026-12-23"]),
                             "ltp": [232.1, 232.2], "volume": [500, 39021]})
        for draw in (charts.price_trend, charts.volume_trend,
                     charts.price_vs_volume):
            for axis in draw(days, "light", True).select_yaxes():
                self.assertEqual((axis.tickfont.color, axis.title.font.color),
                                 ("#4a5876", "#4a5876"), draw.__name__)
            for axis in draw(days, "light", True).select_xaxes():
                self.assertEqual(axis.tickfont.color, "#4a5876", draw.__name__)

    def test_dse_not_answering_is_not_asked_at_every_redraw(self):
        # The page redraws every 12 seconds; each attempt can take 8.
        with mock.patch("company.daily_history",
                        side_effect=company.CompanyFetchError) as asked:
            self.assertTrue(company.get_daily_history("GP").empty)
            self.assertTrue(company.get_daily_history("GP").empty)
        self.assertEqual(asked.call_count, 1)


if __name__ == "__main__":
    unittest.main()
