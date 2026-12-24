"""
views/dashboard.py
------------------
My Dashboard — the multi-stock command centre.

A professional searchable multi-select (every DSE stock, shown as
"[index]. [code]") drives a responsive grid of live glassmorphic cards.
Each card auto-updates, opens the full analytics view, or can be removed
(with a confirmation prompt).
"""

from __future__ import annotations

import streamlit as st

from components.cards import card_display_name, render_cards
from runtime import (confirm_action, flash, get_monitor, get_user, hero,
                     open_stock, pill, prices_from, request_confirm,
                     status_pills, stock_picker)

monitor = get_monitor()
user = get_user()

hero("My Dashboard",
     "Your selected stocks · live cards · one-click deep-dive analytics")

idx_map = {q.code: q.index for q in monitor.all_quotes()}
all_codes = sorted(idx_map, key=lambda c: idx_map[c])

stock_picker(
    "Select stocks to monitor", all_codes, key="dash_select",
    format_func=lambda c: f"{idx_map.get(c, '?')}. {c}",
    placeholder="Search by trading code or index number…",
    help="Type to search 396+ stocks by code or index. Add as many as you "
         "like — each becomes a live card below.",
)
selected = user.selected

top = st.columns([3, 1, 1])
with top[1]:
    if st.button("🗑 Clear all", width="stretch", disabled=not selected):
        request_confirm("_clear_all")
with top[2]:
    if st.button("⚡ Refresh", width="stretch"):
        monitor.refresh_now()
        flash("Prices refreshed", "⚡")
        st.rerun()

n_cards = len(selected) + sum(len(user.copies.get(c, [])) for c in selected)
st.markdown(
    pill(f"{len(selected)} STOCKS · {n_cards} CARDS" if n_cards != len(selected)
         else f"{len(selected)} STOCKS TRACKED", "violet"),
    unsafe_allow_html=True,
)

# A ✕ on a card sets this flag (from inside the live fragment); we open the
# confirmation modal here at the top level.
if pending := st.session_state.get("_pending_remove"):
    confirm_action(
        f"Remove {pending} from your dashboard?",
        "The live card and its duplicate cards are removed. The price "
        "conditions of the first card are kept, in case you add it again.",
        on_confirm=lambda c=pending: user.remove_stock(c),
        clear_key="_pending_remove",
        confirm_label="🗑 Yes, remove",
        success_message=f"{pending} removed", success_icon="🗑",
    )


def _save_band(slot: str, entries: list) -> None:
    """Persist the popover's full set of ticked conditions for one card."""
    user.set_conditions(slot, entries)
    name = card_display_name(slot)
    if not entries:
        flash(f"{name} conditions cleared", "🧹")
        return
    parts = []
    for condition, lo, hi in entries:
        parts.append({
            "above": f"LTP ≥ {lo:g}",
            "below": f"LTP ≤ {hi:g}",
            "range": f"band {min(lo, hi):g}–{max(lo, hi):g}",
            "outside": f"outside {min(lo, hi):g}–{max(lo, hi):g}",
        }.get(condition, f"{lo:g}–{hi:g}"))
    flash(f"{name} tracking {' · '.join(parts)} BDT", "🎯")


def _clear_band(slot: str) -> None:
    user.set_conditions(slot, [])
    flash(f"{card_display_name(slot)} conditions cleared", "🧹")


def _toggle_bell(slot: str, muted: bool) -> None:
    user.set_muted(slot, muted)
    flash(f"{card_display_name(slot)} notifications {'muted' if muted else 'on'}",
          "🔕" if muted else "🔔")


def _duplicate_card(slot: str) -> None:
    """Clone a card into a new independent duplicate of the same stock."""
    new_slot = user.add_copy(slot)
    flash(f"{card_display_name(new_slot)} created — its conditions are "
          "independent of the original card", "➕")


@st.fragment(run_every="12s")
def cards_grid() -> None:
    market_open = monitor.market_status()[0]
    st.markdown(f"{status_pills()}&ensp;{prices_from()}",
                unsafe_allow_html=True)
    # One card per selected stock, plus that stock's duplicate cards right
    # after it — each duplicate is an independent (quote, slot) instance.
    live = [(q, slot) for c in user.selected if (q := monitor.get_quote(c))
            for slot in [c] + [f"{c}#{n}" for n in user.copies.get(c, [])]]
    detail_code, remove_slot = render_cards(
        # New widgets when another tab has changed the cards: these would
        # still hold the old settings.
        live, key_prefix=f"dash{user.generation}",
        show_remove=True, ai_lookup=monitor.ai_result,
        bounds_lookup=lambda slot: user.conditions.get(slot, []),
        on_save_band=_save_band, on_clear_band=_clear_band,
        bell_muted_lookup=lambda slot: slot in user.muted,
        on_toggle_bell=_toggle_bell, on_duplicate=_duplicate_card,
        closed_note="" if market_open else prices_from(time=False),
    )
    if remove_slot:
        if "#" in remove_slot:
            # Duplicates are disposable observation cards — drop instantly.
            user.remove_copy(remove_slot)
            flash(f"{card_display_name(remove_slot)} removed", "🗑")
        else:
            st.session_state["_pending_remove"] = remove_slot
        st.rerun()
    if detail_code:
        open_stock(detail_code)
    st.caption("Cards auto-refresh every 12 seconds · set a **🎯 price "
               "condition** on any card · **＋** duplicates a card so the "
               "same stock can be observed with different parameters")


if selected:
    cards_grid()
else:
    st.info("👆 No stocks selected yet. Use the search box above (or the "
            "**Market Overview**) to add stocks — they'll appear here as "
            "live cards.")
