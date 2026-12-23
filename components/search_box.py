"""
components/search_box.py
------------------------
A search box that reports its text while it is being typed.

``st.text_input`` reports only on Enter or when the box loses focus. Faking
that Enter from a script loses letters: Streamlit rewrites its own box after
every report, over whatever was typed meanwhile. This one is a plain <input>
that Streamlit never writes to or disables, so typing is never disturbed.
"""

from __future__ import annotations

import streamlit as st

_box = st.components.v2.component(
    "dse_search_box",
    html='<label><span></span><input type="search" autocomplete="off"></label>',
    css="""
label { display: block; font-size: 14px; color: var(--text); }
span { display: block; line-height: 24px; margin-bottom: 4px; }
span:empty { display: none; }
input {
    box-sizing: border-box; width: 100%; height: 40px; padding: 8px 12px;
    font: inherit; color: var(--input-text); background: var(--input-bg);
    border: 1px solid var(--border-2); border-radius: 11px; outline: none;
}
input:focus { border-color: #7c3aed; box-shadow: 0 0 0 1px #7c3aed; }
input::placeholder { color: var(--text-faint); }
""",
    js="""
export default ({ parentElement, data, setStateValue }) => {
  const box = parentElement.querySelector("input");
  if (!box.oninput) {          // first call only: later ones must not touch the text
    parentElement.querySelector("span").textContent = data.label;
    box.ariaLabel = data.label || data.placeholder;
    box.placeholder = data.placeholder;
    box.value = data.text;
  }
  box.oninput = () => {
    clearTimeout(box.timer);
    box.timer = setTimeout(() => setStateValue("text", box.value), 250);
  };
};
""")


def search_box(placeholder: str, key: str, label: str = "") -> str:
    """Render the box; return its text, updated 1/4 s after each keystroke."""
    # Streamlit forgets a widget's state after any run that didn't get to
    # render it (every sidebar button causes one), so keep a copy.
    kept = f"_{key}_text"
    text = st.session_state.get(kept, "")
    text = _box(key=key, default={"text": text}, on_text_change=lambda: None,
                data={"label": label, "placeholder": placeholder,
                      "text": text}).text
    st.session_state[kept] = text
    return text
