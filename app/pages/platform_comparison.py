"""Polymarket and Kalshi: the same calibration measures, computed the same way on both platforms.

Reads only the tables written by src/analysis/platform_comparison.py (docs/data/platform_comparison/), never a
database: the online database holds Polymarket only, and Kalshi is loaded by hand into the local one. Every number
on the page is a value from those tables, formatted with the report's own helpers. Same dark look as the
calibration page.

The page runs from main(), so tests can import the table helpers without drawing the page.
"""
import importlib
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# Same reason as in app/dashboard.py: Streamlit keeps imported modules between runs, so reload ours
for module_name in ["load.postgres", "analysis.calibration", "analysis.bootstrap", "analysis.combined_yes_strategy",
                    "analysis.group_a_deep_dive", "analysis.platform_comparison"]:
    importlib.reload(importlib.import_module(module_name))

from analysis.calibration import THEMES  # noqa: E402
from analysis.platform_comparison import (  # noqa: E402
    GROUPS, MARKERS, PLATFORMS, SERIES, band_rows, calibration_rows, describe_group_cell, gap_rows, pct, signed,
    small_cells_sentence, with_interval,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = Path(os.environ.get("PLATFORM_COMPARISON_DIR", PROJECT_ROOT / "docs" / "data" / "platform_comparison"))
REPORT_URL = "https://github.com/karakusethem09/prediction-markets/blob/main/docs/platform_comparison.md"
THESIS_URL = "https://github.com/karakusethem09/prediction-markets/blob/main/docs/thesis.pdf"
C, COLORS = THEMES["dark"], SERIES["dark"]
GROUP_NAMES = {"all": "All markets", **GROUPS}
FILES = ["sample.csv", "calibration.csv", "calibration_curves.csv", "brier_gap_decomposition.csv",
         "long_shot_band_7d.csv", "one_side_of_each_pair_gaps.csv"]
CELL_MEASURES = ["Markets", "Events", "Brier [95%]", "Near-certain", "Brier on the rest [95%]"]
LINKS = (f"Full method, tables and limitations: [platform comparison report]({REPORT_URL}) · "
         f"[written report (PDF)]({THESIS_URL})")


@st.cache_data
def load_bundle(folder, modified):  # `modified` makes a new bundle replace the cached one
    """The comparison's tables, or None without calibration.csv. Any other missing file reads as an empty table,
    and the page leaves its section out."""
    folder = Path(folder)
    if not (folder / "calibration.csv").exists():
        return None
    tables = {}
    for name in FILES:
        try:
            tables[name] = pd.read_csv(folder / name)
        except (FileNotFoundError, pd.errors.EmptyDataError):
            tables[name] = pd.DataFrame()
    for column in ["first_close", "last_close"]:
        if column in tables["sample.csv"]:
            tables["sample.csv"][column] = pd.to_datetime(tables["sample.csv"][column], utc=True, format="ISO8601")
    return tables


def bundle_modified(folder):
    """The newest change to any of the page's files (0 if there are none)."""
    return max(((folder / name).stat().st_mtime for name in FILES if (folder / name).exists()), default=0)


def horizon_label(days):
    return f"{days} day{'s' if days > 1 else ''}"


def sample_table(sample):
    """The report's sample table, with the snapshot counts per horizon and the closes per year on one line each."""
    s = sample.set_index("platform")
    years = [c for c in sample.columns if c.startswith("closed_") and c.removeprefix("closed_").isdigit()]
    snapshots = [c for c in sample.columns if c.startswith("snapshots_")]
    def count(p, column):
        return f"{int(s.loc[p, column]):,}"
    rows = {
        "Markets": lambda p: count(p, "markets"),
        "Events": lambda p: count(p, "events"),
        "Closed between": lambda p: f"{s.loc[p, 'first_close']:%Y-%m-%d} – {s.loc[p, 'last_close']:%Y-%m-%d}",
        "Median days open": lambda p: f"{s.loc[p, 'median_days_open']:.1f}",
        "Median volume (USD)": lambda p: f"${s.loc[p, 'median_volume_usd'] / 1e6:.2f}M",
        "YES rate": lambda p: pct(s.loc[p, "yes_rate"]),
        "Markets in a two-sided pair": lambda p: count(p, "two_sided_pair_markets"),
        **{f"{name} markets": (lambda p, g=g: count(p, f"markets_{g}")) for g, name in GROUPS.items()},
        f"Snapshots at {' / '.join(c.removeprefix('snapshots_') for c in snapshots)}":
            lambda p: " / ".join(count(p, c) for c in snapshots),
        "Markets with no snapshot": lambda p: count(p, "markets_without_snapshot"),
        f"Closed in {' / '.join(c.removeprefix('closed_') for c in years)}":
            lambda p: " / ".join(count(p, c) for c in years),
    }
    platforms = [p for p in PLATFORMS if p in s.index]
    return pd.DataFrame({"": list(rows), **{PLATFORMS[p]: [show(p) for show in rows.values()] for p in platforms}})


def cell_table(cell):
    """One group and horizon (a row per platform) as the report formats it, the platforms side by side. A Note
    row appears only when the tables mark a platform's cell, e.g. 'too small: 20 events'."""
    if cell.empty:
        return pd.DataFrame()
    order = {p: i for i, p in enumerate(PLATFORMS)}
    shown = calibration_rows(cell.sort_values("platform", key=lambda p: p.map(order))).set_index("Platform")
    measures = CELL_MEASURES + (["Note"] if shown["Note"].ne("").any() else [])
    return shown.reindex(columns=measures).fillna("").T.rename_axis(index="Measure", columns=None).reset_index()


def selected_curves(curves, group, horizon):
    """The two platforms' curves for a group and horizon, and the group they belong to: 'all' when the tables
    have no curves for the group asked for."""
    shown = group if (curves["group"] == group).any() else "all"
    return curves[(curves["group"] == shown) & (curves["horizon_days"] == horizon)], shown


def decomposition_table(gaps, group):
    """The Brier gap (Kalshi − Polymarket) and its parts for one group, with intervals; empty if not in the tables."""
    part = gaps[gaps["group"] == group] if not gaps.empty else gaps
    return gap_rows(part) if not part.empty else pd.DataFrame()


def long_shot_table(long_shot):
    """The 20–30% band per platform and group, as in the report; too-small rows carry a note."""
    return band_rows(long_shot, ("Group", lambda r: GROUP_NAMES.get(r.group, r.group)))


def one_side_table(gaps, one_side, group="single_game"):
    """The Brier gap within a group with both sides of each two-sided pair and with one side (report section 6)."""
    def gap(table, horizon):
        rows = table[(table["group"] == group) & (table["horizon_days"] == horizon)] if not table.empty else table
        return "n/a" if rows.empty else with_interval(*rows.iloc[0][["brier", "brier_low", "brier_high"]], fmt=signed)
    horizons = sorted(one_side.loc[one_side["group"] == group, "horizon_days"])
    return pd.DataFrame([{"Horizon": f"{h}d", "Both sides": gap(gaps, h), "One side of each pair": gap(one_side, h)}
                         for h in horizons])


def layout(fig, height=420, showlegend=True, margin=None, **kwargs):
    """The calibration chart's dark look: recessive grid, muted axes, the page's surface."""
    fig.update_layout(height=height, margin=margin or dict(l=20, r=20, t=40, b=50), paper_bgcolor=C["surface"],
                      plot_bgcolor=C["surface"], showlegend=showlegend,
                      font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=C["text"], size=13),
                      hoverlabel=dict(bgcolor=C["hover_bg"], font_color=C["text"]), **kwargs)
    fig.update_xaxes(gridcolor=C["grid"], linecolor=C["axis"], tickfont=dict(color=C["muted"]),
                     title_font=dict(color=C["text_secondary"]), zeroline=False, automargin=True)
    fig.update_yaxes(gridcolor=C["grid"], linecolor=C["axis"], tickfont=dict(color=C["muted"]),
                     title_font=dict(color=C["text_secondary"]), zeroline=False, automargin=True)
    return fig


