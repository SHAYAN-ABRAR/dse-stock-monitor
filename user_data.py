"""
user_data.py
------------
One visitor's own data: their stocks, price conditions with hit counters,
duplicate cards, muted bells, watchlists, downloads and settings.

It is kept in the visitor's browser (components/device.py); the server only
has a copy for each open page. So nobody sees or changes anybody else's, and
it outlives the server, which Vercel stops soon after the last visitor left.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterable, Optional, Set, Tuple

STORAGE_KEY = "dse-terminal"  # its name in the browser's localStorage

_CONDITION = {"condition": ("above", "below", "range", "outside"),
              "low": (int, float, None), "high": (int, float, None),
              "hits": int, "met": bool}

# Everything that is saved: the shape it must have (see _fits) and what a new
# visitor starts with.
_FIELDS: Dict[str, Tuple[Any, Any]] = {
    "theme": (("light", "dark"), "light"),
    "running": (bool, True),                    # Start / Stop
    "refresh_seconds": (range(30, 601), 60),
    "selected": ([str], []),                    # stocks on the dashboard
    "copies": ({str: [int]}, {}),               # {"GP": [2, 3]}: extra cards
    # A card's "slot" is its stock's code, or "GP#2" for a duplicate.
    "conditions": ({str: [_CONDITION]}, {}),    # by slot
    "muted": ([str], []),                       # slots whose bell is off
    "watchlists": ({str: [str]}, {}),
    "last_stock": (str, ""),                    # on the Stock Details page
    "choices": ({str: str}, {}),                # select boxes, by widget key
    "bulk_ticked": ([str], set()),
    "bulk_downloaded": ({str: str}, {}),        # {"GP": "2026-12-24"}
    "twilio": ({str: str}, {}),                 # as named in AppConfig
}


def _fits(value: Any, shape: Any) -> bool:
    """Whether saved data looks as expected: ``[x]`` is a list of x,
    ``{str: x}`` a dict of x, a tuple a choice, a range its numbers."""
    if isinstance(shape, tuple):
        return any(_fits(value, option) for option in shape)
    if isinstance(shape, list):
        return isinstance(value, list) and all(
            _fits(item, shape[0]) for item in value)
    if isinstance(shape, dict):
        if not isinstance(value, dict):
            return False
        if str in shape:
            return all(_fits(item, shape[str]) for item in value.values())
        return value.keys() == shape.keys() and all(
            _fits(value[key], shape[key]) for key in shape)
    if isinstance(shape, range):
        return type(value) is int and value in shape
    return type(value) is shape if isinstance(shape, type) else value == shape


def condition_satisfied(condition: str, ltp: Optional[float],
                        low: Optional[float], high: Optional[float]) -> Optional[bool]:
    """Is the LTP currently satisfying the condition? None when unknown."""
    if ltp is None:
        return None
    if condition == "above":
        return low is not None and ltp >= low
    if condition == "below":
        return high is not None and ltp <= high
    if condition == "outside":
        return (low is not None and high is not None
                and (ltp < low or ltp > high))
    return low is not None and high is not None and low <= ltp <= high


class UserData:
    """The fields above as attributes, and what the pages do with them."""

    def __init__(self, saved: str = "{}", **configured: Any) -> None:
        """``configured``: what to start with instead of the values above."""
        self._configured = configured
        # Goes up when another tab's newer copy replaces this one. It is part
        # of the keys of widgets that would else put their old value back.
        self.generation = 0
        self._take({}, 0)
        self.load(saved)

    def _take(self, data: Dict[str, Any], rev: float) -> None:
        for name, (shape, default) in _FIELDS.items():
            value = data.get(name, self._configured.get(name))
            setattr(self, name,
                    type(default)(value if _fits(value, shape) else default))
        self.rev = rev
        self._last = self._text()

    def _text(self, **extra: Any) -> str:
        return json.dumps(
            {**extra, **{name: getattr(self, name) for name in _FIELDS}},
            default=sorted)  # a set becomes a list

    def load(self, saved: str) -> None:
        """Take over a copy from the browser, if it is newer than this one."""
        self.dump()  # changes made here meanwhile count as newer
        try:
            data = json.loads(saved)
            newer = data["rev"] > self.rev
        except (ValueError, TypeError, KeyError):  # nothing saved, or damaged
            return
        if newer:
            self._take(data, data["rev"])
            self.generation += 1

    def dump(self) -> str:
        """What to save. ``rev`` only grows when something has changed."""
        if self._text() != self._last:
            self._last = self._text()
            self.rev = max(int(time.time() * 1000), self.rev + 1)
        return self._text(rev=self.rev)

    # ---- Dashboard ---------------------------------------------------
    def select(self, codes: Iterable[str]) -> None:
        """Make these the dashboard's stocks."""
        self.selected = list(dict.fromkeys(code.upper() for code in codes))

    def remove_stock(self, code: str) -> None:
        """Take a stock off the dashboard, with its duplicate cards. The
        conditions of its first card are kept for when it comes back."""
        for number in self.copies.get(code, []):
            self.remove_copy(f"{code}#{number}")
        self.select(c for c in self.selected if c != code)

    def add_copy(self, slot: str) -> str:
        """Duplicate a card with its conditions; return the new card's slot."""
        code = slot.split("#")[0]
        numbers = self.copies.get(code, [])
        new = max(numbers, default=1) + 1
        self.copies[code] = numbers + [new]
        if slot in self.conditions:
            self.conditions[f"{code}#{new}"] = [
                dict(entry) for entry in self.conditions[slot]]
        return f"{code}#{new}"

    def remove_copy(self, slot: str) -> None:
        """Remove a duplicate card and everything set on it."""
        code, _, number = slot.partition("#")
        numbers = [n for n in self.copies.pop(code, []) if str(n) != number]
        if numbers:
            self.copies[code] = numbers
        self.conditions.pop(slot, None)
        self.set_muted(slot, False)

    def set_muted(self, slot: str, muted: bool) -> None:
        self.muted = [s for s in self.muted if s != slot] + [slot] * muted

    def set_conditions(
        self, slot: str, entries: Iterable[Tuple[str, float, float]],
    ) -> None:
        """Watch exactly these ``(condition, low, high)`` on a card. One that
        was there before keeps its hits."""
        before = {(e["condition"], e["low"], e["high"]): e
                  for e in self.conditions.pop(slot, [])}
        after = []
        for condition, low, high in entries:
            low, high = sorted((round(float(low), 4), round(float(high), 4)))
            key = (condition, None if condition == "below" else low,
                   None if condition == "above" else high)
            after.append(before.get(key) or {
                "condition": key[0], "low": key[1], "high": key[2],
                "hits": 0, "met": False})
        if after:
            self.conditions[slot] = after

    def count_hits(self, prices: Dict[str, Optional[float]]) -> None:
        """Count a hit for each condition that these prices have just met.
        One that stays met isn't counted again. The monitor's thread calls
        this, hence the list(): the page may add a card meanwhile."""
        for slot, entries in list(self.conditions.items()):
            code = slot.split("#")[0]
            if code not in self.selected or prices.get(code) is None:
                continue
            for entry in entries:
                met = condition_satisfied(entry["condition"], prices[code],
                                          entry["low"], entry["high"])
                entry["hits"] += met and not entry["met"]
                entry["met"] = met

    def tracked_codes(self) -> Set[str]:
        """The stocks whose prices are recorded for this visitor."""
        return set(self.selected).union(*list(self.watchlists.values()))
