"""
views/settings.py
-----------------
Settings — WhatsApp (Twilio) notification setup, a one-click test
message, in-tab alert tests (chime + tab flash), refresh cadence,
and platform / data status.
"""

from __future__ import annotations

import re

import streamlit as st

from components.sound import flash_tab, play_chime
from notifier import WhatsAppNotifier
from runtime import (flash, get_monitor, get_user, hero, interval_input,
                     user_config)
from utils import (fmt_hhmm_12, is_valid_whatsapp_number,
                   normalize_whatsapp_number, now_dhaka)

monitor = get_monitor()
user = get_user()
cfg = user_config()

hero("Settings",
     "WhatsApp alerts · Twilio credentials · refresh cadence · data status")

# ======================================================================
# WhatsApp (Twilio)
# ======================================================================
st.markdown('<div class="section-title">📱 WhatsApp Notifications (Twilio)</div>',
            unsafe_allow_html=True)

recipient_now = normalize_whatsapp_number(cfg.recipient_whatsapp_number)
sid_now = cfg.twilio_account_sid.strip()
sender_now = normalize_whatsapp_number(cfg.twilio_whatsapp_number)

with st.container(border=True):
    if cfg.twilio_configured:
        st.success("All credentials are saved in this browser. The grey text "
                   "in each box shows the saved value — leave a field empty "
                   "to keep it.", icon="💾")
    else:
        st.info("Enter your Twilio credentials below to arm WhatsApp alerts. "
                "Get them free at console.twilio.com.", icon="🔐")
    st.caption("Alerts are sent **only** as WhatsApp messages (no calls/SMS). "
               "On the Twilio sandbox, the recipient must first send the "
               "`join <code>` message to the sandbox number.")

    with st.form("twilio_form", border=False, enter_to_submit=False):
        sid_ph = (f"Current: {sid_now[:6]}…{sid_now[-4:]}"
                  if cfg.twilio_configured else "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")
        sid_in = st.text_input("Account SID", value="", placeholder=sid_ph,
                               help="Starts with 'AC' followed by 32 characters.")
        token_in = st.text_input(
            "Auth Token", value="", type="password",
            placeholder="Current token saved (hidden)" if cfg.twilio_configured
            else "Paste your Auth Token",
            help="Hidden for security.")
        sender_in = st.text_input(
            "Twilio WhatsApp sender number", value="",
            placeholder=sender_now or "+14155238886",
            help="The number Twilio sends FROM. Sandbox default: +14155238886")
        recipient_in = st.text_input(
            "Send alerts to this WhatsApp number", value="",
            placeholder=recipient_now or "+8801XXXXXXXXX",
            help="The number that RECEIVES alerts, international format "
                 "e.g. +8801712345678.")
        saved = st.form_submit_button("💾 Save credentials", type="primary",
                                      width="stretch")

    if saved:
        sid_clean = sid_in.strip() or sid_now
        token_clean = token_in.strip() or cfg.twilio_auth_token.strip()
        sender_clean = normalize_whatsapp_number(sender_in) or sender_now
        recipient_clean = normalize_whatsapp_number(recipient_in) or recipient_now
        problems = []
        if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid_clean):
            problems.append("Account SID must be 'AC' + 32 characters.")
        if len(token_clean) < 16 or "your_auth_token" in token_clean.lower():
            problems.append("Auth Token looks invalid — paste the real token.")
        if not is_valid_whatsapp_number(sender_clean):
            problems.append("Sender number must be international format, e.g. +14155238886.")
        if not is_valid_whatsapp_number(recipient_clean):
            problems.append("Recipient number must be international format, e.g. +8801712345678.")
        if problems:
            for p in problems:
                st.error(p)
        else:
            user.twilio = {"twilio_account_sid": sid_clean,
                           "twilio_auth_token": token_clean,
                           "twilio_whatsapp_number": sender_clean,
                           "recipient_whatsapp_number": recipient_clean}
            flash("Credentials saved", "💾")
            st.rerun()

    if cfg.twilio_configured:
        st.success(f"WhatsApp armed · alerts go to {recipient_now}", icon="✅")
        if st.button("📨 Send test WhatsApp message"):
            res = WhatsAppNotifier(cfg).send(
                f"✅ Test from DSE Terminal — {now_dhaka(cfg):%Y-%m-%d %I:%M:%S %p}")
            if res.sent:
                st.success(f"Sent! Message SID: {res.sid}")
            else:
                st.error(f"Failed: {res.error}")
    else:
        st.warning("WhatsApp not yet configured — alerts are disabled.", icon="⚠️")

