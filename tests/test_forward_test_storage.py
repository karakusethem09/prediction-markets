"""End-to-end tests of forward-test collections: a fake collector (no network) and the throwaway test
schema from conftest.py, with the migration applied first (skipped without PostgreSQL; failing in CI)."""
from datetime import timedelta

import pandas as pd
import psycopg
import pytest
import requests

import forward_test.__main__ as lab
from analysis import forward_test_results as ftr
from forward_test.collector import order_books as real_order_books  # fake_collector replaces it
from forward_test.storage import SchemaNotReady, health, load_entries, migrate, save

NOW = pd.Timestamp("2026-10-28 10:00", tz="UTC")
META = {"requested_at": NOW, "received_at": NOW, "sha256": None}


def candidate(market_id, days_left, **fields):
    market = {"market_id": market_id, "platform": "polymarket", "event_id": f"e-{market_id}", "event_title": "Event",
              "question": f"{market_id}?", "outcome_names": ["Yes", "No"], "token_ids": [f"tok-{market_id}", f"no-{market_id}"],
              "observed_outcome": "Yes", "token_id": f"tok-{market_id}", "scheduled_end": NOW + timedelta(days=days_left),
              "market_start": pd.Timestamp("2026-09-01", tz="UTC"), "market_active": True, "market_closed": False,
              "accepting_orders": True, "volume_at_entry": 250_000.0, "liquidity_at_entry": 10_000.0}
    market.update(fields)
    return market


@pytest.fixture
def lab_db(db_url):
    """The test schema with the forward-test migrations applied, as `python -m forward_test migrate` does."""
    with psycopg.connect(db_url, autocommit=True) as conn:
        migrate(conn)
    return db_url


@pytest.fixture
def fake_collector(monkeypatch, tmp_path):
    """A collector we control: markets near entry, pilot markets, asks per token, results."""
    fake = {"near": [], "pilot": [], "asks": {}, "results": {}, "tags": {}}
    c = lab.collector
    monkeypatch.setattr(c, "RAW_DIR", tmp_path)

    def book(token):
        ask = fake["asks"].get(token)
        if ask is None:
            return {"error": "no order book (404)", "requested_at": None, "received_at": None, "sha256": None}
        bids = [] if ask == "no-asks" else [(round(ask - 0.02, 3), 100.0)]
        asks = [] if ask == "no-asks" else [(ask, 1000.0)]
        return {"bids": bids, "asks": asks, "tick_size": 0.01, "min_order_size": 5.0, "last_trade_price": None,
                "book_exchange_time": NOW - timedelta(minutes=1), "book_hash": "h", "requested_at": NOW,
                "received_at": NOW + timedelta(seconds=1), "sha256": None, "error": None}

    monkeypatch.setattr(c, "open_markets_near_entry", lambda now, evidence: [(dict(m), META) for m in fake["near"]])
    monkeypatch.setattr(c, "to_candidate", lambda raw: dict(raw))
    monkeypatch.setattr(c, "order_books", lambda tokens, evidence: {t: book(t) for t in tokens})
    monkeypatch.setattr(c, "event_tags", lambda event_id, evidence, cache: fake["tags"].get(event_id, []))
    monkeypatch.setattr(c, "election_events", lambda evidence: [])
    monkeypatch.setattr(c, "pilot_markets", lambda events, min_volume, evidence:
                        [dict(m, metadata=META, classification="us_midterms_2026", event_tags=["midterms"])
                         for m in fake["pilot"] if m["volume_at_entry"] >= min_volume])
    monkeypatch.setattr(c, "market_result", lambda market_id, evidence: fake["results"].get(
        market_id, {"closed": False, "final": False, "outcome": None, "final_volume": 0.0}))
    return fake


def query(db_url, sql):
    with psycopg.connect(db_url) as conn:
        return conn.execute(sql).fetchall()


def test_collection_refuses_to_run_before_the_migration(db_url, fake_collector):
    with pytest.raises(SchemaNotReady):
        lab.run_collection(db_url, now=NOW)


