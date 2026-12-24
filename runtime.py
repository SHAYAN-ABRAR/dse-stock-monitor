"""
runtime.py
----------
Shared runtime helpers used by every view: the cached ``MarketMonitor``
singleton, the visitor's own data, the JS live clock, the sidebar control
panel, and small HTML render helpers.

The monitor is created once per Streamlit server process via
``st.cache_resource`` and survives page navigation + reruns, so its
background thread (and in-memory market cache) is shared across all views.
"""

from __future__ import annotations

from dataclasses import replace
from html import escape
from typing import Optional
from uuid import uuid4

import streamlit as st

from components import device
from components.sound import check_and_chime
from config import AppConfig, load_config
from market_monitor import MarketMonitor
from user_data import UserData
from utils import fmt_day, fmt_time, fmt_ts, is_trading_hours, parse_hhmm

# Bump when MarketMonitor / AppConfig gain or lose fields so a live server
# rebuilds the cached singleton instead of serving a stale object.
SCHEMA_VERSION = 8


@st.cache_resource(show_spinner=False)
def _build_monitor(schema_version: int) -> MarketMonitor:
    return MarketMonitor(load_config())


def get_monitor() -> MarketMonitor:
    """Return the process-wide MarketMonitor (self-healing across upgrades)."""
    monitor = _build_monitor(SCHEMA_VERSION)
    # Rebuild if a hot-reload left us holding a monitor from an older code
    # version (missing a cfg field or a newly added method).
    if (not hasattr(monitor.cfg, "refresh_interval_seconds")
            or not hasattr(monitor, "add_user")):
        _build_monitor.clear()
        monitor = _build_monitor(SCHEMA_VERSION)
    return monitor


# ----------------------------------------------------------------------
# The visitor's own data (see user_data.py)
# ----------------------------------------------------------------------
def load_user() -> UserData:
    """Get the visitor's data from their browser. For ui.py, once per run:
    the first run of a visit ends here, the browser's answer starts the next.
    """
    with st.container(key="device"):
        saved, stock = device.read(
            st.session_state.setdefault("_visit", uuid4().hex))
        if saved is None and "_user" not in st.session_state:
            _ask_again()
            st.stop()
    if "_user" not in st.session_state:
        st.session_state["_user"] = UserData(
            saved, refresh_seconds=get_monitor().cfg.refresh_interval_seconds)
        st.session_state["_saving"] = saved != "blocked"
    elif saved:
        get_user().load(saved)
    get_monitor().add_user(get_user())
    if stock:
        open_stock(stock)
    return get_user()


@st.fragment(run_every="2s")
def _ask_again() -> None:
    """The page would stay empty if the browser's answer got lost. It can:
    Streamlit runs only a part of the page if that part's timer goes off while
    a run of the whole page is waiting to start."""
    if st.session_state.pop("_asked", False):
        del st.session_state["_visit"]  # the browser answers each visit once
        st.rerun()
    st.session_state["_asked"] = True


def get_user() -> UserData:
    return st.session_state["_user"]


def open_stock(code: str) -> None:
    """Go to the Stock Details of ``code``."""
    st.session_state["detail_code"] = get_user().last_stock = code
    st.switch_page("views/details.py")


def user_config() -> AppConfig:
    """The settings with the visitor's own Twilio account, never the
    server's: anybody can open this site."""
    own = dict.fromkeys(("twilio_account_sid", "twilio_auth_token",
                         "twilio_whatsapp_number", "recipient_whatsapp_number"),
                        "")
    own.update((k, v) for k, v in get_user().twilio.items() if k in own)
    return replace(get_monitor().cfg, **own)


def remembered(widget, label: str, options: list, key: str,
               default: Optional[str] = None, **kwargs) -> str:
    """A select box or radio that opens with the visitor's last choice."""
    choices = get_user().choices

    def remember() -> None:  # only on a real choice: two open tabs would
        choices[key] = st.session_state[key]  # else overrule each other

    chosen = next((c for c in (choices.get(key), default) if c in options),
                  options[0])
    return widget(label, options, index=options.index(chosen), key=key,
                  on_change=remember, **kwargs)


