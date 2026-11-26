"""Tests for the forward-test results analysis, on synthetic data only (no network, no database)."""
import base64
import json
import re

import numpy as np
import pandas as pd
import pytest

from analysis import forward_test_results as ftr
from analysis.forward_test_report import audit_markdown, results_markdown, schedule_text
from forward_test import collector

T0 = pd.Timestamp("2026-10-28 10:00", tz="UTC")


def entry(market_id, ask, status="settled", outcome=0.0, event_id=None, group_a=True, fill_100=None, fill_1000=None,
          hours=0, **fields):
    row = {"market_id": market_id, "event_id": event_id or f"e-{market_id}", "question": f"{market_id}?",
           "token_id": f"tok-{market_id}", "recorded_at": T0 + pd.Timedelta(hours=hours), "run_id": 1,
           "scheduled_end": T0 + pd.Timedelta(days=7), "best_bid": ask - 0.01, "best_ask": ask, "midpoint": ask - 0.005,
           "spread": 0.01, "ask_size_at_best": 500.0, "fill_price_100": ask if fill_100 is None else fill_100,
           "fill_price_1000": ask if fill_1000 is None else fill_1000, "volume_at_entry": 200_000.0,
           "min_order_size": 5.0, "in_group_a": group_a, "status": status, "outcome": outcome}
    row.update(fields)
    return row


def resolution(market_id, final=True, won=False, closed_hours=48, tags=("sports",)):
    return {"market_id": market_id, "final": final,
            "winners": {f"tok-{market_id}": won, f"other-{market_id}": final and not won},
            "official_close_time": T0 + pd.Timedelta(hours=closed_hours) if final else None,
            "outcome_names": ["Yes", "No"], "token_ids": [f"tok-{market_id}", f"other-{market_id}"],
            "event_title": "Event", "event_tags": list(tags), "published_taker_fee": 0}


def positions_for(entries, resolutions, raw_checks=None):
    return ftr.build_positions(pd.DataFrame(entries), resolutions, raw_checks or {})


# ---------- matching and verification ----------

def test_positions_take_the_official_result_of_their_own_token():
    entries = [entry("a", 0.25, outcome=1.0), entry("b", 0.22, status="open", outcome=np.nan),
               entry("c", 0.55, group_a=False)]  # not Group A: never a position
    positions = positions_for(entries, [resolution("a", won=True), resolution("b", final=False)])

    assert list(positions["market_id"]) == ["a", "b"]
    assert list(positions["status"]) == ["settled", "open"] and positions["outcome"].iloc[0] == 1
    assert positions["stored_agrees"].all() and positions["outcome_name"].iloc[0] == "Yes"


def test_a_stored_result_that_disagrees_with_the_official_one_is_flagged():
    positions = positions_for([entry("a", 0.25, outcome=1.0)], [resolution("a", won=False)])
    assert positions["outcome"].iloc[0] == 0 and not positions["stored_agrees"].iloc[0]


def test_the_outcome_name_is_only_given_when_the_token_is_the_first_listed_one():
    official = resolution("a") | {"token_ids": ["other-a", "tok-a"], "outcome_names": ["No", "Yes"]}
    positions = positions_for([entry("a", 0.25)], [official])
    assert positions["outcome_name"].iloc[0] is None and not positions["first_listed_token"].iloc[0]


def book(asks, bids=((0.24, 100.0),), asset="tok-a"):
    return {"asset_id": asset, "timestamp": "1793181647000",
            "asks": [{"price": str(p), "size": str(s)} for p, s in asks],
            "bids": [{"price": str(p), "size": str(s)} for p, s in bids]}


def test_a_quote_is_verified_only_if_every_number_matches_the_raw_book():
    recorded = entry("a", 0.25, ask_size_at_best=1000.0, best_bid=0.24, fill_100=0.25, fill_1000=None)
    recorded["fill_price_1000"] = None  # $250 on offer: a $1,000 order can't fill
    assert ftr.verify_quote(recorded, book([(0.25, 1000.0)]))["raw_book"] == "verified"
    assert ftr.verify_quote(recorded, book([(0.26, 1000.0)]))["raw_book"] == "mismatch"
    assert ftr.verify_quote(recorded, book([(0.25, 1000.0)], asset="tok-b"))["raw_book"] == "mismatch"


# ---------- scenarios and performance ----------

def test_roi_divides_total_profit_by_total_capital_never_averages_trade_rois():
    positions = positions_for([entry("win", 0.20, outcome=1.0), entry("lose", 0.29)],
                              [resolution("win", won=True), resolution("lose")])
    perf = ftr.performance(ftr.scenario_rows(positions))
    assert perf["gross_roi"] == pytest.approx((1 - 0.20 - 0.29) / (0.20 + 0.29))  # 0.51 / 0.49
    assert perf["gross_roi"] != pytest.approx(np.mean([(1 - 0.20) / 0.20, -1.0]))  # average of trade ROIs: 1.5
    assert perf["break_even_win_rate"] == pytest.approx(0.245) and perf["edge"] == pytest.approx(0.5 - 0.245)