def test_entries_are_recorded_once_and_linked_to_their_observation(lab_db, fake_collector):
    fake_collector["near"] = [candidate("a", 6.9), candidate("b", 6.9)]
    fake_collector["asks"] = {"tok-a": 0.25, "tok-b": 0.55}

    assert lab.run_collection(lab_db, now=NOW)["entered"] == 2
    assert lab.run_collection(lab_db, now=NOW)["entered"] == 0  # rerunning never duplicates

    rows = query(lab_db, "SELECT e.market_id, e.in_group_a, e.observed_outcome, o.book_exchange_time "
                         "FROM forward_test_entries e JOIN forward_test_observations o USING (observation_id) ORDER BY 1")
    assert [(m, a, o) for m, a, o, _ in rows] == [("a", True, "Yes"), ("b", False, "Yes")]
    assert rows[0][3] == NOW - timedelta(minutes=1)  # the exchange's book time, kept


def test_saving_the_same_run_twice_adds_nothing(lab_db, fake_collector):
    fake_collector["pilot"] = [candidate("p", 20)]
    fake_collector["asks"] = {"tok-p": 0.40}
    result = lab.run_collection(lab_db, now=NOW, experiments=["election_2026_pilot"])
    run_id = query(lab_db, "SELECT max(run_id) FROM forward_test_runs")[0][0]
    rows_before = query(lab_db, "SELECT count(*) FROM forward_test_observations")[0][0]

    again = query(lab_db, f"SELECT * FROM forward_test_observations WHERE run_id = {run_id}")
    assert result["observations"]["election_2026_pilot"] == 1 and len(again) == 1
    with psycopg.connect(lab_db) as conn:  # the same observation saved again (e.g. a retried save)
        cursor = conn.execute(f"SELECT * FROM forward_test_observations WHERE run_id = {run_id}")
        names = [d.name for d in cursor.description]
        row = dict(zip(names, cursor.fetchone()))
        save(conn, observations=[{k: v for k, v in row.items() if k != "observation_id"}])
    assert query(lab_db, "SELECT count(*) FROM forward_test_observations")[0][0] == rows_before


def test_observations_are_append_only(lab_db, fake_collector):
    fake_collector["pilot"] = [candidate("p", 20)]
    fake_collector["asks"] = {"tok-p": 0.40}
    lab.run_collection(lab_db, now=NOW, experiments=["election_2026_pilot"])
    with psycopg.connect(lab_db) as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("UPDATE forward_test_observations SET best_ask = 0.99")


def test_a_changed_scheduled_end_keeps_both_observations(lab_db, fake_collector):
    fake_collector["asks"] = {"tok-p": 0.40}
    fake_collector["pilot"] = [candidate("p", 20)]
    lab.run_collection(lab_db, now=NOW, experiments=["election_2026_pilot"])
    fake_collector["pilot"] = [candidate("p", 27)]  # the platform moved the end date a week later
    lab.run_collection(lab_db, now=NOW + timedelta(hours=5), experiments=["election_2026_pilot"])

    ends = [r[0] for r in query(lab_db, "SELECT scheduled_end FROM forward_test_observations ORDER BY observation_id")]
    assert ends == [NOW + timedelta(days=20), NOW + timedelta(days=27)]  # history kept, nothing overwritten


def test_missed_only_when_the_collector_was_absent(lab_db, fake_collector):
    lab.run_collection(lab_db, now=NOW - timedelta(days=5))  # the test began 5 days ago (one run, nothing open)

    # "absent": crossed its mark 3 days ago with no run in its first day; "below": runs DID happen then
    fake_collector["near"] = [candidate("absent", 4)]
    assert lab.run_collection(lab_db, now=NOW)["missed"] == 1
    lab.run_collection(lab_db, now=NOW + timedelta(hours=5))  # a run inside "below"'s first day
    # "below" crossed its mark an hour before NOW; runs at NOW and NOW+5h fell inside its first day,
    # but it is first returned 1.5 days later (it only reached $100,000 then)
    fake_collector["near"] = [candidate("below", 7 - 1 / 24)]
    assert lab.run_collection(lab_db, now=NOW + timedelta(days=1, hours=12))["missed"] == 0
    assert query(lab_db, "SELECT market_id, status FROM forward_test_entries") == [("absent", "missed")]


