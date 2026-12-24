"""
views/bulk_download.py
----------------------
Bulk Report Download — export the full DSE company report (every table
on the company page + the Closing Price / Total Trade / Total Volume
graphs at 2 years) for ANY set of stocks, or the entire market, as one
file in three formats: a machine-parsable flat CSV data table (one
fixed-schema row per data point — loads straight into Excel / pandas /
AI tools), the human-readable CSV report layout, or an Excel workbook.

The per-stock content is identical to the dashboard cards' Download
button (see company.py); this page bundles many stocks into one file.
Layout keeps everything above the fold: one control bar (search ·
select all · clear · the single Download dropdown with the three format
options), the progress / ready banner right under it, then the
scrollable checkbox grid — so the Download button never has to be
scrolled to. Reports are fetched concurrently but gently, by a BulkJob in
its own thread: using the page (or a dropped connection) can't stop it.
Once a file is saved its stocks are unticked and marked ✓, so the next
file holds only new ones. Ticks and ✓ marks are part of the visitor's own
data: they are still there at the next visit.
"""

from __future__ import annotations

import streamlit as st

from company import (BULK_MAX_WORKERS, BulkJob, reports_to_csv_bytes,
                     reports_to_excel_bytes, reports_to_flat_csv_bytes)
from components.search_box import search_box
from runtime import get_monitor, get_user, hero
from utils import now_dhaka

# The three export formats. "flat" is one machine-parsable table (for
# Excel / pandas / AI analysis); "csv" is the human-readable report
# layout; "xlsx" the styled workbook.
FMT_BUILDER = {"flat": reports_to_flat_csv_bytes,
               "csv": reports_to_csv_bytes,
               "xlsx": reports_to_excel_bytes}
FMT_LABEL = {"flat": "CSV data table", "csv": "CSV report", "xlsx": "Excel"}
FMT_EXT = {"flat": "csv", "csv": "csv", "xlsx": "xlsx"}
FMT_STEM = {"flat": "DSE_bulk_data", "csv": "DSE_bulk_report",
            "xlsx": "DSE_bulk_report"}

monitor = get_monitor()
user = get_user()

hero("Bulk Report Download",
     "Every table + 2-year graphs per stock · pick any set, or ☑ Select all "
     "~396, and export as one file — flat CSV data table (analysis-ready), "
     "CSV report, or Excel")

quotes = monitor.all_quotes()
all_codes = [q.code for q in quotes]

# The selection lives in ONE set (not in the checkbox widgets): Streamlit
# drops a widget's state the moment it isn't rendered, and the search box
# hides most checkboxes most of the time.
sel = user.bulk_ticked
sel.intersection_update(all_codes)  # drop codes no longer listed

downloaded = user.bulk_downloaded   # {code: day it was saved to a file}

# The latest export: its BulkJob, format, file stamp and whether it was
# saved. Stays until it's discarded or the next export starts.
job = st.session_state.get("_bulkdl_job")
building = job is not None and not job["run"].finished


def _box_key(code: str) -> str:
    # New boxes also when another tab has changed the ticks.
    return (f"bulkdl_cb_{user.generation}"
            f"_{st.session_state.get('_bulkdl_boxes', 0)}_{code}")


def _read_boxes() -> None:
    """Bring the set up to date with the user's clicks."""
    for code in all_codes:
        key = _box_key(code)
        if key in st.session_state:
            (sel.add if st.session_state[key] else sel.discard)(code)


def _tick(codes, on: bool) -> None:
    """Tick or untick stocks from code, by swapping in new checkboxes.
    Assigning to the ones on the page isn't safe: until the browser has the
    new value, each search or progress update sends back the old one, and
    that looks just like the user undoing it."""
    _read_boxes()
    (sel.update if on else sel.difference_update)(codes)
    st.session_state["_bulkdl_boxes"] = (
        st.session_state.get("_bulkdl_boxes", 0) + 1)