def test_dollar_orders_buy_dollars_over_the_average_fill_price():
    positions = positions_for([entry("a", 0.25, outcome=1.0, fill_100=0.26)], [resolution("a", won=True)])
    rows = ftr.scenario_rows(positions, 100)
    assert rows["shares"].iloc[0] == pytest.approx(100 / 0.26) and rows["capital"].iloc[0] == 100
    assert rows["profit"].iloc[0] == pytest.approx(100 / 0.26 - 100)


def test_unfillable_orders_are_counted_but_never_in_the_returns():
    entries = [entry("deep", 0.25, outcome=1.0), entry("thin", 0.25)]
    entries[1]["fill_price_1000"] = None  # the recorded book couldn't take $1,000
    positions = positions_for(entries, [resolution("deep", won=True), resolution("thin")])
    perf = ftr.performance(ftr.scenario_rows(positions, 1_000))
    assert (perf["fillable"], perf["unfillable"], perf["settled"]) == (1, 1, 1)
    assert perf["invested"] == 1_000 and perf["gross_roi"] == pytest.approx(1 / 0.25 - 1)


def test_unresolved_positions_are_neither_wins_nor_losses():
    positions = positions_for([entry("a", 0.25), entry("b", 0.20, status="open", outcome=np.nan)],
                              [resolution("a"), resolution("b", final=False)])
    perf = ftr.performance(ftr.scenario_rows(positions))
    assert (perf["settled"], perf["open"], perf["wins"], perf["losses"]) == (1, 1, 0, 1)
    assert perf["invested"] == pytest.approx(0.25) and perf["open_capital"] == pytest.approx(0.20)


def test_one_contract_is_flagged_below_the_minimum_order_size():
    positions = positions_for([entry("a", 0.25)], [resolution("a")])
    assert ftr.performance(ftr.scenario_rows(positions))["below_minimum_size"] == 1
    assert ftr.performance(ftr.scenario_rows(positions, 100))["below_minimum_size"] == 0  # 400 contracts


# ---------- uncertainty, exposure, concentration ----------

def test_bootstrap_resamples_whole_events():
    # Two events with two positions each: one event won both, the other lost both
    entries = [entry("a1", 0.25, outcome=1.0, event_id="A"), entry("a2", 0.25, outcome=1.0, event_id="A"),
               entry("b1", 0.25, event_id="B"), entry("b2", 0.25, event_id="B")]
    positions = positions_for(entries, [resolution("a1", won=True), resolution("a2", won=True),
                                        resolution("b1"), resolution("b2")])
    boot = ftr.event_bootstrap(ftr.scenario_rows(positions), n_boot=500)
    assert boot["events"] == 2
    assert boot["win_rate_low"] == 0 and boot["win_rate_high"] == 1  # all-or-nothing, never 1/4 or 3/4


def test_bootstrap_needs_at_least_two_settled_events():
    positions = positions_for([entry("a", 0.25)], [resolution("a")])
    assert np.isnan(ftr.event_bootstrap(ftr.scenario_rows(positions))["roi_low"])


def test_binomial_tail():
    assert ftr.binomial_at_most(0, 1, 0.3) == pytest.approx(0.7)
    assert ftr.binomial_at_most(2, 2, 0.3) == pytest.approx(1.0)


def test_exposure_counts_overlapping_capital_without_recycling_it():
    entries = [entry("a", 0.20, hours=0), entry("b", 0.30, hours=1), entry("c", 0.25, hours=48)]
    positions = positions_for(entries, [resolution("a", closed_hours=10), resolution("b", closed_hours=48),
                                        resolution("c", closed_hours=60)])
    exp = ftr.exposure(ftr.scenario_rows(positions), as_of=T0 + pd.Timedelta(days=10))
    # a and b overlap; b closes at the moment c opens, so b's capital is freed first
    assert exp["max_open_positions"] == 2 and exp["max_open_capital"] == pytest.approx(0.50)
    assert exp["total_capital"] == pytest.approx(0.75)


# ---------- audit helpers ----------

def test_missed_labels_are_confirmed_only_without_a_run_in_the_first_day():
    entries = pd.DataFrame([entry("x", 0.25, status="missed"), entry("y", 0.25, status="missed",
                                                                    scheduled_end=T0 + pd.Timedelta(days=30))])
    mark_x = T0  # x's 7-day mark
    checked = ftr.missed_check(entries, [mark_x + pd.Timedelta(hours=5)])
    assert dict(zip(checked["market_id"], checked["confirmed"])) == {"x": False, "y": True}


