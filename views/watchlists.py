"""
views/watchlists.py
-------------------
Watchlists — save, edit, load, and delete named groups of stocks
("Banking", "High Volume", "Long-Term Investments", …). Loading a
watchlist puts its stocks on the dashboard; every watchlist member is
tracked for history + alerts.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from components.device import stock_link
from runtime import (confirm_action, flash, get_monitor, get_user, hero, pill,
                     request_confirm)
from utils import fmt_money

monitor = get_monitor()
user = get_user()

hero("Watchlists",
     "Curate themed stock groups · load them onto your dashboard in one click")

idx_map = {q.code: q.index for q in monitor.all_quotes()}
all_codes = sorted(idx_map, key=lambda c: idx_map[c])


def _form(name: str = "", codes: list = []) -> None:
    """Name and stocks of a new watchlist, or of the existing one ``name``."""
    # A saved form is replaced by an empty one.
    key = f"wl_{name}_{st.session_state.get('_wl_no', 0)}"
    with st.form(key, border=not name):
        f1, f2 = st.columns([1, 2])
        new_name = f1.text_input("Watchlist name", value=name, max_chars=60,
                                 placeholder="e.g. Banking",
                                 key=f"{key}_name").strip()
        stocks = f2.multiselect(
            "Stocks", options=all_codes, default=codes,
            format_func=lambda c: f"{idx_map.get(c, '?')}. {c}",
            placeholder="Search and add stocks…", key=f"{key}_codes")
        b1, b2 = st.columns([3, 1]) if name else (st.container(), None)
        saved = b1.form_submit_button("💾 Save watchlist", type="primary",
                                      width="stretch")
        if b2 and b2.form_submit_button("✖ Cancel", width="stretch"):
            st.session_state.pop("_wl_edit")
            st.rerun()
    if not saved:
        return
    others = {n.casefold() for n in user.watchlists if n != name}
    if not new_name:
        st.error("Please give the watchlist a name.")
    elif not stocks:
        st.error("Add at least one stock.")
    elif new_name.casefold() in others:
        st.error(f"You already have a watchlist called “{new_name}”. Choose "
                 "another name, or press ✏️ Edit on that one.")
    else:
        user.watchlists.pop(name, None)
        user.watchlists[new_name] = stocks
        st.session_state["_wl_no"] = st.session_state.get("_wl_no", 0) + 1
        st.session_state.pop("_wl_edit", None)
        flash(f"Watchlist '{new_name}' saved", "⭐")
        st.rerun()


def _load(name: str) -> None:
    user.select(c for c in user.watchlists[name] if c in idx_map)
    flash(f"Loaded '{name}' ({len(user.selected)} stocks)", "📥")
    st.switch_page("views/dashboard.py")


# Confirmation modals for a pending deletion or load (opened from a flag so
# their buttons are processed on the rerun that handles the click).
if st.session_state.get("_wl_load") not in user.watchlists:
    st.session_state.pop("_wl_load", None)  # deleted meanwhile, in another tab
if (wl_del := st.session_state.get("_wl_delete")) is not None:
    confirm_action(
        f"Delete the watchlist '{wl_del}'?",
        "This permanently deletes the watchlist. Your current dashboard "
        "selection is not affected.",
        on_confirm=lambda: user.watchlists.pop(wl_del, None),
        clear_key="_wl_delete",
        confirm_label="🗑 Yes, delete",
        success_message=f"Watchlist '{wl_del}' deleted", success_icon="🗑",
    )
elif (wl_load := st.session_state.get("_wl_load")) is not None:
    gone = [c for c in user.selected if c not in user.watchlists[wl_load]]
    confirm_action(
        f"Replace your dashboard with '{wl_load}'?",
        f"These stocks leave your dashboard: {', '.join(gone[:12])}"
        + (f" and {len(gone) - 12} more" if len(gone) > 12 else "")
        + ". To keep them, use ➕ Add instead.",
        on_confirm=lambda: _load(wl_load),
        clear_key="_wl_load",
        confirm_label="📥 Yes, replace",
    )

# ======================================================================
# Create a watchlist
# ======================================================================
st.markdown('<div class="section-title">➕ Create a Watchlist</div>',
            unsafe_allow_html=True)
_form()

# ======================================================================
# Existing watchlists
# ======================================================================
st.markdown('<div class="section-title">⭐ Your Watchlists</div>',
            unsafe_allow_html=True)

if not user.watchlists:
    st.info("No watchlists yet. Create one above — for example a **Banking** "
            "list, a **High Volume** list, or **Long-Term Investments**.")

for wl_name, members in sorted(user.watchlists.items()):
    live_members = [c for c in members if c in idx_map]
    with st.container(border=True):
        if st.session_state.get("_wl_edit") == wl_name:
            _form(wl_name, live_members)
            continue
        head = st.columns([3, 1, 1, 1, 1])
        head[0].markdown(
            f"<div><b>{escape(wl_name)}</b> &nbsp; "
            f"{pill(f'{len(live_members)} stocks', 'blue')}</div>",
            unsafe_allow_html=True)
        if head[1].button("📥 Load", key=f"load_{wl_name}", width="stretch",
                          help="Show only these stocks on your dashboard"):
            if set(user.selected) - set(live_members):
                request_confirm("_wl_load", wl_name)
            _load(wl_name)
        if head[2].button("➕ Add", key=f"add_{wl_name}", width="stretch",
                          help="Add these stocks to your dashboard"):
            user.select(user.selected + live_members)
            flash(f"Added '{wl_name}' ({len(live_members)} stocks)", "➕")
            st.rerun()
        if head[3].button("✏️ Edit", key=f"edit_{wl_name}", width="stretch",
                          help="Change its name or stocks"):
            st.session_state["_wl_edit"] = wl_name
            st.rerun()
        if head[4].button("🗑 Delete", key=f"del_{wl_name}", width="stretch"):
            request_confirm("_wl_delete", wl_name)

        # Member mini-table
        rows = ""
        for c in live_members:
            q = monitor.get_quote(c)
            pct = q.change_pct
            pct_str = f"{pct:+.2f}%" if pct is not None else "—"
            rows += (
                f'<span class="stock-row" style="display:inline-flex;gap:6px;align-items:center;'
                f'background:var(--surface);border:1px solid var(--border);'
                f'border-radius:999px;padding:4px 11px;margin:3px;">'
                f'<b style="color:var(--text-strong);">{stock_link(c)}</b>'
                f'<span style="color:var(--text-muted);">{fmt_money(q.price)}</span>'
                f'<span style="color:var(--{q.direction});font-weight:700;">{pct_str}</span></span>'
            )
        st.markdown(f'<div style="margin-top:6px;">{rows}</div>',
                    unsafe_allow_html=True)
