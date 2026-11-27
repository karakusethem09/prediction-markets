"""Tests for the platform comparison: the decomposition, the grouping rule, event resampling and band edges.

Small hand-made tables only; no database.
"""
import numpy as np
import pandas as pd
import pytest

from analysis.calibration import price_bin
from analysis.platform_comparison import (
    HORIZONS_DAYS, analyze, build_report, calibration_summary, decomposition_from_bins, event_resamples,
    gap_table, in_long_shot_band, market_group, murphy_decomposition, one_side_of_each_pair, pair_results,
    platform_seed, prepare, price_bands, resampled_ratio, summary_table, two_sided_pairs, two_sides_of_one_game,
)


# ---------- the Murphy decomposition ----------

def test_decomposition_by_hand():
    # Two buckets: 10-20% (price 0.15, 1 of 2 happened) and 80-90% (price 0.85, 2 of 2 happened)
    parts = murphy_decomposition([0.15, 0.15, 0.85, 0.85], [0, 1, 1, 1])
    assert parts["reliability"] == pytest.approx((2 * 0.35 ** 2 + 2 * 0.15 ** 2) / 4)  # 0.0725
    assert parts["resolution"] == pytest.approx((2 * 0.25 ** 2 + 2 * 0.25 ** 2) / 4)  # 0.0625
    assert parts["uncertainty"] == pytest.approx(0.75 * 0.25)
    # Every price equals its bucket's average, so the binned and the ordinary Brier score are the same
    assert parts["brier"] == pytest.approx((0.15 ** 2 + 0.85 ** 2 + 2 * 0.15 ** 2) / 4)
    assert parts["binned_brier"] == pytest.approx(parts["brier"])
    assert parts["within_bin"] == pytest.approx(0)


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_reliability_minus_resolution_plus_uncertainty_is_the_binned_brier(seed):
    rng = np.random.default_rng(seed)
    prices = rng.uniform(0, 1, 500)
    outcomes = (rng.uniform(size=500) < prices ** 1.3).astype(int)
    parts = murphy_decomposition(prices, outcomes)
    bucket_mean = pd.Series(prices).groupby(price_bin(prices)).transform("mean").to_numpy()
    assert parts["binned_brier"] == pytest.approx(np.mean((bucket_mean - outcomes) ** 2))
    assert parts["reliability"] - parts["resolution"] + parts["uncertainty"] == pytest.approx(parts["binned_brier"], abs=1e-12)
    assert abs(parts["identity_gap"]) < 1e-12
    assert parts["binned_brier"] + parts["within_bin"] == pytest.approx(np.mean((prices - outcomes) ** 2))


def test_decomposition_from_bins_keeps_leading_axes():
    size = np.array([[2, 0, 3], [1, 4, 0]])
    price_sum = np.array([[0.4, 0, 2.4], [0.1, 2.0, 0]])
    outcome_sum = np.array([[1, 0, 2], [0, 3, 0]])
    together = decomposition_from_bins(size, price_sum, outcome_sum)
    for row in range(2):
        alone = decomposition_from_bins(size[row], price_sum[row], outcome_sum[row])
        for t, a in zip(together, alone):
            assert t[row] == pytest.approx(a)


def test_perfect_forecasts_have_no_reliability_and_full_resolution():
    parts = murphy_decomposition([0.0, 0.0, 1.0, 1.0], [0, 0, 1, 1])
    assert parts["reliability"] == pytest.approx(0)
    assert parts["resolution"] == pytest.approx(parts["uncertainty"])
    assert parts["brier"] == pytest.approx(0)


# ---------- the grouping rule ----------

