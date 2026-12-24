"""
components/device.py
--------------------
The page's link to the visitor's browser.

What they select is kept there (localStorage), so it is back at their next
visit, whatever happened to the server, and nobody else gets to see it. Also
reports clicks on stock links: following such a link the normal way would
load the whole site again and end a running bulk download.
"""

from __future__ import annotations

from html import escape
from typing import Optional, Tuple
from urllib.parse import quote

import streamlit as st

from user_data import STORAGE_KEY, UserData

# Streamlit calls these functions again whenever the page changes, so they
# may only set things up in a way that can be repeated.
_reader = st.components.v2.component("dse_reader", js=f"""
const KEY = "{STORAGE_KEY}";
let answered;
""" + """
export default ({ data, setStateValue, setTriggerValue }) => {
  // As state, not as an event: Streamlit drops an event if a run of the page
  // ends just when it is sent, and the server would wait for this one forever.
  const answer = (saved) => setStateValue("answer", { visit: data.visit, saved });
  window.onstorage = (event) => {      // another tab has saved something
    if (event.key === KEY && event.newValue) answer(event.newValue);
  };
  document.onclick = (event) => {
    const link = event.target.closest(".stock-row")?.querySelector(".stock-link");
    const newTab = event.ctrlKey || event.metaKey || event.shiftKey;
    if (!link || newTab || String(getSelection())) return;
    event.preventDefault();
    setTriggerValue("stock", new URL(link.href).searchParams.get("stock"));
  };
  if (answered === data.visit) return;
  answered = data.visit;
  let saved = "blocked";
  try {
    const found = localStorage.getItem(KEY) ?? "{}";
    localStorage.setItem(KEY, found);  // reading can work where saving doesn't
    saved = found;
  } catch {}
  answer(saved);
};
""")

_writer = st.components.v2.component("dse_writer", js=f"""
const KEY = "{STORAGE_KEY}";
""" + """
const showPage = () => {  // takes the loading screen of app.py away
  const styled = getComputedStyle(document.body).getPropertyValue("--app-bg");
  if (styled) document.getElementById("boot")?.remove();
  else setTimeout(showPage, 50);  // on a slow line styles.py comes a bit later
};
export default ({ data }) => {
  showPage();
  let rev = 0;
  try { rev = Number(JSON.parse(localStorage.getItem(KEY)).rev) || 0; } catch {}
  if (data.rev > rev) try { localStorage.setItem(KEY, data.saved); } catch {}
};
""")


def read(visit: str) -> Tuple[Optional[str], Optional[str]]:
    """(what the browser had saved when it was last asked or told, code of
    the stock link just clicked). The browser answers once per ``visit``, by
    starting another run: None until then, "blocked" where it can't save."""
    news = _reader(key="device_reader", data={"visit": visit},
                   on_answer_change=lambda: None, on_stock_change=lambda: None)
    answer = news.answer or {}
    return (answer["saved"] if answer.get("visit") == visit else None,
            news.stock)


def save(user: UserData) -> None:
    """Keep the visitor's data in their browser. To be called when the page
    is complete: this also takes the loading screen away."""
    saved = user.dump()
    _writer(key="device_writer", data={"rev": user.rev, "saved": saved})


def stock_link(code: str) -> str:
    """A trading code that opens its Stock Details, for use in HTML. A click
    anywhere in the surrounding element of class "stock-row" counts too."""
    return (f'<a class="stock-link" target="_self" '
            f'href="details?stock={quote(code, safe="")}">{escape(code)}</a>')
