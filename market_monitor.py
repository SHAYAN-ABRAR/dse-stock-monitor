"""
market_monitor.py
-----------------
Background monitoring engine for the whole DSE market.

A single daemon thread keeps an in-memory cache of every stock fresh by
scraping the latest-share-price page on a cadence. While the market is
open it additionally

    * counts the hits of every open page's price conditions,
    * appends TRACKED stocks (somebody's dashboard or watchlist, or an
      enabled alert rule) to ``price_history`` for today's chart,
    * runs the lightweight AI anomaly analyzer on them, and
    * evaluates the alert rules and fires WhatsApp notifications.

What a visitor selects is not kept here but in their browser: see
user_data.py.

The engine is created once per Streamlit server process (cached via
``st.cache_resource`` in runtime.py) and survives page reruns. All shared
state is guarded by locks and exposed through ``snapshot()`` for the UI.
"""

from __future__ import annotations

import logging
import threading
import weakref
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from ai_analyzer import AnalysisResult, PriceAnalyzer
from config import AppConfig
from market import MarketScraper, StockQuote
from market_db import MarketRepository
from notifier import WhatsAppNotifier
from user_data import UserData
from utils import DHAKA_FMT, is_trading_hours, now_dhaka, parse_hhmm

logger = logging.getLogger(__name__)

# How long after the opening DSE's page may still show the previous day.
OPENING_GRACE = timedelta(minutes=15)


# ----------------------------------------------------------------------
# Alert-rule helpers
# ----------------------------------------------------------------------
def rule_condition_text(rule: Dict[str, Any]) -> str:
    """Human-readable description of an alert rule."""
    c = rule.get("condition")
    lo, hi = rule.get("min_price"), rule.get("max_price")
    if c == "above":
        return f"LTP ≥ {lo:g}" if lo is not None else "LTP above threshold"
    if c == "below":
        return f"LTP ≤ {hi:g}" if hi is not None else "LTP below threshold"
    if c == "range":
        return f"LTP enters {lo:g}–{hi:g}" if lo is not None and hi is not None else "LTP in range"
    if c == "outside":
        return f"LTP exits {lo:g}–{hi:g}" if lo is not None and hi is not None else "LTP outside range"
    return str(c)


def rule_matches(rule: Dict[str, Any], ltp: Optional[float]) -> bool:
    """True when the current LTP satisfies the rule's condition."""
    if ltp is None:
        return False
    c = rule.get("condition")
    lo, hi = rule.get("min_price"), rule.get("max_price")
    if c == "above":
        return lo is not None and ltp >= lo
    if c == "below":
        return hi is not None and ltp <= hi
    if c == "range":
        return lo is not None and hi is not None and lo <= ltp <= hi
    if c == "outside":
        return lo is not None and hi is not None and (ltp < lo or ltp > hi)
    return False


@dataclass
class MarketState:
    """Mutable shared state between the monitor thread and the UI."""

    last_refresh_time: Optional[datetime] = None
    last_refresh_success: Optional[bool] = None
    last_error: str = ""
    consecutive_errors: int = 0
    stock_count: int = 0
    next_refresh_at: Optional[datetime] = None