@pytest.mark.parametrize("question, group", [
    # Polymarket wording
    ("Lakers vs. Celtics", "single_game"),
    ("Will Real Madrid CF win on 2026-09-20?", "single_game"),
    ("Spread: Ravens (-7.5)", "single_game"),
    ("Portugal vs. DR Congo: O/U 2.5", "single_game"),
    ("Exact Score: France 3 - 1 Sweden?", "single_game"),
    ("Counter-Strike: FURIA vs Team Falcons (BO3) - PGL Astana Playoffs", "single_game"),
    ("Germany leading at halftime?", "single_game"),
    ("NBA Playoffs: Rockets vs. Warriors (To Advance)", "other_sports"),  # a best-of-seven series
    ("Will the Detroit Red Wings win the 2026 NHL Stanley Cup?", "other_sports"),
    ("Will Jannik Sinner win the 2026 Australian Open?", "other_sports"),
    ("Will LeBron James play for the Dallas Mavericks in 2026-27?", "other_sports"),
    ("Will Apple run an Ad during Super Bowl LIX?", "not_sports"),
    ("4+ Trump vs. Harris debates before election?", "not_sports"),
    ("Will the FOMC (Federal Open Market Committee) cut rates in June?", "not_sports"),
    ("Will Bitcoin reach $105,000 by December 31, 2025?", "not_sports"),
    # Kalshi wording
    ("Philadelphia wins", "single_game"),
    ("Dallas at Denver Winner?", "single_game"),
    ("Game 6: Edmonton at Anaheim Winner?", "single_game"),
    ("Pittsburgh wins by over 3.5 points?", "single_game"),
    ("Will over 4.5 goals be scored?", "single_game"),
    ("Will both teams score in the 1st Half?", "single_game"),
    ("Erling Haaland: 1+ goals", "single_game"),
    ("Tie is the result", "single_game"),
    ("Will Michael Zheng win the Marozsan vs Zheng: Round Of 128 match?", "single_game"),
    ("Golden State vs Minnesota Series Winner?", "other_sports"),
    ("Will the Jacksonville win the 2026 Pro Football Championship?", "other_sports"),
    ("Will Ben Kohles win the John Deere Classic?", "other_sports"),
    ("Will Purdue be the Big 10 tournament champions?", "other_sports"),
    ("Will Allstate run an ad during the Big Game 2026?", "not_sports"),
    ("Will the Republican party win North Carolina in the presidential election?", "not_sports"),
    ("Will it **rain** in New York City on Friday?", "not_sports"),
    ("Will Spencer Pratt qualify for the runoff in the 2026 Los Angeles mayoral election?", "not_sports"),
])
def test_grouping_rule(question, group):
    assert market_group(pd.Series([question])).iloc[0] == group


def test_grouping_keeps_the_index_and_handles_missing_questions():
    groups = market_group(pd.Series(["Phoenix wins", None], index=[7, 3]))
    assert groups.to_dict() == {7: "single_game", 3: "not_sports"}


# ---------- resampling whole events ----------

def test_resampling_draws_events_not_markets():
    # Event A: three markets, each with squared error 1. Event B: one market with squared error 0.
    # Drawing two events can only give Brier 1 (A, A), 3/4 (A, B) or 0 (B, B); drawing markets would
    # also give values like 1/2 or 1/4.
    events = pd.Series(["A", "A", "A", "B"], index=[10, 11, 12, 13])
    codes, draws = event_resamples(events, n_boot=400, seed=1)
    assert draws.shape == (400, 2) and (draws.sum(axis=1) == 2).all()
    assert codes.tolist() == [0, 0, 0, 1]  # markets of one event share one code, whatever the index
    briers = resampled_ratio(codes, draws, np.array([1.0, 1.0, 1.0, 0.0]), np.ones(4))
    assert set(np.round(briers, 6)) == {0.0, 0.75, 1.0}


def test_markets_without_an_event_are_their_own_event():
    cell = pd.DataFrame({"market_id": ["m1", "m2", "m3"], "event_id": [None, None, "e"],
                         "price": [0.3, 0.6, 0.5], "outcome": [0, 1, 1]})
    row, _ = calibration_summary(cell, n_boot=50)
    assert row["events"] == 3


def test_summary_counts_near_certain_prices_at_the_edges():
    cell = pd.DataFrame({"market_id": list("abcde"), "event_id": list("abcde"),
                         "price": [0.99, 0.01, 0.989, 0.5, 1.0], "outcome": [1, 0, 1, 0, 1]})
    row, _ = calibration_summary(cell, n_boot=50)
    assert row["near_certain"] == 3  # 0.99, 0.01 and 1.0; not 0.989
    assert row["brier_rest"] == pytest.approx((0.011 ** 2 + 0.5 ** 2) / 2)
    assert row["brier_low"] <= row["brier"] <= row["brier_high"]


def test_each_platform_gets_its_own_reproducible_random_stream():
    events = pd.Series([f"e{i}" for i in range(50)])  # the same number of events on both platforms
    _, kalshi = event_resamples(events, n_boot=100, seed=platform_seed("kalshi"))
    _, polymarket = event_resamples(events, n_boot=100, seed=platform_seed("polymarket"))
    assert not np.array_equal(kalshi, polymarket)
    _, again = event_resamples(events, n_boot=100, seed=platform_seed("kalshi"))
    assert np.array_equal(kalshi, again)