def test_a_pilot_only_run_doesnt_hide_a_missed_group_a_market(lab_db, fake_collector):
    lab.run_collection(lab_db, now=NOW - timedelta(days=5))  # the test began 5 days ago
    # The only run in the market's first day collected the election pilot, which never looks at Group A's markets
    lab.run_collection(lab_db, now=NOW - timedelta(days=3) + timedelta(hours=2), experiments=["election_2026_pilot"])
    fake_collector["near"] = [candidate("absent", 4)]  # crossed its 7-day mark 3 days ago
    assert lab.run_collection(lab_db, now=NOW)["missed"] == 1
    with psycopg.connect(lab_db) as conn:
        assert health(conn)["missed_confirmed"] == 1


def test_an_invalid_book_is_recorded_as_invalid_not_traded(lab_db, fake_collector):
    fake_collector["near"] = [candidate("x", 6.9), candidate("empty", 6.9)]
    fake_collector["asks"] = {"tok-empty": "no-asks"}  # tok-x has no book at all
    result = lab.run_collection(lab_db, now=NOW)

    assert result["invalid_entries"] == 2 and result["entered"] == 0
    rows = dict(query(lab_db, "SELECT market_id, book_error FROM forward_test_observations"))
    assert rows == {"x": "no order book (404)", "empty": "no asks: nothing to buy"}
    assert {s for (s,) in query(lab_db, "SELECT status FROM forward_test_entries")} == {"invalid"}


def test_the_two_experiments_never_mix(lab_db, fake_collector):
    # A pilot market priced like Group A is observed, but it never becomes a paper trade
    fake_collector["pilot"] = [candidate("pilot-a", 30)]
    fake_collector["near"] = [candidate("frozen-a", 6.9)]
    fake_collector["asks"] = {"tok-pilot-a": 0.25, "tok-frozen-a": 0.25}
    lab.run_collection(lab_db, now=NOW)

    assert query(lab_db, "SELECT market_id FROM forward_test_entries") == [("frozen-a",)]
    rows = query(lab_db, "SELECT experiment, market_id, meets_group_a_price FROM forward_test_observations ORDER BY 1")
    assert rows == [("election_2026_pilot", "pilot-a", True), ("group_a_7day", "frozen-a", True)]


def test_dry_run_changes_nothing(lab_db, fake_collector, tmp_path):
    fake_collector["near"] = [candidate("a", 6.9)]
    fake_collector["pilot"] = [candidate("p", 20)]
    fake_collector["asks"] = {"tok-a": 0.25, "tok-p": 0.40}
    tables = ["forward_test_runs", "forward_test_entries", "forward_test_observations", "forward_test_raw"]
    before = [query(lab_db, f"SELECT count(*) FROM {t}")[0][0] for t in tables]

    result = lab.run_collection(lab_db, now=NOW, dry_run=True)

    assert result["entered"] == 1 and result["observations"]["election_2026_pilot"] == 1  # it did the work...
    assert [query(lab_db, f"SELECT count(*) FROM {t}")[0][0] for t in tables] == before  # ...and saved nothing
    assert not list(tmp_path.rglob("*.json*"))  # not even files


def test_limit_caps_markets_per_experiment(lab_db, fake_collector):
    fake_collector["near"] = [candidate(f"m{i}", 6.9) for i in range(5)]
    fake_collector["pilot"] = [candidate(f"p{i}", 20) for i in range(5)]
    fake_collector["asks"] = {f"tok-m{i}": 0.25 for i in range(5)} | {f"tok-p{i}": 0.4 for i in range(5)}
    result = lab.run_collection(lab_db, now=NOW, limit=2)
    assert result["entered"] == 2 and result["observations"]["election_2026_pilot"] == 2


def test_recorded_markets_are_settled_once_final(lab_db, fake_collector):
    fake_collector["near"] = [candidate("a", 6.9), candidate("v", 6.9)]
    fake_collector["asks"] = {"tok-a": 0.25, "tok-v": 0.28}
    lab.run_collection(lab_db, now=NOW)
    fake_collector["near"] = []
    fake_collector["results"] = {"a": {"closed": True, "final": True, "outcome": 1, "final_volume": 900_000.0},
                                 "v": {"closed": True, "final": True, "outcome": None, "final_volume": 1.0}}
    assert lab.run_collection(lab_db, now=NOW + timedelta(days=8))["settled"] == 2
    assert dict(query(lab_db, "SELECT market_id, status FROM forward_test_entries")) == {"a": "settled", "v": "void"}


