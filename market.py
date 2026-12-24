"""
market.py
---------
Whole-market scraper for the DSE "Latest Share Price" page.

A single HTTP request to

    https://old.dsebd.org/latest_share_price_scroll_l.php

returns the entire market (~396 instruments) in one HTML table. This
module parses every row into a structured ``StockQuote`` and returns a
``MarketSnapshot``. It never raises to the caller — failures are encoded
in the snapshot so the monitor loop can retry / count errors gracefully.

Table layout (confirmed against the live page):
    # | TRADING CODE | LTP* | HIGH | LOW | CLOSEP* | YCP* | CHANGE
      | TRADE | VALUE (mn) | VOLUME
"""

from __future__ import annotations

import logging
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import certifi
import requests
from bs4 import BeautifulSoup

from config import AppConfig
from sectors import SECTOR_OF
from utils import now_dhaka

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------
# TLS: dsebd.org omits its intermediate CA from the handshake. We ship
# that intermediate and append it to certifi's roots so verification
# stays fully enabled (same approach as the V1 single-stock scraper).
# ----------------------------------------------------------------------
_EXTRA_CA_FILE = (
    Path(__file__).resolve().parent / "certs" / "sectigo-dv-r36-intermediate.pem"
)
_ca_bundle_cache: Optional[str] = None


