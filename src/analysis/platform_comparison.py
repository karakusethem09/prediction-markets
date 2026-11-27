"""Polymarket and Kalshi side by side: the same calibration measures, computed the same way on both.

The two platforms hold very different markets (Kalshi's are mostly single sports games open for a few
days), so platform averages compare different kinds of questions. Besides the platform-wide numbers,
every market is therefore put in one of three groups by one text rule (market_group) and the numbers
are repeated within each group.

Report sections (docs/platform_comparison.md):
  1. the two samples
  2. calibration per platform and horizon: Brier score with an event-level 95% interval,
     near-certain prices, calibration curves
  3. the same within like-for-like groups, and how the grouping rule was checked
  4. the Murphy decomposition of the Brier score: miscalibration (reliability) versus how far the
     prices separate what happened from what didn't (resolution) and how uncertain the questions
     were to begin with (uncertainty)
  5. price bands 7 days before close, including 20-30% (historical and in-sample)
  6. a check with only one side of each two-sided game

    python src/analysis/platform_comparison.py

Reads the local database in a read-only session (Kalshi is only loaded there); DATABASE_URL overrides
it. Also reads Polymarket's latest raw market download, if present, for one check of the grouping rule.
Writes CSV tables to docs/data/platform_comparison/, the report, and one chart
(docs/platform_comparison.png). docs/data/platform_comparison/grouping_hand_check.csv is hand-made
input, never written here: markets labelled by reading their question, used to check the rule.
"""
import argparse
import ast
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import psycopg
from plotly.subplots import make_subplots

from analysis.bootstrap import N_BOOT, apply_event_intervals, calibration_error, event_bootstrap, percentile_or_nan
from analysis.calibration import N_BINS, THEMES, calibration_table, price_bin
from analysis.combined_yes_strategy import (
    GROUPS as PRICE_INTERVALS, HORIZON_DAYS as BAND_HORIZON_DAYS, LOCAL_DATABASE_URL, event_keys, markdown_table,
    price_group,
)
from analysis.group_a_deep_dive import SINGLE_GAME as POLYMARKET_SINGLE_GAME
from transform.snapshots import HORIZONS_DAYS

# Kalshi is only in the local database, so that is the default here (not load.postgres's online one)
DATABASE_URL = os.environ.get("DATABASE_URL", LOCAL_DATABASE_URL)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = PROJECT_ROOT / "docs" / "data" / "platform_comparison"
REPORT = PROJECT_ROOT / "docs" / "platform_comparison.md"
FIGURE = PROJECT_ROOT / "docs" / "platform_comparison.png"
HAND_CHECK = OUT_DIR / "grouping_hand_check.csv"  # hand-made input, see the module docstring

PLATFORMS = {"polymarket": "Polymarket", "kalshi": "Kalshi"}
GROUPS = {"single_game": "Single game or match", "other_sports": "Other sports", "not_sports": "Not sports"}
NEAR_CERTAIN = 0.01  # a price of 99% or more, or 1% or less
MIN_EVENTS = 30  # fewer events than this (the bootstrap resamples events): too few to say anything
LONG_SHOT = PRICE_INTERVALS["A"]  # the 20-30% interval of the earlier long-shot study, lower bound included
FAVOURITES = (0.80, 0.90)  # the price band used for the volume check in the limitations
SEED = 0
# Chart colors: Polymarket keeps the blue of the project's other charts, Kalshi gets the next
# categorical hue. Both pass the palette checks (lightness, chroma, colour-blind separation, contrast).
SERIES = {"light": {"polymarket": THEMES["light"]["series"], "kalshi": "#eb6834"},
          "dark": {"polymarket": THEMES["dark"]["series"], "kalshi": "#d95926"}}
MARKERS = {"polymarket": "circle", "kalshi": "square"}  # so the two never depend on colour alone


# ---------- grouping: one rule for both platforms ----------

# A single game or match. Starts from group_a_deep_dive's rule, which was written from Polymarket's
# wording ("A vs. B", "win on <date>", a spread "(-1.5)", "O/U"), and adds the wording Kalshi uses for
# the same kinds of market. Every pattern is applied to both platforms.
SINGLE_GAME_WORDING = re.compile("|".join([
    POLYMARKET_SINGLE_GAME.pattern,
    r"\bat\b[^?]*\bwinner\b",  # "Dallas at Denver Winner?"
    r"\bat\b[^?]*: (?:total|spread)\b",  # "Michigan at Arizona: Total Points"
    r"\bwins by (?:over|more than) \d",  # "Pittsburgh wins by over 3.5 points?"
    r"\bwins by (?:KO|TKO|submission|decision)",  # how a fight is won
    r"\b(?:over|under) \d+\.5 (?:points?|goals?|runs?)\b",  # "Will over 2.5 goals be scored?"
    r"\bboth teams (?:to )?score\b",
    r"\b(?:final|exact) score\b",
    r"\btie is the result\b",
    r"^[^:]{2,40}: \d\+ (?:goals?|touchdowns?)",  # "Erling Haaland: 1+ goals"
    r"\bwin in (?:regulation|extra time|penalt)",
    r"\b(?:1st|2nd|first|second) half\b",
    r"\bat halftime\b",
    r"\bto advance\b",  # "USA vs Belgium: To Advance"
    r"^[^?:,]{2,60} wins$",  # Kalshi names one side of a game as just "Philadelphia wins"
]), re.IGNORECASE)
# Head-to-head wording that still covers several games: a playoff series
SEVERAL_GAMES = re.compile(r"\bseries\b|\b(?:NBA|NHL|MLB) Playoffs\b.*\bto advance\b", re.IGNORECASE)
# Any other sports question: leagues, competitions, awards, tournaments, transfers, esports
SPORTS_WORDING = re.compile(r"\b(?:" + "|".join([
    r"NBA|WNBA|NFL|MLB|NHL|MLS|NCAA|UFC|PGA|LPGA|ATP|WTA|FIFA|UEFA|IPL|NASCAR|F1|MMA",
    r"Formula 1|Grand Prix|Super Bowl|Stanley Cup|World Series|World Cup|Champions League|Europa League",
    r"Conference League|Premier League|EPL|La Liga|Serie A|Bundesliga|Ligue 1|Eredivisie|Copa|Euros|Euro 20\d\d",
    r"Ballon [Dd][’']Or|Golden (?:Ball|Boot)|Heisman|MVP|Rookie of the Year|ROTY|Cy Young|Coach of the Year",
    r"Defensive Player|Sixth Man|Most Improved|Wimbledon|Grand Slam|Roland Garros|Indian Wells",
    r"[A-Z0-9][\w&.']* Open(?! Market)",  # "Australian Open", "3M Open", not "Federal Open Market"
    r"Masters|Ryder Cup|Presidents Cup|Cup|CUP|Classic|Invitational|Pro-Am|Tournament|tournament|DP World Tour",
    r"LIV Golf|(?:Para)?[Oo]lympics?|Hockey|Tour de France|March Madness|Final Four",
    r"College (?:Football|Basketball|Baseball)|Round of \d+|Second Round|Semifinals?|Quarterfinals?",
    r"Playoffs?|Finals|Championship|(?:Eastern|Western) Conference|AFC|NFC|Pro (?:Football|Basketball|Baseball|Hockey)",
    r"Home ?[Rr]un Derby|3-Point Contest|All-Star|Drivers'? Champion|Constructors'? Champion|Fantasy|Draft",
    r"Head Coach|next team|play for|sign with|be traded|relegated|relegation|cricket|T20|boxing|fight|wins against",
    r"League of Legends|LoL|Valorant|Counter-Strike|CS2|Dota|esports|League Worlds|IEM",
]) + r")\b")
# Questions that mention sport but aren't decided by play: adverts, shows, attendance, debates, elections
NOT_ABOUT_PLAY = re.compile(r"\b(?:attend|halftime show|run an ad|perform(?:ed)? (?:at|by)|debates?|election|"
                            r"opening weekend|box office)\b", re.IGNORECASE)

GROUP_RULE = (
    "Applied to each market's question text, identically on both platforms (Kalshi's `category` is not used "
    "by the rule, only to check it):\n\n"
    "- **Single game or match:** the question names one game, match or fight, or something decided within one: "
    "`A vs. B`, `A at B Winner?`, `Will A win on <date>?`, a bare `Philadelphia wins`, point spreads, totals "
    "(`O/U 2.5`, `over 45.5 points`), exact scores, both teams to score, halves, `to advance`, a player's "
    "goals in a match. Wording that names a playoff **series** is not a single game.\n"
    "- **Other sports:** not a single game, but names a league, competition, award, tournament, transfer or "
    "esport (NBA, World Cup, Champions League, MVP, Masters, `Championship`, `Draft`, `play for`, ...).\n"
    "- **Not sports:** everything else, including questions that mention sport without being decided by play "
    "(adverts during the Super Bowl, halftime shows, who attends a game, debates, elections).\n\n"
    "Season-long futures that end in one final game (e.g. the Super Bowl winner) count as other sports, and so "
    "do golf tournaments and races (many competitors over one or more days). Esports matches count as sport, as "
    "on Kalshi. The rule was written by reading questions from both platforms, before any of the results below "
    "were computed."
)


def market_group(questions):
    """'single_game', 'other_sports' or 'not_sports' for each question (see GROUP_RULE)."""
    questions = questions.fillna("").astype(str)
    game_wording = questions.str.contains(SINGLE_GAME_WORDING)
    sports = (game_wording | questions.str.contains(SPORTS_WORDING)) & ~questions.str.contains(NOT_ABOUT_PLAY)
    single_game = sports & game_wording & ~questions.str.contains(SEVERAL_GAMES)
    return pd.Series(np.select([single_game, sports], ["single_game", "other_sports"], "not_sports"),
                     index=questions.index)


# ---------- data ----------

def read_frame(conn, sql):
    cursor = conn.execute(sql)
    return pd.DataFrame(cursor.fetchall(), columns=[c.name for c in cursor.description])


