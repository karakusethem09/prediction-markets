"""Build docs/poster.pdf: the project as a chart-led research poster (A4 portrait).

Every number on the poster is read from the committed tables in docs/data/ when the poster is built, never
typed by hand, so rebuilding after a data refresh keeps it right. No database is needed.

Each page is one function that draws its charts (saved under docs/poster/) and returns its content; every
page then gets the same footer with its page number, and the pages are joined into one HTML page and printed
to PDF with headless Chrome, the same way as the thesis.

    Page 1  the question, what I did, and the pattern in past markets
    Page 2  the live test of that pattern on new markets
    Page 3  both platforms side by side, what I learned and the limits

    PYTHONPATH=src python src/report/build_poster.py                  # writes docs/poster.pdf
    PYTHONPATH=src python src/report/build_poster.py --html out.html  # also keeps the HTML, to check the layout
"""
import argparse
import html
import json
import math
import re
import tempfile
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from analysis.calibration import wilson_interval
from analysis.forward_test_figure import result_of
from analysis.platform_comparison import FAVOURITES, PLATFORMS
from report.build_thesis import find_browser, inline_images, page_count, print_to_pdf

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOCS = PROJECT_ROOT / "docs"
BUNDLE = DOCS / "data" / "forward_test_election_2026"
COMPARISON = DOCS / "data" / "platform_comparison"
CHARTS = DOCS / "poster"
OUTPUT = DOCS / "poster.pdf"

AUTHOR = "karakusethem09"
REPO = "github.com/karakusethem09/prediction-markets"
TITLE = "Are prediction-market prices honest probabilities?"
# The owner's own words, used exactly as written; only the market count is filled in from the data
STORY_HOOK = "When a market says an outcome has a 5% chance, how often does it happen anyway?"
STORY_REST = ("And does a 95% favourite really win 95 times out of 100? To find out, I compared the prices of more "
              "than {markets} settled markets with what actually happened.")

LIVE_HOOK = "A pattern found in past data may not hold on new data."
LIVE_REST = ("So before any new result came in, I wrote down the rules and froze them: which markets count, when to "
             "buy and at what price. Then I applied them, unchanged, to markets that had not yet closed.")

COMPARE_HOOK = "The 20–30% band covers only one part of the picture."
COMPARE_REST = ("When I added Kalshi and drew both platforms on one chart, the other end stood out: "
                "favourites won less often than their price said.")

# Definitions, not results: Group A's price band and entry horizon (docs/forward_test_spec.md)
BAND_LOW, BAND_HIGH = 0.20, 0.30
HORIZON_DAYS = 7
LONG_SHOT_BELOW = 0.5  # "long shots" in the body text: price groups below this price
ELECTION_DAY = pd.Timestamp("2026-11-03", tz="UTC")  # the US general election (docs/forward_test_spec.md)
LIVE_SCENARIO = "1 contract"  # the row of performance.csv the spec judges: one contract at the best ask
TRADABLE_SCENARIO = "$100"  # one contract is below the exchange's minimum order; $100 a position is not
COMPARE_HORIZON_DAYS = 1  # page 3 compares the platforms one day before close

# Near-black text and strong blues only, no greys, so the page prints crisp. The highlighted price group is
# darker and larger than the others and sits on a blue band, so it stands out in greyscale too.
COLORS = {"text": "#111111", "blue": "#0b44a0", "bright": "#1a6ae0", "navy": "#04153a",
          "grid": "#c3d3ee", "band": "rgba(26, 106, 224, 0.20)"}
FONT = "Helvetica Neue, Helvetica, Arial, sans-serif"
PX_PER_MM = 96 / 25.4  # Chrome prints 96 CSS pixels per inch, so a chart drawn at this size prints 1:1

PAGE_WIDTH_MM = 210
PAGE_MARGIN_MM = 14
CONTENT_WIDTH_MM = PAGE_WIDTH_MM - 2 * PAGE_MARGIN_MM


# ---------- number and date formats ----------

def pct(share, digits=1):
    """0.333 -> '33.3%', -0.645 -> '−64.5%' (a real minus sign, not a hyphen)."""
    return f"{share * 100:.{digits}f}%".replace("-", "−")


def signed_pct(share):
    """A return with its sign: 0.0145 -> '+1.4%', -0.601 -> '−60.1%'."""
    return f"{share * 100:+.1f}%".replace("-", "−")


def points(share):
    """A difference of shares in percentage points with its sign: 0.121 -> '+12.1', -0.05 -> '−5.0'."""
    return f"{share * 100:+.1f}".replace("-", "−")  # a real minus sign, not a hyphen


def whole(number):
    """10768 -> '10,768'."""
    return f"{int(number):,}"


def more_than(number, step=1000):
    """The largest multiple of step below number, so that 'more than' it is true: 10768 -> 10000."""
    return (int(number) - 1) // step * step


def long_date(timestamp):
    """'1 December 2026', with no-break spaces so a date never splits across lines."""
    return f"{timestamp.day}\u00a0{timestamp:%B}\u00a0{timestamp:%Y}"


def short_date(timestamp):
    """'22 Oct 2026', with no-break spaces."""
    return f"{timestamp.day}\u00a0{timestamp:%b}\u00a0{timestamp:%Y}"


def day_month(timestamp):
    """'3 Nov', with a no-break space."""
    return f"{timestamp.day}\u00a0{timestamp:%b}"


def band_label(low=BAND_LOW, high=BAND_HIGH):
    """A price band as text: '20–30%' (Group A's band unless another is given)."""
    return f"{low * 100:.0f}–{high:.0%}"


def text_html(text):
    """Text escaped for HTML, with ranges like 20–30% kept on one line (a word joiner after the dash)."""
    return re.sub(r"(?<=\d)–(?=\d)", "–\u2060", html.escape(text))


# ---------- data ----------

def load_data():
    """The committed tables the poster reads."""
    return {
        "summary": json.loads((BUNDLE / "summary.json").read_text(encoding="utf-8")),
        "sample": pd.read_csv(COMPARISON / "sample.csv"),
        "curves": pd.read_csv(COMPARISON / "calibration_curves.csv"),
        "band": pd.read_csv(COMPARISON / "long_shot_band_7d.csv"),
        "performance": pd.read_csv(BUNDLE / "performance.csv"),
        "positions": pd.read_csv(BUNDLE / "positions.csv"),
        "favourites": pd.read_csv(COMPARISON / "favourites_by_volume_1d.csv"),
        "sports": pd.read_csv(BUNDLE / "sports_split.csv"),
    }


