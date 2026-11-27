"""Tests for the transform step, using small made-up markets (no real data, no network)."""
import json

import pandas as pd
import pandera.errors
import pytest

from extract import kalshi
from transform import normalize
from transform.schemas import markets_schema, prices_schema, snapshots_schema
from transform.snapshots import take_snapshots


def raw_market(market_id="1", outcome_prices='["1", "0"]', status="resolved", **fields):
    """A raw Polymarket market with only the fields normalize uses."""
    market = {
        "id": market_id,
        "question": "Will it happen?",
        "events": [{"id": "e1"}],
        "startDate": "2025-01-01T00:00:00Z",
        "createdAt": "2024-12-31T00:00:00Z",
        "endDate": "2025-12-31T00:00:00Z",
        "closedTime": "2025-01-10 12:00:00+00",
        "outcomePrices": outcome_prices,
        "umaResolutionStatus": status,
        "volumeNum": 2_000_000,
    }
    market.update(fields)
    return market


def test_market_columns_and_ids():
    markets = normalize.normalize_polymarket_markets([raw_market()])

    row = markets.iloc[0]
    assert row["market_id"] == "poly:1"
    assert row["event_id"] == "poly:e1"
    assert row["platform"] == "polymarket"
    assert row["close_time"] == pd.Timestamp("2025-01-10 12:00", tz="UTC")  # closedTime, not endDate
    markets_schema.validate(markets)  # has exactly the standard columns and types


@pytest.mark.parametrize("outcome_prices, expected", [
    ('["1", "0"]', 1),
    ('["0", "1"]', 0),
    ('["0.99999995", "0.00000005"]', 1),  # rounding noise still counts as a clear result
])
def test_outcome_from_final_prices(outcome_prices, expected):
    markets = normalize.normalize_polymarket_markets([raw_market(outcome_prices=outcome_prices)])
    assert markets["outcome"].tolist() == [expected]


def test_markets_without_a_clear_result_are_dropped():
    raw = [
        raw_market("cancelled", outcome_prices='["0.5", "0.5"]'),
        raw_market("not-final", status="proposed"),
        raw_market("ok"),
    ]
    markets = normalize.normalize_polymarket_markets(raw)
    assert markets["market_id"].tolist() == ["poly:ok"]


def test_open_time_falls_back_to_created_at():
    markets = normalize.normalize_polymarket_markets([raw_market(startDate=None)])
    assert markets["open_time"].iloc[0] == pd.Timestamp("2024-12-31", tz="UTC")


def test_drop_short_markets():
    raw = [
        raw_market("23h", startDate="2025-01-09T13:00:00Z"),  # closes 2025-01-10 12:00 -> 23 hours
        raw_market("24h", startDate="2025-01-09T12:00:00Z"),  # exactly 1 day is kept
    ]
    markets = normalize.drop_short_markets(normalize.normalize_polymarket_markets(raw))
    assert markets["market_id"].tolist() == ["poly:24h"]


def test_prices_combine_daily_and_hourly_and_clip(tmp_path):
    (tmp_path / "daily").mkdir()
    (tmp_path / "hourly").mkdir()
    (tmp_path / "daily" / "1.json").write_text(json.dumps({"history": [{"t": 1736467200, "p": 0.6}]}))
    (tmp_path / "hourly" / "1.json").write_text(json.dumps({"history": [{"t": 1736510400, "p": 1.005}]}))
    markets = pd.DataFrame({"market_id": ["poly:1", "poly:no-files"]})  # a market without files is skipped

    prices = normalize.normalize_polymarket_prices(markets, prices_dir=tmp_path)

    assert prices["fidelity"].tolist() == ["daily", "hourly"]
    assert prices["price"].tolist() == [0.6, 1.0]  # 1.005 was clipped to 1
    assert prices["time"].iloc[0] == pd.Timestamp("2025-01-10", tz="UTC")
    prices_schema.validate(prices)


def test_schema_rejects_impossible_values():
    markets = normalize.normalize_polymarket_markets([raw_market()])
    markets.loc[0, "outcome"] = 2
    with pytest.raises(pandera.errors.SchemaError):
        markets_schema.validate(markets)