def test_a_failed_run_is_logged_and_saves_nothing(lab_db, fake_collector, monkeypatch):
    fake_collector["near"] = [candidate("a", 6.9)]
    fake_collector["asks"] = {"tok-a": 0.25}
    lab.run_collection(lab_db, now=NOW)

    def broken(evidence):
        raise RuntimeError("API down")

    # A request that fails for good outside the per-market steps stops the run: here the pilot's event list,
    # read after b's entry was put together. Nothing of the run is saved, b included
    monkeypatch.setattr(lab.collector, "election_events", broken)
    fake_collector["near"] = [candidate("b", 6.9)]
    fake_collector["asks"]["tok-b"] = 0.25
    with pytest.raises(RuntimeError):
        lab.run_collection(lab_db, now=NOW)
    assert query(lab_db, "SELECT status, error FROM forward_test_runs ORDER BY run_id")[-1] == ("failed", "RuntimeError: API down")
    assert query(lab_db, "SELECT count(*) FROM forward_test_entries WHERE market_id = 'b'") == [(0,)]


def test_a_market_whose_order_book_cant_be_read_is_left_unrecorded_and_entered_at_the_next_run(
        lab_db, fake_collector, monkeypatch, capsys):
    fake_collector["near"] = [candidate("a", 6.9), candidate("down", 6.9), candidate("x", 6.9)]
    fake_collector["pilot"] = [candidate("p", 20), candidate("p-down", 20)]
    unreachable = {"tok-down", "tok-p-down"}

    def get(url, params):  # one order book: the real collector code runs, only HTTP is faked
        token = params["token_id"]
        if token in unreachable:
            raise RuntimeError(f"Gave up on {url} after 5 attempts")
        if token == "tok-x":
            raise requests.HTTPError(response=type("R", (), {"status_code": 404})())
        return {"asset_id": token, "bids": [{"price": "0.23", "size": "100"}], "asks": [{"price": "0.25", "size": "1000"}]}

    def post(url, body):  # every batch request gets no answer after every retry
        raise RuntimeError(f"Gave up on {url} after 5 attempts")

    monkeypatch.setattr(lab.collector, "order_books", real_order_books)
    monkeypatch.setattr(lab.collector, "get_with_retry", get)
    monkeypatch.setattr(lab.collector, "post_with_retry", post)

    result = lab.run_collection(lab_db, now=NOW)

    assert (result["entered"], result["invalid_entries"]) == (1, 1)  # x has no book (404): invalid, as before
    assert result["books_not_read"] == {"group_a_7day": 1, "election_2026_pilot": 1}
    assert "'books_not_read': {'group_a_7day': 1, 'election_2026_pilot': 1}" in capsys.readouterr().out
    assert query(lab_db, "SELECT status FROM forward_test_runs") == [("success",)]  # the read-back check agreed
    assert dict(query(lab_db, "SELECT market_id, status FROM forward_test_entries")) == {"a": "open", "x": "invalid"}
    observed = query(lab_db, "SELECT experiment, market_id FROM forward_test_observations ORDER BY 1, 2")
    assert observed == [("election_2026_pilot", "p"), ("group_a_7day", "a"), ("group_a_7day", "x")]

    unreachable.clear()  # 12 hours later, still within the first day after "down"'s 7-day mark
    again = lab.run_collection(lab_db, now=NOW + timedelta(hours=12), experiments=["group_a_7day"])

    assert (again["entered"], again["books_not_read"]["group_a_7day"]) == (1, 0)
    assert dict(query(lab_db, "SELECT market_id, status FROM forward_test_entries")) == {
        "a": "open", "down": "open", "x": "invalid"}


@pytest.mark.parametrize("error", [RuntimeError("Gave up after 5 attempts"),
                                   requests.HTTPError("404 Client Error")])