# ======================================================================
# In-tab alert notifications (chime + tab flash)
# ======================================================================
st.markdown('<div class="section-title">🔔 In-Tab Alert Notifications</div>',
            unsafe_allow_html=True)

with st.container(border=True):
    st.caption(
        "Every dashboard card has a **🔔 bell** — while it's armed, a "
        "price-condition hit plays a chime in this tab **and** flashes the "
        "browser tab's title + icon, so you notice it even from another tab "
        "or with your PC muted. Test both signals here any time.")
    t1, t2 = st.columns(2)
    with t1:
        if st.button("🔊 Test alert sound", width="stretch",
                     help="Play the chime that sounds when a tracked stock "
                          "hits its price condition."):
            play_chime(reps=2, vol=0.85)
            st.toast("Test chime played", icon="🔔")
    with t2:
        if st.button("💡 Test tab flash", width="stretch",
                     help="Flashes this browser tab's title and icon for "
                          "~15 seconds — switch to another tab to see how a "
                          "real hit looks from the outside."):
            flash_tab("🔔 TEST — price target hit!", secs=15)
            st.toast("Tab is flashing — switch to another tab to watch it. "
                     "It stops when you come back or click.", icon="💡")
    st.caption("Hear nothing? Click anywhere in the page first — "
               "browsers block audio until you interact.")

# ======================================================================
# Platform settings + status
# ======================================================================
left, right = st.columns(2)

with left:
    st.markdown('<div class="section-title">⏱ Refresh & Market Hours</div>',
                unsafe_allow_html=True)
    with st.container(border=True):
        interval_input("Market refresh interval (seconds)", key="set_interval")
        st.markdown("**Trading hours (Asia/Dhaka)**")
        st.code(
            f"Sun–Thu\n"
            f"Continuous : {fmt_hhmm_12(cfg.trading_start)} – {fmt_hhmm_12(cfg.trading_continuous_end)}\n"
            f"Post-close : {fmt_hhmm_12(cfg.trading_continuous_end)} – {fmt_hhmm_12(cfg.trading_end)}",
            language=None)
        st.caption("AI anomaly detection: "
                   + ("enabled ✅" if cfg.ai_enabled else "disabled"))

with right:
    st.markdown('<div class="section-title">🗄 Data & Storage</div>',
                unsafe_allow_html=True)
    with st.container(border=True):
        stats = monitor.repo.stats()
        snap = monitor.snapshot()
        st.markdown(f"""
        - **Stocks in snapshot:** {stats['stocks']}
        - **History rows stored:** {stats['history_rows']:,}
        - **Alert rules:** {stats['rules']}
        - **Alerts sent:** {stats['alerts_sent']}
        - **Tracked stocks:** {len(user.tracked_codes())}
        - **Last refresh:** {snap['last_refresh_time'].strftime('%I:%M:%S %p') if snap['last_refresh_time'] else '—'}
        """)
        st.caption("Your stocks, price conditions, watchlists, downloads and "
                   "settings are saved in **this browser**, on this device. "
                   "Clearing the browser's data for this site deletes them; "
                   "other browsers and private windows start empty.")
        st.caption(f"SQLite database: `{cfg.market_db_path}`")
        st.caption(f"History retention: {cfg.history_retention_days} days")
        if snap["consecutive_errors"] > 0:
            st.warning(f"Last refresh error: {snap['last_error']}", icon="⚠️")