def test_scheduled_ends_come_from_end_date_not_close_time():
    ends = normalize.normalize_polymarket_scheduled_ends([raw_market("1"), raw_market("2", endDate=None)])
    assert ends["market_id"].tolist() == ["poly:1"]  # a market without an end date is left out
    assert ends["scheduled_end"].iloc[0] == pd.Timestamp("2025-12-31", tz="UTC")  # endDate, not closedTime


# Kalshi. Candles are trimmed from real answers for KXFEDDECISION-26SEP-H0 (historical tier) and
# KXFEDDECISION-26OCT-H0 (live tier): the same fields under different names in the two tiers.
HISTORICAL_CANDLE = {"end_period_ts": 1789531200, "price": {"close": "0.1200", "mean": "0.1266"}, "volume": "6893332.36"}
LIVE_CANDLE = {"end_period_ts": 1789531200, "price": {"close_dollars": "0.1200", "mean_dollars": "0.1266"},
               "volume_fp": "6893332.36"}
# A period without a trade: the historical tier sends null prices, the live tier leaves them out
HISTORICAL_NO_TRADE = {"end_period_ts": 1789444800, "price": {"close": None, "mean": None}, "volume": "0.00"}
LIVE_NO_TRADE = {"end_period_ts": 1789444800, "price": {"previous_dollars": "0.1300"}, "volume_fp": "0.00"}


def kalshi_market(ticker="KXFEDDECISION-26SEP-H0", **fields):
    """A Kalshi market as kalshi.load_markets returns it (only the fields normalize uses)."""
    market = {
        "ticker": ticker,
        "event_ticker": "KXFEDDECISION-26SEP",
        "market_type": "binary",
        "title": "Will the Federal Reserve Hike rates by 0bps at their September 2026 meeting?",
        "yes_sub_title": "Fed maintains rate",
        "open_time": "2025-09-29T14:00:00Z",
        "close_time": "2026-09-16T17:59:00Z",
        "result": "no",
        "volume_fp": "48286115.02",  # contracts
        "series_ticker": "KXFEDDECISION",
        "category": "Economics",
    }
    market.update(fields)
    return market


def save_candles(prices_dir, fidelity, ticker, candles):
    (prices_dir / fidelity).mkdir(parents=True, exist_ok=True)
    (prices_dir / fidelity / f"{ticker}.json").write_text(json.dumps({"ticker": ticker, "candlesticks": candles}))


def test_both_candle_schemas_read_the_same():
    assert normalize.kalshi_candle(HISTORICAL_CANDLE) == normalize.kalshi_candle(LIVE_CANDLE) == (1789531200, 0.12)
    assert normalize.kalshi_candle(HISTORICAL_NO_TRADE) == normalize.kalshi_candle(LIVE_NO_TRADE) == (1789444800, None)


def test_kalshi_prices_are_the_same_from_either_tier_and_skip_candles_without_a_trade(tmp_path):
    save_candles(tmp_path / "historical", "daily", "A", [HISTORICAL_NO_TRADE, HISTORICAL_CANDLE])
    save_candles(tmp_path / "live", "daily", "A", [LIVE_NO_TRADE, LIVE_CANDLE])
    markets = pd.DataFrame({"market_id": ["kalshi:A", "kalshi:no-files"]})  # a market without files is skipped

    from_historical = normalize.normalize_kalshi_prices(markets, prices_dir=tmp_path / "historical")
    from_live = normalize.normalize_kalshi_prices(markets, prices_dir=tmp_path / "live")

    pd.testing.assert_frame_equal(from_historical, from_live)
    # Only the candle with a trade: the empty day is skipped, never filled with an older price
    assert from_live["price"].tolist() == [0.12]
    assert from_live["time"].tolist() == [pd.Timestamp("2026-09-16 04:00", tz="UTC")]  # the candle's end
    prices_schema.validate(from_live)