def interval_input(label: str, key: str, **kwargs) -> None:
    """The number box for the refresh interval, in the sidebar and Settings.
    Changed in one of them, the other is replaced by a new one: assigning to
    a box can get lost, and it would then put the old value back."""
    user = get_user()
    mine = st.session_state.setdefault(f"_{key}", {"no": 0, "shows": None})
    if mine["shows"] != user.refresh_seconds:
        mine.update(no=mine["no"] + 1, shows=user.refresh_seconds)
    box = f"{key}_{mine['no']}"

    def save() -> None:  # before the page is redrawn: both boxes then show it
        user.refresh_seconds = mine["shows"] = st.session_state[box]
        get_monitor().wake()
        flash(f"Refresh interval → {user.refresh_seconds}s", "⏱")

    st.number_input(label, min_value=30, max_value=600, step=15,
                    value=user.refresh_seconds, key=box, on_change=save,
                    **kwargs)


# ----------------------------------------------------------------------
# Small HTML render helpers
# ----------------------------------------------------------------------
def pill(text: str, kind: str) -> str:
    return f'<span class="pill pill-{kind}">{text}</span>'


def status_pills() -> str:
    """LIVE only while new prices can come in."""
    paused = not get_user().running
    if not get_monitor().market_status()[0]:
        market = pill("MARKET CLOSED", "amber")
    else:
        market = pill("MARKET OPEN" if paused else "● LIVE", "green")
    return (pill("● PAUSED", "red") + "&ensp;" if paused else "") + market


def prices_from(time: bool = True) -> str:
    """Which day the prices are from: "Prices from Wed 23 Dec 2026, 3:10 PM"."""
    monitor = get_monitor()
    if when := monitor.prices_from:
        text = f"Prices from {fmt_day(when)}"
        if time:
            text += f", {fmt_time(when)}"
    else:  # the server has only seen DSE's empty page of this morning
        text = "Last closing prices" if monitor.no_trades_yet else ""
    return text.replace(" ", "\N{NO-BREAK SPACE}")  # one line on phones


def kpi_card(label: str, value: str, sub: str = "", accent: str = "") -> str:
    return (
        f'<div class="glass-card {accent}">'
        f'<div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}</div>'
        f'<div class="kpi-sub">{sub}</div></div>'
    )


def hero(title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="hero"><h1>{title}</h1><p>{subtitle}</p></div>',
        unsafe_allow_html=True,
    )


# ----------------------------------------------------------------------
# Top toast — slides down from the top, holds ~1.5s, slides back up.
# Queue a message with flash(); render_flash() (called once per run from
# ui.py) shows it. A counter forces the DOM node to be recreated so the
# CSS animation replays every time, even for an identical message.
# ----------------------------------------------------------------------
def flash(message: str, icon: str = "✅") -> None:
    """Queue a top-toast notification. Multiple queued toasts play one
    after another (so deleting/adding several things shows several toasts)."""
    queue = st.session_state.get("_flash_queue", [])
    queue.append({"msg": message, "icon": icon})
    st.session_state["_flash_queue"] = queue


# Seconds between the start of consecutive toasts (≈ one toast's full life).
_TOAST_STAGGER = 1.9


def render_flash() -> None:
    queue = st.session_state.pop("_flash_queue", None)
    if not queue:
        return
    n0 = st.session_state.get("_flash_n", 0)
    st.session_state["_flash_n"] = n0 + len(queue)
    html = ""
    for i, item in enumerate(queue):
        # A staggered animation-delay makes each toast appear after the
        # previous one finishes — a clean sequential cascade, all rendered
        # in a single pass so none get cut short by a rerun.
        html += (
            f'<div class="top-toast" data-n="{n0 + i + 1}" '
            f'style="animation-delay:{i * _TOAST_STAGGER:.2f}s">'
            f'<span class="tt-ico">{item.get("icon", "")}</span>'
            f'{escape(item.get("msg", ""))}</div>'
        )
    st.markdown(html, unsafe_allow_html=True)


