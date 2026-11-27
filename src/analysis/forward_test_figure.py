"""One chart of the forward test: every Group A paper position, from entry to its official close.

Reads only the committed results bundle (docs/data/forward_test_election_2026/positions.csv and
summary.json, written by forward_test_results.py), never a database, and writes
docs/forward_test_positions.png. It shows what the summary numbers hide: how the positions cluster
in time and by topic, and how long each one was held.

    python src/analysis/forward_test_figure.py
"""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from analysis.calibration import THEMES

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUNDLE = PROJECT_ROOT / "docs" / "data" / "forward_test_election_2026"
FIGURE = PROJECT_ROOT / "docs" / "forward_test_positions.png"
CATEGORIES = ["Elections", "Sports", "Other", "Crypto"]  # top to bottom
ELECTION_DAY = pd.Timestamp("2026-11-03", tz="UTC")  # the US general election (docs/forward_test_spec.md)

COLORS = THEMES["light"]
# Won and lost take the first two categorical hues of the project's charts; each also has its own marker
# shape, so the result never depends on colour alone. Unresolved and void positions stay neutral.
RESULTS = {
    "won": {"name": "Won", "symbol": "circle", "color": COLORS["series"]},
    "lost": {"name": "Lost", "symbol": "square", "color": "#eb6834"},
    "open": {"name": "Unresolved at the as-of time", "symbol": "circle-open", "color": COLORS["muted"]},
    "void": {"name": "Void", "symbol": "x-thin-open", "color": COLORS["text_secondary"]},
}


def load_bundle(bundle=BUNDLE):
    """The positions table and the bundle's as-of time."""
    positions = pd.read_csv(bundle / "positions.csv")
    for column in ["recorded_at", "official_close_time"]:
        positions[column] = pd.to_datetime(positions[column], utc=True, format="ISO8601")
    as_of = pd.Timestamp(json.loads((bundle / "summary.json").read_text())["as_of_utc"])
    return positions, as_of


def result_of(position):
    """'won', 'lost', 'open' or 'void' for one position row."""
    if position["status"] == "settled":
        return "won" if position["outcome"] == 1 else "lost"
    return position["status"]


def layout_rows(positions):
    """One row per position: grouped by category (in CATEGORIES order), by entry time within a group."""
    order = {category: i for i, category in enumerate(CATEGORIES)}
    rows = positions.assign(
        result=positions.apply(result_of, axis=1),
        category_rank=positions["category"].map(order).fillna(len(CATEGORIES)),
    ).sort_values(["category_rank", "recorded_at", "market_id"]).reset_index(drop=True)
    rows["y"] = range(len(rows) - 1, -1, -1)  # first row at the top
    return rows


def forward_test_figure(positions, as_of):
    """Each position as a line from its entry to its official close (or to as_of while unresolved)."""
    rows = layout_rows(positions)
    rows["end"] = rows["official_close_time"].where(rows["result"] != "open", as_of)
    fig = go.Figure()

    # Holding periods: solid until the official close, dashed while still unresolved
    for unresolved, dash in [(False, "solid"), (True, "dot")]:
        part = rows[(rows["result"] == "open") == unresolved]
        x, y = [], []
        for _, row in part.iterrows():
            x += [row["recorded_at"], row["end"], None]
            y += [row["y"], row["y"], None]
        fig.add_trace(go.Scatter(x=x, y=y, mode="lines", line=dict(color=COLORS["axis"], width=2, dash=dash),
                                 hoverinfo="skip", showlegend=False))

    fig.add_trace(go.Scatter(  # entry: a short tick
        x=rows["recorded_at"], y=rows["y"], mode="markers", showlegend=False, hoverinfo="skip",
        marker=dict(symbol="line-ns-open", size=10, color=COLORS["text_secondary"], line=dict(width=1.5)),
    ))
    for result, style in RESULTS.items():  # the end of each line: the official result
        part = rows[rows["result"] == result]
        fig.add_trace(go.Scatter(
            x=part["end"], y=part["y"], mode="markers", name=f"{style['name']} ({len(part)})",
            marker=dict(symbol=style["symbol"], size=10, color=style["color"], line=dict(color=style["color"], width=2)),
            customdata=part[["question"]], hovertemplate="%{customdata[0]}<extra></extra>",
        ))

    # Category bands: a label at the middle of each group, a thin rule between groups
    ticks, labels = [], []
    for category, group in rows.groupby("category", sort=False):
        ticks.append(group["y"].mean())
        labels.append(f"{category} ({len(group)})")
        fig.add_hline(y=group["y"].min() - 0.5, line=dict(color=COLORS["grid"], width=1))
    for x, text, side in [(ELECTION_DAY, "US election day", "left"), (as_of, f"as of {as_of:%Y-%m-%d}", "right")]:
        fig.add_vline(x=x, line=dict(color=COLORS["muted"], width=1, dash="dash"))
        fig.add_annotation(x=x, y=len(rows) - 0.3, text=text, showarrow=False, xanchor=side, yanchor="bottom",
                           xshift=4 if side == "left" else -4, font=dict(color=COLORS["text_secondary"], size=12))

    fig.update_xaxes(range=[rows["recorded_at"].min() - pd.Timedelta(days=1), as_of + pd.Timedelta(days=2)],
                     tickformat="%b %d", dtick=7 * 24 * 3600 * 1000, tick0="2026-10-26",
                     gridcolor=COLORS["grid"], showline=True, linecolor=COLORS["axis"],
                     tickfont=dict(color=COLORS["muted"]), title_text="Entry to official close (UTC)",
                     title_font=dict(color=COLORS["text_secondary"]))
    fig.update_yaxes(tickvals=ticks, ticktext=labels, range=[-0.8, len(rows) + 0.8], showgrid=False,
                     zeroline=False, tickfont=dict(color=COLORS["text_secondary"]))
    fig.update_layout(
        width=1200, height=560, margin=dict(l=130, r=30, t=60, b=60),
        paper_bgcolor=COLORS["surface"], plot_bgcolor=COLORS["surface"],
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=COLORS["text"], size=13),
        legend=dict(orientation="h", x=0, y=1.02, xanchor="left", yanchor="bottom", font=dict(size=13)),
    )
    return fig


def main(out=FIGURE):
    positions, as_of = load_bundle()
    forward_test_figure(positions, as_of).write_image(out, scale=2)
    print(f"Wrote {out.relative_to(PROJECT_ROOT)} ({len(positions)} positions, as of {as_of:%Y-%m-%d %H:%M} UTC)")


if __name__ == "__main__":
    main()