def test_kalshi_market_columns_ids_and_outcome(tmp_path):
    markets = normalize.normalize_kalshi_markets(
        [kalshi_market(), kalshi_market("KXFEDDECISION-26SEP-C25", result="yes")], events_dir=tmp_path)

    row = markets.iloc[0]
    assert row["market_id"] == "kalshi:KXFEDDECISION-26SEP-H0"
    assert row["event_id"] == "kalshi:KXFEDDECISION-26SEP"
    assert row["platform"] == "kalshi"
    assert row["category"] == "Economics"
    assert row["question"].startswith("Will the Federal Reserve Hike rates by 0bps")
    assert row["close_time"] == pd.Timestamp("2026-09-16 17:59", tz="UTC")
    assert markets["outcome"].tolist() == [0, 1]  # "no" -> 0, "yes" -> 1
    markets_schema.validate(markets)  # has exactly the standard columns and types


def test_kalshi_dollar_volume_is_half_a_dollar_per_contract(tmp_path):
    markets = normalize.normalize_kalshi_markets([kalshi_market()], events_dir=tmp_path)

    assert markets["volume_usd"].tolist() == [0.5 * 48286115.02]  # no candles needed


def test_kalshi_dollar_volume_does_not_depend_on_the_result(tmp_path):
    # Valued at the YES price, the market that settled yes (its price rose) would count for more
    raw = [kalshi_market("settled-yes", result="yes", volume_fp="3000000.00"),
           kalshi_market("settled-no", result="no", volume_fp="3000000.00")]

    markets = normalize.normalize_kalshi_markets(raw, events_dir=tmp_path)

    assert markets["volume_usd"].tolist() == [1_500_000.0, 1_500_000.0]


def test_kalshi_markets_below_a_million_dollars_or_without_a_clear_result_are_dropped(tmp_path):
    raw = [
        kalshi_market("small", volume_fp="1999999.99"),  # $999,999.995 at half a dollar a contract
        kalshi_market("exactly", volume_fp="2000000.00"),  # exactly $1M is kept
        kalshi_market("scalar", result="scalar"),  # settled at a fair price, not yes or no
        kalshi_market("not-binary", market_type="scalar"),
        kalshi_market("ok"),
    ]

    markets = normalize.normalize_kalshi_markets(raw, events_dir=tmp_path)

    assert markets["market_id"].tolist() == ["kalshi:exactly", "kalshi:ok"]


def test_kalshi_question_falls_back_to_event_title_and_outcome(tmp_path):
    (tmp_path / "KXFEDDECISION-26SEP.json").write_text(json.dumps({"event": {"title": "Fed decision in Sep 2026?"}}))

    markets = normalize.normalize_kalshi_markets([kalshi_market(title="")], events_dir=tmp_path)

    assert markets["question"].tolist() == ["Fed decision in Sep 2026? Fed maintains rate"]


def test_no_kalshi_markets_still_gives_tables_that_pass_their_schemas(tmp_path):
    markets = normalize.normalize_kalshi_markets([], events_dir=tmp_path)
    prices = normalize.normalize_kalshi_prices(markets, prices_dir=tmp_path)

    markets_schema.validate(markets)
    prices_schema.validate(prices)


def hourly_candle(end, price):
    """An hourly candle (historical tier) ending at the given time, with one trade price."""
    end_ts = int(pd.Timestamp(end, tz="UTC").timestamp())
    return {"end_period_ts": end_ts, "price": {"close": price, "mean": price}, "volume": "10.00"}


def test_a_kalshi_snapshot_never_uses_a_candle_that_ends_after_the_target(tmp_path):
    # Close 2026-09-16 17:59, so the 1-day target is 2026-09-15 17:59. The candle ending at 18:00
    # holds trades from 17:00 to 18:00, some after the target: it must not be used.
    candles = [hourly_candle("2026-09-15 17:00", "0.30"), hourly_candle("2026-09-15 18:00", "0.90")]
    save_candles(tmp_path, "hourly", "A", candles)
    markets = pd.DataFrame([{"market_id": "kalshi:A", "open_time": pd.Timestamp("2026-09-01", tz="UTC"),
                             "close_time": pd.Timestamp("2026-09-16 17:59", tz="UTC")}])

    snapshots = take_snapshots(markets, normalize.normalize_kalshi_prices(markets, prices_dir=tmp_path), horizons_days=[1])

    assert snapshots["price"].tolist() == [0.30]
    assert snapshots["price_time"].iloc[0] == pd.Timestamp("2026-09-15 17:00", tz="UTC")
    snapshots_schema.validate(snapshots)