def load_tables(database_url=DATABASE_URL):
    """Every market and every snapshot (read-only session), typed for the analysis."""
    with psycopg.connect(database_url) as conn:
        conn.read_only = True  # the database refuses any write in this session
        markets = read_frame(conn, "SELECT market_id, platform, event_id, question, category, open_time, "
                                   "close_time, outcome, volume_usd FROM markets")
        snapshots = read_frame(conn, "SELECT market_id, horizon_days, price FROM snapshots")
    for column in ["open_time", "close_time"]:
        markets[column] = pd.to_datetime(markets[column], utc=True)
    markets["outcome"] = markets["outcome"].astype(int)
    markets["volume_usd"] = markets["volume_usd"].astype(float)
    snapshots["horizon_days"] = snapshots["horizon_days"].astype(int)
    snapshots["price"] = snapshots["price"].astype(float)
    return markets, snapshots


# How a question names one side of a game: "Philadelphia wins", "Arizona vs Los Angeles C game: Arizona wins?",
# "Will A win the A vs B match?", "Will A win on 2026-05-01?". The rest of the wording is the game.
NAMED_SIDE = [re.compile(r"^(?:(?P<game>.+): )?(?P<side>[^:?]+?) wins\??$", re.IGNORECASE),
              re.compile(r"^Will (?:the )?(?P<side>.+?) win (?:the )?(?P<game>.+)$", re.IGNORECASE)]
# A game-winner title that names both sides; Kalshi gives both sides' markets this same title
GAME_WINNER_TITLE = re.compile(r"^(?:game \d+: )?.+ (?:vs\.?|at) .+ winner\??$", re.IGNORECASE)


def named_side(question):
    """(game, side) when the question names one side of a game, else (question, None); lower case, single spaces."""
    question = " ".join(str(question).split()).lower()
    for pattern in NAMED_SIDE:
        match = pattern.match(question)
        if match:
            return match.group("game") or "", match.group("side")
    return question, None


def two_sides_of_one_game(questions):
    """Whether two questions are the two sides of one game, judged from their wording alone: each names a
    different side with otherwise the same wording, or both carry the same game-winner title."""
    (game_a, side_a), (game_b, side_b) = (named_side(q) for q in questions)
    if side_a is not None and side_b is not None:
        return game_a == game_b and side_a != side_b
    return side_a is None and side_b is None and game_a == game_b and bool(GAME_WINNER_TITLE.match(game_a))


def two_sided_pairs(markets):
    """True for the markets of a *two-sided pair*: an event with exactly two markets in the sample, both single
    games by market_group, whose questions are the two sides of one game (two_sides_of_one_game). Kalshi lists
    each side of a game as its own yes/no market; Polymarket usually has one market per game.

    Structural only: results are never used (pair_results reports them as a check). Not pairs: two lines of
    one spread or total, a moneyline next to a spread, a game next to one of its maps, or two titles that word
    the same game differently.
    """
    events = event_keys(markets)
    keys = [markets["platform"], events]
    size = markets.groupby(keys)["market_id"].transform("size")
    all_games = markets["group"].eq("single_game").groupby(keys).transform("all")
    candidates = markets[size.eq(2) & all_games]
    sides = candidates.groupby([candidates["platform"], event_keys(candidates)])["question"].agg(
        lambda questions: two_sides_of_one_game(list(questions)))
    return pd.MultiIndex.from_arrays(keys).isin(sides[sides].index)


def pair_results(markets):
    """A check of the pair definition, never part of it: per platform, how many two-sided pairs had results
    summing to 1 (one side won), 0 (neither, e.g. a draw) or 2."""
    pairs = markets[markets["two_sided_pair"]]
    wins = pairs.groupby([pairs["platform"], pairs["event"]])["outcome"].sum()
    table = wins.groupby(level="platform").value_counts().unstack(fill_value=0)
    return table.reindex(index=list(PLATFORMS), columns=[1, 0, 2], fill_value=0)


def prepare(markets, snapshots):
    """Markets with their group, and snapshots with the market details the analysis needs."""
    markets = markets.assign(group=market_group(markets["question"]), event=event_keys(markets))
    markets["two_sided_pair"] = two_sided_pairs(markets)  # needs the group
    columns = ["market_id", "platform", "event_id", "event", "question", "outcome", "volume_usd", "group",
               "two_sided_pair"]
    data = snapshots.merge(markets[columns], on="market_id", validate="many_to_one")
    return markets, data


def one_side_of_each_pair(data):
    """The snapshots with only one market of every two-sided pair: at each horizon the first by market_id, a
    choice that ignores prices and results. Every other market is kept."""
    pairs = data[data["two_sided_pair"]].sort_values("market_id").drop_duplicates(["horizon_days", "event"])
    return pd.concat([data[~data["two_sided_pair"]], pairs], ignore_index=True)


def other_side_of_long_shots(data, platform="kalshi", horizon=BAND_HORIZON_DAYS):
    """Of the snapshots in the 20-30% band: how many are one side of a two-sided pair whose other side is also
    priced at this horizon, and how many of those other sides sit in the 70-80% band."""
    snapshots = data[(data["platform"] == platform) & (data["horizon_days"] == horizon)]
    band = snapshots[in_long_shot_band(snapshots["price"])]
    sides = snapshots.loc[snapshots["two_sided_pair"], ["event", "market_id", "price"]]
    other = band[["event", "market_id"]].merge(sides, on="event", suffixes=("", "_other"))
    other = other[other["market_id"] != other["market_id_other"]]
    in_70_80 = (other["price"] >= 1 - LONG_SHOT[1]) & (other["price"] < 1 - LONG_SHOT[0])
    return {"band": len(band), "other_side_priced": len(other), "other_side_in_70_80": int(in_70_80.sum())}


def pair_sides(data, platform="kalshi", horizon=1):
    """Brier score of the first and of the second side (by market_id) of every two-sided pair with both sides
    priced at this horizon: nearly equal when one side's price is close to 1 minus the other's."""
    pairs = data[(data["platform"] == platform) & (data["horizon_days"] == horizon) & data["two_sided_pair"]]
    pairs = pairs[pairs.groupby("event")["market_id"].transform("size") == 2].sort_values("market_id")
    squared = (pairs["price"] - pairs["outcome"]) ** 2
    first = ~pairs["event"].duplicated()
    return {"events": int(first.sum()), "first": squared[first].mean(), "second": squared[~first].mean()}


# ---------- event-level resampling ----------

def platform_seed(platform):
    """Each platform's own random stream, derived from SEED: the two platforms are resampled independently, so
    an interval for a difference between them is honest, and every run gives the same numbers."""
    return np.random.SeedSequence(SEED, spawn_key=(list(PLATFORMS).index(platform),))


def event_resamples(events, n_boot=N_BOOT, seed=SEED):
    """Resample whole events with replacement, as analysis/bootstrap.py does. seed: an int or a SeedSequence
    (see platform_seed).

    Returns (codes, draws): each row's event number, and draws[b, e] = how often event e was drawn in
    resample b. A market counts as often as its event was drawn.
    """
    codes, uniques = pd.factorize(pd.Series(events).reset_index(drop=True))
    n = len(uniques)
    rng = np.random.default_rng(seed)
    draws = np.stack([np.bincount(rng.integers(0, n, n), minlength=n) for _ in range(n_boot)]).astype(np.int32)
    return codes, draws


def per_event(codes, n_events, values):
    return np.bincount(codes, weights=np.asarray(values, dtype=float), minlength=n_events)


def resampled_ratio(codes, draws, numerator, denominator):
    """sum(numerator) / sum(denominator) in every resample: e.g. the Brier score with numerator = squared
    error and denominator = 1 per market. NaN in a resample where the denominator is 0."""
    n = draws.shape[1]
    with np.errstate(invalid="ignore", divide="ignore"):
        return (draws @ per_event(codes, n, numerator)) / (draws @ per_event(codes, n, denominator))


def interval(values):
    return percentile_or_nan(values, 2.5), percentile_or_nan(values, 97.5)


# ---------- the Murphy decomposition ----------