def test_a_result_that_cant_be_read_leaves_the_market_open_for_the_next_run(lab_db, fake_collector, monkeypatch,
                                                                             error):
    fake_collector["near"] = [candidate("a", 6.9), candidate("b", 6.9)]
    fake_collector["asks"] = {"tok-a": 0.25, "tok-b": 0.28}
    lab.run_collection(lab_db, now=NOW)
    fake_collector["near"] = []
    fake_collector["results"] = {"a": {"closed": True, "final": True, "outcome": 1, "final_volume": 900_000.0},
                                 "b": {"closed": True, "final": True, "outcome": 0, "final_volume": 1.0}}
    reachable = lab.collector.market_result

    def unreachable_a(market_id, evidence):
        if market_id == "a":
            raise error
        return reachable(market_id, evidence)

    monkeypatch.setattr(lab.collector, "market_result", unreachable_a)
    result = lab.run_collection(lab_db, now=NOW + timedelta(days=8))

    assert (result["settled"], result["results_not_read"]) == (1, 1)  # b settled; a counted, not lost
    assert query(lab_db, "SELECT status FROM forward_test_runs ORDER BY run_id")[-1] == ("success",)
    assert dict(query(lab_db, "SELECT market_id, status FROM forward_test_entries")) == {"a": "open", "b": "settled"}
    monkeypatch.setattr(lab.collector, "market_result", reachable)
    assert lab.run_collection(lab_db, now=NOW + timedelta(days=8, hours=12))["settled"] == 1  # tried again
    assert dict(query(lab_db, "SELECT market_id, status FROM forward_test_entries")) == {"a": "settled", "b": "settled"}


def test_a_killed_run_counts_as_failed_and_the_next_run_logs_it(lab_db, fake_collector):
    lab.run_collection(lab_db, now=NOW)
    with psycopg.connect(lab_db, autocommit=True) as conn:  # e.g. stopped by the workflow's 20-minute timeout
        conn.execute("INSERT INTO forward_test_runs (status, started_at) VALUES "
                     "('running', now() - interval '2 hours'), ('running', now() - interval '10 minutes')")
        h = health(conn)
    assert (h["runs"]["running"], h["runs"]["unfinished"]) == (2, 1)  # the recent one may still be going
    text, healthy = lab.health_report(h, NOW + timedelta(minutes=5), lab.STALE_AFTER)
    assert not healthy and "KILLED: 1 runs still 'running' more than 1:00:00 after they started" in text

    lab.run_collection(lab_db, now=NOW + timedelta(hours=12))

    rows = query(lab_db, "SELECT status, finished_at IS NOT NULL, error FROM forward_test_runs ORDER BY run_id")
    assert rows == [("success", True, None),
                    ("failed", True, "killed or timed out: no end logged within 1 h of its start"),
                    ("running", False, None), ("success", True, None)]
    with psycopg.connect(lab_db) as conn:
        h = health(conn)
    assert (h["runs"]["failed"], h["runs"]["unfinished"], h["latest_failure"][0]) == (1, 0, 2)
    text, healthy = lab.health_report(h, NOW + timedelta(hours=12, minutes=5), lab.STALE_AFTER)
    assert healthy and "1 failed runs; latest: run 2" in text and "KILLED" not in text


def test_the_results_audit_also_ignores_pilot_only_runs(lab_db, fake_collector):
    # The same history as test_a_pilot_only_run_doesnt_hide_a_missed_group_a_market, read the way
    # src/analysis/forward_test_results.py reads the online database
    lab.run_collection(lab_db, now=NOW - timedelta(days=5))
    lab.run_collection(lab_db, now=NOW - timedelta(days=3) + timedelta(hours=2), experiments=["election_2026_pilot"])
    fake_collector["near"] = [candidate("absent", 4)]
    lab.run_collection(lab_db, now=NOW)

    runs = ftr.load_runs(lab_db)
    entries = ftr.read_query(lab_db, "SELECT * FROM forward_test_entries")
    assert list(runs["collected_group_a"]) == [True, False, True]
    no_github_runs = pd.DataFrame(columns=["github_run_id", "created_at", "event", "conclusion", "every_hours"])
    audit = ftr.analyze(entries, runs, [], {}, no_github_runs, None, as_of=NOW)["audit"]
    assert (audit["missed_labels"], audit["missed_confirmed"], audit["online_success"]) == (1, 1, 2)
    assert audit["max_gap_hours"] == 5 * 24