def test_scheduled_slots_count_from_the_slot_the_first_run_served():
    # GitHub queues a scheduled run after its slot: a run created at 12:19 served the 09:41 slot (or earlier)
    first = pd.Timestamp("2026-10-22 12:19", tz="UTC")
    assert ftr.scheduled_slots(first, pd.Timestamp("2026-10-22 18:41", tz="UTC")) == 4  # 09:41 ... 18:41


def test_slots_are_counted_with_the_schedule_each_run_was_made_from():
    created = ["2026-11-06 00:50", "2026-11-06 03:50", "2026-11-06 09:50",  # every 3 h: 4 slots 00:41-09:41, one skipped
               "2026-11-07 05:30",                                          # a manual run: not a slot
               "2026-11-08 00:50", "2026-11-09 00:50"]                      # every 12 h: 3 slots, the 12:41 one skipped
    gh = pd.DataFrame({"created_at": pd.to_datetime(created, utc=True),
                       "event": ["schedule"] * 3 + ["workflow_dispatch"] + ["schedule"] * 2,
                       "every_hours": [3, 3, 3, 3, 12, 12]})
    segments = ftr.schedule_segments(gh)
    assert [(s["every_hours"], s["scheduled_runs"], s["slots"]) for s in segments] == [(3, 3, 4), (12, 2, 3)]
    assert schedule_text({"schedules": segments}) == ("every 3 hours (Nov 06 – Nov 06: 3 runs for 4 slots), "
                                                      "then every 12 hours (Nov 08 – Nov 09: 2 runs for 3 slots)")


def test_cron_hours_reads_the_interval_and_refuses_other_forms():
    assert ftr.cron_hours("41 */12 * * *") == 12 and ftr.cron_hours("41 */3 * * *") == 3
    with pytest.raises(ValueError):
        ftr.cron_hours("41 0,12 * * *")  # a form scheduled_slots can't count: fail loudly, never guess


def test_the_schedule_is_read_from_the_workflow_file_at_the_runs_commit(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, params):
        calls.append(params)
        return {"content": base64.b64encode(b'on:\n  schedule:\n    - cron: "41 */12 * * *"  # note\n').decode()}

    monkeypatch.setattr(ftr, "get_with_retry", fake_get)
    assert ftr.workflow_cron_hours("abc123", tmp_path) == 12
    assert ftr.workflow_cron_hours("abc123", tmp_path) == 12  # from the saved response: a commit never changes
    assert calls == [{"ref": "abc123"}] and (tmp_path / "forward_test_yml_abc123.json").exists()


def test_period_labels_are_utc_days_not_poll_closing_times():
    assert ftr.period(pd.Timestamp("2026-11-02 23:59", tz="UTC")) == "before Nov 3"
    assert ftr.period(pd.Timestamp("2026-11-03 23:30", tz="UTC")) == "Nov 3"
    assert ftr.period(pd.Timestamp("2026-11-04 00:00", tz="UTC")) == "after Nov 3"


# ---------- whole analysis and reports ----------

RUNS = pd.DataFrame({"run_id": [1], "started_at": [T0], "finished_at": [T0], "status": ["success"],
                     "entered": [2], "missed": [0], "settled": [0], "collected_group_a": [True]})
GITHUB = pd.DataFrame({"github_run_id": [10], "created_at": [T0 - pd.Timedelta(minutes=2)], "event": ["schedule"],
                       "conclusion": ["success"], "every_hours": [3]})


def analyze(entries, resolutions):
    return ftr.analyze(pd.DataFrame(entries), RUNS, resolutions, {}, GITHUB, None,
                       as_of=T0 + pd.Timedelta(days=10), n_boot=200)


def test_reports_say_no_data_when_nothing_was_recorded():
    empty = pd.DataFrame(columns=list(entry("a", 0.25)))
    results = ftr.analyze(empty, RUNS.iloc[:0], [], {}, GITHUB.iloc[:0], None, as_of=T0)
    assert ftr.NO_DATA in results_markdown(results) and ftr.NO_DATA in audit_markdown(results)
    assert results["verdict"] == ftr.NO_DATA


def test_without_settled_positions_no_realized_return_is_reported():
    results = analyze([entry("a", 0.25, status="open", outcome=np.nan)], [resolution("a", final=False)])
    text = results_markdown(results)
    assert "No position has officially settled yet" in text and "Gross result at the best ask" not in text
    assert results["verdict"].startswith("PENDING: 0 of 100")


def test_the_verdict_stays_pending_below_100_settled_positions():
    results = analyze([entry("a", 0.25, outcome=1.0), entry("b", 0.25)], [resolution("a", won=True), resolution("b")])
    assert results["verdict"].startswith("PENDING: 2 of 100")
    assert "SUPPORTS" not in results_markdown(results)


