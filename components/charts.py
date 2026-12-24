"""
components/charts.py
--------------------
Professional Plotly charts for the detailed stock analytics view.

All charts have a transparent background so they sit cleanly on the page,
and take the page's theme ("dark" | "light"). Every function returns a
``go.Figure`` ready for ``st.plotly_chart``. The history charts take a
DataFrame with ``ts``, ``ltp`` and ``volume``; ``daily`` tells whether its
points are whole trading days or moments of one day.
"""

from __future__ import annotations

from typing import Optional

import pandas as pd
import plotly.graph_objects as go

_THEMES = {
    "dark": dict(font="#a9b9d8", grid="rgba(255,255,255,0.08)",
                 hover_bg="#0f1830", hover_border="#2a3a5e",
                 hover_text="#e8eefc", strong="#ffffff",
                 track="rgba(255,255,255,0.18)",
                 up="#34d399", down="#f87171", blue="#60a5fa",
                 violet="#c084fc"),
    "light": dict(font="#4a5876", grid="rgba(20,40,80,0.10)",
                  hover_bg="#ffffff", hover_border="#cdd8ec",
                  hover_text="#15233f", strong="#0b1526",
                  track="rgba(20,40,80,0.20)",
                  up="#047857", down="#c81e1e", blue="#2563eb",
                  violet="#7c3aed"),
}


def _tint(color: str, alpha: float) -> str:
    """'#34d399' -> 'rgba(52,211,153,0.1)'"""
    return f"rgba({int(color[1:3], 16)},{int(color[3:5], 16)},{int(color[5:], 16)},{alpha})"


def _layout(fig: go.Figure, theme: str, height: int) -> go.Figure:
    c = _THEMES[theme]
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=28, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=c["font"], family="Inter, sans-serif"),
        hoverlabel=dict(bgcolor=c["hover_bg"], bordercolor=c["hover_border"],
                        font=dict(color=c["hover_text"])),
        showlegend=False,
    )
    # Without the font colours Streamlit puts its own, for a dark page only.
    fig.update_xaxes(gridcolor=c["grid"], zeroline=False, title=None,
                     tickfont_color=c["font"])
    fig.update_yaxes(gridcolor=c["grid"], zeroline=False,
                     tickfont_color=c["font"], title_font_color=c["font"])
    return fig


def _empty(message: str, theme: str) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False,
                       font=dict(color=_THEMES[theme]["font"], size=14))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return _layout(fig, theme, height=130)


def _over_time(fig: go.Figure, theme: str, height: int,
               daily: bool) -> go.Figure:
    """What the history charts have in common: one box with all values of the
    day (or minute) under the pointer."""
    fig.update_layout(hovermode="x unified")
    fig.update_xaxes(
        hoverformat="%a %e %b %Y" if daily else "%I:%M %p",
        tickformat=None if daily else "%I:%M %p")
    return _layout(fig, theme, height)


def _price_line(d: pd.DataFrame, color: str, **kwargs) -> go.Scatter:
    return go.Scatter(x=d["ts"], y=d["ltp"], mode="lines",
                      line=dict(color=color, width=2), name="Price",
                      hovertemplate="%{y:,.2f} BDT", **kwargs)


def _volume_bars(d: pd.DataFrame, color: str, **kwargs) -> go.Bar:
    return go.Bar(x=d["ts"], y=d["volume"], name="Volume",
                  marker=dict(color=color, line_width=0),
                  hovertemplate="%{y:,.0f} shares", **kwargs)


def _price_range(d: pd.DataFrame, *also: Optional[float]) -> list:
    """From just under the lowest price to just over the highest."""
    prices = [*d["ltp"].dropna(), *(p for p in also if p)]
    pad = (max(prices) - min(prices)) * 0.08 or 0.5
    return [min(prices) - pad, max(prices) + pad]