_read_boxes()


def _start_job(codes: list, fmt: str) -> None:
    st.session_state["_bulkdl_job"] = {
        "run": BulkJob(codes, FMT_BUILDER[fmt]), "fmt": fmt, "saved": False,
        "stamp": f"{now_dhaka(monitor.cfg):%Y-%m-%d_%H%M}"}
    # Popovers can't be closed programmatically — remount it closed.
    st.session_state["_bulkdl_nonce"] = nonce + 1
    st.rerun()


def _discard_job() -> None:
    job["run"].cancel()
    st.session_state.pop("_bulkdl_job", None)


def _job_saved() -> None:
    """The file went to the browser — its stocks are done. Failed ones stay
    ticked, so the next Download picks them up again."""
    job["saved"] = True
    _tick(job["run"].fetched, False)
    today = f"{now_dhaka(monitor.cfg):%Y-%m-%d}"
    downloaded.update(dict.fromkeys(job["run"].fetched, today))


def _tick_downloaded() -> None:
    _tick(downloaded, True)
    downloaded.clear()


@st.fragment(run_every=2)
def _progress(run: BulkJob, label: str) -> None:
    if run.finished:
        st.rerun()  # the whole page: swaps in the finished file
    text = (f"Fetched {run.done} / {run.total} — building the {label} file…"
            if run.done == run.total else
            f"Fetching {run.done} / {run.total} company reports"
            + (f" — latest: {run.latest}" if run.latest else "…"))
    st.progress(run.done / run.total, text=text)


# ======================================================================
# Control bar: search · select all · clear · THE Download dropdown.
# Everything actionable sits here, above the grid — no scrolling to find
# the download button.
# ======================================================================
st.markdown('<div class="section-title">📋 Choose stocks & download</div>',
            unsafe_allow_html=True)

nonce = st.session_state.get("_bulkdl_nonce", 0)
top = st.columns([2.4, 1.05, 0.95, 1.6], gap="small",
                 vertical_alignment="center")
with top[0]:
    term = search_box("🔍 Search by trading code, sector or #index…",
                      key="bulkdl_search")

t = term.strip().lower()
shown = ([q for q in quotes
          if t in q.code.lower() or t in q.sector.lower()
          or t == str(q.index)]
         if t else quotes)

# These buttons render BEFORE the download popover and the checkboxes, so
# both show the new ticks on this same run.
fresh = [q.code for q in shown if q.code not in downloaded]
if top[1].button(f"☑ Select {'shown' if t else 'all'} ({len(fresh)})",
                 width="stretch", key="bulkdl_select_all",
                 disabled=not fresh,
                 help="Tick every stock listed in the grid below, except the "
                      "ones you already downloaded (✓)"):
    _tick(fresh, True)
if top[2].button("☐ Clear", width="stretch", key="bulkdl_clear",
                 disabled=not sel, help="Untick everything"):
    _tick(list(sel), False)

selected_codes = [q.code for q in quotes if q.code in sel]  # market order
n_sel = len(selected_codes)
label = ("Downloading…" if building
         else f"Download ({n_sel} of {len(all_codes)})"
         if n_sel else "Download — select stocks first")
with top[3].popover(label, icon=":material/download:", width="stretch",
                    disabled=building or not selected_codes,
                    key=f"bulkdl_pop_{nonce}"):
    st.caption(f"**{n_sel} stocks** — full DSE company page (every table) + "
               "the three 2-year graphs per stock, in one file.")
    if st.button("CSV — data table (for analysis)", icon=":material/dataset:",
                 width="stretch", key="bulkdl_flat",
                 help="One flat table (six fixed columns, one row per data "
                      "point) that loads straight into Excel, pandas or an "
                      "AI tool — the machine-readable choice"):
        _start_job(selected_codes, "flat")
    if st.button("CSV — formatted report", icon=":material/csv:",
                 width="stretch", key="bulkdl_csv",
                 help="Human-readable layout mirroring the DSE company page, "
                      "one block per stock — for reading, not parsing"):
        _start_job(selected_codes, "csv")
    if st.button("Excel workbook", icon=":material/table_view:",
                 width="stretch", key="bulkdl_xlsx",
                 help="Styled workbook: Overview sheet + one sheet per stock"):
        _start_job(selected_codes, "xlsx")