def test_the_bundle_holds_aggregates_and_positions_but_no_secrets(tmp_path):
    results = analyze([entry("a", 0.25, outcome=1.0), entry("b", 0.25)], [resolution("a", won=True), resolution("b")])
    ftr.write_bundle(results, tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"positions.csv", "performance.csv", "comparison.csv",
                                                    "subgroups.csv", "price_selection.csv", "sports_split.csv",
                                                    "runs.csv", "pilot_daily.csv", "summary.json"}
    text = " ".join(p.read_text() for p in tmp_path.iterdir())
    assert "postgresql://" not in text and "password" not in text.lower()
    performance = pd.read_csv(tmp_path / "performance.csv")
    assert list(performance["scenario"]) == ["1 contract", "$100", "$1,000"]
    assert performance["net_roi"].isna().all()  # no verified fee model: never a net figure


# ---------- the historical-style comparison and the sports split ----------

def price_selection_entries():
    """a: selected by both prices; b: by the ask only; c: by the midpoint only (its ask is 0.31, so not Group A);
    n: by the ask only, like any Group A position, though it has no midpoint (a valid book with asks but no
    bids); x, m: never selected (invalid, missed)."""
    return [entry("a", 0.25, outcome=1.0), entry("b", 0.20, midpoint=0.195),
            entry("c", 0.31, midpoint=0.29, outcome=1.0, group_a=False),
            entry("x", 0.25, status="invalid", group_a=False),
            entry("m", 0.25, status="missed", group_a=False, best_ask=None, midpoint=None),
            entry("n", 0.25, best_bid=None, midpoint=None, spread=None, status="open", outcome=np.nan)]


def test_the_midpoint_cohort_is_built_from_every_quoted_entry_not_only_group_a():
    entries = pd.DataFrame(price_selection_entries())
    by_ask, by_midpoint = ftr.price_cohorts(entries)
    assert list(entries.loc[by_ask, "market_id"]) == ["a", "b", "n"]  # exactly Group A, midpoint or not
    assert list(entries.loc[by_midpoint, "market_id"]) == ["a", "c"]

    table = ftr.price_selection(entries, [resolution("a", won=True), resolution("b"), resolution("c", won=True)],
                                n_boot=50).set_index("selected_by")

    # n has no official result here: it is in the ask cohort but not settled, so no return changes
    assert table.loc["best ask", ["positions", "in_both", "only_this", "settled", "wins"]].tolist() == [3, 1, 2, 2, 1]
    assert table.loc["midpoint", ["positions", "in_both", "only_this", "settled", "wins"]].tolist() == [2, 1, 1, 2, 2]
    assert table["settled_with_midpoint"].tolist() == [2, 2]
    # One contract each, the same official results, valued at two prices: profit / capital
    assert table.loc["best ask", "roi_at_ask"] == pytest.approx((2 - 1 - 0.25 - 0.20) / (0.25 + 0.20))
    assert table.loc["best ask", "roi_at_midpoint"] == pytest.approx((2 - 1 - 0.245 - 0.195) / (0.245 + 0.195))
    assert table.loc["midpoint", "roi_at_ask"] == pytest.approx(2 / (0.25 + 0.31) - 1)
    assert table.loc["midpoint", "roi_at_midpoint"] == pytest.approx(2 / (0.245 + 0.29) - 1)
    assert table.loc["midpoint", ["avg_ask", "avg_midpoint"]].tolist() == pytest.approx([0.28, 0.2675])


def test_the_midpoint_comparison_leaves_the_group_a_results_and_verdict_unchanged():
    resolutions = [resolution("a", won=True), resolution("b"), resolution("c", won=True), resolution("n", final=False)]
    results = analyze(price_selection_entries(), resolutions)
    group_a_only = analyze([e for e in price_selection_entries() if e["market_id"] != "c"], resolutions)

    one = results["performance"]["1 contract"]
    # the midpoint-only market c is never a position
    assert pd.Series(one).equals(pd.Series(group_a_only["performance"]["1 contract"]))
    assert list(results["positions"]["market_id"]) == ["a", "b", "n"] and results["verdict"] == group_a_only["verdict"]
    ask = results["price_selection"].set_index("selected_by").loc["best ask"]
    # n has no midpoint but is a Group A position: the ask cohort is Group A exactly, with its settled result
    assert ask["positions"] == len(results["positions"]) and ask["settled"] == one["settled"]
    assert (ask["roi_at_ask"], ask["roi_at_ask_low"], ask["roi_at_ask_high"]) == pytest.approx(
        (one["gross_roi"], one["roi_low"], one["roi_high"]))