def price_trend(d: pd.DataFrame, theme: str, daily: bool,
                ycp: Optional[float] = None) -> go.Figure:
    """Price line with a faint area fill, green when it ends higher than it
    began, and (within one day) the previous close to compare with."""
    c = _THEMES[theme]
    prices = d["ltp"].dropna()
    begin = ycp or prices.iloc[0]
    color = c["up"] if prices.iloc[-1] >= begin else c["down"]
    fig = go.Figure(_price_line(d, color, fill="tozeroy",
                                fillcolor=_tint(color, 0.10)))
    if ycp:
        fig.add_hline(y=ycp, line_dash="dot", line_color=c["font"],
                      annotation_text="Prev close",
                      annotation_font_color=c["font"])
    fig.update_yaxes(range=_price_range(d, ycp), title="Price (BDT)")
    return _over_time(fig, theme, 340, daily)


def volume_trend(d: pd.DataFrame, theme: str, daily: bool) -> go.Figure:
    """Bar chart of the shares traded."""
    fig = go.Figure(_volume_bars(d, _THEMES[theme]["blue"]))
    fig.update_yaxes(title="Shares traded")
    return _over_time(fig, theme, 320, daily)


def price_vs_volume(d: pd.DataFrame, theme: str, daily: bool) -> go.Figure:
    """Price over volume, on one time axis: each has its own scale, so they
    don't share a panel."""
    c = _THEMES[theme]
    fig = go.Figure([
        _price_line(d, c["violet"]),
        _volume_bars(d, _tint(c["blue"], 0.75), yaxis="y2"),
    ])
    fig.update_layout(
        hoversubplots="axis",
        xaxis=dict(anchor="y2"),
        yaxis=dict(domain=[0.42, 1], title="Price (BDT)",
                   range=_price_range(d)),
        yaxis2=dict(domain=[0, 0.34], title="Shares"),
    )
    return _over_time(fig, theme, 320, daily)


def performance_gauge(change_pct: Optional[float], theme: str) -> go.Figure:
    """Bullish / Neutral / Bearish gauge driven by % change."""
    c = _THEMES[theme]
    value = round(change_pct or 0.0, 2)
    if value > 0.3:
        bar = c["up"]
        label = "BULLISH"
    elif value < -0.3:
        bar = c["down"]
        label = "BEARISH"
    else:
        bar = c["blue"]
        label = "NEUTRAL"
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=value,
        number=dict(suffix="%", font=dict(size=30, color=c["strong"])),
        title=dict(text=label, font=dict(size=15, color=bar)),
        gauge=dict(
            axis=dict(range=[-10, 10], tickcolor=c["font"],
                      tickfont=dict(color=c["font"], size=10)),
            bar=dict(color=bar, thickness=0.28),
            bgcolor="rgba(0,0,0,0)",
            borderwidth=0,
            steps=[
                dict(range=[-10, -1.5], color=_tint(c["down"], 0.18)),
                dict(range=[-1.5, 1.5], color=_tint(c["blue"], 0.14)),
                dict(range=[1.5, 10], color=_tint(c["up"], 0.18)),
            ],
            threshold=dict(line=dict(color=c["strong"], width=3),
                           thickness=0.8, value=value),
        ),
    ))
    fig.update_layout(
        height=240, margin=dict(l=20, r=20, t=40, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=c["font"], family="Inter, sans-serif"),
    )
    return fig


def day_range_bar(low: Optional[float], high: Optional[float],
                  ltp: Optional[float], theme: str) -> go.Figure:
    """Horizontal day-range indicator showing where LTP sits in low–high."""
    if None in (low, high) or high <= low:
        return _empty("Day range unavailable", theme)
    c = _THEMES[theme]
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=[low, high], y=[0, 0], mode="lines",
        line=dict(color=c["track"], width=10),
        hoverinfo="skip",
    ))
    if ltp is not None:
        fig.add_trace(go.Scatter(
            x=[ltp], y=[0], mode="markers+text",
            marker=dict(color=c["violet"], size=18,
                        line=dict(color=c["strong"], width=2)),
            text=[f"{ltp:g}"], textposition="top center",
            textfont=dict(color=c["strong"], size=13), hoverinfo="skip",
        ))
    fig.add_annotation(x=low, y=0, text=f"L {low:g}", showarrow=False,
                       yshift=-22, font=dict(color=c["down"], size=11))
    fig.add_annotation(x=high, y=0, text=f"H {high:g}", showarrow=False,
                       yshift=-22, font=dict(color=c["up"], size=11))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, range=[-1, 1])
    return _layout(fig, theme, 130)