def test_a_difference_between_identical_platforms_still_has_an_interval():
    # Same markets on both platforms: the point difference is 0, but with independent resamples its interval
    # must straddle 0 (a shared random stream would give every resample a difference of exactly 0)
    rng = np.random.default_rng(5)
    prices = rng.uniform(0, 1, 200)
    outcomes = (rng.uniform(size=200) < prices).astype(int)
    rows = [{"market_id": f"{platform}{i}", "event_id": f"{platform}e{i // 2}", "platform": platform,
             "group": "single_game", "horizon_days": 1, "price": prices[i], "outcome": outcomes[i]}
            for platform in ["polymarket", "kalshi"] for i in range(200)]
    table, resamples = summary_table(pd.DataFrame(rows), n_boot=200)
    assert not np.array_equal(resamples[("kalshi", "all", 1)]["brier"], resamples[("polymarket", "all", 1)]["brier"])
    gap = gap_table(table, resamples).iloc[0]
    assert gap["brier"] == pytest.approx(0)
    assert gap["brier_low"] < 0 < gap["brier_high"]


def test_gap_parts_add_up_to_the_brier_gap():
    rng = np.random.default_rng(3)
    rows = []
    for platform in ["polymarket", "kalshi"]:
        for i in range(300):
            price = rng.uniform(0, 1)
            rows.append({"market_id": f"{platform}{i}", "event_id": f"{platform}e{i // 3}", "platform": platform,
                         "group": "single_game", "horizon_days": 1, "price": price,
                         "outcome": int(rng.uniform() < price)})
    table, resamples = summary_table(pd.DataFrame(rows), n_boot=50)
    gap = gap_table(table, resamples).iloc[0]
    assert gap["brier"] == pytest.approx(gap["reliability"] + gap["resolution"] + gap["uncertainty"] + gap["within_bin"])
    assert gap["brier_low"] <= gap["brier"] <= gap["brier_high"]


# ---------- price bands ----------

@pytest.mark.parametrize("price, inside", [(0.20, True), (0.2999, True), (0.25, True), (0.30, False),
                                           (0.1999, False), (0.3001, False)])
def test_long_shot_band_includes_its_lower_edge_and_excludes_its_upper_edge(price, inside):
    assert in_long_shot_band(np.array([price]))[0] == inside
    assert (price_bin(np.array([price]))[0] == 2) == inside  # the band table's [0.20, 0.30) agrees


def test_price_bands_put_edges_and_one_in_the_right_band():
    prices = [0.0, 0.1, 0.2, 0.3, 0.99, 1.0]
    data = pd.DataFrame({"platform": "kalshi", "horizon_days": 7, "market_id": [f"m{i}" for i in range(6)],
                         "event_id": [f"e{i}" for i in range(6)], "price": prices, "outcome": [0, 0, 1, 0, 1, 1]})
    bands = price_bands(data, n_boot=20).query("platform == 'kalshi'").set_index("band")["markets"]
    assert bands.to_dict() == {0: 1, 1: 1, 2: 1, 3: 1, 4: 0, 5: 0, 6: 0, 7: 0, 8: 0, 9: 2}


# ---------- two-sided pairs ----------

@pytest.mark.parametrize("questions, sides", [
    (["Philadelphia wins", "Kansas City wins"], True),
    (["Will Michael Zheng win the Zheng vs Kecmanovic: Round Of 128 match?",
      "Will Miomir Kecmanovic win the Zheng vs Kecmanovic: Round Of 128 match?"], True),
    (["Will Everton win on 2024-12-07?", "Will Liverpool win on 2024-12-07?"], True),
    (["Dallas at Denver Winner?", "Dallas at Denver Winner?"], True),
    (["Philadelphia wins", "Philadelphia wins"], False),  # the same side twice
    (["Lakers vs. Celtics", "Spread: Lakers (-4.5)"], False),  # a moneyline next to a spread
    (["Oklahoma City wins by over 13.5 points?", "Oklahoma City wins by over 16.5 points?"], False),  # two lines
    (["Game 1: New York at San Antonio: Total Points"] * 2, False),  # two lines of a total, same title
    (["Oklahoma City vs Los Angeles C Winner?", "Oklahoma City vs LA Winner?"], False),  # worded differently
])
def test_two_sides_of_one_game_from_wording(questions, sides):
    assert two_sides_of_one_game(questions) == sides