def curve_figure(rows):
    """Both platforms' calibration curves on one chart, with their 95% intervals and the diagonal."""
    fig = go.Figure(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", line=dict(color=C["muted"], width=1),
                               hoverinfo="skip", showlegend=False))
    for platform, name in PLATFORMS.items():
        r = rows[rows["platform"] == platform]
        if r.empty:
            continue
        color = COLORS[platform]
        fig.add_trace(go.Scatter(
            x=r["avg_price"], y=r["happened_rate"], mode="lines+markers", name=name,
            line=dict(color=color, width=2),
            marker=dict(size=8, symbol=MARKERS[platform], color=color, line=dict(color=C["surface"], width=2)),
            # Plotly draws a bar as distances from the point; these end exactly at the table's ci_low and ci_high
            error_y=dict(type="data", symmetric=False, color=color, thickness=1, width=0,
                         array=r["ci_high"] - r["happened_rate"], arrayminus=r["happened_rate"] - r["ci_low"]),
            customdata=r[["bin_label", "markets", "ci_low", "ci_high"]],
            hovertemplate=(f"{name} · priced %{{customdata[0]}} (%{{customdata[1]:,}} markets)<br>"
                           "Average price %{x:.1%}<br>YES happened %{y:.1%} "
                           "(95% interval %{customdata[2]:.1%}–%{customdata[3]:.1%})<extra></extra>")))
    # As in the report's chart: the label sits below the diagonal at low prices, where neither platform has points
    fig.add_annotation(x=0.2, y=0.2, ax=0.45, ay=0.07, axref="x", ayref="y", text="Perfect calibration",
                       showarrow=True, arrowhead=0, arrowwidth=1, arrowcolor=C["muted"],
                       font=dict(color=C["text_secondary"], size=12))
    layout(fig, xaxis_title="Market price", yaxis_title="How often YES happened",
           legend=dict(orientation="h", x=0, y=1.02, xanchor="left", yanchor="bottom",
                       font=dict(color=C["text_secondary"])))
    fig.update_xaxes(range=[0, 1], tickformat=".0%", dtick=0.2)
    fig.update_yaxes(range=[0, 1], tickformat=".0%", dtick=0.2)
    return fig


