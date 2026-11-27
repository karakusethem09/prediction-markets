"""Tests for the Kalshi extractor. HTTP is always mocked: no real API calls.

The market and candle objects below are trimmed copies of real API answers (November 2026),
keeping only the fields the code uses.
"""
import json
from datetime import date

import pandas as pd
import psycopg
import pytest
import requests

from extract import kalshi
from extract.polymarket import MIN_VOLUME
from load.postgres import run_load
from transform import normalize
from transform.schemas import snapshots_schema
from transform.snapshots import take_snapshots


def market(ticker="KXFEDDECISION-26SEP-H0", **fields):
    """A raw Kalshi market (trimmed from GET /historical/markets?series_ticker=KXFEDDECISION)."""
    raw = {
        "ticker": ticker,
        "event_ticker": "KXFEDDECISION-26SEP",
        "market_type": "binary",
        "title": "Will the Federal Reserve Hike rates by 0bps at their September 2026 meeting?",
        "yes_sub_title": "Fed maintains rate",
        "open_time": "2025-09-29T14:00:00Z",
        "close_time": "2026-09-16T17:59:00Z",
        "settlement_ts": "2026-09-16T18:08:08.647338Z",
        "status": "finalized",  # what the API calls a settled market
        "result": "no",
        "volume_fp": "48286115.02",  # contracts, not dollars
    }
    raw.update(fields)
    return raw


def page(markets, cursor=""):
    """A listing page as both tiers return it: the last page has an empty cursor."""
    return {"cursor": cursor, "markets": markets}


def not_found():
    """The HTTPError get_with_retry raises for a 404, made by the real raise_for_status()."""
    response = requests.Response()
    response.status_code = 404
    response._content = b'{"error": {"code": "not_found", "message": "not found"}}'
    response.url = kalshi.BASE_URL
    try:
        response.raise_for_status()
    except requests.HTTPError as error:
        return error


@pytest.fixture
def sleeps(monkeypatch):
    """Record sleep times instead of actually sleeping, so tests run instantly."""
    waits = []
    monkeypatch.setattr(kalshi.time, "sleep", waits.append)
    return waits


@pytest.fixture
def fake_api(monkeypatch, sleeps):
    """Replace get_with_retry with a fake that answers each request with answer(url, params).

    Usage: calls = fake_api(answer); calls then holds (url, params) of every request made.
    An answer that is an exception is raised instead of returned.
    """
    def setup(answer):
        calls = []

        def fake_get_with_retry(url, params):
            calls.append((url, dict(params)))
            result = answer(url, params)
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(kalshi, "get_with_retry", fake_get_with_retry)
        return calls

    return setup


@pytest.fixture
def raw_dirs(monkeypatch, tmp_path):
    """Send every saved file to a temp folder instead of the real data/raw."""
    monkeypatch.setattr(kalshi, "RAW_DIR", tmp_path / "markets" / "2026-11-26")
    monkeypatch.setattr(kalshi, "PRICES_DIR", tmp_path / "prices")
    monkeypatch.setattr(kalshi, "EVENTS_DIR", tmp_path / "events")
    for kind in kalshi.CANDLE_MINUTES:
        (tmp_path / "prices" / kind).mkdir(parents=True)
    return tmp_path


def test_the_contract_threshold_is_the_shared_dollar_threshold_at_half_a_dollar_a_contract():
    assert kalshi.MIN_CONTRACTS == MIN_VOLUME / 0.5 == 2_000_000


def test_only_series_that_could_hold_a_qualifying_market_are_listed():
    series = [
        {"ticker": "KXFEDDECISION", "volume_fp": "660333132.00"},
        {"ticker": "EXACTLY", "volume_fp": "2000000.00"},  # exactly the market threshold is kept
        {"ticker": "SMALL", "volume_fp": "1999999.99"},  # below it in total: no market of it can qualify
        {"ticker": "OLD", "volume_fp": "0.00"},  # old series whose markets the API no longer serves
    ]
    assert [s["ticker"] for s in kalshi.busy_series(series)] == ["KXFEDDECISION", "EXACTLY"]