def stock_picker(label: str, options: list, key: str, **kwargs) -> None:
    """The multiselect that edits the dashboard's stocks. Saves each edit
    and queues one toast per change.

    Only the user ever changes its value. One assigned from code can get
    lost on its way to the browser (the next click cuts that run short), and
    the browser would then report the old or an empty value like an edit.
    So when the stocks were changed elsewhere (✕ on a card, Clear all, a
    watchlist), a new widget with a new default takes this one's place.
    """
    user = get_user()
    selected = list(user.selected)
    mine = st.session_state.setdefault(f"_{key}", {"no": 0, "shows": selected})
    if mine["shows"] != selected:
        mine.update(no=mine["no"] + 1, shows=selected)
    listed = [c for c in selected if c in options]
    picked = st.multiselect(label, options, default=listed,
                            key=f"{key}_{mine['no']}", **kwargs)
    if len(listed) > 1 and not picked:  # ⊗ or Esc in the box: ask first,
        mine["no"] += 1                 # and show them all until confirmed
        request_confirm("_clear_all")
    if st.session_state.get("_clear_all"):
        confirm_action(
            "Remove all stocks from your dashboard?",
            "This clears every card (duplicates included). Your watchlists and "
            "alert rules are kept.",
            on_confirm=lambda: [user.remove_stock(c) for c in selected],
            clear_key="_clear_all",
            confirm_label="🗑 Yes, clear all",
            success_message="Dashboard cleared", success_icon="🗑",
        )
    changes = ([(c, "added", "➕") for c in picked if c not in listed]
               + [(c, "removed", "🗑") for c in listed if c not in picked])
    if not changes:
        return
    user.select(picked + [c for c in selected if c not in options])
    mine["shows"] = list(user.selected)
    # Toasts cascade; capped so a huge bulk edit can't spawn dozens.
    for code, verb, icon in changes[:6]:
        flash(f"{code} {verb}", icon)
    if len(changes) > 6:
        flash(f"+{len(changes) - 6} more changes", "ℹ️")


# ----------------------------------------------------------------------
# Reusable confirmation modal (SweetAlert-style) for destructive actions
# ----------------------------------------------------------------------
def request_confirm(flag_key: str, value=True) -> None:
    """Flag a destructive action for confirmation, then rerun so the modal
    opens at the top level. The modal must be opened from a persistent flag
    (not directly on the button press) so its own buttons are processed on
    the rerun that handles the click."""
    st.session_state[flag_key] = value
    st.rerun()


# Not dismissible (✕, Esc): that would leave the flag set, and the dialog
# would come back on the next page.
@st.dialog("⚠️ Please confirm", dismissible=False)
def confirm_action(message: str, detail: str = "", on_confirm=None,
                   clear_key: Optional[str] = None,
                   confirm_label: str = "✅ Yes, proceed",
                   success_message: str = "", success_icon: str = "🗑") -> None:
    """Open a modal asking the user to confirm before a destructive action.

    ``on_confirm`` runs only if the user clicks the confirm button.
    ``clear_key`` (if given) is popped from session_state on close so a
    flag-driven opener does not re-trigger the dialog. ``success_message``
    (if given) is flashed as a top toast after a confirmed action.
    """
    st.markdown(f"#### {message}")
    if detail:
        st.caption(detail)
    yes, no = st.columns(2)
    if yes.button(confirm_label, type="primary", width="stretch",
                  key="_confirm_yes"):
        try:
            if on_confirm is not None:
                on_confirm()
        finally:
            if clear_key:
                st.session_state.pop(clear_key, None)
        if success_message:
            flash(success_message, success_icon)
        st.rerun()
    if no.button("✖ Cancel", width="stretch", key="_confirm_no"):
        if clear_key:
            st.session_state.pop(clear_key, None)
        st.rerun()


# ----------------------------------------------------------------------
# Live clock (ticks client-side every second; counts down to open/close)
# ----------------------------------------------------------------------
# Per-theme colours for the clock iframe (it has its own document, so the
# page's CSS variables don't reach it — we substitute colours directly).
_CLOCK_COLORS = {
    "dark": dict(bg="rgba(255,255,255,0.05)", border="rgba(255,255,255,0.11)",
                 text="#ffffff", sub="#9fb3d9", count="#8ea4cc"),
    "light": dict(bg="rgba(255,255,255,0.75)", border="rgba(20,40,80,0.13)",
                  text="#0b1526", sub="#566b8c", count="#6a7da0"),
}