@pytest.fixture
def kalshi_dirs(monkeypatch, tmp_path):
    """Point the Kalshi folders at a temp folder; returns the folder that holds the listings."""
    monkeypatch.setattr(normalize, "KALSHI_MARKETS_DIR", tmp_path / "markets")
    monkeypatch.setattr(kalshi, "PRICES_DIR", tmp_path / "prices")
    monkeypatch.setattr(kalshi, "EVENTS_DIR", tmp_path / "events")
    return tmp_path / "markets"


def save_listing(folder, tickers, finished=True):
    """A listing folder as the extractor saves it: the series list and one page of one series' markets."""
    (folder / "KXFEDDECISION").mkdir(parents=True)
    kalshi.save_gzip_json(folder / "series.json.gz", {"series": [{"ticker": "KXFEDDECISION", "category": "Economics"}]})
    listed = [{k: v for k, v in kalshi_market(ticker).items() if k not in ("series_ticker", "category")}
              for ticker in tickers]
    kalshi.save_gzip_json(folder / "KXFEDDECISION" / "historical_0000.json.gz", {"cursor": "", "markets": listed})
    if finished:  # as the first download wrote it, before start and finish times were saved too
        (folder / kalshi.COMPLETE_FILE).write_text(json.dumps({"series": 1, "markets": len(tickers)}))


def test_kalshi_tables_are_built_from_the_latest_listing(kalshi_dirs, tmp_path):
    save_listing(kalshi_dirs / "2026-11-26", ["KXFEDDECISION-26SEP-H0"])
    save_candles(tmp_path / "prices", "daily", "KXFEDDECISION-26SEP-H0", [HISTORICAL_NO_TRADE, HISTORICAL_CANDLE])

    markets, prices = normalize.build_kalshi_tables()

    assert markets["market_id"].tolist() == ["kalshi:KXFEDDECISION-26SEP-H0"]
    assert markets["category"].tolist() == ["Economics"]  # from the series list
    assert prices["price"].tolist() == [0.12]  # the day without a trade is skipped


def test_an_unfinished_kalshi_listing_is_never_used(kalshi_dirs):
    save_listing(kalshi_dirs / "2026-11-26", ["KXFEDDECISION-26SEP-H0"], finished=False)

    with pytest.raises(RuntimeError, match="python -m extract.kalshi"):
        normalize.build_kalshi_tables()


def test_a_newer_unfinished_kalshi_listing_is_skipped_for_the_latest_finished_one(kalshi_dirs, capsys):
    save_listing(kalshi_dirs / "2026-11-20", ["FINISHED"])
    save_listing(kalshi_dirs / "2026-11-26", ["UNFINISHED"], finished=False)

    markets, _ = normalize.build_kalshi_tables(verbose=True)

    assert markets["market_id"].tolist() == ["kalshi:FINISHED"]
    assert "Skipped the unfinished Kalshi listing in 2026-11-26; using 2026-11-20" in capsys.readouterr().out


def test_normalized_tables_combine_the_platforms_asked_for(monkeypatch):
    def fake(platform):
        markets = normalize.normalize_polymarket_markets([raw_market(f"{platform}-1")])
        markets["platform"] = platform
        prices = pd.DataFrame({"market_id": markets["market_id"], "time": markets["close_time"],
                               "price": 0.5, "fidelity": "daily"})
        return lambda verbose=False: (markets, prices)

    monkeypatch.setattr(normalize, "PLATFORM_TABLES", {"polymarket": fake("polymarket"), "kalshi": fake("kalshi")})

    only_default, _ = normalize.build_normalized_tables()
    both, prices = normalize.build_normalized_tables(platforms=("polymarket", "kalshi"))

    assert only_default["platform"].tolist() == ["polymarket"]  # unchanged default: Polymarket only
    assert both["platform"].tolist() == ["polymarket", "kalshi"]
    assert len(prices) == 2