def test_series_list_is_downloaded_once_per_listing(fake_api, raw_dirs):
    calls = fake_api(lambda url, params: {"series": [{"ticker": "KXFEDDECISION", "volume_fp": "1.00"}]})

    kalshi.fetch_series()
    series = kalshi.fetch_series()  # the second call reuses the saved copy

    assert series == [{"ticker": "KXFEDDECISION", "volume_fp": "1.00"}]
    assert calls == [(f"{kalshi.BASE_URL}/series", {"include_volume": "true"})]


def test_a_series_is_listed_from_both_tiers_following_each_cursor(fake_api, raw_dirs):
    pages = {
        "live": [page([market("A")], cursor="c1"), page([market("B")])],
        "historical": [page([market("C")])],
    }
    calls = fake_api(lambda url, params: pages["historical" if "/historical/" in url else "live"].pop(0))

    total = kalshi.fetch_series_markets("KXFEDDECISION")

    assert total == 3
    live_1, live_2, historical = [params for _, params in calls]
    # Only the live tier takes status and mve_filter (the historical tier refuses mve_filter with a series)
    assert live_1 == {"series_ticker": "KXFEDDECISION", "limit": 1000, "status": "settled", "mve_filter": "exclude"}
    assert live_2["cursor"] == "c1" and "cursor" not in live_1  # each page asks for the one after it
    assert historical == {"series_ticker": "KXFEDDECISION", "limit": 1000}
    saved = sorted(p.name for p in (kalshi.RAW_DIR / "KXFEDDECISION").iterdir())
    # Every raw page kept, gzipped, and no temporary file left behind
    assert saved == ["historical_0000.json.gz", "live_0000.json.gz", "live_0001.json.gz"]
    assert kalshi.read_gzip_json(kalshi.RAW_DIR / "KXFEDDECISION" / "live_0001.json.gz") == page([market("B")])


def test_listing_resumes_from_saved_pages(fake_api, raw_dirs):
    folder = kalshi.RAW_DIR / "KXFEDDECISION"
    folder.mkdir(parents=True)
    kalshi.save_gzip_json(folder / "live_0000.json.gz", page([market("A")], cursor="c1"))
    (folder / "live_0001.json.gz.partial").write_bytes(b"cut off")  # a write a stopped run didn't finish
    calls = fake_api(lambda url, params: page([market("B")]))

    assert kalshi.fetch_series_markets("KXFEDDECISION") == 3

    # The saved first page wasn't asked for again: the run continued from its cursor,
    # and asked again for the page whose write was cut off
    assert [params.get("cursor") for _, params in calls] == ["c1", None]
    assert kalshi.read_gzip_json(folder / "live_0001.json.gz") == page([market("B")])


def test_one_failing_series_does_not_stop_the_listing(fake_api, raw_dirs, monkeypatch):
    series = [{"ticker": "BAD", "volume_fp": "5000000"}, {"ticker": "GOOD", "volume_fp": "5000000"}]
    monkeypatch.setattr(kalshi, "fetch_series", lambda: series)
    fake_api(lambda url, params: RuntimeError("gave up") if params["series_ticker"] == "BAD" else page([market()]))

    total, failed = kalshi.fetch_all_series_markets()

    assert failed == ["BAD"]
    assert total == 2  # GOOD's one market from each tier
    assert not (kalshi.RAW_DIR / kalshi.COMPLETE_FILE).exists()  # so the next run resumes this listing


def test_a_finished_listing_is_marked_complete_with_when_it_started_and_finished(fake_api, raw_dirs, monkeypatch):
    monkeypatch.setattr(kalshi, "fetch_series", lambda: [{"ticker": "GOOD", "volume_fp": "5000000"}])
    times = iter(["2026-11-26T08:00:00+00:00", "2026-11-26T09:30:00+00:00"])
    monkeypatch.setattr(kalshi, "utc_now", lambda: next(times))
    fake_api(lambda url, params: page([market()]))

    kalshi.fetch_all_series_markets()

    assert json.loads((kalshi.RAW_DIR / kalshi.COMPLETE_FILE).read_text()) == {
        "series": 1, "markets": 2, "started": "2026-11-26T08:00:00+00:00", "finished": "2026-11-26T09:30:00+00:00"}