def test_report_waits_for_enough_trades_before_a_verdict(lab_db, fake_collector):
    fake_collector["near"] = [candidate("a", 6.9)]
    fake_collector["asks"] = {"tok-a": 0.25}
    lab.run_collection(lab_db, now=NOW)
    fake_collector["near"] = []
    fake_collector["results"] = {"a": {"closed": True, "final": True, "outcome": 1, "final_volume": 1.0}}
    lab.run_collection(lab_db, now=NOW + timedelta(days=8))
    text = lab.report(load_entries(lab_db))
    assert "Group A (best ask 20-30 cents): 1 entered, 1 settled" in text
    assert "Verdict: not yet (1 of 100 settled Group A trades needed)" in text


def test_each_run_records_its_settings_and_the_volume_floor_is_applied(lab_db, fake_collector, monkeypatch):
    monkeypatch.delenv("GITHUB_WORKFLOW", raising=False)  # GitHub Actions sets it; outside a workflow it's "local"
    fake_collector["pilot"] = [candidate("big", 20), candidate("small", 20, volume_at_entry=50_000.0)]
    fake_collector["asks"] = {"tok-big": 0.4, "tok-small": 0.4}
    lab.run_collection(lab_db, now=NOW, experiments=["election_2026_pilot"], pilot_min_volume=100_000)

    assert query(lab_db, "SELECT market_id FROM forward_test_observations") == [("big",)]
    settings = query(lab_db, "SELECT settings FROM forward_test_runs")[0][0]
    assert settings == {"experiments": ["election_2026_pilot"], "pilot_min_volume": 100_000, "limit": None,
                        "trigger": "local"}


def test_group_a_markets_outside_elections_are_labelled_not_election(lab_db, fake_collector):
    fake_collector["near"] = [candidate("game", 6.9, event_title="Lakers vs. Celtics")]
    fake_collector["asks"] = {"tok-game": 0.25}
    lab.run_collection(lab_db, now=NOW, experiments=["group_a_7day"])
    assert query(lab_db, "SELECT classification FROM forward_test_observations") == [("not_election",)]


def test_a_run_whose_rows_cant_be_read_back_is_logged_as_failed(lab_db, fake_collector, monkeypatch):
    fake_collector["pilot"] = [candidate("p", 20)]
    fake_collector["asks"] = {"tok-p": 0.40}
    monkeypatch.setattr(lab, "saved_counts", lambda conn, run_id: {})  # as if the rows never arrived
    with pytest.raises(RuntimeError, match="read-back check failed"):
        lab.run_collection(lab_db, now=NOW, experiments=["election_2026_pilot"])
    status, error = query(lab_db, "SELECT status, error FROM forward_test_runs")[0]
    assert status == "failed" and "read-back check failed for election_2026_pilot" in error


def test_health_counts_observations_and_flags_a_stale_collector(lab_db, fake_collector):
    fake_collector["pilot"] = [candidate("a", 20), candidate("b", 20), candidate("x", 20)]
    fake_collector["asks"] = {"tok-a": 0.25, "tok-b": 0.55}  # tok-x has no book: an invalid observation
    lab.run_collection(lab_db, now=NOW, experiments=["election_2026_pilot"])
    with psycopg.connect(lab_db) as conn:
        h = health(conn)

    pilot = h["observations"]["election_2026_pilot"]
    assert (pilot["observations"], pilot["valid"], pilot["invalid"], pilot["markets"]) == (3, 2, 1, 3)
    assert pilot["group_a_matches"] == 1
    # observed_at is the real clock (never the simulated run time), so count against the stored times
    before = query(lab_db, "SELECT count(*) FROM forward_test_observations WHERE observed_at < '2026-11-03 23:00+00'")
    assert pilot["before_first_poll_close"] == before[0][0]
    assert h["runs"]["success"] == 1 and h["last_success"]["election_2026_pilot"] == NOW
    _, healthy = lab.health_report(h, NOW + timedelta(minutes=10), timedelta(minutes=30), ["election_2026_pilot"])
    assert healthy
    text, healthy = lab.health_report(h, NOW + timedelta(hours=1), timedelta(minutes=30), ["election_2026_pilot"])
    assert not healthy and "election_2026_pilot: last successful run 2026-10-28 10:00:00 UTC -> STALE" in text
    # Storage numbers come from the database itself; the rows just written count as this week's growth
    assert h["success_times"] == {"election_2026_pilot": [NOW]}
    assert h["storage"]["database_bytes"] > 0 and h["storage"]["forward_test_week_bytes"] > 0
    assert "forward_test_observations" in {name for name, _ in h["storage"]["largest_tables"]}