class MarketMonitor:
    """Owns the background thread, scraper, repository, notifier, analyzers."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.scraper = MarketScraper(cfg)
        self.repo = MarketRepository(cfg)
        self.notifier = WhatsAppNotifier(cfg)

        self._market: Dict[str, StockQuote] = {}
        self._market_lock = threading.Lock()
        self._analyzers: Dict[str, PriceAnalyzer] = {}
        self._ai_results: Dict[str, AnalysisResult] = {}

        self.prices_from: Optional[datetime] = None  # as DSE's page says
        self.no_trades_yet = False  # that page has a new day, but no prices

        # The data of everybody who has the site open; that of a closed page
        # drops out by itself.
        self._users: weakref.WeakSet[UserData] = weakref.WeakSet()

        self._state = MarketState()
        self._lock = threading.Lock()
        self._refresh_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_prune: Optional[datetime] = None

        self._ensure_thread()

    # ==================================================================
    # Market cache access (UI thread)
    # ==================================================================
    def all_quotes(self) -> List[StockQuote]:
        with self._market_lock:
            return sorted(self._market.values(), key=lambda q: q.index)

    def get_quote(self, code: str) -> Optional[StockQuote]:
        with self._market_lock:
            return self._market.get(code.upper())

    def market_ready(self) -> bool:
        with self._market_lock:
            return len(self._market) > 0

    def search(self, query: str, limit: int = 50) -> List[StockQuote]:
        """Filter the market by code / index / sector."""
        q = query.strip().lower()
        quotes = self.all_quotes()
        if not q:
            return quotes[:limit]
        out = [
            s for s in quotes
            if q in s.code.lower()
            or q == str(s.index)
            or q in s.sector.lower()
        ]
        return out[:limit]

    def ai_result(self, code: str) -> Optional[AnalysisResult]:
        with self._market_lock:
            return self._ai_results.get(code.upper())

    def ensure_loaded(self) -> None:
        """Block until the first load, usually under way already, is done.
        If it failed, the thread goes on trying, without anybody waiting."""
        with self._refresh_lock:
            if self._state.last_refresh_time is None:
                self._refresh()

    def market_status(self) -> Tuple[bool, str]:
        """(open?, why): by the clock, and by DSE's page, which goes on
        showing the last trading day on a public holiday."""
        open_now, reason = is_trading_hours(self.cfg)
        now = now_dhaka(self.cfg)
        opened = datetime.combine(now, parse_hhmm(self.cfg.trading_start),
                                  now.tzinfo)
        if open_now and now - opened > OPENING_GRACE and (
                self.no_trades_yet or (self.prices_from and
                                       self.prices_from.date() < now.date())):
            return False, "No new prices on DSE today (public holiday?)"
        return open_now, reason

    # ==================================================================
    # Control API
    # ==================================================================
    def add_user(self, user: UserData) -> None:
        """Record this visitor's stocks and count their hits from now on."""
        with self._lock:
            self._users.add(user)

    def wake(self) -> None:
        """Refresh now instead of at the end of the current pause."""
        self._wake_event.set()

    def refresh_now(self) -> Dict[str, Any]:
        """Force an immediate full-market refresh; return a fresh snapshot."""
        logger.info("Manual market refresh triggered")
        self._refresh()
        return self.snapshot()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            s = self._state
            return {
                "last_refresh_time": s.last_refresh_time,
                "last_refresh_success": s.last_refresh_success,
                "last_error": s.last_error,
                "consecutive_errors": s.consecutive_errors,
                "stock_count": s.stock_count,
                "next_refresh_at": s.next_refresh_at,
            }

    # ==================================================================
    # Background loop
    # ==================================================================
    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop, name="dse-market-monitor", daemon=True
            )
            self._thread.start()

    def _run_loop(self) -> None:
        logger.info("Market monitor thread started")
        while not self._stop_event.is_set():
            try:
                self._refresh()
            except Exception as exc:  # absolute safety net
                logger.exception("Refresh cycle error: %s", exc)

            # As often as the most impatient visitor wants while the market
            # is live, slower when it is closed (prices are static then).
            with self._lock:
                sleep_s = min((u.refresh_seconds for u in self._users),
                              default=self.cfg.refresh_interval_seconds)
                loaded = self._state.last_refresh_success
            if loaded and not self.market_status()[0]:
                sleep_s = max(sleep_s, 300)
            self._sleep_interruptibly(sleep_s)
        logger.info("Market monitor thread exiting")

    def _sleep_interruptibly(self, seconds: float) -> None:
        with self._lock:
            self._state.next_refresh_at = (
                now_dhaka(self.cfg) + timedelta(seconds=seconds)
            )
        self._wake_event.wait(timeout=seconds)
        self._wake_event.clear()

    # ------------------------------------------------------------------
    def _refresh(self) -> None:
        """Scrape the whole market and update the caches. With new prices of
        an open market: also count hits, record history, evaluate alerts."""
        with self._refresh_lock:
            snap = self.scraper.fetch_all()
            ts = now_dhaka(self.cfg)

            if not snap.success or snap.count == 0:
                with self._lock:
                    self._state.last_refresh_time = ts
                    self._state.last_refresh_success = False
                    self._state.last_error = snap.error
                    self._state.consecutive_errors += 1
                logger.warning("Market refresh failed: %s", snap.error)
                return

            with self._market_lock:
                self._market = {q.code: q for q in snap.quotes}
            # From about 9:30 until the first trades, DSE's page has the new
            # date but no prices: these are still the last closing prices.
            self.no_trades_yet = not any(q.ltp for q in snap.quotes)
            if not self.no_trades_yet:
                self.prices_from = snap.as_of
            with self._lock:
                self._state.last_refresh_time = ts
                self._state.last_refresh_success = True
                self._state.last_error = ""
                self._state.consecutive_errors = 0
                self._state.stock_count = snap.count

            # Persist the latest snapshot of the whole market (cheap upsert).
            self.repo.upsert_snapshot(snap.quotes)

            if (not self.market_status()[0]
                    or (snap.as_of and snap.as_of.date() < ts.date())):
                return
            with self._lock:
                visitors = list(self._users)
            watching = [user for user in visitors if user.running]
            if visitors and not watching:
                return  # everybody pressed Stop

            prices = {q.code: q.ltp for q in snap.quotes}
            tracked = {str(rule["code"]).upper()
                       for rule in self.repo.get_rules(enabled_only=True)}
            for user in watching:
                user.count_hits(prices)
                tracked |= user.tracked_codes()
            if not tracked:
                return
            tracked_quotes = [q for q in snap.quotes if q.code in tracked]

            # 1) History
            self.repo.insert_history(tracked_quotes)

            # 2) AI analysis per tracked stock
            self._run_ai(tracked_quotes)

            # 3) Alert evaluation
            self._evaluate_alerts(tracked_quotes, ts)

            # 4) Occasional housekeeping (once per day)
            if (self._last_prune is None
                    or (ts - self._last_prune).total_seconds() > 86_400):
                self.repo.prune_history(self.cfg.history_retention_days)
                self._last_prune = ts

    # ------------------------------------------------------------------
    def _run_ai(self, quotes: List[StockQuote]) -> None:
        if not self.cfg.ai_enabled:
            return
        for q in quotes:
            if q.ltp is None:
                continue
            analyzer = self._analyzers.get(q.code)
            if analyzer is None:
                analyzer = PriceAnalyzer(self.cfg)
                self._analyzers[q.code] = analyzer
            try:
                result = analyzer.add_and_analyze(q.ltp)
                with self._market_lock:
                    self._ai_results[q.code] = result
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("AI analysis failed for %s: %s", q.code, exc)

    # ------------------------------------------------------------------
    def _evaluate_alerts(self, quotes: List[StockQuote], ts: datetime) -> None:
        rules = self.repo.get_rules(enabled_only=True)
        if not rules:
            return
        quote_by_code = {q.code: q for q in quotes}
        ts_str = ts.strftime(DHAKA_FMT)

        for rule in rules:
            code = str(rule["code"]).upper()
            quote = quote_by_code.get(code)
            if quote is None or quote.ltp is None:
                continue
            if not rule_matches(rule, quote.ltp):
                continue
            if self._in_cooldown(rule, ts):
                continue

            condition = rule_condition_text(rule)
            ai = self.ai_result(code)
            note = ai.note if (ai and ai.is_anomaly) else ""
            result = self.notifier.send_stock_alert(
                code, quote.ltp, condition, ts_str,
                change_pct=quote.change_pct, note=note,
            )
            self.repo.log_alert(
                code, rule["id"], rule["condition"], quote.ltp,
                result.message, result.sent, result.error,
            )
            # Mark fired so the cooldown applies (prevents alert spam even
            # when Twilio is misconfigured and the send fails).
            self.repo.mark_rule_fired(rule["id"], ts)
            if result.sent:
                logger.info("Alert sent for %s (%s)", code, condition)
            else:
                logger.warning("Alert for %s NOT sent: %s", code, result.error)

    @staticmethod
    def _in_cooldown(rule: Dict[str, Any], ts: datetime) -> bool:
        last = rule.get("last_fired_at")
        if not last:
            return False
        try:
            last_dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            return False
        # `ts` is tz-aware; compare on naive wall-clock to match stored format.
        elapsed = (ts.replace(tzinfo=None) - last_dt).total_seconds()
        return elapsed < float(rule.get("cooldown_sec", 600))