def test_a_group_a_position_without_a_midpoint_stays_in_the_ask_cohort_once_it_settles():
    # "nobid": a valid book with asks but no bids (forward_test.models.validate_book), so no midpoint
    entries = [entry("a", 0.25, outcome=1.0), entry("b", 0.22),
               entry("nobid", 0.24, best_bid=None, midpoint=None, spread=None, outcome=1.0)]
    results = analyze(entries, [resolution("a", won=True), resolution("b"), resolution("nobid", won=True)])
    one = results["performance"]["1 contract"]
    ask = results["price_selection"].set_index("selected_by").loc["best ask"]

    # The column labelled Group A holds exactly Group A's positions and settled result
    assert (ask["positions"], ask["settled"], ask["wins"]) == (3, 3, 2)
    assert (len(results["positions"]), one["settled"], one["wins"]) == (3, 3, 2)
    assert (ask["roi_at_ask"], ask["roi_at_ask_low"], ask["roi_at_ask_high"]) == pytest.approx(
        (one["gross_roi"], one["roi_low"], one["roi_high"]))
    # Valued at the midpoint it is left out, and the table says how many settled positions that covers
    assert ask["settled_with_midpoint"] == 2
    assert ask["roi_at_midpoint"] == pytest.approx((1 - 0.245 - 0.215) / (0.245 + 0.215))
    assert "| Settled positions valued at the midpoint | 2 of 3 | 2 of 2 |" in results_markdown(results)


def test_sports_matches_are_told_apart_by_the_recorded_question_with_their_hours_to_close():
    entries = [entry("tennis", 0.25, outcome=1.0, question="Lyon Open: Luca Van Assche vs Lorenzo Musetti"),
               entry("game", 0.22, question="Will the Lakers win on 2026-11-01?"),
               entry("fed", 0.28, question="Will the Fed cut rates in November?"),
               entry("later", 0.24, status="open", outcome=np.nan, question="Will it snow in Paris?")]
    resolutions = [resolution("tennis", won=True, closed_hours=8), resolution("game", closed_hours=20),
                   resolution("fed", closed_hours=160), resolution("later", final=False)]

    table = analyze(entries, resolutions)["sports_split"].set_index("markets")

    assert table.loc["Single game or match", ["positions", "settled", "wins"]].tolist() == [2, 2, 1]
    assert table.loc["Other", ["positions", "settled", "wins"]].tolist() == [2, 1, 0]
    assert table["median_hours_to_close"].tolist() == [14.0, 160.0]  # the open position has no close yet
    assert table.loc["Single game or match", "gross_roi"] == pytest.approx(1 / (0.25 + 0.22) - 1)
    assert table.loc["Other", "gross_roi"] == -1


def test_the_report_and_the_bundle_hold_the_midpoint_comparison_and_the_sports_split(tmp_path):
    entries = price_selection_entries() + [entry("match", 0.26, question="Paris Masters: Fritz vs Alcaraz")]
    results = analyze(entries, [resolution("a", won=True, closed_hours=150), resolution("b", closed_hours=170),
                                resolution("c", won=True), resolution("n", final=False),
                                resolution("match", closed_hours=6)])
    text = results_markdown(results)

    assert "## Historical-style comparison: the same markets selected by midpoint" in text
    assert "| Measure | Selected by best ask (Group A) | Selected by midpoint |" in text
    assert "Both prices select 2 of these markets, only the ask 2 and only the midpoint 1." in text
    assert "## Sports matches versus other markets" in text
    assert ("held a median of 6.0 hours for single games or matches and 160.0 hours (6.7 days) for other markets, "
            "from entry to official close: a sports market's scheduled end is set days after the match") in text
    ftr.write_bundle(results, tmp_path)
    assert list(pd.read_csv(tmp_path / "price_selection.csv")["positions"]) == [4, 3]
    assert list(pd.read_csv(tmp_path / "sports_split.csv")["positions"]) == [1, 3]


def test_an_empty_midpoint_cohort_is_reported_without_made_up_numbers():
    # The only position's ask is 0.20 but its midpoint 0.195: nothing is selected by midpoint
    text = results_markdown(analyze([entry("a", 0.20)], [resolution("a")]))
    assert "Both prices select 0 of these markets, only the ask 1 and only the midpoint 0." in text
    assert "| Return at the midpoint, one contract each (95% range) | -100.0% | n/a |" in text
    assert "Selected and valued by midpoint" not in text and not re.search(r"\bnan\b", text)


# ---------- regressions found by the independent review ----------