st.caption(f"Tick stocks below (selection survives searching) — or "
           f"**☑ Select all** for the whole market. Each report is fetched "
           f"fresh from dsebd.org (4 pages per stock, {BULK_MAX_WORKERS} at "
           "a time), so all ~396 take a few minutes. You can keep searching "
           "and ticking while it builds — just leave this tab open.")

# ---- The export: progress, then the finished file one click away ------
# Rendered here, right under the control bar, so it's visible on click.
if job:
    run, fmt = job["run"], job["fmt"]
    row = st.columns([3.8, 0.5] if building or run.error else [2.2, 1.6, 0.5],
                     gap="small", vertical_alignment="center")
    if building:
        with row[0]:
            _progress(run, FMT_LABEL[fmt])
    elif run.error:
        row[0].error("**The download failed.** Your stocks are still ticked, "
                     f"so you can try again. Reason: {run.error}", icon="❌")
    else:
        count = len(run.fetched)
        row[0].success(f"**{FMT_LABEL[fmt]} "
                       f"{'downloaded' if job['saved'] else 'ready'}** — "
                       f"{count} stocks · {len(run.data) / 1_000_000:.1f} MB",
                       icon="✅")
        row[1].download_button(
            "💾 Save again" if job["saved"] else f"💾 Save {FMT_LABEL[fmt]}",
            data=run.data,
            file_name=(f"{FMT_STEM[fmt]}_{count}stocks_{job['stamp']}"
                       f".{FMT_EXT[fmt]}"),
            mime=("text/csv" if FMT_EXT[fmt] == "csv"
                  else "application/vnd.openxmlformats-officedocument"
                       ".spreadsheetml.sheet"),
            type="secondary" if job["saved"] else "primary",
            width="stretch", on_click=_job_saved, key="bulkdl_save")
    row[-1].button("✕", width="stretch", key="bulkdl_discard",
                   on_click=_discard_job,
                   help="Stop this download" if building
                        else "Drop the built file to free memory")
    if run.data and run.failures:
        failed = [code for code, _ in run.failures]
        st.warning(
            f"{len(failed)} stock(s) could not be fetched and are marked as "
            "failed in the file. They stay ticked, so you can download them "
            "again: " + ", ".join(failed[:12])
            + (f" +{len(failed) - 12} more" if len(failed) > 12 else ""),
            icon="⚠️")

if downloaded:
    d1, d2 = st.columns([3.8, 1.1], gap="small", vertical_alignment="center")
    d1.caption(f"✓ **{len(downloaded)} stocks already downloaded** — marked ✓ "
               "below and skipped by Select all, so your next file holds only "
               "new ones.")
    d2.button("↺ Tick them again", width="stretch", key="bulkdl_again",
              on_click=_tick_downloaded,
              help="Put the ✓ stocks back in the selection, e.g. to get them "
                   "in another format")

# ======================================================================
# Checkbox grid (scrollable, styled via st-key-bulkdl_grid)
# ======================================================================
with st.container(height=400, border=True, key="bulkdl_grid"):
    if not shown:
        st.info(f"No stock matches “{term.strip()}”.")
    GRID = 4
    for start in range(0, len(shown), GRID):
        cols = st.columns(GRID, gap="small")
        for col, q in zip(cols, shown[start:start + GRID]):
            mark = " ✓" if q.code in downloaded else ""
            col.checkbox(f"{q.index}. **{q.code}**{mark}",
                         value=q.code in sel, key=_box_key(q.code),
                         help=q.sector or "DSE listed security")