_CLOCK_HTML = """
<style>
  body { margin:0; }
  #now { display:flex; align-items:center; justify-content:center; gap:14px; }
  @media (max-width: 560px) { #now { flex-direction:column; gap:1px; } }
</style>
<div style="display:flex;flex-direction:column;align-items:center;gap:3px;
    font-family:'Inter','Segoe UI',system-ui,sans-serif;
    background:__CLOCKBG__;border:1px solid __CLOCKBORDER__;
    border-radius:16px;padding:10px 18px;backdrop-filter:blur(14px);">
  <div id="now">
    <span id="liveclock" style="font-size:1.8rem;font-weight:800;letter-spacing:0.07em;
        color:__CLOCKTEXT__;font-variant-numeric:tabular-nums;">--:--:--</span>
    <span id="livedate" style="font-size:0.82rem;color:__CLOCKSUB__;"></span>
  </div>
  <span id="countdown" style="font-size:0.76rem;color:__CLOCKCOUNT__;letter-spacing:0.04em;
        font-variant-numeric:tabular-nums;"></span>
</div>
<script>
  const TZ = "__TZ__";
  const TRADING_DAYS = [__DAYS__];
  const START_MIN = __START_MIN__, END_MIN = __END_MIN__;
  const HOLIDAY = __HOLIDAY__;
  function dhakaNow(){ return new Date(new Date().toLocaleString("en-US",{timeZone:TZ})); }
  function fmtDur(ms){ let s=Math.max(0,Math.floor(ms/1000));
    const d=Math.floor(s/86400);s-=d*86400;const h=Math.floor(s/3600);s-=h*3600;
    const m=Math.floor(s/60);s-=m*60;
    const core=[h,m,s].map(x=>String(x).padStart(2,"0")).join(":");
    return d>0?d+"d "+core:core; }
  function countdownText(){
    const now=dhakaNow();const mins=now.getHours()*60+now.getMinutes();
    if(TRADING_DAYS.includes(now.getDay())&&mins>=START_MIN&&mins<END_MIN&&!HOLIDAY){
      const end=new Date(now);end.setHours(Math.floor(END_MIN/60),END_MIN%60,0,0);
      return "\\uD83D\\uDFE2 Market closes in "+fmtDur(end-now);
    }
    for(let d=0;d<8;d++){const c=new Date(now);c.setDate(now.getDate()+d);
      c.setHours(Math.floor(START_MIN/60),START_MIN%60,0,0);
      if(TRADING_DAYS.includes(c.getDay())&&c>now) return "\\u23F3 Market opens in "+fmtDur(c-now);}
    return "";
  }
  function tick(){const now=new Date();
    document.getElementById("liveclock").textContent=
      now.toLocaleTimeString("en-US",{timeZone:TZ,hour12:true,hour:"2-digit",minute:"2-digit",second:"2-digit"});
    document.getElementById("livedate").textContent=
      now.toLocaleDateString("en-US",{timeZone:TZ,weekday:"long",year:"numeric",month:"short",day:"numeric"})+" \\u00B7 Dhaka (BDT)";
    document.getElementById("countdown").textContent=countdownText();
  }
  tick();setInterval(tick,1000);
</script>
"""


def live_clock() -> None:
    cfg = get_monitor().cfg
    start_t = parse_hhmm(cfg.trading_start)
    end_t = parse_hhmm(cfg.trading_end)
    holiday = is_trading_hours(cfg)[0] and not get_monitor().market_status()[0]
    colors = _CLOCK_COLORS[get_user().theme]
    st.iframe(
        _CLOCK_HTML
        .replace("__TZ__", cfg.timezone)
        .replace("__DAYS__", ",".join(str((d + 1) % 7) for d in sorted(cfg.trading_days)))
        .replace("__START_MIN__", str(start_t.hour * 60 + start_t.minute))
        .replace("__END_MIN__", str(end_t.hour * 60 + end_t.minute))
        .replace("__HOLIDAY__", str(holiday).lower())
        .replace("__CLOCKBG__", colors["bg"])
        .replace("__CLOCKBORDER__", colors["border"])
        .replace("__CLOCKTEXT__", colors["text"])
        .replace("__CLOCKSUB__", colors["sub"])
        .replace("__CLOCKCOUNT__", colors["count"]),
        height=100,
    )