def decomposition_from_bins(size, price_sum, outcome_sum):
    """Reliability, resolution and uncertainty from per-bucket totals (last axis = buckets; any leading
    axes, e.g. bootstrap resamples, are kept).

    With n_k markets in bucket k, average price f_k and happened rate o_k, and o the overall rate:
      reliability = sum n_k (f_k - o_k)^2 / N   how far prices are from what happened (0 = calibrated)
      resolution  = sum n_k (o_k - o)^2 / N     how much the buckets' outcomes differ from the overall rate
      uncertainty = o (1 - o)                   set by the YES rate alone: the score of always forecasting o
    """
    size, price_sum, outcome_sum = (np.asarray(a, dtype=float) for a in (size, price_sum, outcome_sum))
    total = size.sum(axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        base_rate = outcome_sum.sum(axis=-1) / total
        mean_price = np.where(size > 0, price_sum / size, 0.0)
        rate = np.where(size > 0, outcome_sum / size, 0.0)
        reliability = (size * (mean_price - rate) ** 2).sum(axis=-1) / total
        resolution = (size * (rate - np.expand_dims(base_rate, -1)) ** 2).sum(axis=-1) / total
    return reliability, resolution, base_rate * (1 - base_rate)


def murphy_decomposition(prices, outcomes, n_bins=N_BINS):
    """Brier score = reliability - resolution + uncertainty, exactly, for the *binned* Brier score:
    the one where every price is replaced by its bucket's average price. The ordinary Brier score adds a
    small within-bucket term (prices differ within a bucket), reported as within_bin.

    identity_gap = reliability - resolution + uncertainty - binned Brier, with the binned Brier computed
    market by market, so it checks the formula numerically (it should be ~1e-16).
    """
    prices, outcomes = np.asarray(prices, dtype=float), np.asarray(outcomes, dtype=float)
    bins = price_bin(prices, n_bins)
    size = np.bincount(bins, minlength=n_bins)
    price_sum = np.bincount(bins, weights=prices, minlength=n_bins)
    reliability, resolution, uncertainty = decomposition_from_bins(
        size, price_sum, np.bincount(bins, weights=outcomes, minlength=n_bins))
    bucket_price = price_sum / np.maximum(size, 1)
    binned_brier = np.mean((bucket_price[bins] - outcomes) ** 2)
    brier = np.mean((prices - outcomes) ** 2)
    return {"brier": brier, "binned_brier": binned_brier, "reliability": reliability, "resolution": resolution,
            "uncertainty": uncertainty, "identity_gap": reliability - resolution + uncertainty - binned_brier,
            "within_bin": brier - binned_brier}


# ---------- summaries ----------

def is_near_certain(prices):
    prices = np.asarray(prices, dtype=float)
    return (prices >= 1 - NEAR_CERTAIN) | (prices <= NEAR_CERTAIN)


def resampled_scores(cell, n_boot=N_BOOT, seed=SEED):
    """The Brier score, the Brier score without near-certain prices, and the decomposition's parts in each of
    n_boot event resamples (a dict of arrays)."""
    prices, outcomes = cell["price"].to_numpy(dtype=float), cell["outcome"].to_numpy(dtype=float)
    near, ones = is_near_certain(prices), np.ones(len(cell))
    squared = (prices - outcomes) ** 2
    codes, draws = event_resamples(event_keys(cell), n_boot, seed)
    # Totals per event and price bucket, so the decomposition can be recomputed in every resample
    bins, n_events = price_bin(prices), draws.shape[1]
    def by_event_and_bucket(values):
        return np.bincount(codes * N_BINS + bins, weights=values, minlength=n_events * N_BINS).reshape(n_events, N_BINS)
    reliability, resolution, uncertainty = decomposition_from_bins(
        draws @ by_event_and_bucket(ones), draws @ by_event_and_bucket(prices), draws @ by_event_and_bucket(outcomes))
    brier = resampled_ratio(codes, draws, squared, ones)
    return {"brier": brier, "brier_rest": resampled_ratio(codes, draws, squared * ~near, ~near),
            "reliability": reliability, "resolution": resolution, "uncertainty": uncertainty,
            "within_bin": brier - (reliability - resolution + uncertainty)}


def calibration_summary(cell, n_boot=N_BOOT, seed=SEED):
    """The headline numbers for one set of snapshots (e.g. one platform at one horizon), with 95% intervals
    from resampling whole events. Returns (row, resamples).

    Reliability and resolution are pushed up by chance (random noise in a bucket's YES rate looks like
    miscalibration, and like resolution). *_noise is the bootstrap's estimate of that push: the average
    resampled value minus the estimate. A reliability no bigger than its noise is as calibrated as this
    sample can tell.
    """
    row = {"markets": len(cell), "events": event_keys(cell).nunique() if len(cell) else 0}
    row["too_small"] = row["events"] < MIN_EVENTS
    if cell.empty:
        return row, None
    prices, outcomes = cell["price"].to_numpy(dtype=float), cell["outcome"].to_numpy(dtype=float)
    near = is_near_certain(prices)
    boot = resampled_scores(cell, n_boot, seed)
    parts = murphy_decomposition(prices, outcomes)
    row.update({
        "mean_price": prices.mean(), "yes_rate": outcomes.mean(), "yes_rate_minus_price": outcomes.mean() - prices.mean(),
        "brier": parts["brier"], "brier_low": interval(boot["brier"])[0], "brier_high": interval(boot["brier"])[1],
        "near_certain": int(near.sum()), "near_certain_share": near.mean(), "rest_markets": int((~near).sum()),
        "brier_rest": ((prices - outcomes)[~near] ** 2).mean() if (~near).any() else np.nan,
        "brier_rest_low": interval(boot["brier_rest"])[0], "brier_rest_high": interval(boot["brier_rest"])[1],
        "calibration_error": calibration_error(prices, outcomes),
        "reliability": parts["reliability"], "reliability_noise": np.mean(boot["reliability"]) - parts["reliability"],
        "resolution": parts["resolution"], "resolution_noise": np.mean(boot["resolution"]) - parts["resolution"],
        "uncertainty": parts["uncertainty"], "binned_brier": parts["binned_brier"],
        "identity_gap": parts["identity_gap"], "within_bin": parts["within_bin"],
    })
    return row, boot


def summary_table(data, groups=("all",), n_boot=N_BOOT):
    """One calibration_summary row per platform, group ('all' = every market) and horizon.
    Returns (table, resamples keyed by (platform, group, horizon))."""
    rows, resamples = [], {}
    for platform in PLATFORMS:
        for group in groups:
            for horizon in HORIZONS_DAYS:
                keep = (data["platform"] == platform) & (data["horizon_days"] == horizon)
                if group != "all":
                    keep &= data["group"] == group
                row, boot = calibration_summary(data[keep], n_boot=n_boot, seed=platform_seed(platform))
                rows.append({"platform": platform, "group": group, "horizon_days": horizon, **row})
                resamples[(platform, group, horizon)] = boot
    return pd.DataFrame(rows), resamples


def gap_table(table, resamples, group="all"):
    """Kalshi minus Polymarket per horizon: the Brier gap and its split into reliability, resolution,
    uncertainty and the within-bucket term (they add up to the gap). Resolution lowers the Brier score, so its
    share of the gap is minus the difference in resolution. 95% intervals from the two platforms' independent
    event resamples."""
    signs = {"brier": 1, "reliability": 1, "resolution": -1, "uncertainty": 1, "within_bin": 1}
    rows = []
    for h in HORIZONS_DAYS:
        k, p = resamples.get(("kalshi", group, h)), resamples.get(("polymarket", group, h))
        if k is None or p is None:
            continue
        k_row = table[(table.platform == "kalshi") & (table.group == group) & (table.horizon_days == h)].iloc[0]
        p_row = table[(table.platform == "polymarket") & (table.group == group) & (table.horizon_days == h)].iloc[0]
        row = {"group": group, "horizon_days": h}
        for part, sign in signs.items():
            row[part] = sign * (k_row[part] - p_row[part])
            row[f"{part}_low"], row[f"{part}_high"] = interval(sign * (k[part] - p[part]))
        rows.append(row)
    return pd.DataFrame(rows)


def curves_and_slopes(data, groups=("all",), n_boot=N_BOOT):
    """Calibration curves (10 price buckets, 95% event-bootstrap intervals) and the calibration slope and
    error with their intervals, from analysis/bootstrap.py, per platform, group and horizon."""
    curves, slopes = [], []
    for platform in PLATFORMS:
        for group in groups:
            part = data[data["platform"] == platform]
            if group != "all":
                part = part[part["group"] == group]
            if part.empty:
                continue
            summary, bins = event_bootstrap(part, n_boot=n_boot, seed=SEED)
            curve = apply_event_intervals(calibration_table(part), bins)
            curves.append(curve.assign(platform=platform, group=group))
            slopes.append(summary.assign(platform=platform, group=group))
    curve_columns = ["platform", "group", "horizon_days", "bin", "bin_label", "markets", "happened", "avg_price",
                     "happened_rate", "ci_low", "ci_high"]
    return pd.concat(curves, ignore_index=True)[curve_columns], pd.concat(slopes, ignore_index=True)


def band_row(part, n_boot=N_BOOT, seed=SEED):
    """How often YES happened in a set of snapshots against its average price, and the return of buying one
    YES share at each snapshot price and holding it to the result (no fees, no spread), with 95% intervals."""
    row = {"markets": len(part), "events": event_keys(part).nunique() if len(part) else 0}
    row["too_small"] = row["events"] < MIN_EVENTS
    if part.empty:
        return row
    prices, outcomes = part["price"].to_numpy(dtype=float), part["outcome"].to_numpy(dtype=float)
    codes, draws = event_resamples(event_keys(part), n_boot, seed)
    profit = outcomes - prices
    edge_low, edge_high = interval(resampled_ratio(codes, draws, profit, np.ones(len(part))))
    roi_low, roi_high = interval(resampled_ratio(codes, draws, profit, prices))
    row.update({"wins": int(outcomes.sum()), "yes_rate": outcomes.mean(), "mean_price": prices.mean(),
                "yes_rate_minus_price": profit.mean(), "yes_rate_minus_price_low": edge_low,
                "yes_rate_minus_price_high": edge_high,
                "roi": profit.sum() / prices.sum() if prices.sum() > 0 else np.nan,  # all free: no return to speak of
                "roi_low": roi_low, "roi_high": roi_high})
    return row


def price_bands(data, horizon=BAND_HORIZON_DAYS, n_boot=N_BOOT):
    """Per platform and 10-point price band at one horizon. A band includes its lower bound and excludes its
    upper one (the 0.20-0.30 band is [0.20, 0.30)); a price of exactly 1.0 counts in the top band."""
    rows = []
    for platform in PLATFORMS:
        part = data[(data["platform"] == platform) & (data["horizon_days"] == horizon)]
        bands = price_bin(part["price"])
        for band in range(N_BINS):
            rows.append({"platform": platform, "horizon_days": horizon, "band": band,
                         "band_low": band / N_BINS, "band_high": (band + 1) / N_BINS,
                         **band_row(part[bands == band], n_boot=n_boot, seed=platform_seed(platform))})
    return pd.DataFrame(rows)


def in_long_shot_band(prices):
    """[0.20, 0.30): the interval of the earlier long-shot study (combined_yes_strategy's Group A)."""
    return pd.Series(prices).map(price_group).eq("A").to_numpy()


def long_shot_rows(data, horizon=BAND_HORIZON_DAYS, n_boot=N_BOOT):
    """The [0.20, 0.30) band per platform, for all markets and for each group."""
    rows = []
    for platform in PLATFORMS:
        part = data[(data["platform"] == platform) & (data["horizon_days"] == horizon)]
        band = part[in_long_shot_band(part["price"])]
        for group in ["all", *GROUPS]:
            piece = band if group == "all" else band[band["group"] == group]
            rows.append({"platform": platform, "group": group, "horizon_days": horizon,
                         **band_row(piece, n_boot=n_boot, seed=platform_seed(platform))})
    return pd.DataFrame(rows)


def favourites_by_volume(data, horizon=1, band=FAVOURITES, n_boot=N_BOOT):
    """Single games priced in `band` at one horizon, split into thirds of the market's final traded volume:
    does the YES rate depend on volume that was mostly traded after the snapshot?"""
    rows = []
    for platform in PLATFORMS:
        games = data[(data["platform"] == platform) & (data["horizon_days"] == horizon) & (data["group"] == "single_game")]
        # Ranked first, so equal volumes can't make two thirds share an edge
        thirds = (pd.qcut(games["volume_usd"].rank(method="first"), 3, labels=["lowest", "middle", "highest"])
                  if len(games) >= 3 else pd.Series("lowest", index=games.index))
        in_band = (games["price"] >= band[0]) & (games["price"] < band[1])
        for third in ["lowest", "middle", "highest"]:
            rows.append({"platform": platform, "horizon_days": horizon, "volume_third": third,
                         **band_row(games[in_band & (thirds == third)], n_boot=n_boot, seed=platform_seed(platform))})
    return pd.DataFrame(rows)


def sample_description(markets, data):
    """Per platform: what the markets look like and how many snapshots each horizon has."""
    rows = []
    years = sorted(markets["close_time"].dt.year.unique())
    for platform in PLATFORMS:
        m = markets[markets["platform"] == platform]
        s = data[data["platform"] == platform]
        days_open = (m["close_time"] - m["open_time"]).dt.total_seconds() / 86_400
        row = {"platform": platform, "markets": len(m), "events": m["event"].nunique(),
               "first_close": m["close_time"].min(), "last_close": m["close_time"].max(),
               "median_days_open": days_open.median(), "median_volume_usd": m["volume_usd"].median(),
               "yes_rate": m["outcome"].mean(), "two_sided_pair_markets": int(m["two_sided_pair"].sum()),
               "markets_without_snapshot": int((~m["market_id"].isin(s["market_id"])).sum())}
        row.update({f"snapshots_{h}d": int((s["horizon_days"] == h).sum()) for h in HORIZONS_DAYS})
        row.update({f"markets_{g}": int((m["group"] == g).sum()) for g in GROUPS})
        row.update({f"closed_{y}": int((m["close_time"].dt.year == y).sum()) for y in years})
        row["closed_2025_or_later"] = int((m["close_time"].dt.year >= 2025).sum())
        rows.append(row)
    return pd.DataFrame(rows)


# ---------- checking the grouping rule ----------

def kalshi_category_check(markets):
    """Kalshi's own category (Sports or not) against the rule's groups: an independent label for the
    sports / not-sports half of the rule."""
    kalshi = markets[markets["platform"] == "kalshi"]
    label = np.where(kalshi["category"].eq("Sports"), "Sports", "Other categories")
    return (pd.crosstab(label, kalshi["group"]).reindex(columns=list(GROUPS), fill_value=0)
            .rename_axis("label").reset_index())


def polymarket_game_labels(raw_markets):
    """market_id -> whether Polymarket itself marks the market as a game line: a sportsMarketType
    (moneyline, spreads, totals, ...) or an event with a gameId. Older markets predate these fields."""
    rows = []
    for market in raw_markets:
        events = market.get("events") or []
        if isinstance(events, str):  # saved as text
            events = ast.literal_eval(events) if "gameId" in events else []
        has_game = any(event.get("gameId") for event in events if isinstance(event, dict))
        rows.append({"market_id": f"poly:{market['id']}", "exchange_game": bool(market.get("sportsMarketType")) or has_game})
    return pd.DataFrame(rows, columns=["market_id", "exchange_game"]).drop_duplicates("market_id")


def polymarket_game_check(markets, labels):
    """Polymarket's game marker against the rule's groups, plus the markets themselves (None, None when the
    raw download isn't available)."""
    if labels is None:
        return None, None
    poly = markets[markets["platform"] == "polymarket"].merge(labels, on="market_id", how="left")
    poly["label"] = np.where(poly["exchange_game"].fillna(False).astype(bool), "Marked as a game", "Not marked")
    table = (pd.crosstab(poly["label"], poly["group"]).reindex(columns=list(GROUPS), fill_value=0)
             .rename_axis("label").reset_index())
    return table, poly


def hand_check(hand_labels):
    """The rule against hand-made labels: per sample and platform, how many were checked and how many the
    rule got wrong, plus the disagreements themselves."""
    if hand_labels is None:
        return None, None
    checked = hand_labels.assign(rule_group=market_group(hand_labels["question"]))
    checked["agrees"] = checked["rule_group"] == checked["hand_group"]
    summary = (checked.groupby(["sample", "platform"])["agrees"].agg(checked="size", agree="sum").reset_index()
               .assign(disagree=lambda t: t["checked"] - t["agree"]))
    return summary, checked[~checked["agrees"]]


def load_hand_labels(path=HAND_CHECK):
    return pd.read_csv(path) if path.exists() else None


def load_polymarket_raw():
    """The latest raw Polymarket market download and its folder name, or (None, None) if there is none."""
    from extract.polymarket import load_markets  # platform-specific reading
    from transform.normalize import POLYMARKET_MARKETS_DIR
    folders = sorted(d for d in POLYMARKET_MARKETS_DIR.iterdir() if d.is_dir()) if POLYMARKET_MARKETS_DIR.exists() else []
    return (load_markets(folders[-1]), folders[-1].name) if folders else (None, None)


# ---------- the chart ----------

def comparison_figure(curves, theme="light"):
    """Both platforms' calibration curves, one chart per horizon, with 95% event-bootstrap intervals."""
    c, colors = THEMES[theme], SERIES[theme]
    horizons = sorted(curves["horizon_days"].unique())
    titles = []
    for h in horizons:
        counts = " · ".join(f"{name} {curves.loc[(curves.horizon_days == h) & (curves.platform == p), 'markets'].sum():,}"
                            for p, name in PLATFORMS.items())
        titles.append(f"{h} day{'s' if h > 1 else ''} before close<br><span style='font-size:11px'>{counts}</span>")
    fig = make_subplots(rows=1, cols=len(horizons), shared_yaxes=True, subplot_titles=titles, horizontal_spacing=0.04)
    for col, horizon in enumerate(horizons, start=1):
        fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", line=dict(color=c["muted"], width=1),
                                 hoverinfo="skip", showlegend=False), row=1, col=col)
        for platform, name in PLATFORMS.items():
            rows = curves[(curves["horizon_days"] == horizon) & (curves["platform"] == platform)]
            fig.add_trace(go.Scatter(
                x=rows["avg_price"], y=rows["happened_rate"], mode="lines+markers", name=name,
                legendgroup=platform, showlegend=col == 1,
                line=dict(color=colors[platform], width=2),
                marker=dict(size=8, symbol=MARKERS[platform], color=colors[platform],
                            line=dict(color=c["surface"], width=2)),
                error_y=dict(type="data", symmetric=False, color=colors[platform], thickness=1, width=0,
                             array=rows["ci_high"] - rows["happened_rate"],
                             arrayminus=rows["happened_rate"] - rows["ci_low"]),
            ), row=1, col=col)
    # The label sits below the diagonal at low prices, where neither platform has points
    fig.add_annotation(x=0.2, y=0.2, ax=0.45, ay=0.07, axref="x", ayref="y", text="Perfect calibration",
                       showarrow=True, arrowhead=0, arrowwidth=1, arrowcolor=c["muted"],
                       font=dict(color=c["text_secondary"], size=12), row=1, col=1)
    axis = dict(range=[0, 1], tickformat=".0%", dtick=0.2, gridcolor=c["grid"], gridwidth=1, zeroline=False,
                showline=True, linecolor=c["axis"], ticks="", tickfont=dict(color=c["muted"]))
    fig.update_xaxes(**axis, title_text="Market price", title_font=dict(color=c["text_secondary"]))
    fig.update_yaxes(**axis)
    fig.update_yaxes(title_text="How often it happened", title_font=dict(color=c["text_secondary"]), row=1, col=1)
    fig.update_layout(
        height=470, margin=dict(l=70, r=20, t=100, b=60), paper_bgcolor=c["surface"], plot_bgcolor=c["surface"],
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=c["text"], size=13),
        legend=dict(orientation="h", x=0, y=1.22, xanchor="left", yanchor="bottom", font=dict(color=c["text_secondary"])),
    )
    return fig