def health_numbers(group_a_runs, database_mb=20, latest_status="success"):
    """What storage.health() returns for a database whose successful Group A runs started at these times."""
    last = group_a_runs[-1]
    return {"runs": {"total": len(group_a_runs), "success": len(group_a_runs), "failed": 0, "running": 0,
                     "unfinished": 0},
            "latest_run": (len(group_a_runs), latest_status, last, None), "latest_failure": None,
            "last_success": {"group_a_7day": last}, "success_times": {"group_a_7day": group_a_runs},
            "observations": {}, "entries": {}, "group_a_entries": 0, "missed_confirmed": 0,
            "storage": {"database_bytes": database_mb * lab.MB, "largest_tables": [("markets", 2 * lab.MB)],
                        "forward_test_week_bytes": 1.5 * lab.MB}}


def test_a_gap_longer_than_the_entry_window_fails_the_health_check_once():
    runs = [NOW, NOW + timedelta(hours=12), NOW + timedelta(hours=40)]  # the slot at +24 h never ran
    text, healthy = lab.health_report(health_numbers(runs), runs[-1] + timedelta(minutes=5), lab.STALE_AFTER)
    assert not healthy and "Gaps longer than the 24 h entry window: 1" in text and "MISSED WINDOW" in text
    later = runs + [runs[-1] + timedelta(hours=12)]
    text, healthy = lab.health_report(health_numbers(later), later[-1] + timedelta(minutes=5), lab.STALE_AFTER)
    assert healthy and "entry window: 1; latest 2026-10-28 22:00:00 UTC -> 2026-10-30 02:00:00 UTC" in text
    assert "MISSED WINDOW" not in text  # reported once, then kept in the count


def test_group_a_is_stale_after_one_schedule_interval_plus_githubs_delay():
    assert lab.STALE_AFTER == timedelta(hours=22)
    _, healthy = lab.health_report(health_numbers([NOW]), NOW + timedelta(hours=21), lab.STALE_AFTER)
    assert healthy  # the next 12-hour run, started 9 h late by GitHub: normal
    text, healthy = lab.health_report(health_numbers([NOW]), NOW + timedelta(hours=23), lab.STALE_AFTER)
    assert not healthy and "group_a_7day: last successful run 2026-10-28 10:00:00 UTC -> STALE" in text
    _, healthy = lab.health_report(health_numbers([NOW], latest_status="failed"), NOW, lab.STALE_AFTER)
    assert not healthy


def test_storage_is_summarised_and_warns_near_the_limit():
    limit = 500 * lab.MB
    text, healthy = lab.health_report(health_numbers([NOW], database_mb=100), NOW, lab.STALE_AFTER, storage_limit_bytes=limit)
    assert healthy and "Storage: database 100 MB of 500 MB (20%)" in text and "WARNING" not in text
    assert "grew ~1.5 MB in the last 7 days (at that rate the limit is ~1,867 days away)" in text
    text, healthy = lab.health_report(health_numbers([NOW], database_mb=410), NOW, lab.STALE_AFTER, storage_limit_bytes=limit)
    assert not healthy and "WARNING: over 80% of the limit" in text
    _, healthy = lab.health_report(health_numbers([NOW], database_mb=900), NOW, lab.STALE_AFTER)
    assert healthy  # no limit given (the local database): summary only


def test_health_confirms_missed_labels_only_when_no_run_happened(lab_db, fake_collector):
    lab.run_collection(lab_db, now=NOW - timedelta(days=5))
    fake_collector["near"] = [candidate("absent", 4)]
    lab.run_collection(lab_db, now=NOW)
    with psycopg.connect(lab_db) as conn:
        h = health(conn)
    assert h["entries"] == {"missed": 1} and h["missed_confirmed"] == 1