def platform_row(sample, platform):
    """One platform's row of sample.csv, with the number of markets that have at least one snapshot."""
    row = sample.set_index("platform").loc[platform]
    return row, int(row["markets"] - row["markets_without_snapshot"])


def long_shot_band(table):
    """The 20–30% group of all Polymarket markets a week before close, from long_shot_band_7d.csv."""
    return table[(table["platform"] == "polymarket") & (table["group"] == "all")
                 & (table["horizon_days"] == HORIZON_DAYS)].iloc[0]


def page_one_numbers(data):
    """Everything page 1 shows, picked from the data tables."""
    polymarket, polymarket_markets = platform_row(data["sample"], "polymarket")
    _, kalshi_markets = platform_row(data["sample"], "kalshi")
    curves = data["curves"]
    curve = curves[(curves["platform"] == "polymarket") & (curves["group"] == "all")
                   & (curves["horizon_days"] == HORIZON_DAYS)].sort_values("bin").reset_index(drop=True)
    band = long_shot_band(data["band"])
    # Price groups of long shots, and how many of them have their whole 95% interval above their average price
    long_shots = curve[curve["avg_price"] < LONG_SHOT_BELOW]
    return {
        "as_of": pd.Timestamp(data["summary"]["as_of_utc"]),
        "live_start": pd.Timestamp(data["summary"]["audit"]["first_success"]),
        "live": live_result(data["performance"]),
        "polymarket_markets": polymarket_markets,
        "kalshi_markets": kalshi_markets,
        "first_close": pd.Timestamp(polymarket["first_close"]),
        "last_close": pd.Timestamp(polymarket["last_close"]),
        "curve": curve,
        "curve_markets": int(curve["markets"].sum()),
        "band_markets": int(band["markets"]),
        "band_yes_rate": band["yes_rate"],
        "band_price": band["mean_price"],
        "band_gap": band["yes_rate_minus_price"],
        "band_gap_low": band["yes_rate_minus_price_low"],
        "band_gap_high": band["yes_rate_minus_price_high"],
        "long_shot_groups": len(long_shots),
        "long_shot_groups_above": int((long_shots["ci_low"] > long_shots["avg_price"]).sum()),
    }


def live_result(performance):
    """The live test's settled count, wins and average price paid (one contract each), and whether the share
    that won is below that price. Every page that mentions the live result reads it from here."""
    live = performance.set_index("scenario").loc[LIVE_SCENARIO]
    return {"settled": int(live["settled"]), "wins": int(live["wins"]), "avg_price": live["avg_price"],
            "below_price": bool(live["win_rate"] < live["avg_price"])}


def settled_and_needed(verdict):
    """The bundle's verdict line as numbers: 'PENDING: 23 of 100 settled ...' -> (23, 100)."""
    match = re.search(r"(\d+) of (\d+) settled", verdict)
    if not match:  # the verdict has been reached: page 2 then needs new wording, not a progress bar
        raise SystemExit(f"summary.json's verdict is no longer pending ({verdict!r}): update page 2")
    return int(match.group(1)), int(match.group(2))


def page_two_numbers(data):
    """Everything page 2 shows, picked from the forward-test bundle."""
    summary = data["summary"]
    history = summary["historical"]
    scenarios = data["performance"].set_index("scenario")
    live, hundred = scenarios.loc[LIVE_SCENARIO], scenarios.loc[TRADABLE_SCENARIO]
    _, needed = settled_and_needed(summary["verdict"])
    games = data["sports"].set_index("markets").loc["Single game or match"]

    positions = data["positions"].copy()
    positions["recorded_at"] = pd.to_datetime(positions["recorded_at"], utc=True, format="ISO8601")
    positions["result"] = positions.apply(result_of, axis=1)  # won, lost, open or void
    # Both bars get the same interval: a Wilson score interval on wins out of settled positions
    past_wins = round(history["win_rate"] * history["markets"])
    past_low, past_high = wilson_interval(past_wins, history["markets"])
    live_low, live_high = wilson_interval(live["wins"], live["settled"])
    # The day on which the most election markets were bought (they all ended around one election)
    election_days = positions.loc[positions["category"] == "Elections", "recorded_at"].dt.normalize().value_counts()
    return {
        "as_of": pd.Timestamp(summary["as_of_utc"]),
        "positions": int(live["positions"]),
        "settled": int(live["settled"]),
        "needed": needed,
        "wins": int(live["wins"]),
        "open": int(live["open"]),
        "void": int(live["void"]),
        "win_rate": live["win_rate"],
        "win_rate_low": float(live_low),
        "win_rate_high": float(live_high),
        "avg_price": live["avg_price"],
        "roi": live["gross_roi"],
        "below_minimum": int(live["below_minimum_size"]),
        "roi_100": hundred["gross_roi"],
        "roi_100_low": hundred["gross_roi_low"],
        "roi_100_high": hundred["gross_roi_high"],
        "game_settled": int(games["settled"]),
        "game_hours": games["median_hours_to_close"],
        "page_one_markets": int(long_shot_band(data["band"])["markets"]),
        "past_markets": int(history["markets"]),
        "past_win_rate": history["win_rate"],
        "past_win_rate_low": float(past_low),
        "past_win_rate_high": float(past_high),
        "past_price": history["avg_price"],
        "election_positions": int(summary["audit"]["election_positions"]),
        "election_day_count": int(election_days.max()),
        "election_day": election_days.idxmax(),
        "first_entry": positions["recorded_at"].min(),
        "last_entry": positions["recorded_at"].max(),
        "table": positions,
    }




def page_three_numbers(data):
    """Everything page 3 shows, per platform, picked from the platform-comparison tables."""
    curves, sample = data["curves"], data["sample"].set_index("platform")
    numbers = {"as_of": pd.Timestamp(data["summary"]["as_of_utc"])}
    for platform in PLATFORMS:
        curve = curves[(curves["platform"] == platform) & (curves["group"] == "all")
                       & (curves["horizon_days"] == COMPARE_HORIZON_DAYS)].sort_values("bin").reset_index(drop=True)
        in_band = (curve["avg_price"] >= FAVOURITES[0]) & (curve["avg_price"] < FAVOURITES[1])
        favourites = curve[curve["avg_price"] >= LONG_SHOT_BELOW]  # price groups above 50%
        numbers[platform] = {
            "curve": curve,
            "markets": int(curve["markets"].sum()),
            "first_close": pd.Timestamp(sample.loc[platform, "first_close"]),
            "last_close": pd.Timestamp(sample.loc[platform, "last_close"]),
            "band": curve[in_band].iloc[0],  # the 80–90% group
            "favourite_groups": len(favourites),
            # how many of those groups have their whole 95% interval below their average price
            "favourite_groups_below": int((favourites["ci_high"] < favourites["avg_price"]).sum()),
        }
    kalshi = sample.loc["kalshi"]
    numbers["pair_share"] = kalshi["two_sided_pair_markets"] / kalshi["markets"]
    numbers["by_volume"] = data["favourites"]
    numbers["live"] = live_result(data["performance"])
    return numbers