def test_a_listing_resumed_the_same_day_keeps_its_start_time(fake_api, raw_dirs, monkeypatch):
    monkeypatch.setattr(kalshi, "fetch_series", lambda: [{"ticker": "GOOD", "volume_fp": "5000000"}])
    times = iter(["2026-11-26T08:00:00+00:00", "2026-11-26T11:00:00+00:00", "2026-11-26T12:00:00+00:00"])
    monkeypatch.setattr(kalshi, "utc_now", lambda: next(times))
    api_up = False
    fake_api(lambda url, params: page([market()]) if api_up else RuntimeError("gave up"))

    kalshi.fetch_all_series_markets()  # stopped at 08:00 by a failing series
    api_up = True
    kalshi.fetch_all_series_markets()  # resumed and finished at 11:00
    finished = (kalshi.RAW_DIR / kalshi.COMPLETE_FILE).read_text()
    kalshi.fetch_all_series_markets()  # a rerun at 12:00, e.g. to retry failed price downloads

    complete = json.loads(finished)
    assert (complete["started"], complete["finished"]) == ("2026-11-26T08:00:00+00:00", "2026-11-26T11:00:00+00:00")
    assert (kalshi.RAW_DIR / kalshi.COMPLETE_FILE).read_text() == finished  # the rerun doesn't move the finish


def test_a_stopped_listing_is_resumed_only_on_the_day_it_started(tmp_path):
    (tmp_path / "2026-11-25").mkdir()  # started yesterday, never finished
    (tmp_path / "2026-11-26").mkdir()  # started today, never finished

    assert kalshi.listing_folder(tmp_path, today=date(2026, 11, 26)) == tmp_path / "2026-11-26"
    assert kalshi.listing_folder(tmp_path, today=date(2026, 11, 27)) == tmp_path / "2026-11-27"


def test_a_listing_stopped_on_an_earlier_day_is_abandoned_so_markets_settled_since_are_listed(
        fake_api, monkeypatch, tmp_path, capsys):
    series = [{"ticker": "KXFEDDECISION", "category": "Economics", "volume_fp": "660333132.00"},
              {"ticker": "BAD", "category": "Economics", "volume_fp": "5000000.00"}]
    settled = [market("A")]
    bad_fails = True

    def answer(url, params):
        if url == f"{kalshi.BASE_URL}/series":
            return {"series": series}
        if params["series_ticker"] == "BAD":
            return RuntimeError("gave up") if bad_fails else page([])
        return page([]) if "/historical/" in url else page(list(settled))

    fake_api(answer)
    # Day 1: KXFEDDECISION is listed to its last page, but BAD fails, so the listing never finishes
    monkeypatch.setattr(kalshi, "RAW_DIR", kalshi.listing_folder(tmp_path, today=date(2026, 11, 25)))
    kalshi.fetch_all_series_markets()
    # Day 2: another KXFEDDECISION market has settled since, and BAD works again
    settled.append(market("B"))
    bad_fails = False
    monkeypatch.setattr(kalshi, "RAW_DIR", kalshi.listing_folder(tmp_path, today=date(2026, 11, 26)))
    capsys.readouterr()

    total, failed = kalshi.fetch_all_series_markets()

    assert kalshi.RAW_DIR == tmp_path / "2026-11-26"
    assert (total, failed) == (2, [])
    assert [m["ticker"] for m in kalshi.load_markets(kalshi.RAW_DIR)] == ["A", "B"]  # B wasn't on day 1's last page
    assert (kalshi.RAW_DIR / kalshi.COMPLETE_FILE).exists()
    # Day 1's folder is left as it was
    assert [m["ticker"] for m in kalshi.load_markets(tmp_path / "2026-11-25")] == ["A"]
    assert not (tmp_path / "2026-11-25" / kalshi.COMPLETE_FILE).exists()
    assert "The unfinished listing in 2026-11-25 is abandoned" in capsys.readouterr().out


def test_a_new_listing_starts_after_a_finished_one(tmp_path):
    (tmp_path / "2026-11-25").mkdir()
    (tmp_path / "2026-11-25" / kalshi.COMPLETE_FILE).write_text("{}")

    assert kalshi.listing_folder(tmp_path, today=date(2026, 11, 26)) == tmp_path / "2026-11-26"
    assert kalshi.listing_folder(tmp_path / "missing", today=date(2026, 11, 26)) == tmp_path / "missing" / "2026-11-26"