def test_dollar_scenarios_report_no_single_break_even_or_edge():
    # 15 cheap losers and 5 dearer winners: the plain win rate beats the harmonic mean, yet $100 each loses
    entries = [entry(f"l{i}", 0.20) for i in range(15)] + [entry(f"w{i}", 0.299, outcome=1.0) for i in range(5)]
    resolutions = [resolution(f"l{i}") for i in range(15)] + [resolution(f"w{i}", won=True) for i in range(5)]
    perf = ftr.performance(ftr.scenario_rows(positions_for(entries, resolutions), 100))
    assert perf["gross_roi"] < 0
    assert np.isnan(perf["edge"]) and np.isnan(perf["break_even_win_rate"])  # never a misleading positive edge


def test_a_void_position_returns_its_capital_when_it_closes():
    entries = [entry("void", 0.25, status="void", outcome=np.nan), entry("later", 0.25, hours=100)]
    official_void = resolution("void", closed_hours=2) | {"winners": {"tok-void": False, "other-void": False}}
    positions = positions_for(entries, [official_void, resolution("later", closed_hours=120)])
    assert positions["status"].iloc[0] == "void"
    exp = ftr.exposure(ftr.scenario_rows(positions), as_of=T0 + pd.Timedelta(days=30))
    assert exp["max_open_positions"] == 1 and exp["max_open_capital"] == pytest.approx(0.25)


def test_positions_without_a_usable_official_result_are_counted():
    entries = [entry("a", 0.25), entry("x", 0.25)]
    unmatched = resolution("x") | {"winners": {"someone-else": True, "other": False}}
    perf = ftr.performance(ftr.scenario_rows(positions_for(entries, [resolution("a"), unmatched])))
    assert (perf["settled"], perf["open"], perf["void"], perf["no_official_result"]) == (1, 0, 0, 1)


def test_group_a_membership_is_rechecked_against_the_rules():
    entries = [entry("ok", 0.25), entry("dear", 0.30), entry("thin", 0.25, volume_at_entry=50_000.0)]
    positions = positions_for(entries, [resolution(m) for m in ["ok", "dear", "thin"]])
    assert list(positions["meets_rules"]) == [True, False, False]


def test_with_nothing_settled_the_report_claims_no_direction():
    text = results_markdown(analyze([entry("a", 0.25, status="open", outcome=np.nan)], [resolution("a", final=False)]))
    assert "Nothing has settled, so there is no direction yet" in text
    assert "agree in direction" not in text and not re.search(r"\bnan\b", text)


def test_at_100_settled_positions_the_verdict_applies_and_pending_wording_goes():
    entries = [entry(f"m{i}", 0.25, outcome=float(i % 2)) for i in range(120)]
    results = analyze(entries, [resolution(f"m{i}", won=bool(i % 2)) for i in range(120)])
    text = results_markdown(results)
    assert not results["verdict"].startswith("PENDING")
    assert "Fewer than 100 settled positions" not in text and "provisional" not in text


def test_records_without_group_a_positions_are_pending_not_missing_data():
    results = analyze([entry("a", 0.55, group_a=False)], [])
    assert results["verdict"].startswith("PENDING: 0 of 100")
    assert ftr.NO_DATA not in audit_markdown(results)


def test_summary_json_is_strict_json(tmp_path):
    results = analyze([entry("a", 0.25, status="open", outcome=np.nan)], [resolution("a", final=False)])
    ftr.write_bundle(results, tmp_path)
    def no_nan(constant):
        raise ValueError(f"not valid JSON: {constant}")
    json.loads((tmp_path / "summary.json").read_text(), parse_constant=no_nan)


def test_times_are_always_shown_in_utc():
    assert ftr.fmt_time(pd.Timestamp("2026-11-03 18:00", tz="America/New_York")) == "2026-11-03 23:00:00 UTC"


# ---------- raw books in the saved GitHub artifacts ----------