# ---------- the report ----------

def num(value, digits=3):
    return "n/a" if value is None or pd.isna(value) else f"{value:.{digits}f}"


def signed(value, digits=4):
    return "n/a" if value is None or pd.isna(value) else f"{value:+.{digits}f}"


def pct(value, digits=1):
    return "n/a" if value is None or pd.isna(value) else f"{value * 100:.{digits}f}%"


def pts(value, digits=1):
    return "n/a" if value is None or pd.isna(value) else f"{value * 100:+.{digits}f} pts"


def with_interval(value, low, high, fmt=num):
    return f"{fmt(value)} [{fmt(low)}, {fmt(high)}]"


PART_NAMES = {"reliability": "reliability", "resolution": "resolution", "uncertainty": "uncertainty",
              "within_bin": "the within-bucket term"}


def md_text(text):
    """A question safe to quote in Markdown: no stray spaces around it, no table-breaking pipes."""
    return str(text).strip().replace("|", "/")


def cell(table, platform, horizon, group="all"):
    rows = table[(table["platform"] == platform) & (table["horizon_days"] == horizon) & (table["group"] == group)]
    return rows.iloc[0]


def too_small_note(row):
    return f"too small: {row.events} events" if row.too_small else ""


def calibration_rows(table, group_label=False):
    """The summary table as Markdown-ready strings."""
    rows = []
    for r in table.itertuples(index=False):
        row = {"Platform": PLATFORMS[r.platform]}
        if group_label:
            row["Group"] = GROUPS.get(r.group, "All markets")
        row.update({"Horizon": f"{r.horizon_days}d", "Markets": f"{r.markets:,}", "Events": f"{r.events:,}"})
        if r.markets == 0:
            rows.append({**row, "Note": "no markets"})
            continue
        row.update({
            "Brier [95%]": with_interval(r.brier, r.brier_low, r.brier_high),
            "Mean price": pct(r.mean_price), "YES rate": pct(r.yes_rate),
            "Near-certain": f"{r.near_certain:,} ({pct(r.near_certain_share)})",
            "Brier on the rest [95%]": with_interval(r.brier_rest, r.brier_rest_low, r.brier_rest_high),
            "Note": too_small_note(r),
        })
        rows.append(row)
    return pd.DataFrame(rows).fillna("")