@pytest.mark.parametrize("fields, kept", [
    ({}, True),
    ({"result": "yes"}, True),
    ({"result": "scalar"}, False),  # e.g. a cancelled game settled at 0.50
    ({"result": ""}, False),
    ({"market_type": "scalar"}, False),
    ({"volume_fp": "1999999.99"}, False),  # under $1M at half a dollar a contract
    ({"volume_fp": "2000000.00"}, True),
    ({"mve_collection_ticker": "KXMVECROSSCATEGORY-R"}, False),  # a combo of other markets
    ({"open_time": "2026-09-15T18:00:00Z"}, False),  # open 23h59m: dropped later anyway, so not downloaded
    ({"open_time": "2026-09-15T17:59:00Z"}, True),  # exactly one day
])
def test_which_markets_are_candidates(fields, kept):
    assert kalshi.is_candidate(market(**fields)) is kept


def test_loading_keeps_candidates_once_with_their_series_and_category(tmp_path):
    folder = tmp_path / "2026-11-26"
    (folder / "KXFEDDECISION").mkdir(parents=True)
    kalshi.save_gzip_json(folder / "series.json.gz",
                          {"series": [{"ticker": "KXFEDDECISION", "category": "Economics", "volume_fp": "660333132.00"}]})
    # The same market in both tiers (it moved tier while the series was being listed), and a small one
    kalshi.save_gzip_json(folder / "KXFEDDECISION" / "live_0000.json.gz", page([market("A"), market("SMALL", volume_fp="10")]))
    kalshi.save_gzip_json(folder / "KXFEDDECISION" / "historical_0000.json.gz", page([market("A")]))

    markets = kalshi.load_markets(folder)

    assert [m["ticker"] for m in markets] == ["A"]
    assert markets[0]["series_ticker"] == "KXFEDDECISION"
    assert markets[0]["category"] == "Economics"


def test_time_windows_respect_the_5000_candle_limit():
    start = 1_000_000_000
    end = start + 12_000 * 86400  # 12,000 days of daily candles

    windows = kalshi.time_windows(start, end, 1440)

    assert len(windows) == 3
    assert all((e - s) / 86400 <= 5000 for s, e in windows)  # the API refuses more than 5000 periods
    assert windows[0][0] == start and windows[-1][1] == end  # nothing at either end is missed
    # Consecutive windows don't overlap (both ends are inclusive) and leave no gap
    assert all(later[0] == earlier[1] + 1 for earlier, later in zip(windows, windows[1:]))


def test_exactly_5000_candles_fit_in_one_request():
    # Checked against the live API: 5000 hourly periods are accepted, one second more is refused
    assert kalshi.time_windows(0, 5000 * 3600, 60) == [(0, 5000 * 3600)]
    assert len(kalshi.time_windows(0, 5000 * 3600 + 1, 60)) == 2


def test_a_long_range_is_fetched_in_chunks_and_joined(fake_api):
    calls = fake_api(lambda url, params: {"candlesticks": [{"end_period_ts": params["end_ts"]}]})

    candles = kalshi.fetch_candles("url", 0, 12_000 * 86400, 1440)

    assert len(calls) == 3
    assert [c["end_period_ts"] for c in candles] == [params["end_ts"] for _, params in calls]


CUTOFF = kalshi.unix_seconds("2026-09-27T00:00:00Z")  # GET /historical/cutoff's market_settled_ts
HISTORICAL_URL = f"{kalshi.BASE_URL}/historical/markets/KXFEDDECISION-26SEP-H0/candlesticks"
LIVE_URL = f"{kalshi.BASE_URL}/series/KXFEDDECISION/markets/KXFEDDECISION-26SEP-H0/candlesticks"


def listed(**fields):
    """A market as load_markets returns it: with the series it was listed under."""
    return {**market(**fields), "series_ticker": "KXFEDDECISION", "category": "Economics"}


@pytest.mark.parametrize("settled, first", [
    ("2026-09-16T18:08:08Z", HISTORICAL_URL),  # before the cutoff: only in the historical tier
    ("2026-10-28T18:06:30Z", LIVE_URL),
])
def test_prices_are_asked_from_the_tier_the_market_should_be_in(settled, first):
    tiers = kalshi.tiers_to_try(listed(settlement_ts=settled), CUTOFF)
    assert [url for _, url in tiers] == [first, LIVE_URL if first == HISTORICAL_URL else HISTORICAL_URL]