# ---------- charts ----------

def chart_layout(fig, width_mm, height_mm, margin, grid="y"):
    """The poster's chart style: white, thin blue grid lines along one axis only, axis lines at the bottom
    and left, large near-black text. A legend, if the chart has one, sits in a row above the plot."""
    fig.update_layout(
        width=round(width_mm * PX_PER_MM), height=round(height_mm * PX_PER_MM), margin=margin,
        paper_bgcolor="white", plot_bgcolor="white",
        font=dict(family=FONT, size=15, color=COLORS["text"]),
        legend=dict(orientation="h", x=0, y=1.02, xanchor="left", yanchor="bottom", font=dict(size=14),
                    itemclick=False, bordercolor="white"),  # no border; white so no default grey is left
    )
    axis = dict(gridcolor=COLORS["grid"], gridwidth=1, showline=True, linecolor=COLORS["text"], linewidth=1.2,
                mirror=False, zeroline=False, ticks="outside", tickcolor=COLORS["text"], ticklen=5,
                tickfont=dict(size=14, color=COLORS["text"]), title_font=dict(size=15, color=COLORS["text"]))
    fig.update_xaxes(**axis, showgrid=grid == "x")
    fig.update_yaxes(**axis, showgrid=grid == "y")
    return fig


def rate_trace(rows, color, size, mode, thickness=2):
    """Share that happened against average price, one dot per price group, with its 95% interval."""
    return go.Scatter(
        x=rows["avg_price"], y=rows["happened_rate"], mode=mode, line=dict(color=color, width=2),
        marker=dict(color=color, size=size, line=dict(color="white", width=2)),  # the ring keeps dots apart
        error_y=dict(type="data", symmetric=False, array=rows["ci_high"] - rows["happened_rate"],
                     arrayminus=rows["happened_rate"] - rows["ci_low"], color=color, thickness=thickness, width=0),
    )


def calibration_chart(numbers, width_mm, height_mm):
    """How often the event happened against its price a week before close, the Group A band highlighted."""
    curve = numbers["curve"]
    in_band = (curve["avg_price"] >= BAND_LOW) & (curve["avg_price"] < BAND_HIGH)
    margin = dict(l=72, r=16, t=12, b=62)
    fig = go.Figure()
    fig.add_vrect(x0=BAND_LOW, x1=BAND_HIGH, fillcolor=COLORS["band"], line_width=0, layer="below")
    fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", hoverinfo="skip",
                             line=dict(color=COLORS["text"], width=1.6, dash="dash")))
    fig.add_trace(rate_trace(curve, COLORS["blue"], size=12, mode="lines+markers"))  # every price group
    fig.add_trace(rate_trace(curve[in_band], COLORS["navy"], size=20, mode="markers", thickness=3))  # on top

    # The diagonal, labelled along its own slope, just below it where the curve leaves room
    plot_w = width_mm * PX_PER_MM - margin["l"] - margin["r"]
    plot_h = height_mm * PX_PER_MM - margin["t"] - margin["b"]
    fig.add_annotation(x=0.38, y=0.38, text="price = how often it happened", showarrow=False, yshift=-13,
                       textangle=-math.degrees(math.atan(plot_h / plot_w)), font=dict(size=13, color=COLORS["text"]))
    fig.add_annotation(x=0.015, y=0.985, xanchor="left", yanchor="top", showarrow=False, align="left",
                       text="Above the line:<br>happened more often than priced",
                       font=dict(size=14, color=COLORS["text"]))
    fig.add_annotation(x=0.985, y=0.03, xanchor="right", yanchor="bottom", showarrow=False, align="right",
                       text="Below the line:<br>happened less often than priced",
                       font=dict(size=14, color=COLORS["text"]))
    band_point = curve[in_band].iloc[0]
    fig.add_annotation(
        x=band_point["avg_price"], y=band_point["ci_high"], ax=0.05, ay=0.66, axref="x", ayref="y",
        xanchor="left", yanchor="bottom", align="left", showarrow=True, arrowhead=0, arrowwidth=1.5,
        arrowcolor=COLORS["text"], standoff=4,
        text=(f"<b>{band_label()}: {points(numbers['band_gap'])} points above the price</b><br>"
              f"95% interval {points(numbers['band_gap_low'])} to {points(numbers['band_gap_high'])}, "
              f"{numbers['band_markets']} markets"),
        font=dict(size=15, color=COLORS["text"]),
    )
    fig.update_xaxes(range=[0, 1], dtick=0.1, tickformat=".0%", title_text=f"Price {HORIZON_DAYS} days before close")
    fig.update_yaxes(range=[0, 1], dtick=0.2, tickformat=".0%", title_text="Share that happened")
    fig.update_layout(showlegend=False)
    return chart_layout(fig, width_mm, height_mm, margin)  # horizontal grid only: the band marks the prices