def decomposition_rows(table, group_label=False):
    rows = []
    for r in table.itertuples(index=False):
        if r.markets == 0:
            continue
        row = {"Platform": PLATFORMS[r.platform]}
        if group_label:
            row["Group"] = GROUPS.get(r.group, "All markets")
        row.update({
            "Horizon": f"{r.horizon_days}d", "Markets": f"{r.markets:,}", "Brier": num(r.brier, 4),
            "Reliability": num(r.reliability, 4), "of which noise": num(r.reliability_noise, 4),
            "Resolution": num(r.resolution, 4), "Uncertainty": num(r.uncertainty, 4),
            "Binned Brier": num(r.binned_brier, 4), "Rel − Res + Unc − binned": f"{r.identity_gap:.1e}",
            "Within-bucket term": num(r.within_bin, 4),
        })
        if group_label:
            row["Note"] = too_small_note(r)
        rows.append(row)
    return pd.DataFrame(rows)


def gap_rows(gaps):
    def part(r, name):
        return f"{signed(getattr(r, name))} [{signed(getattr(r, f'{name}_low'))}, {signed(getattr(r, f'{name}_high'))}]"
    return pd.DataFrame([{"Horizon": f"{r.horizon_days}d", "Brier gap": part(r, "brier"),
                          "from reliability": part(r, "reliability"), "from resolution": part(r, "resolution"),
                          "from uncertainty": part(r, "uncertainty"), "from within-bucket term": part(r, "within_bin")}
                         for r in gaps.itertuples(index=False)])


def curve_rows(curves, horizon):
    """One horizon's calibration curves, both platforms side by side."""
    rows = []
    for b in range(N_BINS):
        row = {"Price bucket": f"{b * 100 // N_BINS}–{(b + 1) * 100 // N_BINS}%"}
        for platform, name in PLATFORMS.items():
            r = curves[(curves["platform"] == platform) & (curves["horizon_days"] == horizon) & (curves["bin"] == b)]
            if r.empty:
                row[f"{name}: n"], row[f"{name}: mean price"], row[f"{name}: YES rate [95%]"] = "0", "", ""
                continue
            r = r.iloc[0]
            row[f"{name}: n"] = f"{r.markets:,}"
            row[f"{name}: mean price"] = pct(r.avg_price)
            row[f"{name}: YES rate [95%]"] = f"{pct(r.happened_rate)} [{pct(r.ci_low)}, {pct(r.ci_high)}]"
        rows.append(row)
    return pd.DataFrame(rows)


def band_label(r):
    return f"[{r.band_low:.2f}, {r.band_high:.2f}{']' if r.band == N_BINS - 1 else ')'}"


def band_rows(table, label=None):
    """Band, group or volume rows as Markdown-ready strings; label = (column title, function of a row)."""
    rows = []
    for r in table.itertuples(index=False):
        row = {"Platform": PLATFORMS[r.platform]}
        if label:
            row[label[0]] = label[1](r)
        row.update({"Markets": f"{r.markets:,}", "Events": f"{r.events:,}"})
        if r.markets == 0:
            rows.append({**row, "Note": "no markets"})
            continue
        row.update({
            "YES rate": pct(r.yes_rate), "Mean price": pct(r.mean_price),
            "YES rate − price [95%]": f"{pts(r.yes_rate_minus_price)} [{pts(r.yes_rate_minus_price_low)}, "
                                      f"{pts(r.yes_rate_minus_price_high)}]",
            "Return on YES [95%]": f"{pct(r.roi)} [{pct(r.roi_low)}, {pct(r.roi_high)}]",
            "Note": too_small_note(r),
        })
        rows.append(row)
    return pd.DataFrame(rows).fillna("")


def pair_results_text(table):
    """The check of the pair definition against results, as one sentence."""
    parts = [f"{PLATFORMS[p]} {int(table.loc[p].sum()):,} pairs: {int(table.loc[p, 1]):,} with exactly one side winning, "
             f"{int(table.loc[p, 0]):,} with neither (e.g. a draw), {int(table.loc[p, 2]):,} with both" for p in table.index]
    return "As a check, not part of the definition: " + "; ".join(parts) + "."


def small_cells_sentence(table, what, describe):
    """Name every cell with fewer than MIN_EVENTS events (describe(row) labels a cell)."""
    small = table[table["too_small"] & (table["markets"] > 0)]
    empty = table[table["markets"] == 0]
    if small.empty and empty.empty:
        return f"Every {what} has at least {MIN_EVENTS} events."
    text = ""
    if len(small):
        text = (f"**Too small to say anything:** {'; '.join(f'{describe(r)} ({r.events} events)' for r in small.itertuples())}. "
                f"With fewer than {MIN_EVENTS} events an interval from resampling events is itself unreliable, so these "
                "numbers are shown only for completeness.")
    if len(empty):
        text += f" No markets at all: {'; '.join(describe(r) for r in empty.itertuples())}."
    return text.strip()


def describe_group_cell(row):
    return f"{PLATFORMS[row.platform]} {GROUPS.get(row.group, 'all markets').lower()} at {row.horizon_days}d"


def describe_band_cell(row):
    return f"{PLATFORMS[row.platform]} {band_label(row)}"


def counts(table):
    """A crosstab with thousands separators and readable group names."""
    return table.assign(**{g: table[g].map("{:,}".format) for g in GROUPS}).rename(columns={"label": "", **GROUPS})


def summary_points(results):
    """The report's opening summary, generated from the numbers."""
    sample, overall, groups, long_shot = results["sample"], results["overall"], results["groups"], results["long_shot"]
    points = []
    one = {p: cell(overall, p, 1) for p in PLATFORMS}
    gaps = results["gaps"].set_index("horizon_days")
    briers = "; ".join(f"{h}d {num(cell(overall, 'kalshi', h).brier)} vs {num(cell(overall, 'polymarket', h).brier)}"
                       for h in HORIZONS_DAYS)
    gap_excludes_zero = [h for h in HORIZONS_DAYS if gaps.loc[h, "brier_low"] > 0 or gaps.loc[h, "brier_high"] < 0]
    worse = all(cell(overall, "kalshi", h).brier > cell(overall, "polymarket", h).brier for h in HORIZONS_DAYS)
    points.append(f"**Raw scores.** Kalshi's Brier score (lower is better) is {'higher than' if worse else 'not always higher than'} "
                  f"Polymarket's at every horizon (Kalshi vs Polymarket: {briers}); the 95% interval of the difference "
                  + ("excludes zero at every horizon." if len(gap_excludes_zero) == len(HORIZONS_DAYS) else
                     f"excludes zero only at {', '.join(f'{h}d' for h in gap_excludes_zero) or 'no horizon'}."))
    s = sample.set_index("platform")
    game_share = {p: cell(groups, p, 1, "single_game").markets / one[p].markets for p in PLATFORMS}
    points.append(f"**They hold different markets.** {pct(game_share['kalshi'], 0)} of Kalshi's 1-day snapshots are single "
                  f"games or matches, against {pct(game_share['polymarket'], 0)} of Polymarket's, and the median Kalshi "
                  f"market is open {s.loc['kalshi', 'median_days_open']:.1f} days against "
                  f"{s.loc['polymarket', 'median_days_open']:.1f}. One day before close "
                  f"{pct(one['polymarket'].near_certain_share, 0)} of Polymarket's prices are already near-certain (99% or "
                  f"more, or 1% or less), against {pct(one['kalshi'].near_certain_share, 0)} of Kalshi's; without them the "
                  f"1-day Brier scores are {num(one['kalshi'].brier_rest)} and {num(one['polymarket'].brier_rest)}.")
    gap = gaps.loc[1]
    reliability_part = gap["reliability"]
    resolution_and_uncertainty_part = gap["resolution"] + gap["uncertainty"]
    parts = ["reliability", "resolution", "uncertainty", "within_bin"]
    largest = {h: max(parts, key=lambda part: abs(gaps.loc[h, part])) for h in HORIZONS_DAYS}
    points.append(
        f"**Where the 1-day gap comes from.** The Brier gap of {signed(gap['brier'], 3)} (Kalshi − Polymarket) splits into "
        f"{signed(gap['reliability'], 3)} from reliability (miscalibration within the 10 price buckets), "
        f"{signed(gap['resolution'], 3)} from resolution (Kalshi {num(one['kalshi'].resolution)}, Polymarket "
        f"{num(one['polymarket'].resolution)}) and {signed(gap['uncertainty'], 3)} from uncertainty "
        f"({num(one['kalshi'].uncertainty)} vs {num(one['polymarket'].uncertainty)}). "
        + ("So the gap is mostly lower resolution plus higher uncertainty, not binned miscalibration. "
           if abs(reliability_part) < abs(resolution_and_uncertainty_part) / 3 else
           "Binned miscalibration is a sizeable part of it. ")
        + "Only uncertainty is fixed by the YES rate; resolution is how well the prices separate what happened from "
          "what didn't, and the decomposition cannot say why it differs (market mix, information, or the platform "
          f"itself). The largest part is {', '.join(f'{PART_NAMES[largest[h]]} at {h}d' for h in HORIZONS_DAYS)}; "
          f"reliability's part is at most {signed(gaps['reliability'].abs().max(), 3)} at any horizon.")
    single = results["single_game_gaps"].set_index("horizon_days")
    like, apart, all_smaller = [], [], True
    for h in single.index:
        kg, pg, g = cell(groups, "kalshi", h, "single_game"), cell(groups, "polymarket", h, "single_game"), single.loc[h]
        if g["brier_low"] > 0 or g["brier_high"] < 0:
            apart.append(f"{h}d")
        all_smaller &= abs(g["brier"]) < abs(gaps.loc[h, "brier"])
        like.append(f"{h}d {num(kg.brier)} vs {num(pg.brier)} (difference {signed(g['brier'], 3)}, 95% interval "
                    f"{signed(g['brier_low'], 3)} to {signed(g['brier_high'], 3)})")
    conclusion = ("At every horizon the gap is much smaller than across all markets"
                  if all_smaller else "The gap is not smaller than across all markets at every horizon")
    conclusion += (f"; its interval excludes zero only at {' and '.join(apart)}." if apart else
                   "; its interval includes zero at every horizon.")
    if all_smaller:
        conclusion += (" This comparison, not the decomposition, is the evidence that the market mix accounts for most "
                       "of the all-market gap.")
    one_side = results["one_side_gaps"].set_index("horizon_days")
    if 1 in one_side.index:
        o = one_side.loc[1]
        conclusion += (f" With one side of each two-sided pair the 1-day single-game difference is {signed(o['brier'], 3)} "
                       f"({signed(o['brier_low'], 3)} to {signed(o['brier_high'], 3)}).")
    points.append(f"**Like for like.** Within single games or matches, Kalshi vs Polymarket: {'; '.join(like)}. "
                  f"{conclusion}")
    band = {pl: long_shot[(long_shot.platform == pl) & (long_shot.group == "all")].iloc[0] for pl in PLATFORMS}
    points.append(f"**20–30% at {BAND_HORIZON_DAYS} days.** YES happened {pct(band['kalshi'].yes_rate)} of the time on Kalshi "
                  f"against an average price of {pct(band['kalshi'].mean_price)} ({pts(band['kalshi'].yes_rate_minus_price)}, "
                  f"95% interval {pts(band['kalshi'].yes_rate_minus_price_low)} to {pts(band['kalshi'].yes_rate_minus_price_high)}), "
                  f"and {pct(band['polymarket'].yes_rate)} against {pct(band['polymarket'].mean_price)} on Polymarket "
                  f"({pts(band['polymarket'].yes_rate_minus_price)}, {pts(band['polymarket'].yes_rate_minus_price_low)} to "
                  f"{pts(band['polymarket'].yes_rate_minus_price_high)}). Historical and in-sample, before fees and spreads.")
    points.append("**What this does not show.** The platforms list different questions over different periods, their "
                  "prices are measured differently (Kalshi: last trade; Polymarket: its price-history series) and both "
                  "samples are filtered on final traded volume, so these are descriptions of two samples, not a ranking "
                  "of the exchanges or a tradable result.")
    return points