def test_price_history_saves_daily_and_hourly_candles(fake_api, raw_dirs):
    calls = fake_api(lambda url, params: {"candlesticks": [{"end_period_ts": 1}], "ticker": "KXFEDDECISION-26SEP-H0"})

    kalshi.fetch_price_history(listed(), CUTOFF)

    (daily_url, daily), (hourly_url, hourly) = calls
    assert daily_url == hourly_url == HISTORICAL_URL
    close = kalshi.unix_seconds("2026-09-16T17:59:00Z")
    # Daily: the whole life, plus the day the close falls in (that candle ends after the close)
    assert daily == {"start_ts": kalshi.unix_seconds("2025-09-29T14:00:00Z"), "end_ts": close + 86400,
                     "period_interval": 1440}
    # Hourly: the last 15 days before the close, the same window as Polymarket's
    assert hourly == {"start_ts": close - 15 * 86400, "end_ts": close, "period_interval": 60}
    saved = json.loads((kalshi.PRICES_DIR / "daily" / "KXFEDDECISION-26SEP-H0.json").read_text())
    assert saved == {"ticker": "KXFEDDECISION-26SEP-H0", "tier": "historical", "candlesticks": [{"end_period_ts": 1}]}
    assert (kalshi.PRICES_DIR / "hourly" / "KXFEDDECISION-26SEP-H0.json").exists()


CANDLE = {"end_period_ts": 1789531200, "price": {"close": "0.1200", "mean": "0.1266"}, "volume": "6893332.36"}
SAVED_PRICES = {"ticker": "KXFEDDECISION-26SEP-H0", "tier": "historical", "candlesticks": [CANDLE]}


def test_price_history_skips_files_already_downloaded(fake_api, raw_dirs):
    for kind in kalshi.CANDLE_MINUTES:
        (kalshi.PRICES_DIR / kind / "KXFEDDECISION-26SEP-H0.json").write_text(json.dumps(SAVED_PRICES))
    calls = fake_api(lambda url, params: pytest.fail("nothing should be requested"))

    kalshi.fetch_price_history(listed(), CUTOFF)

    assert calls == []


def test_a_price_file_whose_write_was_cut_off_is_ignored_and_downloaded_again(fake_api, raw_dirs):
    daily = kalshi.PRICES_DIR / "daily"
    (daily / "KXFEDDECISION-26SEP-H0.json.partial").write_text(json.dumps(SAVED_PRICES)[:40])  # a stopped write
    markets = pd.DataFrame({"market_id": ["kalshi:KXFEDDECISION-26SEP-H0"]})
    assert normalize.normalize_kalshi_prices(markets, prices_dir=kalshi.PRICES_DIR).empty  # never read
    calls = fake_api(lambda url, params: {"candlesticks": [CANDLE]})

    kalshi.fetch_price_history(listed(), CUTOFF)

    assert len(calls) == 2  # daily and hourly
    assert json.loads((daily / "KXFEDDECISION-26SEP-H0.json").read_text()) == SAVED_PRICES
    assert sorted(p.name for p in daily.iterdir()) == ["KXFEDDECISION-26SEP-H0.json"]  # no temporary file left


def test_a_price_write_stopped_halfway_leaves_no_file_a_later_run_would_skip(fake_api, raw_dirs, monkeypatch):
    fake_api(lambda url, params: {"candlesticks": [CANDLE]})

    def cut_off(path, content, *args, **kwargs):
        with open(path, "wb" if isinstance(content, bytes) else "w") as f:
            f.write(content[:40])
        raise OSError("No space left on device")

    monkeypatch.setattr(kalshi.Path, "write_bytes", cut_off)
    monkeypatch.setattr(kalshi.Path, "write_text", cut_off)

    with pytest.raises(OSError):
        kalshi.fetch_price_history(listed(), CUTOFF)

    assert not (kalshi.PRICES_DIR / "daily" / "KXFEDDECISION-26SEP-H0.json").exists()  # so the next run asks again


def test_a_market_that_moved_tier_is_found_in_the_other_one(fake_api, raw_dirs):
    # Listed as live, but by now archived to the historical tier: the live tier answers 404
    calls = fake_api(lambda url, params: not_found() if url == LIVE_URL else {"candlesticks": []})

    kalshi.fetch_price_history(listed(settlement_ts="2026-10-28T18:06:30Z"), CUTOFF)

    # One 404, then the hourly request goes straight to the tier that worked
    assert [url for url, _ in calls] == [LIVE_URL, HISTORICAL_URL, HISTORICAL_URL]
    saved = json.loads((kalshi.PRICES_DIR / "daily" / "KXFEDDECISION-26SEP-H0.json").read_text())
    assert saved["tier"] == "historical"


