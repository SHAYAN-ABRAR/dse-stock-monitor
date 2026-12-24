"""
components/detail.py
--------------------
The detailed stock analytics view: basic info, price data, trading
activity, a market-summary panel (day-range + performance gauge +
AI momentum) and the professional Plotly charts, fed by DSE's own daily
history of the last 2 years.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from company import get_daily_history
from components import charts
from market import StockQuote
from runtime import get_user, prices_from, remembered, status_pills
from utils import fmt_compact, fmt_money, fmt_signed

_MONTHS = {"1 month": 1, "6 months": 6, "1 year": 12, "2 years": 24}


def _cells(pairs) -> str:
    body = "".join(
        f'<div class="detail-cell {" ".join(css)}"><div class="k">{k}</div>'
        f'<div class="v">{v}</div></div>'
        for k, v, *css in pairs
    )
    return f'<div class="detail-grid">{body}</div>'


def _with_latest(days: pd.DataFrame, q: StockQuote, monitor) -> pd.DataFrame:
    """The daily history up to the price page, which is always fresher."""
    if not q.ltp or not monitor.prices_from:
        return days
    day = pd.Timestamp(monitor.prices_from.date())
    price = q.ltp if monitor.market_status()[0] else q.close or q.ltp
    latest = pd.DataFrame([{"ts": day, "ltp": price, "volume": q.volume}])
    return pd.concat([days[days["ts"] < day], latest], ignore_index=True)


def _minutes_of_day(monitor, code: str) -> pd.DataFrame:
    """The prices recorded on the day the page shows, while it was open."""
    points = monitor.repo.get_history(code, limit=1000)
    if points.empty or not monitor.prices_from:
        return points.iloc[:0]
    points["ts"] = pd.to_datetime(points["ts"])
    points = points[(points["ts"].dt.date == monitor.prices_from.date())
                    & points["ltp"].notna()]
    # DSE gives the shares traded since the opening.
    return points.assign(volume=points["volume"].diff())


def _history_charts(monitor, q: StockQuote) -> None:
    theme = get_user().theme
    minutes = _minutes_of_day(monitor, q.code)
    options = (["1 day"] if len(minutes) > 1 else []) + list(_MONTHS)
    period = remembered(st.radio, "Period", options, key="period",
                        default="1 year", horizontal=True,
                        label_visibility="collapsed")
    daily = period != "1 day"
    if daily:
        with st.spinner("Getting 2 years of prices from DSE…"):
            history = get_daily_history(q.code)
        if history.empty:
            st.info("DSE's price history doesn't answer at the moment. The "
                    "charts appear here as soon as it does.", icon="📡")
            return
        history = _with_latest(history, q, monitor)
        since = history["ts"].max() - pd.DateOffset(months=_MONTHS[period])
        shown = history[history["ts"] >= since]
    else:
        shown = minutes

    st.markdown('<div class="section-title">📈 Price Trend</div>',
                unsafe_allow_html=True)
    st.plotly_chart(charts.price_trend(shown, theme, daily,
                                       None if daily else q.ycp),
                    width="stretch", key=f"trend_{q.code}")
    g1, g2 = st.columns(2)
    with g1:
        st.markdown('<div class="section-title">🔊 Volume Trend</div>',
                    unsafe_allow_html=True)
        st.plotly_chart(charts.volume_trend(shown, theme, daily),
                        width="stretch", key=f"vol_{q.code}")
    with g2:
        st.markdown('<div class="section-title">⚖️ Price vs Volume</div>',
                    unsafe_allow_html=True)
        st.plotly_chart(charts.price_vs_volume(shown, theme, daily),
                        width="stretch", key=f"pvv_{q.code}")
    st.caption("Closing price and volume of each trading day, from DSE."
               if daily else
               "Recorded while this site was open during trading hours.")


def render_stock_detail(monitor, code: str) -> None:
    """Render the full analytics view for one trading code."""
    q: StockQuote | None = monitor.get_quote(code)
    if q is None:
        st.warning(f"No live data for **{code}** yet. Try **Refresh now** "
                   "in the sidebar.")
        return

    direction = q.direction
    pct = q.change_pct
    pct_str = f"{pct:+.2f}%" if pct is not None else "—"
    arrow = {"up": "▲", "down": "▼", "flat": "◆"}[direction]
    color = f"var(--{direction})"
    theme = get_user().theme

    # ---- Header ----
    st.markdown(
        f"""
        <div class="hero" style="margin-bottom:1rem;">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;">
            <div>
              <h1 style="font-size:1.9rem;">{q.code}
                <span style="font-size:0.9rem;color:var(--text-muted);font-weight:600;-webkit-text-fill-color:var(--text-muted);">#{q.index} · {q.sector}</span>
              </h1>
              <p style="margin-top:6px;">{status_pills()}&ensp;{prices_from()}</p>
            </div>
            <div style="text-align:right;">
              <div style="font-size:2.4rem;font-weight:800;color:var(--text-strong);line-height:1;">
                {fmt_money(q.price)} <span style="font-size:1rem;color:var(--text-muted);">BDT</span></div>
              <div style="font-size:1.05rem;font-weight:700;color:{color};margin-top:4px;">
                {f"{arrow} {fmt_signed(q.change)} · {pct_str}" if q.ltp else "No trades"}</div>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    ai = monitor.ai_result(code)

    # ---- Info / Price / Activity ----
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown('<div class="section-title">🏷️ Basic Information</div>',
                    unsafe_allow_html=True)
        st.markdown(_cells([
            ("Index No.", f"#{q.index}"),
            ("Trading Code", q.code),
            ("Company", q.display_name, "wide"),
            ("Sector", q.sector, "wide"),
        ]), unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="section-title">💵 Price Data</div>',
                    unsafe_allow_html=True)
        st.markdown(_cells([
            ("LTP", fmt_money(q.ltp)),
            ("Day High", fmt_money(q.high)),
            ("Day Low", fmt_money(q.low)),
            ("Prev Close (YCP)", fmt_money(q.ycp)),
            ("Close", fmt_money(q.close)),
            ("Change %", pct_str),
        ]), unsafe_allow_html=True)
    with c3:
        st.markdown('<div class="section-title">📊 Trading Activity</div>',
                    unsafe_allow_html=True)
        st.markdown(_cells([
            ("Volume", fmt_compact(q.volume)),
            ("Value (mn)", fmt_money(q.value_mn)),
            ("Total Trades", fmt_compact(q.trades)),
            ("Change", fmt_signed(q.change)),
        ]), unsafe_allow_html=True)

    # ---- Market summary: day range + gauge + momentum ----
    st.markdown('<div class="section-title">🧭 Market Summary</div>',
                unsafe_allow_html=True)
    s1, s2 = st.columns([1.4, 1])
    with s1:
        st.caption("Day range — where the LTP sits between the day's low and high")
        st.plotly_chart(charts.day_range_bar(q.low, q.high, q.ltp, theme),
                        width="stretch", key=f"range_{code}")
        momentum = "Neutral"
        if ai is not None:
            momentum = ai.note
        badge = "blue"
        if direction == "up":
            badge = "green"
        elif direction == "down":
            badge = "red"
        st.markdown(
            f'<span class="pill pill-{badge}">Momentum · {momentum}</span>',
            unsafe_allow_html=True)
    with s2:
        st.plotly_chart(charts.performance_gauge(pct, theme),
                        width="stretch", key=f"gauge_{code}")

    _history_charts(monitor, q)