def validation_text(results):
    """Section 3's account of how the grouping rule was checked."""
    validation = results["validation"]
    hand_summary, disagreements = validation["hand_summary"], validation["hand_disagreements"]
    if hand_summary is not None:
        text = ("**By hand.** Markets drawn at random with a fixed seed after the rule was written, and labelled by "
                "reading the question before comparing with the rule. The random sample shows the overall error rate; "
                "the stratified one checks every group, including the small ones.\n\n"
                + markdown_table(hand_summary.rename(columns={"sample": "Sample", "platform": "Platform", "checked": "Checked",
                                                              "agree": "Rule agrees", "disagree": "Rule wrong"})
                                 .assign(Platform=lambda t: t["Platform"].map(PLATFORMS))))
        if len(disagreements):
            text += "\n\nWhere the rule was wrong:\n\n" + markdown_table(pd.DataFrame({
                "Platform": disagreements["platform"].map(PLATFORMS), "Question": disagreements["question"].map(md_text),
                "By hand": disagreements["hand_group"].map(GROUPS), "Rule": disagreements["rule_group"].map(GROUPS)}))
    else:
        text = f"**By hand:** {HAND_CHECK.name} not found, so no hand check is reported."

    markets = results["markets"]
    kalshi = markets[markets["platform"] == "kalshi"]
    sports = kalshi["category"].eq("Sports")
    missed = kalshi[sports & (kalshi["group"] == "not_sports")]
    false_sports = int((~sports & (kalshi["group"] != "not_sports")).sum())
    questions = missed["question"].drop_duplicates()
    examples = "; ".join(f"*{md_text(q)}*" for q in questions.sample(min(3, len(questions)), random_state=SEED))
    text += (f"\n\n**Against Kalshi's own category** (all {len(kalshi):,} Kalshi markets): of {int(sports.sum()):,} markets "
             f"Kalshi files under Sports, the rule puts {len(missed)} ({pct(len(missed) / sports.sum())}) in *not sports*"
             + (f", for example {examples}" if len(missed) else "")
             + f"; of the {int((~sports).sum()):,} in other categories it calls {false_sports} sport. Within Kalshi's "
             f"*not sports* group that makes {pct(len(missed) / max((kalshi['group'] == 'not_sports').sum(), 1))} sports "
             "markets.\n\n" + markdown_table(counts(validation["kalshi_category"])))

    table, poly = validation["polymarket_marker"], validation["polymarket_marked"]
    if table is not None:
        marked = poly["label"] == "Marked as a game"
        unmarked_games = poly[~marked & (poly["group"] == "single_game")]
        marked_other = poly[marked & (poly["group"] != "single_game")]
        def some(frame):
            questions = frame["question"].drop_duplicates()
            return "; ".join(f"*{md_text(q)}*" for q in questions.sample(min(3, len(questions)), random_state=SEED))
        text += (f"\n\n**Against Polymarket's own game marker** (a `sportsMarketType` such as moneyline, spreads or totals, "
                 f"or an event with a `gameId`, in the raw download of {validation['polymarket_raw_folder']}): of "
                 f"{int(marked.sum()):,} markets marked as games, the rule calls "
                 f"{int((marked & (poly['group'] == 'single_game')).sum()):,} single games, "
                 f"{int((marked & (poly['group'] == 'other_sports')).sum()):,} other sports and "
                 f"{int((marked & (poly['group'] == 'not_sports')).sum()):,} not sports"
                 + (f" (for example {some(marked_other)})" if len(marked_other) else "")
                 + f". It also calls {len(unmarked_games):,} markets without the marker single games"
                 + (f", for example {some(unmarked_games)}" if len(unmarked_games) else "")
                 + ": the marker is missing on some game markets, so these are not necessarily rule errors.\n\n"
                 + markdown_table(counts(table)))
    else:
        text += "\n\nPolymarket's raw download was not found, so its game marker could not be compared."
    return text