def test_a_market_in_neither_tier_fails_and_saves_nothing(fake_api, raw_dirs):
    fake_api(lambda url, params: not_found())

    with pytest.raises(requests.HTTPError):
        kalshi.fetch_price_history(listed(), CUTOFF)

    assert not (kalshi.PRICES_DIR / "daily" / "KXFEDDECISION-26SEP-H0.json").exists()  # retried next run


def test_an_untitled_market_gets_its_event_saved(fake_api, raw_dirs):
    calls = fake_api(lambda url, params: {"event": {"title": "Fed decision in Sep 2026?"}}
                     if "/events/" in url else {"candlesticks": []})

    kalshi.fetch_price_history(listed(title=""), CUTOFF)

    assert calls[-1][0] == f"{kalshi.BASE_URL}/events/KXFEDDECISION-26SEP"
    assert (kalshi.EVENTS_DIR / "KXFEDDECISION-26SEP.json").exists()


def test_one_failing_market_does_not_stop_the_run(monkeypatch, raw_dirs):
    monkeypatch.setattr(kalshi, "fetch_cutoff", lambda: CUTOFF)
    fetched = []

    def fake_fetch_price_history(market, cutoff):
        if market["ticker"] == "bad":
            raise RuntimeError("gave up")
        fetched.append(market["ticker"])

    monkeypatch.setattr(kalshi, "fetch_price_history", fake_fetch_price_history)

    failed = kalshi.fetch_all_price_histories([listed(ticker="bad"), listed(ticker="good")])

    assert failed == ["bad"]
    assert fetched == ["good"]


def test_cutoff_is_read_from_the_historical_cutoff_endpoint(fake_api):
    fake_api(lambda url, params: {"market_settled_ts": "2026-09-27T00:00:00Z", "trades_created_ts": "2026-09-27T00:00:00Z"})
    assert kalshi.fetch_cutoff() == CUTOFF


def test_kalshi_rows_load_into_the_database_alongside_polymarket(db_url, tmp_path):
    # A day of real candles (historical tier) for a market, normalized, snapshotted and loaded
    (tmp_path / "daily").mkdir()
    (tmp_path / "hourly").mkdir()
    day = {"end_period_ts": 1789531200, "price": {"close": "0.1200", "mean": "0.1266"}, "volume": "6893332.36"}
    (tmp_path / "daily" / "KXFEDDECISION-26SEP-H0.json").write_text(json.dumps({"candlesticks": [day]}))
    # 2026-09-15 17:00 UTC: the last full hour before the 1-day target (close 2026-09-16 17:59, minus a day)
    (tmp_path / "hourly" / "KXFEDDECISION-26SEP-H0.json").write_text(json.dumps({"candlesticks": [
        {"end_period_ts": 1789491600, "price": {"close": "0.1300", "mean": "0.1300"}, "volume": "1.00"}]}))
    markets = normalize.normalize_kalshi_markets([listed()], events_dir=tmp_path)
    prices = normalize.normalize_kalshi_prices(markets, prices_dir=tmp_path)
    snapshots = snapshots_schema.validate(take_snapshots(markets, prices))
    polymarket = pd.DataFrame([{
        "market_id": "poly:1", "platform": "polymarket", "event_id": None, "question": "Will it happen?",
        "category": None, "open_time": pd.Timestamp("2025-01-01", tz="UTC"),
        "close_time": pd.Timestamp("2025-01-10", tz="UTC"), "outcome": 1, "volume_usd": 2_000_000.0,
    }])

    run_load({"markets": polymarket}, db_url)
    run_load({"markets": markets, "price_history": prices, "snapshots": snapshots}, db_url)

    with psycopg.connect(db_url) as conn:
        rows = conn.execute("SELECT platform, count(*) FROM markets GROUP BY platform ORDER BY platform").fetchall()
        snapshot = conn.execute("SELECT market_id, horizon_days, price FROM snapshots").fetchall()
    assert rows == [("kalshi", 1), ("polymarket", 1)]  # the earlier platform's rows are kept
    assert snapshot == [("kalshi:KXFEDDECISION-26SEP-H0", 1, 0.13)]
