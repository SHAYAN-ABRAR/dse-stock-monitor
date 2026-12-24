"""
views/details.py
----------------
Stock Details — the deep-dive analytics view.

Renders the full breakdown (basic info, price data, trading activity,
market-summary panel and professional charts) for any chosen stock: the one
clicked on another page (runtime.open_stock), the one in the page's link
(details?stock=GP), or one picked here. Auto-refreshes live.
"""

from __future__ import annotations

import streamlit as st

from components.detail import render_stock_detail
from runtime import flash, get_monitor, get_user

monitor = get_monitor()
user = get_user()

idx_map = {q.code: q.index for q in monitor.all_quotes()}
all_codes = sorted(idx_map, key=lambda c: idx_map[c])

# Start with the first of these that is a listed stock.
default_code = next(c for c in (
    st.session_state.get("detail_code"), st.query_params.get("stock"),
    user.last_stock, *user.selected, *all_codes) if c in idx_map)

c1, c2, c3 = st.columns([3, 1, 1])
code = c1.selectbox(
    "Choose a stock",
    options=all_codes,
    index=all_codes.index(default_code),
    format_func=lambda c: f"{idx_map.get(c, '?')}. {c}",
    key="detail_pick",
)
if code != st.session_state.get("detail_code"):
    st.session_state["detail_code"] = user.last_stock = code

with c2:
    st.write("")
    # Reflect dashboard membership (the selection this button toggles) —
    # NOT the broader tracked set, which also includes watchlists and alert
    # rules and would leave the button stuck on "Tracked".
    on_dashboard = code in user.selected
    if on_dashboard:
        if st.button("★ Tracked", width="stretch",
                     help="On your dashboard — click to remove"):
            user.remove_stock(code)
            flash(f"{code} untracked", "☆")
            st.rerun()
    else:
        if st.button("☆ Track", type="primary", width="stretch",
                     help="Add to your dashboard"):
            user.select(user.selected + [code])
            flash(f"{code} tracked", "★")
            st.rerun()
with c3:
    st.write("")
    if st.button("⚡ Refresh", width="stretch"):
        monitor.refresh_now()
        flash("Prices refreshed", "⚡")
        st.rerun()


@st.fragment(run_every="12s")
def live_detail() -> None:
    render_stock_detail(monitor, code)


live_detail()