def past_and_live_chart(numbers, width_mm, height_mm):
    """For the past markets and the live test: the average price paid next to the share that won."""
    rows = [f"<b>Past markets</b><br>{whole(numbers['past_markets'])}, frozen rule",
            f"<b>Live test</b><br>{numbers['settled']} settled"]
    price = [numbers["past_price"], numbers["avg_price"]]
    won = [numbers["past_win_rate"], numbers["win_rate"]]
    low = [numbers["past_win_rate_low"], numbers["win_rate_low"]]
    high = [numbers["past_win_rate_high"], numbers["win_rate_high"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(  # hollow: what you pay is also the share you need to win to break even
        y=rows, x=price, orientation="h", name="Average price paid (break-even share)",
        marker=dict(color="white", line=dict(color=COLORS["text"], width=2)),
        text=[pct(p) for p in price], textposition="outside", textfont=dict(size=15, color=COLORS["text"]),
    ))
    fig.add_trace(go.Bar(
        y=rows, x=won, orientation="h", name="Share that won, with its 95% Wilson interval",
        marker=dict(color=COLORS["blue"], line=dict(color=COLORS["blue"], width=2)),
        error_x=dict(type="data", symmetric=False, array=[h - w for h, w in zip(high, won)],
                     arrayminus=[w - lo for w, lo in zip(won, low)], color=COLORS["text"], thickness=2, width=7),
    ))
    for row, rate, top in zip(rows, won, high):  # the value just past the end of its interval, not on top of it
        fig.add_annotation(x=top, y=row, text=f"<b>{pct(rate)}</b>", showarrow=False, xanchor="left", xshift=8,
                           yshift=-14, font=dict(size=15, color=COLORS["text"]))
    chart_layout(fig, width_mm, height_mm, dict(l=128, r=12, t=40, b=36), grid="x")
    fig.update_layout(barmode="group", bargap=0.28, bargroupgap=0.1)
    fig.update_xaxes(range=[0, 0.45], dtick=0.1, tickformat=".0%")
    fig.update_yaxes(autorange="reversed", ticks="", showline=False, ticklabelstandoff=10)  # past on top
    return fig


# How each position's result is drawn: shape and fill tell them apart without colour
RESULT_STYLES = {
    "won": {"name": "Won", "symbol": "circle", "color": COLORS["bright"], "size": 13},
    "lost": {"name": "Lost", "symbol": "square", "color": COLORS["navy"], "size": 10},
    "open": {"name": "Still open", "symbol": "circle-open", "color": COLORS["blue"], "size": 11},
    "void": {"name": "Void", "symbol": "diamond-open", "color": COLORS["text"], "size": 12},
}


def positions_chart(numbers, width_mm, height_mm):
    """Every live position on its entry day, stacked in entry order, marked by its result."""
    rows = numbers["table"].sort_values("recorded_at").copy()
    rows["day"] = rows["recorded_at"].dt.normalize()
    rows["stack"] = rows.groupby("day").cumcount() + 1  # 1 = the first position entered that day
    fig = go.Figure()
    for result, style in RESULT_STYLES.items():
        part = rows[rows["result"] == result]
        fig.add_trace(go.Scatter(
            x=part["day"], y=part["stack"], mode="markers", name=f"{style['name']} ({len(part)})",
            marker=dict(symbol=style["symbol"], size=style["size"], color=style["color"],  # outline only on
                        line=dict(color=style["color"], width=2.5 if "open" in style["symbol"] else 0)),  # hollow marks
        ))
    top = rows["stack"].max()
    fig.add_vline(x=ELECTION_DAY, line=dict(color=COLORS["text"], width=1.5, dash="dash"))
    fig.add_annotation(x=ELECTION_DAY, y=top, text=f"US election, {day_month(ELECTION_DAY)}", showarrow=False,
                       xanchor="left", yanchor="top", xshift=6, font=dict(size=14, color=COLORS["text"]))
    fig.add_annotation(x=numbers["election_day"], y=top, showarrow=False, xanchor="left", yanchor="top", xshift=12,
                       align="left", font=dict(size=14, color=COLORS["text"]),
                       text=(f"{numbers['election_day_count']} election<br>markets<br>"
                             f"on {day_month(numbers['election_day'])}"))
    chart_layout(fig, width_mm, height_mm, dict(l=12, r=12, t=36, b=54), grid="none")
    fig.update_xaxes(range=[rows["day"].min() - pd.Timedelta(days=1.5), numbers["as_of"] + pd.Timedelta(days=1)],
                     tickformat="%-d %b", dtick=7 * 24 * 3600 * 1000, tick0="2026-10-26", title_text="Entry day (UTC)")
    fig.update_yaxes(range=[0.3, top + 0.8], showticklabels=False, showline=False, ticks="")
    return fig


# How each platform is drawn: hue, shade and marker shape all differ, so they never depend on colour alone
PLATFORM_STYLES = {"polymarket": {"color": COLORS["navy"], "symbol": "circle"},
                   "kalshi": {"color": COLORS["bright"], "symbol": "square"}}


def platforms_chart(numbers, width_mm, height_mm):
    """Both platforms' calibration one day before close, with the favourites' side shaded."""
    fig = go.Figure()
    fig.add_vrect(x0=LONG_SHOT_BELOW, x1=1, fillcolor=COLORS["band"], line_width=0, layer="below")
    fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", hoverinfo="skip", showlegend=False,
                             line=dict(color=COLORS["text"], width=1.6, dash="dash")))
    for platform, style in PLATFORM_STYLES.items():
        rows = numbers[platform]["curve"]
        fig.add_trace(go.Scatter(
            x=rows["avg_price"], y=rows["happened_rate"], mode="lines+markers",
            name=PLATFORMS[platform],
            line=dict(color=style["color"], width=2.5),
            marker=dict(symbol=style["symbol"], color=style["color"], size=11, line=dict(color="white", width=1.5)),
            error_y=dict(type="data", symmetric=False, array=rows["ci_high"] - rows["happened_rate"],
                         arrayminus=rows["happened_rate"] - rows["ci_low"], color=style["color"], thickness=2,
                         width=0),
        ))
    band = numbers["kalshi"]["band"]
    fig.add_annotation(  # the headline's group, pointed out
        x=band["avg_price"], y=band["happened_rate"], ax=0.98, ay=0.44, axref="x", ayref="y", xanchor="right",
        yanchor="top", align="right", showarrow=True, arrowhead=0, arrowwidth=1.5, arrowcolor=COLORS["text"],
        standoff=8, font=dict(size=14, color=COLORS["text"]),
        text=(f"<b>Kalshi, {band_label(*FAVOURITES)}:</b><br>"
              f"{abs(band['happened_rate'] - band['avg_price']) * 100:.1f} points below the price"))
    fig.add_annotation(x=0.98, y=0.03, xanchor="right", yanchor="bottom", showarrow=False, align="right",
                       text="Below the line:<br>won less often than priced", font=dict(size=14, color=COLORS["text"]))
    fig.add_annotation(x=LONG_SHOT_BELOW, y=0.995, xanchor="left", yanchor="top", xshift=6, showarrow=False,
                       text=f"<b>Favourites</b><br>above {LONG_SHOT_BELOW:.0%}", align="left",
                       font=dict(size=14, color=COLORS["text"]))
    chart_layout(fig, width_mm, height_mm, dict(l=66, r=12, t=34, b=56))
    fig.update_xaxes(range=[0, 1], dtick=0.2, tickformat=".0%", title_text="Price one day before close")
    fig.update_yaxes(range=[0, 1], dtick=0.2, tickformat=".0%", title_text="Share that happened")
    return fig