def main():
    st.set_page_config(page_title="Polymarket and Kalshi", layout="wide")
    st.title("Polymarket and Kalshi")
    st.markdown("Calibration of resolved Polymarket and Kalshi markets, measured the same way on both platforms. "
                "The platforms list different questions over different periods, their prices are measured differently "
                "(Kalshi: last trade; Polymarket: its price-history series) and both samples are filtered on final "
                "traded volume, so these are **descriptions of two samples, not a ranking of the exchanges** or a "
                "tradable result.")

    folder = RESULTS_DIR
    bundle = load_bundle(str(folder), bundle_modified(folder))
    if bundle is None:
        st.info("No platform comparison tables available.", icon="ℹ️")
        st.markdown(LINKS)
        st.stop()
    st.caption("Read from the tables in docs/data/platform_comparison/, written by src/analysis/platform_comparison.py "
               "from the local database · 95% intervals from resampling whole events")

    # 1. The two samples
    sample = bundle["sample.csv"]
    if not sample.empty:
        st.subheader("The two samples")
        st.dataframe(sample_table(sample), hide_index=True)
        st.caption("Resolved markets with at least $1M traded (Kalshi: each contract counted as $0.50), open at least "
                   "a day. A two-sided pair is an event whose two markets are the two sides of one game, found from the "
                   "question text only: Kalshi lists each side of a game as its own market.")

    # 2. Calibration curves and the numbers of the selected cell
    calibration = bundle["calibration.csv"]
    st.subheader("Calibration")
    horizons = sorted(int(h) for h in calibration["horizon_days"].unique())
    groups = [g for g in GROUP_NAMES if g in set(calibration["group"])]
    horizon_col, group_col = st.columns(2)
    picked = horizon_col.segmented_control("Time before close", horizons, default=horizons[0],
                                           format_func=horizon_label, key="horizon")
    horizon = horizons[0] if picked is None else picked  # clicking the selected button again un-selects it
    picked = group_col.segmented_control(
        "Markets", groups, default=groups[0], format_func=GROUP_NAMES.get, key="group",
        help="One text rule puts every market of both platforms in a group by its question (section 3 of the report)")
    group = groups[0] if picked is None else picked

    chart_col, numbers_col = st.columns([3, 2])
    curves = bundle["calibration_curves.csv"]
    if curves.empty:
        chart_col.markdown("No calibration curves in these tables.")
    else:
        rows, shown_group = selected_curves(curves, group, horizon)
        chart_col.plotly_chart(curve_figure(rows), theme=None, width="stretch")
        chart_col.caption("Each point is one 10-point price bucket: its average price against how often YES happened. "
                          "Vertical bars are 95% intervals from resampling events. Points on the gray diagonal are "
                          "perfectly calibrated.")
        if shown_group != group:
            chart_col.caption("These tables have calibration curves for all markets only: the chart shows all markets, "
                              "and the group choice changes only the numbers beside it.")
    cell = calibration[(calibration["group"] == group) & (calibration["horizon_days"] == horizon)]
    numbers_col.markdown(f"**{GROUP_NAMES[group]}, {horizon_label(horizon)} before close**")
    numbers_col.dataframe(cell_table(cell), hide_index=True, width="stretch")
    if cell["too_small"].any():
        numbers_col.markdown(small_cells_sentence(cell, "platform", describe_group_cell))
    numbers_col.caption("Brier score = average of (price − outcome)², lower is better. Near-certain = a price of 99% "
                        "or more, or 1% or less; the Brier on the rest leaves them out, so it is not the same set of "
                        "questions on both platforms.")

    # 3. The Brier gap split into its parts, for the selected group
    gaps = bundle["brier_gap_decomposition.csv"]
    if not gaps.empty:
        st.subheader("Why the Brier scores differ")
        split = decomposition_table(gaps, group)
        if split.empty:
            have = " and ".join(f"*{GROUP_NAMES.get(g, g)}*" for g in gaps["group"].unique())
            st.markdown(f"The tables split the Brier gap only for {have}, not for *{GROUP_NAMES[group]}*.")
        else:
            st.dataframe(split, hide_index=True)
            st.caption(f"{GROUP_NAMES[group]}: the Brier gap (Kalshi − Polymarket) split into the Murphy "
                       "decomposition's parts, with 95% intervals from the two platforms' independent resamples. The "
                       "parts add up to the gap; resolution lowers the Brier score, so its part is minus the difference "
                       "in resolution.")
        st.markdown("The report's reading, across all markets at 1 day: the gap is mostly lower resolution plus higher "
                    "uncertainty, not miscalibration within the price buckets, and the decomposition cannot say why "
                    "resolution differs (market mix, information or the platform itself).")

    # 4. The 20-30% band, and the check with one side of each pair
    long_shot, one_side = bundle["long_shot_band_7d.csv"], bundle["one_side_of_each_pair_gaps.csv"]
    if not long_shot.empty:
        days = int(long_shot["horizon_days"].iloc[0])
        st.subheader(f"The 20–30% band, {days} days before close")
        st.dataframe(long_shot_table(long_shot), hide_index=True)
        st.caption(f"**Historical and in-sample, no fees or spread.** Recorded snapshot prices {days} days before each "
                   "market's actual close, in [0.20, 0.30); the band was picked earlier from Polymarket's own history, "
                   "so on Polymarket this repeats the data it came from. It describes the past: not a test of any "
                   "trading rule. Return on YES = buy one YES share at each snapshot price and hold it to the result: "
                   "total profit ÷ total paid.")
        if long_shot["too_small"].any():
            st.markdown(small_cells_sentence(long_shot, "group", describe_group_cell))
    if not one_side.empty:
        with st.expander("Check: one side of each two-sided pair"):
            st.dataframe(one_side_table(gaps, one_side), hide_index=True)
            st.caption("The Kalshi − Polymarket Brier gap within single games or matches, with 95% intervals. Kalshi "
                       "lists each side of a game as its own market, so many Kalshi games enter twice; the check keeps "
                       "only the first market of each two-sided pair (by market_id, which ignores prices and results).")

    # 5. Where the rest is
    st.subheader("Full report")
    st.markdown(LINKS)


if __name__ == "__main__":  # Streamlit runs a page as __main__; a test importing it only gets the helpers
    main()