def build_report(results, generated_at):
    sample, overall, groups = results["sample"], results["overall"], results["groups"]
    curves, bands, long_shot = results["curves"], results["bands"], results["long_shot"]
    s = sample.set_index("platform")
    years = [c for c in sample.columns if c.startswith("closed_") and c.removeprefix("closed_").isdigit()]

    sample_view = pd.DataFrame({
        "": ["Markets", "Events", "First close", "Last close", "Median days open", "Median volume (USD)", "YES rate",
             "Markets in a two-sided pair", *[f"{GROUPS[g]} markets" for g in GROUPS],
             *[f"Snapshots at {h}d" for h in HORIZONS_DAYS], "Markets with no snapshot",
             *[f"Closed in {c.removeprefix('closed_')}" for c in years]],
        **{name: [f"{s.loc[p, 'markets']:,}", f"{s.loc[p, 'events']:,}", f"{s.loc[p, 'first_close']:%Y-%m-%d}",
                  f"{s.loc[p, 'last_close']:%Y-%m-%d}", f"{s.loc[p, 'median_days_open']:.1f}",
                  f"${s.loc[p, 'median_volume_usd'] / 1e6:.2f}M", pct(s.loc[p, 'yes_rate']),
                  f"{s.loc[p, 'two_sided_pair_markets']:,} ({pct(s.loc[p, 'two_sided_pair_markets'] / s.loc[p, 'markets'], 0)})",
                  *[f"{s.loc[p, f'markets_{g}']:,}" for g in GROUPS],
                  *[f"{s.loc[p, f'snapshots_{h}d']:,}" for h in HORIZONS_DAYS], f"{s.loc[p, 'markets_without_snapshot']:,}",
                  *[f"{s.loc[p, c]:,}" for c in years]]
           for p, name in PLATFORMS.items()},
    })

    k1, p1 = cell(overall, "kalshi", 1), cell(overall, "polymarket", 1)
    max_gap = max(overall["identity_gap"].abs().max(), groups["identity_gap"].abs().max())
    pres = results.get("kalshi_pres_close")
    pres_text = (f" For example, Kalshi's 2024 presidential-election markets closed on {pres:%Y-%m-%d} (inauguration day), "
                 f"so even their 30-day snapshot ({pres - pd.Timedelta(days=30):%Y-%m-%d}) came after the November 2024 "
                 "election had been decided." if pres is not None else "")
    pairs, pair_check = results["pair_check"], results["one_side"]
    both = results["single_game_gaps"].set_index("horizon_days")
    one = results["one_side_gaps"].set_index("horizon_days")
    pair_sentence = "; ".join(
        f"{h}d {num(cell(overall, 'kalshi', h).brier)} → {num(cell(pair_check, 'kalshi', h).brier)}" for h in HORIZONS_DAYS)
    favourites = results["favourites"]
    fav = {(r.platform, r.volume_third): r for r in favourites.itertuples()}
    favourite_text = "; ".join(
        f"{name} {pct(fav[(p, 'lowest')].yes_rate, 0)} in the lowest third and {pct(fav[(p, 'highest')].yes_rate, 0)} "
        f"in the highest ({fav[(p, 'lowest')].markets} and {fav[(p, 'highest')].markets} markets, average prices "
        f"{pct(fav[(p, 'lowest')].mean_price, 0)} and {pct(fav[(p, 'highest')].mean_price, 0)})"
        for p, name in PLATFORMS.items())
    long_all = long_shot[long_shot["group"] == "all"]
    other_side = results["other_side_of_long_shots"]
    games = results["markets"][results["markets"]["group"] == "single_game"]
    single_pairs = games.groupby("platform")["two_sided_pair"].mean()  # share of single-game markets in a pair

    sections = [
        "# Polymarket and Kalshi: calibration measured the same way",
        f"*Generated {generated_at:%Y-%m-%d %H:%M} UTC by `src/analysis/platform_comparison.py` from the local database "
        "(read-only). Every number below is computed from the stored snapshots and results; none is typed by hand. "
        f"95% intervals come from resampling whole events ({N_BOOT:,} resamples), because markets in one event depend "
        "on the same underlying event, so their results are related. The tables behind the report are in "
        "`docs/data/platform_comparison/`.*",
        "## Summary\n\n" + "\n".join(f"- {p}" for p in summary_points(results)),

        "## 1. The two samples\n\nEvery resolved market in the database with at least $1M traded and open at least a day "
        "(the project's filters), and its snapshots: the latest price at or before 1, 7 and 30 days before close, at most "
        "a day old.\n\n"
        "A *two-sided pair* is an event with exactly two markets in the sample, both single games, whose questions are "
        "the two sides of one game: each names a different side with otherwise the same wording (`Philadelphia wins` / "
        "`Kansas City wins`, `Will A win the A vs B match?` / `Will B win the A vs B match?`, `Will A win on <date>?` / "
        "`Will B win on <date>?`), or both carry the same game-winner title (`Dallas at Denver Winner?`). It uses "
        "question text only, never results, and leaves out pairs whose two titles word the game differently. Kalshi "
        "lists each side of a game as its own yes/no market; Polymarket usually has one market per game (this project "
        "uses its first outcome). " + pair_results_text(results["pair_results"]) + "\n\n" + markdown_table(sample_view),

        "## 2. Calibration per platform and horizon\n\n"
        "Brier score = average of (price − outcome)², lower is better. *Near-certain* = a price of 99% or more, or 1% "
        "or less; such a price adds almost nothing to the score when it turns out right, so the score on the rest shows "
        "how the still-uncertain prices did. The near-certain markets differ by platform and horizon, so the rest is "
        "not the same set of questions either.\n\n" + markdown_table(calibration_rows(overall))
        + "\n\n![Calibration curves of Polymarket and Kalshi, 1, 7 and 30 days before close](platform_comparison.png)\n\n"
        "*Each point is one 10-point price bucket: its average price against how often YES happened. Vertical bars are "
        "95% intervals from resampling events. Points on the gray diagonal are perfectly calibrated.*\n\n"
        + "\n\n".join(f"### {h} day{'s' if h > 1 else ''} before close\n\n" + markdown_table(curve_rows(curves, h))
                      for h in HORIZONS_DAYS),

        "## 3. Like for like: the same numbers within groups of similar markets\n\n"
        "### The grouping rule\n\n" + GROUP_RULE
        + "\n\n### How the rule was checked\n\n" + validation_text(results)
        + "\n\n### Results per group\n\n" + markdown_table(calibration_rows(groups, group_label=True))
        + "\n\n" + small_cells_sentence(groups, "group and horizon", describe_group_cell)
        + "\n\nThe Brier gap between the platforms within single games or matches, split as in section 4 "
          "(Kalshi − Polymarket, 95% intervals):\n\n" + markdown_table(gap_rows(results["single_game_gaps"])),

        "## 4. Why the Brier scores differ: the Murphy decomposition\n\n"
        "With the same 10 price buckets as the curves: **reliability** is how far each bucket's average price is from "
        "how often its markets happened (0 = perfectly calibrated; this is the miscalibration part). **Resolution** is "
        "how much the buckets' YES rates differ from the overall YES rate (higher is better: the prices sort what "
        "happens from what doesn't). **Uncertainty** is YES rate × (1 − YES rate), set by how often YES happened in the "
        "sample, not by the prices (0.25 when half happen). Binned Brier = reliability − resolution + uncertainty exactly, where the binned Brier replaces "
        "every price by its bucket's average price; the ordinary Brier adds a small within-bucket term. The "
        "*Rel − Res + Unc − binned* column checks this identity numerically, with the binned Brier computed market by "
        f"market (largest gap in any cell of this report: {max_gap:.1e}).\n\n"
        "Chance alone makes reliability positive: even perfectly calibrated prices give buckets whose YES rate misses "
        "their price a little. *Of which noise* is the bootstrap's estimate of that part (the average resampled "
        "reliability minus the estimate); reliability not clearly above it is as calibrated as the sample can show.\n\n"
        + markdown_table(decomposition_rows(overall))
        + "\n\nThe Brier gap (Kalshi − Polymarket) split into those parts, with 95% intervals from the two platforms' "
          "independent resamples. The parts add up to the gap; resolution *lowers* the Brier score, so its part is "
          "minus the difference in resolution.\n\n" + markdown_table(gap_rows(results["gaps"]))
        + "\n\nWhat this can and cannot say: a small reliability part means the gap is not miscalibration within the "
          "10 price buckets. Only uncertainty is fixed by the YES rate. Resolution says how well the prices separated what "
          "happened from what didn't, not why: lower resolution can come from a mix of closer contests, from less "
          "information in the prices, or from the platform itself, and the decomposition cannot tell these apart. The "
          "like-for-like comparison in section 3 is the evidence on market mix."
        + f"\n\nKalshi's higher uncertainty reflects its YES rate being closer to 50% ({pct(k1.yes_rate)} vs "
          f"{pct(p1.yes_rate)} at 1 day); a two-sided pair in which one side won adds one YES and one NO, which pulls the "
          "rate towards one half. The same decomposition per group:\n\n"
        + markdown_table(decomposition_rows(groups, group_label=True)),

        f"## 5. Price bands {BAND_HORIZON_DAYS} days before close\n\n"
        f"> **Historical and in-sample.** These are recorded snapshot prices {BAND_HORIZON_DAYS} days before each market's "
        "*actual* close, with no fees or spread; the 20–30% band was picked earlier from Polymarket's own history "
        "(`docs/combined_yes_strategy.md`), so on Polymarket this repeats the data it came from. This describes the past; "
        "it is not a test of any trading rule, and it is not a test of the forward-test hypothesis.\n\n"
        "*Return on YES* = buy one YES share at each snapshot price, hold it to the result: total profit ÷ total paid. "
        "YES rate − price is the average profit per share.\n\n"
        f"### The 20–30% band ([{LONG_SHOT[0]:.2f}, {LONG_SHOT[1]:.2f}): 0.20 included, 0.30 excluded)\n\n"
        + markdown_table(band_rows(long_all))
        + "\n\nPer group:\n\n" + markdown_table(band_rows(long_shot[long_shot["group"] != "all"],
                                                          ("Group", lambda r: GROUPS[r.group])))
        + "\n\n" + small_cells_sentence(long_shot[long_shot["group"] != "all"], "group in this band", describe_group_cell)
        + f"\n\nOf the {other_side['band']} Kalshi snapshots in this band, {other_side['other_side_priced']} are one side "
          f"of a two-sided pair whose other side is also priced at {BAND_HORIZON_DAYS} days, and "
          f"{other_side['other_side_in_70_80']} of those other sides sit in the 70–80% band: those games appear in both "
          "bands, once from each side.\n\n"
        f"### All bands, {BAND_HORIZON_DAYS} days before close\n\n" + markdown_table(band_rows(bands, ("Price band", band_label)))
        + "\n\n" + small_cells_sentence(bands, "band", describe_band_cell),

        "## 6. Check: one side of each two-sided pair\n\n"
        f"{pct(s.loc['kalshi', 'two_sided_pair_markets'] / s.loc['kalshi', 'markets'], 0)} of Kalshi's markets are in a "
        f"two-sided pair (section 1; Polymarket: "
        f"{pct(s.loc['polymarket', 'two_sided_pair_markets'] / s.loc['polymarket', 'markets'], 0)}), so many Kalshi games "
        "enter twice, once from each side. Keeping only the first market of each pair (by `market_id`, which ignores "
        "prices and results) and every other market as it is:\n\n"
        + markdown_table(pd.DataFrame([{
            "Platform": PLATFORMS[r.platform], "Group": GROUPS.get(r.group, "All markets"), "Horizon": f"{r.horizon_days}d",
            "Markets": f"{r.markets:,}", "Brier [95%]": with_interval(r.brier, r.brier_low, r.brier_high),
            "YES rate": pct(r.yes_rate), "Near-certain": pct(r.near_certain_share), "Brier on the rest": num(r.brier_rest),
            "Reliability": num(r.reliability, 4), "Resolution": num(r.resolution, 4), "Uncertainty": num(r.uncertainty, 4)}
            for r in pair_check.itertuples() if r.markets]))
        + f"\n\nAt 1 day this leaves out {int(pairs.loc['kalshi']):,} Kalshi snapshots and {int(pairs.loc['polymarket']):,} "
          f"Polymarket ones. Kalshi's Brier score on all markets moves {pair_sentence} (both sides → one side). The two "
          f"sides of a pair score almost the same (first side {num(results['pair_sides']['first'], 4)}, second side "
          f"{num(results['pair_sides']['second'], 4)} on Kalshi at 1 day, over {results['pair_sides']['events']:,} pairs), "
          "so the all-market score moves mainly because those games then count once instead of twice next to the other "
          "markets.\n\nThe Kalshi − Polymarket Brier difference within single games or matches, with both sides of each "
          "pair (as in section 3) and with one side (95% intervals from independent resamples of the two platforms):\n\n"
        + markdown_table(pd.DataFrame([{
            "Horizon": f"{h}d",
            "Both sides": with_interval(*both.loc[h, ["brier", "brier_low", "brier_high"]], fmt=lambda v: signed(v, 4)),
            "One side of each pair": with_interval(*one.loc[h, ["brier", "brier_low", "brier_high"]],
                                                   fmt=lambda v: signed(v, 4))}
            for h in both.index.intersection(one.index)])),

        "## Limitations\n\n"
        f"- **Different market mix.** Kalshi's sample is {pct(s.loc['kalshi', 'markets_single_game'] / s.loc['kalshi', 'markets'], 0)} "
        f"single games or matches, Polymarket's {pct(s.loc['polymarket', 'markets_single_game'] / s.loc['polymarket', 'markets'], 0)}; "
        "the groups in section 3 narrow this, but even within a group the questions differ (which sports and leagues, "
        "how long before the game a market opens). The grouping is a text rule with the errors counted in section 3.\n"
        "- **Different prices.** A Kalshi snapshot is the last trade of an hourly or daily candle (a candle without a trade "
        "is skipped, so the price can be up to a day old); Polymarket's comes from its price-history endpoint. Neither is a "
        "bid or ask that could have been traded. A last trade can sit at the bid or at the ask; such noise can make prices "
        "look more extreme than the information behind them, which shows up as worse reliability.\n"
        f"- **Different volume filters.** Kalshi publishes contracts, not dollars; the project counts each contract as "
        f"$0.50, so the shared $1M bar means 2M contracts on Kalshi. Median volume is "
        f"${s.loc['kalshi', 'median_volume_usd'] / 1e6:.2f}M on Kalshi and ${s.loc['polymarket', 'median_volume_usd'] / 1e6:.2f}M "
        "on Polymarket by this measure, which does not mean the same on both.\n"
        "- **Filtered on final volume.** Both platforms keep only markets whose *final* volume passed the bar, and much of "
        "a game's volume is traded after the snapshot, during the game. If upsets and close games trade more, the filter "
        "keeps them more often, which would make favourites look overpriced. Single games priced "
        f"{FAVOURITES[0]:.0%}–{FAVOURITES[1]:.0%} one day before close were followed by YES: {favourite_text}. This "
        "data cannot separate that selection from real mispricing.\n"
        "- **Close time is not when the result was known.** Horizons are counted back from `close_time`, which can be "
        f"well after the outcome was settled in the real world.{pres_text} Such snapshots are near-certain and flatter "
        "the Brier score; section 2 shows the score without near-certain prices. In the other direction, a market that "
        "closes early because its event happened (a game ending) is measured from that actual close, which nobody knew "
        "in advance.\n"
        f"- **Different periods.** Kalshi's archive is "
        f"{'almost entirely' if s.loc['kalshi', 'closed_2025_or_later'] / s.loc['kalshi', 'markets'] >= 0.95 else 'mostly'} "
        f"from 2025 on ({pct(s.loc['kalshi', 'closed_2025_or_later'] / s.loc['kalshi', 'markets'], 1)} of its markets closed in 2025 "
        f"or later, through {s.loc['kalshi', 'last_close']:%Y-%m-%d}); Polymarket's runs from "
        f"{s.loc['polymarket', 'first_close']:%Y-%m-%d} to {s.loc['polymarket', 'last_close']:%Y-%m-%d}.\n"
        f"- **Two-sided pairs.** {pct(single_pairs['kalshi'], 0)} of Kalshi's single-game markets are one side of a "
        f"two-sided pair (Polymarket: {pct(single_pairs['polymarket'], 0)}), so those games enter twice, once from each "
        "side, and where one side won the YES rate is pulled towards 50%. The event bootstrap treats each pair as one "
        "event; section 6 shows the numbers with one side only. The pair rule reads wording only, so it misses pairs "
        "whose two titles word the game differently.\n"
        "- **No fees, no spread.** Every return in section 5 is before fees, spreads and price impact.\n"
        "- **In-sample.** Everything here describes markets that have already resolved, and the 20–30% band was chosen "
        "after looking at Polymarket's history. Nothing was fixed in advance, so none of it is a test.\n"
        f"- **Small cells.** Cells with fewer than {MIN_EVENTS} events are marked; reliability is inflated by noise, "
        "most in small cells (the *of which noise* column).",
    ]
    return "\n\n".join(sections) + "\n"