def favourites_chart(numbers, width_mm, height_mm):
    """Single-game favourites priced 80–90%: average price against share that won, by volume third."""
    table = numbers["by_volume"]
    fig = go.Figure()
    for platform in ["kalshi", "polymarket"]:  # Kalshi on top, as in the headline
        style = PLATFORM_STYLES[platform]
        rows = table[table["platform"] == platform].set_index("volume_third").loc[["lowest", "middle", "highest"]]
        labels = [f"{PLATFORMS[platform]}, {third} volume" for third in rows.index]
        for label, row in zip(labels, rows.itertuples()):  # a thin line from the price to the share that won
            fig.add_trace(go.Scatter(x=[row.mean_price, row.yes_rate], y=[label, label], mode="lines",
                                     line=dict(color=COLORS["text"], width=1.2), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(
            x=rows["mean_price"], y=labels, mode="markers", name="Average price",
            showlegend=platform == "kalshi",  # one legend entry for both platforms
            marker=dict(symbol="diamond-open", size=12, color=COLORS["text"], line=dict(width=2)),
        ))
        fig.add_trace(go.Scatter(  # the interval of (share won − price), drawn around the share that won
            x=rows["yes_rate"], y=labels, mode="markers", name=f"{PLATFORMS[platform]}: share won",
            marker=dict(symbol=style["symbol"], size=12, color=style["color"]),
            error_x=dict(type="data", symmetric=False,
                         array=rows["yes_rate_minus_price_high"] - rows["yes_rate_minus_price"],
                         arrayminus=rows["yes_rate_minus_price"] - rows["yes_rate_minus_price_low"],
                         color=style["color"], thickness=2, width=5),
        ))
    chart_layout(fig, width_mm, height_mm, dict(l=170, r=12, t=30, b=36), grid="x")
    fig.update_layout(legend=dict(x=-0.02, font=dict(size=13)))
    fig.update_xaxes(range=[0.5, 0.95], dtick=0.1, tickformat=".0%")
    fig.update_yaxes(autorange="reversed", ticks="", showline=False, ticklabelstandoff=8, tickfont=dict(size=13),
                     dtick=1)  # label every row, never skip one
    return fig


def save_chart(fig, name):
    """Write a chart as SVG (sharp at any zoom) and return its path relative to docs/, for the HTML."""
    CHARTS.mkdir(exist_ok=True)
    fig.write_image(CHARTS / name, format="svg")
    return f"{CHARTS.name}/{name}"


# ---------- page 1 ----------

def page_one_steps(numbers):
    """The four steps of the project, as (title, text) pairs."""
    return [
        ("Measure", f"I compared price and result on {whole(numbers['polymarket_markets'])} Polymarket "
                    f"markets, {numbers['first_close']:%Y} to {numbers['last_close']:%Y}."),
        ("Spot a pattern", f"I noticed that {band_label()} contracts came true more often than priced."),
        ("Freeze and test live", f"I froze the rules (“Group A”) and paper-traded them "
                                 f"from {short_date(numbers['live_start'])}."),
        ("Compare platforms", f"I added {whole(numbers['kalshi_markets'])} Kalshi markets and measured both "
                              f"the same way."),
    ]


def page_one_headline(numbers):
    """The finding of page 1, in one sentence, for the same markets as the chart's highlighted group."""
    return (f"In past Polymarket markets, {band_label()} contracts settled YES {pct(numbers['band_yes_rate'], 0)} "
            f"of the time, at an average price of {pct(numbers['band_price'], 0)}.")


def page_one_body(numbers):
    """The short text next to the big figures (at most about 65 words)."""
    return (f"Most price groups sit near the diagonal, but long shots settled YES more often than priced: in "
            f"{numbers['long_shot_groups_above']} of the {numbers['long_shot_groups']} groups below "
            f"{LONG_SHOT_BELOW:.0%}, the 95% interval lies above the price. I chose the {band_label()} band after "
            f"looking at these data, and the week is counted back from each market's actual close, known only "
            f"afterwards. So the band needed a test on new markets.")


def bottom_line(live):
    """The whole poster's result in one sentence, from the live test's current numbers."""
    result = f"{live['wins']} of {live['settled']} settled positions won"
    if live["below_price"]:
        return (f"Bottom line: past prices drift at both ends, but my pattern has not repeated in the live test so "
                f"far ({result}). No tradable edge is established.")
    return (f"Bottom line: past prices drift at both ends, and my live test is in line with the pattern I picked so "
            f"far ({result}), but its checkpoint is still ahead. No tradable edge is established.")


def page_one_note(numbers):
    """The small print under the chart: sample, dates and how the intervals were made."""
    return (f"Chart: {whole(numbers['curve_markets'])} resolved Polymarket markets that closed "
            f"{short_date(numbers['first_close'])} to {short_date(numbers['last_close'])}, grouped by their last "
            f"recorded price {HORIZON_DAYS} days before the actual close. Bars: 95% intervals from resampling whole "
            f"events; each is for its own group, not a joint test.")


def steps_html(steps):
    """A row of numbered steps."""
    cells = [f'<div class="step"><div class="step-number">{number}</div>'
             f'<div class="step-title">{text_html(title)}</div>'
             f'<div class="step-text">{text_html(text)}</div></div>'
             for number, (title, text) in enumerate(steps, start=1)]
    return f'<div class="steps">{"".join(cells)}</div>'


def figure_cells(figures):
    """Big key numbers, one cell each: (value, label, css class) triples."""
    return "".join(f'<div class="figure {css}"><div class="value">{text_html(value)}</div>'
                   f'<div class="label">{text_html(label)}</div></div>' for value, label, css in figures)


def figures_html(figures):
    """A row of big key numbers."""
    return f'<div class="figures">{figure_cells(figures)}</div>'


def story_html(hook, rest):
    """An opening paragraph whose first sentence is the bold hook."""
    return f'<p class="story"><strong class="hook">{text_html(hook)}</strong> {text_html(rest)}</p>'


def footer_html(as_of, number, total):
    """Author, repository link, the as-of date of the data and the page number."""
    return (f'<footer><span class="author">{AUTHOR}</span>'
            f'<a href="https://{REPO}">{REPO}</a>'
            f'<span>Data as of {long_date(as_of)}</span>'
            f'<span>Page {number} of {total}</span></footer>')


def page_html(content, number, total, as_of, name=None):
    """One printed page: an optional running head (every page after the first), the content, the footer."""
    head = (f'<div class="running-head"><span>{html.escape(TITLE)}</span>'
            f'<span class="name">{number} · {html.escape(name)}</span></div>') if name else ""
    return f'<section class="page">{head}{content}{footer_html(as_of, number, total)}</section>'


def page_one_html(numbers, chart_src):
    """Page 1's content, with the chart linked from chart_src."""
    figures = [
        (whole(numbers["band_markets"]), f"markets at {band_label()} a week before close", "plain"),
        (pct(numbers["band_yes_rate"]), "of them settled YES", "highlight"),
        (pct(numbers["band_price"]), "was their average price", "plain"),
    ]
    story = STORY_REST.format(markets=whole(more_than(numbers["polymarket_markets"])))
    return (
        f'<header><h1>{html.escape(TITLE)}</h1>{story_html(STORY_HOOK, story)}</header>'
        '<div class="section-label">What I did</div>'
        f'{steps_html(page_one_steps(numbers))}'
        f'<h2 class="headline">{text_html(page_one_headline(numbers))}</h2>'
        f'<div class="key-row"><div>{figures_html(figures)}'
        f'<p class="bottom-line">{text_html(bottom_line(numbers["live"]))}</p></div>'
        f'<p class="body">{text_html(page_one_body(numbers))} <span class="pointer">Next page →</span></p></div>'
        f'<figure><img src="{chart_src}" alt="Calibration curve of Polymarket prices a week before close">'
        f'<figcaption>{text_html(page_one_note(numbers))}</figcaption></figure>'
    )


CHART_ONE_SIZE_MM = (CONTENT_WIDTH_MM, 90)


def page_one(data):
    """Page 1: the question, how the project went, and the historical finding."""
    numbers = page_one_numbers(data)
    chart = save_chart(calibration_chart(numbers, *CHART_ONE_SIZE_MM), "page1_calibration.svg")
    return page_one_html(numbers, chart)


# ---------- page 2 ----------

def interval_side(low, high, price):
    """Where a 95% interval lies against a price: 'includes', 'below' or 'above'."""
    if high < price:
        return "below"
    if low > price:
        return "above"
    return "includes"


def page_two_headline(numbers):
    """The live result in one sentence, and one line on what its interval allows us to say."""
    result = f"{numbers['wins']} of {numbers['settled']} settled positions won"
    if numbers["win_rate"] < numbers["avg_price"]:
        headline = f"So far the live test points the other way: {result}."
    else:
        headline = f"So far the live test is in line with the pattern: {result}."
    side = interval_side(numbers["win_rate_low"], numbers["win_rate_high"], numbers["avg_price"])
    if side == "includes":
        deck = "The sample is small, and the 95% interval still includes the break-even share."
    else:
        deck = f"The sample is small, but the 95% interval already lies {side} the break-even share."
    return headline, deck


def page_two_body(numbers):
    """The rule and the two caveats on its sample (at most about 90 words)."""
    hours = f"{numbers['game_hours']:.1f}"
    return (f"I buy one YES contract when its best ask is {band_label()} a week before the scheduled end, and "
            f"hold it to settlement. {numbers['election_positions']} of the {numbers['positions']} positions are "
            f"election markets, {numbers['election_day_count']} bought on {day_month(numbers['election_day'])}; races "
            f"decided on the same election day are not independent. The "
            f"{numbers['game_settled']} settled single-game positions closed a median of {hours} hours after entry, so "
            f"they were not week-ahead bets in practice. The frozen rules set a checkpoint at {numbers['needed']} "
            f"settled positions ({numbers['needed'] - numbers['settled']} to go): a pre-set point to judge the rule, "
            f"not proof either way.")


def page_two_figures_html(numbers):
    """Four key numbers; the first shows the progress towards the verdict as a bar."""
    done = min(numbers["settled"] / numbers["needed"], 1)
    progress = (f'<div class="figure"><div class="value">{numbers["settled"]}<small> of {numbers["needed"]}</small>'
                f'</div><div class="progress"><span style="width: {done:.1%}"></span></div>'
                '<div class="label">settled positions: verdict pending</div></div>')
    rest = figure_cells([
        (pct(numbers["win_rate"]), f"won ({numbers['wins']} of {numbers['settled']}); average price paid "
                                   f"{pct(numbers['avg_price'])}", "highlight"),
        (signed_pct(numbers["roi_100"]), f"return at $100 a position (95%: {signed_pct(numbers['roi_100_low'])} "
                                         f"to {signed_pct(numbers['roi_100_high'])})", "plain"),
        (signed_pct(numbers["roi"]), f"at 1 contract each, but {numbers['below_minimum']} of "
                                     f"{numbers['positions']} are below the exchange’s minimum order", "plain"),
    ])
    return f'<div class="figures four">{progress}{rest}</div>'


def page_two_notes(numbers):
    """The small print under the two charts."""
    chart_a = (f"Past: the {whole(numbers['past_markets'])} past markets that fit the frozen rule, priced a week "
               f"before the scheduled end, not the actual close (page 1: {whole(numbers['page_one_markets'])}). Live: "
               f"{numbers['settled']} settled paper positions at the best ask; fees not included. Bars: 95% Wilson "
               f"score intervals on wins out of settled positions, treating every position as independent.")
    chart_b = (f"Each mark is one paper position (no real orders), placed on its entry day and stacked in entry "
               f"order: {numbers['positions']} positions entered {short_date(numbers['first_entry'])} to "
               f"{short_date(numbers['last_entry'])}, results as of {short_date(numbers['as_of'])}. Still open: not "
               f"settled yet. Void: settled without a single winner, counted as neither a win nor a loss.")
    return chart_a, chart_b


def page_two_html(numbers, chart_a_src, chart_b_src):
    """Page 2's content, with the two charts linked from their files."""
    headline, deck = page_two_headline(numbers)
    note_a, note_b = page_two_notes(numbers)
    return (
        f'{story_html(LIVE_HOOK, LIVE_REST)}'
        f'<h2 class="headline">{text_html(headline)}</h2><p class="deck">{text_html(deck)}</p>'
        f'{page_two_figures_html(numbers)}'
        '<div class="chart-row">'
        f'<figure><img src="{chart_a_src}" alt="Average price paid and share that won, past markets and live test">'
        f'<figcaption>{text_html(note_a)}</figcaption></figure>'
        f'<p class="body">{text_html(page_two_body(numbers))} <span class="pointer">Next page →</span></p></div>'
        f'<figure><img src="{chart_b_src}" alt="Every live position on its entry day, marked by its result">'
        f'<figcaption>{text_html(note_b)}</figcaption></figure>'
    )


CHART_TWO_A_SIZE_MM = (116, 63)
CHART_TWO_B_SIZE_MM = (CONTENT_WIDTH_MM, 69)


def page_two(data):
    """Page 2: the live test of the pattern on new markets."""
    numbers = page_two_numbers(data)
    chart_a = save_chart(past_and_live_chart(numbers, *CHART_TWO_A_SIZE_MM), "page2_past_and_live.svg")
    chart_b = save_chart(positions_chart(numbers, *CHART_TWO_B_SIZE_MM), "page2_positions.svg")
    return page_two_html(numbers, chart_a, chart_b)


# ---------- page 3 ----------

def page_three_headline(numbers):
    """The comparison's finding in one sentence, for the platform where it is clear."""
    band = numbers["kalshi"]["band"]
    return (f"One day before close, Kalshi favourites priced {band_label(*FAVOURITES)} won "
            f"{pct(band['happened_rate'], 0)} of the time, at an average price of {pct(band['avg_price'], 0)}.")


def page_three_body(numbers):
    """How strong the pattern is on each platform, why, and that it is untested (at most about 70 words)."""
    kalshi, polymarket = numbers["kalshi"], numbers["polymarket"]
    return (f"In this sample the 95% interval lies below the price in {kalshi['favourite_groups_below']} of "
            f"Kalshi's {kalshi['favourite_groups']} price groups above {LONG_SHOT_BELOW:.0%} and in "
            f"{polymarket['favourite_groups_below']} of {polymarket['favourite_groups']} on Polymarket. Of all Kalshi "
            f"markets in the sample, {pct(numbers['pair_share'])} are one side of a two-sided game, so “favourites win "
            f"less” and “long shots win more” are largely one fact, seen from two sides. These are past data; I have "
            f"not tested this on new markets.")


def page_three_lessons(numbers):
    """The three things I learned, in my own words."""
    live = ("My live test has not supported it so far." if numbers["live"]["below_price"] else
            "My live test is in line with it so far, but its checkpoint is still ahead.")
    return [
        "Observed frequencies were closest to prices in the middle of the range and drifted at both ends.",
        f"A historical pattern is a hypothesis. {live}",
        "On a platform that lists both sides of every game, one upset counts as a favourite's loss and a long "
        "shot's win, so the two ends of the chart are not independent evidence.",
    ]


LIMITS = ("The price bands were chosen after looking at these data. Both samples are filtered on final traded "
          "volume, which is known only after the event. Prices are recorded last trades (Kalshi) or price-history "
          "points (Polymarket), not prices anyone could have traded at, and fees and spreads are not included. The "
          "platforms list different mixes of markets over different periods. Each interval is for its own group, "
          "not a joint test.")


def page_three_notes(numbers):
    """The small print for the two charts."""
    kalshi, polymarket = numbers["kalshi"], numbers["polymarket"]
    chart_a = (f"Chart: every market's last recorded price one day before close, in 10-point groups. Polymarket: "
               f"{whole(polymarket['markets'])} markets that closed {short_date(polymarket['first_close'])} to "
               f"{short_date(polymarket['last_close'])}; Kalshi: {whole(kalshi['markets'])} markets that closed "
               f"{short_date(kalshi['first_close'])} to {short_date(kalshi['last_close'])}. Bars: 95% intervals "
               f"from resampling whole events.")
    table = numbers["by_volume"].set_index(["platform", "volume_third"])
    counts = {platform: ", ".join(str(table.loc[(platform, third), "markets"]) for third in ["lowest", "middle", "highest"])
              for platform in PLATFORMS}
    chart_b = (f"Single games only, priced {band_label(*FAVOURITES)} one day before close, in thirds of each "
               f"platform's single games by final traded volume (Polymarket {counts['polymarket']} markets; Kalshi "
               f"{counts['kalshi']}). Bars: 95% interval of share won minus price, from resampling events. Busy games "
               f"may include more upsets, which this cannot tell apart from mispricing.")
    return chart_a, chart_b


def page_three_html(numbers, chart_a_src, chart_b_src):
    """Page 3's content, with the two charts linked from their files."""
    kalshi, polymarket = numbers["kalshi"]["band"], numbers["polymarket"]["band"]
    busiest = numbers["by_volume"].set_index(["platform", "volume_third"]).loc[("kalshi", "highest")]
    figures = figures_html([
        (pct(kalshi["happened_rate"]), f"of Kalshi’s {band_label(*FAVOURITES)} favourites won; average price "
                                       f"{pct(kalshi['avg_price'])}", "highlight"),
        (pct(polymarket["happened_rate"]), f"of Polymarket’s {band_label(*FAVOURITES)} favourites won; average "
                                           f"price {pct(polymarket['avg_price'])}", "navy"),
        (pct(busiest["yes_rate"]), f"of Kalshi’s highest-volume {band_label(*FAVOURITES)} games won; "
                                   f"average price {pct(busiest['mean_price'])}", "plain"),
    ])
    note_a, note_b = page_three_notes(numbers)
    lessons = "".join(f"<li>{text_html(lesson)}</li>" for lesson in page_three_lessons(numbers))
    return (
        f'{story_html(COMPARE_HOOK, COMPARE_REST)}'
        f'<h2 class="headline">{text_html(page_three_headline(numbers))}</h2>'
        f'{figures.replace('class="figures"', 'class="figures three"')}'
        '<div class="chart-row">'
        f'<img src="{chart_a_src}" alt="Calibration one day before close, Polymarket and Kalshi">'
        f'<div><p class="body">{text_html(page_three_body(numbers))}</p>'
        f'<p class="side-note">{text_html(note_a)}</p></div></div>'
        '<div class="chart-row">'
        f'<figure><img src="{chart_b_src}" alt="Favourites priced 80 to 90 percent by volume third">'
        f'<figcaption>{text_html(note_b)}</figcaption></figure>'
        f'<div class="learned"><h3>What I learned</h3><ul>{lessons}</ul></div></div>'
        f'<p class="limits"><strong>Limits.</strong> {text_html(LIMITS)}</p>'
    )


CHART_THREE_A_SIZE_MM = (116, 82)
CHART_THREE_B_SIZE_MM = (116, 54)


def page_three(data):
    """Page 3: both platforms side by side, what I learned, and the limits."""
    numbers = page_three_numbers(data)
    chart_a = save_chart(platforms_chart(numbers, *CHART_THREE_A_SIZE_MM), "page3_platforms.svg")
    chart_b = save_chart(favourites_chart(numbers, *CHART_THREE_B_SIZE_MM), "page3_favourites.svg")
    return page_three_html(numbers, chart_a, chart_b)


# The pages in order, each with its name for the running head (page 1 carries the big title instead)
PAGES = [(None, page_one), ("The live test", page_two), ("Both platforms", page_three)]


# ---------- the whole poster ----------

CSS = f"""
@page {{ size: A4; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: #fff; }}
body {{ font-family: {FONT}; color: {COLORS["text"]}; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.page {{ width: {PAGE_WIDTH_MM}mm; min-height: 296.5mm; padding: 13mm {PAGE_MARGIN_MM}mm 10mm; display: flex;
         flex-direction: column; break-after: page; }}
.page:last-child {{ break-after: auto; }}
header {{ border-bottom: 2.5pt solid {COLORS["blue"]}; padding-bottom: 3mm; margin-bottom: 4mm; }}
.running-head {{ display: flex; justify-content: space-between; font-size: 10pt; font-weight: 700;
                 border-bottom: 2.5pt solid {COLORS["blue"]}; padding-bottom: 2mm; margin-bottom: 5mm; }}
.running-head .name {{ color: {COLORS["blue"]}; }}
h1 {{ font-size: 31pt; line-height: 1.08; letter-spacing: -0.015em; margin: 0 0 2.5mm; font-weight: 700; }}
.story {{ font-size: 11.5pt; line-height: 1.45; margin: 0; }}
.story .hook {{ font-size: 13.5pt; font-weight: 700; }}
.section-label {{ font-size: 9pt; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
                  color: {COLORS["blue"]}; margin-bottom: 2mm; }}
.steps {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 4mm; margin-bottom: 5mm; }}
.step {{ border-top: 3pt solid {COLORS["blue"]}; padding-top: 2.5mm; }}
.step-number {{ font-size: 20pt; font-weight: 700; color: {COLORS["blue"]}; line-height: 1; }}
.step-title {{ font-size: 11.5pt; font-weight: 700; margin: 1.5mm 0 1mm; }}
.step-text {{ font-size: 9.5pt; line-height: 1.32; }}
.headline {{ font-size: 19pt; line-height: 1.2; margin: 0 0 4mm; font-weight: 700; letter-spacing: -0.005em; }}
.story + .headline {{ margin-top: 5mm; }}
.deck {{ font-size: 11.5pt; line-height: 1.4; margin: -2mm 0 5mm; }}
.key-row {{ display: grid; grid-template-columns: 1fr 72mm; gap: 6mm; align-items: start; margin-bottom: 3mm; }}
.figures {{ display: grid; grid-template-columns: 0.8fr 1fr 1fr; gap: 4mm; }}
.figure .value {{ font-size: 31pt; white-space: nowrap; font-weight: 700; line-height: 1; letter-spacing: -0.02em; }}
.figure.highlight .value {{ color: {COLORS["bright"]}; }}
.figure.navy .value {{ color: {COLORS["navy"]}; }}
.figures.three {{ grid-template-columns: repeat(3, 1fr); gap: 8mm; margin-bottom: 5mm; }}
.figures.four {{ grid-template-columns: 1.05fr 0.9fr 1fr 1.1fr; gap: 6mm; margin-bottom: 5mm; }}
.figure .value small {{ font-size: 17pt; letter-spacing: 0; }}
.progress {{ height: 4mm; border: 1.2pt solid {COLORS["blue"]}; margin-top: 2mm; }}
.progress span {{ display: block; height: 100%; background: {COLORS["blue"]}; }}
.figure .label {{ font-size: 9.5pt; line-height: 1.3; margin-top: 1.5mm; }}
.body {{ font-size: 9.8pt; line-height: 1.38; margin: 0; }}
.pointer {{ font-weight: 700; color: {COLORS["blue"]}; white-space: nowrap; }}
.bottom-line {{ font-size: 10.5pt; line-height: 1.35; font-weight: 700; margin: 4mm 0 0; padding-left: 3mm;
                border-left: 3pt solid {COLORS["blue"]}; }}
.chart-row {{ display: grid; grid-template-columns: {CHART_TWO_A_SIZE_MM[0]}mm 1fr; gap: 6mm; align-items: start;
              margin-bottom: 4mm; }}
.chart-row img {{ width: 100%; display: block; }}
.side-note {{ font-size: 8.2pt; line-height: 1.35; margin: 3mm 0 0; }}
.learned {{ border-top: 3pt solid {COLORS["blue"]}; padding-top: 2.5mm; }}
.learned h3 {{ font-size: 12.5pt; margin: 0 0 2mm; }}
.learned ul {{ margin: 0; padding-left: 4.5mm; font-size: 9.8pt; line-height: 1.38; }}
.learned li {{ margin-bottom: 1.8mm; }}
.limits {{ font-size: 9.8pt; line-height: 1.38; margin: 0 0 3mm; border-top: 1.2pt solid {COLORS["blue"]};
           padding-top: 2mm; }}
figure {{ margin: 0 0 3mm; }}
figure img {{ width: 100%; display: block; }}
figcaption {{ font-size: 8.2pt; line-height: 1.35; margin-top: 1mm; }}
footer {{ margin-top: auto; border-top: 1.2pt solid {COLORS["blue"]}; padding-top: 2.5mm; display: flex;
          justify-content: space-between; font-size: 9.5pt; }}
footer .author {{ font-weight: 700; }}
footer a {{ color: inherit; text-decoration: none; }}
"""


def poster_html(pages):
    """The pages as one self-contained HTML document (images still as file links)."""
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>{html.escape(TITLE)}</title>'
            f'<style>{CSS}</style></head><body>{"".join(pages)}</body></html>\n')


def build(output=OUTPUT, keep_html=None):
    data = load_data()
    as_of = pd.Timestamp(data["summary"]["as_of_utc"])
    pages = [page_html(page(data), number, len(PAGES), as_of, name)
             for number, (name, page) in enumerate(PAGES, start=1)]
    page = inline_images(poster_html(pages), DOCS)
    with tempfile.TemporaryDirectory() as folder:
        page_file = Path(folder) / "poster.html"
        page_file.write_text(page, encoding="utf-8")
        if keep_html:
            Path(keep_html).write_text(page, encoding="utf-8")
        print_to_pdf(page_file, output, find_browser())
    printed = page_count(output)
    if printed != len(pages):  # pages may grow (min-height), so a page that overflows adds a PDF page
        raise SystemExit(f"{output.name} has {printed} pages, expected {len(pages)}: a page is too full")
    print(f"Wrote {output.relative_to(PROJECT_ROOT)} ({printed} page{'s' if printed > 1 else ''})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--html", help="also save the HTML page to this file")
    args = parser.parse_args()
    build(keep_html=args.html)