def recorded_quote():
    """Entry "a" as recorded from book([(0.25, 1000.0)]): $250 on offer, so a $1,000 order can't fill."""
    return entry("a", 0.25, ask_size_at_best=1000.0, best_bid=0.24, fill_100=0.25) | {"fill_price_1000": None}


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    """GitHub run 10's artifact (GITHUB, which started database run 1), as saved locally before it expired.
    The collector's raw files are written straight into it: the artifact is its data/raw/forward_test/."""
    folder = tmp_path / "10"
    folder.mkdir()
    monkeypatch.setattr(ftr, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(collector, "RAW_DIR", folder)
    return folder


def check(entries):
    return ftr.raw_book_checks(pd.DataFrame(entries), RUNS, GITHUB)


def test_a_book_saved_by_the_current_collector_is_found_by_its_token(artifact):
    evidence = collector.Evidence(T0)
    collector.archive_book(book([(0.25, 1000.0)]) | {"hash": "h1"}, evidence)  # gzip, no timestamp or hash
    collector.archive_book(book([(0.40, 10.0)], asset="tok-b"), evidence)  # another market's book
    assert [p.name.endswith(".json.gz") for p in artifact.rglob("book_*")] == [True, True]

    raw = check([recorded_quote()])["a"]

    assert raw["raw_book"] == "verified" and raw["ask_levels"] == 1
    assert raw["exchange_time"] is None  # the archived body has no timestamp: none is made up


def test_a_book_saved_by_the_original_collector_is_still_found(artifact):
    folder = artifact / "2026-10-28" / "1000"
    folder.mkdir(parents=True)
    (folder / "book_tok-a.json").write_text(json.dumps(book([(0.25, 1000.0)])))  # book_<token[-12:]>.json

    raw = check([recorded_quote()])["a"]

    assert raw["raw_book"] == "verified"
    assert raw["exchange_time"] == pd.Timestamp("2026-10-28 10:00:47", tz="UTC")  # the book's own timestamp


def test_with_two_runs_in_one_artifact_the_quote_is_checked_against_each_book_of_its_token(artifact):
    # A pilot run three minutes earlier, in the same GitHub run, saw a different book for the same token
    collector.archive_book(book([(0.27, 50.0)]), collector.Evidence(T0 - pd.Timedelta(minutes=3)))
    assert check([recorded_quote()])["a"]["raw_book"] == "mismatch"
    collector.archive_book(book([(0.25, 1000.0)]), collector.Evidence(T0))  # the Group A run's own book
    assert check([recorded_quote()])["a"]["raw_book"] == "verified"


def test_a_token_without_a_saved_book_is_reported_missing(artifact):
    collector.archive_book(book([(0.40, 10.0)], asset="tok-b"), collector.Evidence(T0))
    assert check([recorded_quote()])["a"] == {"raw_book": "missing from artifact"}


# ---------- which runs count ----------

def test_pilot_only_runs_dont_count_as_the_collector_being_there():
    # Mirrors storage's test_a_pilot_only_run_doesnt_hide_a_missed_group_a_market: "absent" crossed its
    # 7-day mark at T0 + 1 day, and the only run in its first day after that collected the election pilot
    runs = pd.DataFrame({"run_id": [1, 2, 3], "status": ["success"] * 3, "collected_group_a": [True, False, True],
                         "started_at": [T0, T0 + pd.Timedelta(days=1, hours=2), T0 + pd.Timedelta(days=3)],
                         "finished_at": [T0] * 3, "entered": [0] * 3, "missed": [0, 0, 1], "settled": [0] * 3})
    absent = entry("absent", 0.25, status="missed", group_a=False, run_id=3,
                   scheduled_end=T0 + pd.Timedelta(days=8), recorded_at=T0 + pd.Timedelta(days=3))
    results = ftr.analyze(pd.DataFrame([absent]), runs, [], {}, GITHUB, None, as_of=T0 + pd.Timedelta(days=4))
    audit = results["audit"]
    assert (audit["missed_labels"], audit["missed_confirmed"]) == (1, 1)
    assert audit["online_success"] == 2 and audit["max_gap_hours"] == 72  # the pilot run splits no gap


def test_a_run_still_running_long_after_it_started_counts_as_failed():
    # Killed (e.g. by the workflow's timeout) before it could log its end, and not yet marked by a later run
    as_of = T0 + pd.Timedelta(hours=5)
    runs = pd.DataFrame({"run_id": [1, 2, 3, 4], "status": ["success", "failed", "running", "running"],
                         "started_at": [T0, T0 + pd.Timedelta(hours=1), T0 + pd.Timedelta(hours=2),
                                        as_of - pd.Timedelta(minutes=10)],  # the last one may still be going
                         "collected_group_a": [True] * 4})
    assert list(ftr.failed_runs(runs, as_of)) == [False, True, True, False]
    results = ftr.analyze(pd.DataFrame([entry("a", 0.25)]), runs, [resolution("a")], {}, GITHUB, None,
                          as_of=as_of, n_boot=50)
    assert results["audit"]["online_logged_failures"] == 2


# ---------- entry times, runs, void positions and events (second review) ----------

def test_the_exchange_time_is_the_one_stored_with_the_entry_or_else_the_raw_books():
    # The current collector stores the book's exchange time with the entry (the books it archives have none);
    # an older entry has only its raw book's timestamp, and "expired" has neither
    stored = T0 + pd.Timedelta(hours=1, seconds=-0.4)
    entries = [entry("old", 0.25), entry("new", 0.25, hours=1, book_exchange_time=stored),
               entry("expired", 0.25, hours=2)]
    raw = {"old": {"raw_book": "verified", "exchange_time": T0 + pd.Timedelta(seconds=2)},
           "new": {"raw_book": "verified", "exchange_time": None}}
    results = ftr.analyze(pd.DataFrame(entries), RUNS, [resolution(m) for m in ["old", "new", "expired"]], raw,
                          GITHUB, None, as_of=T0 + pd.Timedelta(days=10), n_boot=50)

    times = results["positions"]["exchange_time"]
    assert times.iloc[:2].tolist() == [T0 + pd.Timedelta(seconds=2), stored] and pd.isna(times.iloc[2])
    assert results["audit"]["exchange_lag_seconds"] == pytest.approx((-0.4, 2.0))
    assert ("The exchange's own book timestamps, for the 2 of 3 positions that have one, are -0.40 s to +2.00 s "
            "from the entry's time") in audit_markdown(results)


def test_positions_entered_in_one_run_count_as_one_run_whatever_their_entry_times(tmp_path):
    # The current collector times each entry when its book was observed: run 1 began just before midnight
    # and recorded two election markets after it, run 2 one more two days later
    start = pd.Timestamp("2026-10-28 23:59:30", tz="UTC")
    runs = pd.DataFrame({"run_id": [1, 2], "started_at": [start, start + pd.Timedelta(days=2)],
                         "finished_at": [start, start + pd.Timedelta(days=2)], "status": ["success"] * 2,
                         "entered": [2, 1], "missed": [0, 0], "settled": [0, 0], "collected_group_a": [True, True]})
    entries = [entry("a", 0.25, recorded_at=start + pd.Timedelta(seconds=10)),
               entry("b", 0.25, recorded_at=start + pd.Timedelta(seconds=40)),
               entry("c", 0.25, recorded_at=start + pd.Timedelta(days=2, seconds=10), run_id=2)]
    resolutions = [resolution(m, closed_hours=24 * 5, tags=("midterms",)) for m in ["a", "b", "c"]]
    results = ftr.analyze(pd.DataFrame(entries), runs, resolutions, {}, GITHUB, None,
                          as_of=start + pd.Timedelta(days=10), n_boot=50)
    text = results_markdown(results)

    assert results["audit"]["election_entry_runs"] == 2
    assert "3 are election markets, entered in 2 run(s) (2026-10-28, 2026-10-30)" in text  # the runs' own dates
    assert "2 positions were entered in a single run (started 2026-10-28 23:59:30 UTC)" in text
    ftr.write_bundle(results, tmp_path)
    assert list(pd.read_csv(tmp_path / "positions.csv")["run_id"]) == [1, 1, 2]


def test_the_audit_says_which_entry_times_are_the_run_start_and_which_follow_the_book():
    # Run 1 began at T0. The original collector stamped every entry with its run's start, and the current one
    # still does for 'missed' labels, but it times an entered market just after its book arrived
    received = T0 + pd.Timedelta(seconds=3)
    entries = [entry("old", 0.25),
               entry("new", 0.25, recorded_at=received + pd.Timedelta(milliseconds=5), book_received_at=received),
               entry("late", 0.25, status="missed", group_a=False)]
    results = analyze(entries, [resolution("old"), resolution("new")])
    audit = results["audit"]

    assert (audit["recorded_at_is_run_start"], audit["recorded_at_after_book"], audit["recorded_at_other"]) == (2, 1, 0)
    assert ("An entry's time is its run's start (database clock) for 2 of 3 entries (the original collector's rule, "
            "still used for 'missed' labels), and the moment the current collector assembled the entry's "
            "observation, at or after its order book arrived, for 1.") in audit_markdown(results)


def test_a_void_position_is_counted_wherever_positions_are_totalled():
    entries = [entry("won", 0.25, outcome=1.0), entry("lost", 0.25), entry("open", 0.25, status="open", outcome=np.nan),
               entry("void", 0.25, status="void", outcome=np.nan)]
    official_void = resolution("void") | {"winners": {"tok-void": False, "other-void": False}}
    resolutions = [resolution("won", won=True), resolution("lost"), resolution("open", final=False), official_void]
    text = results_markdown(analyze(entries, resolutions))

    # 2 settled + 1 unresolved + 1 void = the 4 positions
    assert "**4 Group A paper positions**" in text and "**2 have officially settled: 1 won, 1 lost**" in text
    assert "1 remain unresolved and 1 is void (final without a single winner" in text
    assert "| Settled | Unresolved | Void | Wins |" in text
    without_void = results_markdown(analyze(entries[:3], resolutions[:3]))
    assert "| Settled | Unresolved | Wins |" in without_void and " void" not in without_void.split("## Research")[0]


def test_positions_in_one_event_are_called_related_not_sharing_an_outcome():
    # Two questions in one event, settled differently: one won, one lost
    entries = [entry("a1", 0.25, outcome=1.0, event_id="A"), entry("a2", 0.25, event_id="A")]
    text = results_markdown(analyze(entries, [resolution("a1", won=True), resolution("a2")]))
    assert "share their outcome" not in text
    assert "positions in the same event can settle differently but may be related" in text