# ---------- running it ----------

def analyze(markets, snapshots, raw_polymarket=None, raw_folder=None, hand_labels=None, n_boot=N_BOOT):
    """Every table of the report, from the markets and snapshots tables."""
    for platform in PLATFORMS:
        if not (markets["platform"] == platform).any():
            raise SystemExit(f"No {PLATFORMS[platform]} markets in this database: Kalshi is only in the local one.")
    markets, data = prepare(markets, snapshots)
    # The 20-30% band computed two ways must agree: the band table's bucket 2 and the earlier study's interval
    if not np.array_equal(price_bin(data["price"]) == 2, in_long_shot_band(data["price"])):
        raise SystemExit("The 0.20-0.30 price band and the long-shot interval disagree; check the band edges.")
    slope_columns = ["platform", "group", "horizon_days", "error_low", "error_high", "slope", "slope_low", "slope_high"]
    curves, slopes = curves_and_slopes(data, groups=["all", *GROUPS], n_boot=n_boot)
    overall, resamples = summary_table(data, n_boot=n_boot)
    groups, group_resamples = summary_table(data, groups=list(GROUPS), n_boot=n_boot)
    reduced = one_side_of_each_pair(data)
    one_side, one_side_resamples = summary_table(reduced, groups=["all", "single_game"], n_boot=n_boot)
    removed = ((data["horizon_days"] == 1).groupby(data["platform"]).sum()
               - (reduced["horizon_days"] == 1).groupby(reduced["platform"]).sum())  # 1-day snapshots left out
    poly_table, poly_marked = polymarket_game_check(
        markets, polymarket_game_labels(raw_polymarket) if raw_polymarket is not None else None)
    hand_summary, hand_disagreements = hand_check(hand_labels)
    pres = markets.loc[markets["event_id"].eq("kalshi:PRES-2024"), "close_time"]
    return {
        "markets": markets, "sample": sample_description(markets, data),
        "overall": overall.merge(slopes[slope_columns], on=slope_columns[:3], how="left"),
        "groups": groups.merge(slopes[slope_columns], on=slope_columns[:3], how="left"),
        "gaps": gap_table(overall, resamples), "single_game_gaps": gap_table(groups, group_resamples, "single_game"),
        "curves": curves[curves["group"] == "all"], "group_curves": curves[curves["group"] != "all"],
        "bands": price_bands(data, n_boot=n_boot), "long_shot": long_shot_rows(data, n_boot=n_boot),
        "favourites": favourites_by_volume(data, n_boot=n_boot), "one_side": one_side, "pair_check": removed,
        "one_side_gaps": gap_table(one_side, one_side_resamples, "single_game"),
        "pair_results": pair_results(markets), "pair_sides": pair_sides(data),
        "other_side_of_long_shots": other_side_of_long_shots(data),
        "kalshi_pres_close": pres.max() if len(pres) else None,
        "validation": {
            "kalshi_category": kalshi_category_check(markets), "polymarket_marker": poly_table,
            "polymarket_marked": poly_marked, "polymarket_raw_folder": raw_folder,
            "hand_summary": hand_summary, "hand_disagreements": hand_disagreements,
        },
    }


def write_bundle(results, out_dir=OUT_DIR):
    """The tables behind the report, as CSV (the hand-check input file in the same folder is left alone)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results["sample"].to_csv(out_dir / "sample.csv", index=False)
    pd.concat([results["overall"], results["groups"]], ignore_index=True).to_csv(out_dir / "calibration.csv", index=False)
    pd.concat([results["gaps"], results["single_game_gaps"]], ignore_index=True).to_csv(
        out_dir / "brier_gap_decomposition.csv", index=False)
    pd.concat([results["curves"], results["group_curves"]], ignore_index=True).to_csv(
        out_dir / "calibration_curves.csv", index=False)
    results["bands"].to_csv(out_dir / "price_bands_7d.csv", index=False)
    results["long_shot"].to_csv(out_dir / "long_shot_band_7d.csv", index=False)
    results["favourites"].to_csv(out_dir / "favourites_by_volume_1d.csv", index=False)
    results["one_side"].to_csv(out_dir / "one_side_of_each_pair.csv", index=False)
    results["one_side_gaps"].to_csv(out_dir / "one_side_of_each_pair_gaps.csv", index=False)
    results["pair_results"].rename(columns=lambda wins: f"pairs_with_{wins}_winners").rename_axis("platform").to_csv(
        out_dir / "two_sided_pair_results.csv")
    results["markets"][["market_id", "platform", "event", "group", "two_sided_pair"]].rename(
        columns={"event": "event_key"}).to_csv(out_dir / "market_groups.csv", index=False)
    validation = results["validation"]
    checks = [validation["kalshi_category"].assign(check="kalshi_category")]
    if validation["polymarket_marker"] is not None:
        checks.append(validation["polymarket_marker"].assign(check="polymarket_game_marker"))
    pd.concat(checks, ignore_index=True)[["check", "label", *GROUPS]].to_csv(out_dir / "grouping_checks.csv", index=False)
    if validation["hand_summary"] is not None:
        validation["hand_summary"].to_csv(out_dir / "grouping_hand_check_summary.csv", index=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=DATABASE_URL, help="database with both platforms (default: local)")
    args = parser.parse_args()
    markets, snapshots = load_tables(args.database_url)
    raw_polymarket, raw_folder = load_polymarket_raw()
    results = analyze(markets, snapshots, raw_polymarket, raw_folder, load_hand_labels())
    write_bundle(results)
    comparison_figure(results["curves"]).write_image(FIGURE, width=1200, height=470, scale=2)
    REPORT.write_text(build_report(results, datetime.now(timezone.utc)))
    pd.set_option("display.width", 200)
    print(results["overall"][["platform", "horizon_days", "markets", "events", "brier", "brier_low", "brier_high",
                              "near_certain", "brier_rest", "reliability", "resolution", "uncertainty"]]
          .round(4).to_string(index=False))
    print(f"Wrote {OUT_DIR.relative_to(PROJECT_ROOT)}/, {REPORT.relative_to(PROJECT_ROOT)} and "
          f"{FIGURE.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