def test_two_sided_pairs_are_structural_and_ignore_results():
    rows = [("a1", "A", "Philadelphia wins", 0), ("a2", "A", "Kansas City wins", 0),  # a pair, even with no winner
            ("b1", "B", "Dallas at Denver Winner?", 1), ("b2", "B", "Dallas at Denver Winner?", 0),
            # two markets, opposite results, but not a game: never a pair
            ("c1", "C", "Will Jannik Sinner win the 2026 Australian Open?", 1),
            ("c2", "C", "Will Carlos Alcaraz win the 2026 Australian Open?", 0),
            ("d1", "D", "Lakers vs. Celtics", 1), ("d2", "D", "Spread: Lakers (-4.5)", 0),
            ("e1", "E", "Arsenal wins", 0), ("e2", "E", "Chelsea wins", 0), ("e3", "E", "Tie is the result", 1)]
    markets = pd.DataFrame(rows, columns=["market_id", "event_id", "question", "outcome"]).assign(platform="kalshi")
    markets["group"] = market_group(markets["question"])
    paired = two_sided_pairs(markets)
    assert markets.loc[paired, "market_id"].tolist() == ["a1", "a2", "b1", "b2"]
    flipped = two_sided_pairs(markets.assign(outcome=1 - markets["outcome"]))  # results play no part
    assert flipped.tolist() == paired.tolist()

    markets = markets.assign(event=markets["event_id"], two_sided_pair=paired)
    results = pair_results(markets).loc["kalshi"]
    assert (results[1], results[0], results[2]) == (1, 1, 0)  # B had one winner, A none
    kept = one_side_of_each_pair(markets.assign(horizon_days=1))
    assert sorted(kept["market_id"]) == ["a1", "b1", "c1", "c2", "d1", "d2", "e1", "e2", "e3"]


# ---------- the whole report on made-up data ----------

QUESTIONS = {"single_game": ["Team {i} vs. Team {j}", "Town {i} wins"],
             "other_sports": ["Will Team {i} win the 2026 NBA Finals?"],
             "not_sports": ["Will candidate {i} win the {j} election?", "Bitcoin above {i} on day {j}?"]}


def made_up_tables(seed=0, n=600):
    rng = np.random.default_rng(seed)
    markets, snapshots = [], []
    for platform in ["polymarket", "kalshi"]:
        for i in range(n):
            group = list(QUESTIONS)[i % 3]
            template = QUESTIONS[group][i % len(QUESTIONS[group])]
            close = pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 300)))
            price = rng.uniform(0, 1)
            market_id = f"{platform}:{i}"
            markets.append({"market_id": market_id, "platform": platform, "event_id": f"{platform}:e{i // 2}",
                            "question": template.format(i=i, j=i + 1), "category": "Sports" if group != "not_sports" else "Politics",
                            "open_time": close - pd.Timedelta(days=40), "close_time": close,
                            "outcome": int(rng.uniform() < price), "volume_usd": 1e6 + 1e3 * i})
            for horizon in HORIZONS_DAYS:
                snapshots.append({"market_id": market_id, "horizon_days": horizon,
                                  "price": float(np.clip(price + rng.normal(0, 0.05), 0, 1))})
    return pd.DataFrame(markets), pd.DataFrame(snapshots)


def test_report_is_built_from_made_up_data():
    markets, snapshots = made_up_tables()
    hand = pd.DataFrame({"sample": "random", "market_id": ["kalshi:0", "kalshi:2"], "platform": "kalshi",
                         "question": ["Team 0 vs. Team 1", "Will candidate 2 win the 3 election?"],
                         "hand_group": ["single_game", "other_sports"]})
    results = analyze(markets, snapshots, hand_labels=hand, n_boot=20)
    report = build_report(results, pd.Timestamp("2026-11-27", tz="UTC"))
    for heading in ["## Summary", "## 1. The two samples", "## 2. Calibration per platform and horizon",
                    "## 3. Like for like", "## 4. Why the Brier scores differ", "## 5. Price bands 7 days before close",
                    "## 6. Check", "## Limitations"]:
        assert heading in report
    assert "not a test of the forward-test hypothesis" in report
    assert results["validation"]["hand_summary"]["disagree"].sum() == 1  # the election question
    assert len(results["overall"]) == 2 * len(HORIZONS_DAYS)


def test_a_database_without_kalshi_is_refused():
    markets, snapshots = made_up_tables(n=30)
    markets = markets[markets["platform"] == "polymarket"]
    with pytest.raises(SystemExit, match="No Kalshi markets"):
        analyze(markets, snapshots[snapshots["market_id"].isin(markets["market_id"])], n_boot=5)


def test_prepare_adds_group_and_event():
    markets, snapshots = made_up_tables(n=6)
    markets, data = prepare(markets, snapshots)
    assert {"group", "event", "two_sided_pair"} <= set(data.columns)
    assert len(data) == len(snapshots)