def _ca_bundle_path() -> str:
    global _ca_bundle_cache
    if _ca_bundle_cache is not None:
        return _ca_bundle_cache
    bundle = certifi.where()
    if _EXTRA_CA_FILE.exists():
        try:
            combined = Path(tempfile.gettempdir()) / "dse_market_ca_bundle.pem"
            combined.write_text(
                Path(bundle).read_text(encoding="utf-8")
                + "\n"
                + _EXTRA_CA_FILE.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            bundle = str(combined)
        except OSError as exc:
            logger.warning("Could not build combined CA bundle (%s); using certifi.", exc)
    _ca_bundle_cache = bundle
    return bundle


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

PRICE_SANITY_MAX = 1_000_000.0


# The heading over the table: "Latest Share Price On Dec 23, 2026 at 3:10 PM"
_AS_OF_RE = re.compile(r"Latest Share Price On (\w+ \d+, \d+ at [\d:]+ [AP]M)")


def _to_float(text: str) -> Optional[float]:
    """'146.70' / '1,234.5' / '--' -> float | None."""
    if text is None:
        return None
    cleaned = text.replace(",", "").replace("+", "").strip()
    if cleaned in ("", "-", "--", "N/A", "n/a"):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _to_int(text: str) -> Optional[int]:
    value = _to_float(text)
    return int(value) if value is not None else None


@dataclass
class StockQuote:
    """One row of the latest-share-price table."""

    index: int                       # row number on the page (1..N)
    code: str                        # trading code, e.g. "OLYMPIC"
    ltp: Optional[float] = None      # last traded price; None: no trade that day
    high: Optional[float] = None
    low: Optional[float] = None
    close: Optional[float] = None    # CLOSEP* (today's closing price)
    ycp: Optional[float] = None      # yesterday's closing price (prev close)
    change: Optional[float] = None   # absolute change vs YCP
    trades: Optional[int] = None     # number of trades
    value_mn: Optional[float] = None  # turnover, millions BDT
    volume: Optional[int] = None     # shares traded
    sector: str = ""
    name: str = ""                   # company name (not on this page)
    captured_at: datetime = field(default_factory=datetime.now)

    @property
    def price(self) -> Optional[float]:
        """What the stock costs: its last trade, else its last close."""
        return self.ltp or self.close or self.ycp

    @property
    def change_pct(self) -> Optional[float]:
        """Percentage change vs yesterday's close."""
        if self.change is not None and self.ycp not in (None, 0):
            return self.change / self.ycp * 100.0
        if (self.ltp is not None and self.ycp not in (None, 0)):
            return (self.ltp - self.ycp) / self.ycp * 100.0
        return None

    @property
    def direction(self) -> str:
        c = self.change
        if c is None:
            return "flat"
        if c > 1e-9:
            return "up"
        if c < -1e-9:
            return "down"
        return "flat"

    @property
    def display_name(self) -> str:
        return self.name or self.code

    def to_row(self) -> Dict[str, object]:
        """Flat dict for DataFrames / DB upserts."""
        return {
            "index": self.index,
            "code": self.code,
            "ltp": self.ltp,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "ycp": self.ycp,
            "change": self.change,
            "change_pct": self.change_pct,
            "trades": self.trades,
            "value_mn": self.value_mn,
            "volume": self.volume,
            "sector": self.sector,
        }


@dataclass
class MarketSnapshot:
    """Outcome of one whole-market scrape."""

    success: bool
    quotes: List[StockQuote] = field(default_factory=list)
    error: str = ""
    captured_at: datetime = field(default_factory=datetime.now)
    as_of: Optional[datetime] = None  # when the prices are from, says DSE
    method: str = "table"

    @property
    def count(self) -> int:
        return len(self.quotes)


class MarketScraper:
    """Fetches and parses the whole DSE latest-share-price table."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self._session = requests.Session()
        self._session.headers.update(HEADERS)
        self._session.verify = _ca_bundle_path()

    # ------------------------------------------------------------------
    def fetch_all(self) -> MarketSnapshot:
        """Fetch + parse the full market with retries. Never raises."""
        last_error = "unknown error"
        for attempt in range(1, self.cfg.max_retries_per_scrape + 1):
            html, err = self._get_html()
            if html:
                snap = self._parse(html)
                if snap.success and snap.count > 0:
                    return snap
                last_error = snap.error or "no rows parsed"
            else:
                last_error = err
            logger.warning(
                "Market scrape attempt %d/%d failed: %s",
                attempt, self.cfg.max_retries_per_scrape, last_error,
            )
            time.sleep(min(2 * attempt, 8))
        return MarketSnapshot(success=False, error=last_error)

    # ------------------------------------------------------------------
    def _get_html(self) -> tuple[Optional[str], str]:
        try:
            resp = self._session.get(
                self.cfg.scrape_url, timeout=self.cfg.request_timeout_seconds
            )
            resp.raise_for_status()
            if len(resp.text) < 2000:
                return None, "Response suspiciously small (possible block page)"
            return resp.text, ""
        except requests.exceptions.Timeout:
            return None, "HTTP timeout"
        except requests.exceptions.ConnectionError as exc:
            return None, f"Connection error: {exc}"
        except requests.exceptions.RequestException as exc:
            return None, f"HTTP error: {exc}"

    # ------------------------------------------------------------------
    def _parse(self, html: str) -> MarketSnapshot:
        try:
            soup = BeautifulSoup(html, "lxml")
        except Exception:
            soup = BeautifulSoup(html, "html.parser")

        # The data table is the one with the most <tr> rows whose header
        # contains "TRADING CODE". Be tolerant of layout changes.
        best_rows: List = []
        for table in soup.find_all("table"):
            rows = table.find_all("tr")
            if len(rows) < 10:
                continue
            header_text = " ".join(
                c.get_text(strip=True).upper()
                for c in rows[0].find_all(["td", "th"])
            )
            if "TRADING CODE" in header_text and "LTP" in header_text:
                if len(rows) > len(best_rows):
                    best_rows = rows

        if not best_rows:
            # Fallback: simply pick the largest table.
            tables = soup.find_all("table")
            if not tables:
                return MarketSnapshot(success=False, error="No tables found in page")
            best_rows = max(tables, key=lambda t: len(t.find_all("tr"))).find_all("tr")

        quotes: List[StockQuote] = []
        # Asia/Dhaka wall-clock so the card "Updated …" stamp matches the
        # live clock and the sidebar "last refresh" (which also use now_dhaka),
        # even when the app runs on a non-Dhaka host (e.g. a UTC cloud server).
        now = now_dhaka(self.cfg)
        seen: set[str] = set()
        for row in best_rows:
            cells = [c.get_text(strip=True) for c in row.find_all("td")]
            if len(cells) < 11:
                continue
            code = cells[1].strip().upper()
            # Skip header / non-data rows.
            if not code or code in ("TRADING CODE", "") or code in seen:
                continue
            if not re.match(r"^[A-Z0-9]", code):
                continue
            idx = _to_int(cells[0]) or (len(quotes) + 1)
            # DSE prints 0 for the prices of a stock nobody traded that day.
            ltp = _to_float(cells[2]) or None
            if ltp is not None and ltp > PRICE_SANITY_MAX:
                continue
            quote = StockQuote(
                index=idx,
                code=code,
                ltp=ltp,
                high=_to_float(cells[3]) or None,
                low=_to_float(cells[4]) or None,
                close=_to_float(cells[5]) or None,
                ycp=_to_float(cells[6]),
                change=_to_float(cells[7]),
                trades=_to_int(cells[8]),
                value_mn=_to_float(cells[9]),
                volume=_to_int(cells[10]),
                sector=SECTOR_OF.get(code, "Other"),
                captured_at=now,
            )
            quotes.append(quote)
            seen.add(code)

        if not quotes:
            return MarketSnapshot(
                success=False, error="Parsed table but found 0 valid stock rows"
            )
        logger.info("Market scrape OK: %d stocks", len(quotes))
        as_of = _AS_OF_RE.search(html)
        try:
            as_of = as_of and datetime.strptime(
                as_of[1], "%b %d, %Y at %I:%M %p").replace(tzinfo=now.tzinfo)
        except ValueError:  # written in another way than today
            as_of = None
        return MarketSnapshot(success=True, quotes=quotes, captured_at=now,
                              as_of=as_of)