# ----------------------------------------------------------------------
# On every page, last and then on its own timer: notify of conditions that
# were just met (chime + tab flash + toast) and keep the visitor's data in
# their browser, hit counters included.
# ----------------------------------------------------------------------
@st.fragment(run_every="8s")
def background() -> None:
    with st.container(key="device_background"):
        check_and_chime(get_monitor(), get_user())
        device.save(get_user())


# ----------------------------------------------------------------------
# The parts of the sidebar that change by themselves
# ----------------------------------------------------------------------
@st.fragment(run_every="15s")
def _sidebar_status() -> None:
    st.markdown(status_pills(), unsafe_allow_html=True)
    st.caption(f"{get_monitor().market_status()[1]}  \n{prices_from()}")


@st.fragment(run_every="15s")
def _sidebar_refreshes() -> None:
    snap = get_monitor().snapshot()
    st.caption(f"Stocks loaded: **{snap['stock_count']}** · "
               f"last refresh {fmt_ts(snap['last_refresh_time'])}")
    if snap["next_refresh_at"] and get_user().running:
        st.caption(f"Next refresh ≈ {snap['next_refresh_at'].strftime('%I:%M:%S %p').lstrip('0')}")


# ----------------------------------------------------------------------
# Shared sidebar control panel (rendered once from ui.py, under the nav)
# ----------------------------------------------------------------------
def render_sidebar(monitor: MarketMonitor) -> None:
    user = get_user()
    with st.sidebar:
        # The separating line above the brand is drawn as a CSS top-border on
        # .sb-brand (light mode only) — no extra element, so no extra gap.
        st.markdown('<div class="sb-brand"><span>📈</span> DSE Terminal</div>',
                    unsafe_allow_html=True)
        st.caption("Dhaka Stock Exchange · live monitoring platform")

        # ---- Appearance: sun / moon sliding toggle switch ----
        cur_theme = user.theme
        nxt_theme = "light" if cur_theme == "dark" else "dark"
        mode_label = "🌙 Dark mode" if cur_theme == "dark" else "☀️ Light mode"
        lab_col, sw_col = st.columns([1.5, 1])
        lab_col.markdown(f'<div class="theme-label">{mode_label}</div>',
                         unsafe_allow_html=True)
        with sw_col:
            # A fully-styled button acting as a switch; the knob side + icons
            # are driven by CSS keyed on the theme in the button's key.
            if st.button("Toggle theme", key=f"theme_toggle_{cur_theme}",
                         help=f"Switch to {nxt_theme} mode"):
                user.theme = nxt_theme
                st.rerun()

        st.divider()

        # ---- Live monitoring controls ----
        running = user.running
        st.markdown("**Live monitoring**")
        c1, c2 = st.columns(2)
        if c1.button("▶ Start", type="primary" if not running else "secondary",
                     disabled=running, width="stretch", key="sb_start"):
            user.running = True
            monitor.wake()
            flash("Monitoring started", "🟢")
            st.rerun()
        if c2.button("⏸ Stop", type="primary" if running else "secondary",
                     disabled=not running, width="stretch", key="sb_stop"):
            user.running = False
            flash("Monitoring stopped", "🔴")
            st.rerun()

        _sidebar_status()

        st.divider()
        # ---- Refresh cadence ----
        st.markdown("**Data refresh**")
        interval_input("Every (seconds)", key="sb_interval",
                       help="How often the whole market is re-scraped while "
                            "open. Minimum 30s to stay gentle on dsebd.org.")

        if st.button("⚡ Refresh now", width="stretch", key="btn_refresh"):
            with st.spinner("Scraping the whole market…"):
                fresh = monitor.refresh_now()
            if fresh["last_refresh_success"]:
                flash(f"Updated {fresh['stock_count']} stocks", "⚡")
            else:
                flash(f"Refresh failed: {fresh['last_error']}", "❌")
            st.rerun()

        _sidebar_refreshes()

        st.divider()
        # ---- Twilio quick status ----
        if user_config().twilio_configured:
            st.success("WhatsApp alerts armed", icon="✅")
        else:
            st.warning("WhatsApp not configured — open **Settings**", icon="⚠️")
        if not st.session_state["_saving"]:
            st.warning("This browser doesn't let the site save anything: your "
                       "stocks and settings are gone when you close the page. "
                       "Private windows and blocked cookies cause this.",
                       icon="💾")
        st.caption("Data: dsebd.org · Times in Asia/Dhaka")
