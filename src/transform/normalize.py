"""Turn raw API downloads into clean tables with the same columns for every platform.

Platform-specific code lives only in the normalize_<platform>_* functions;
drop_short_markets works on any platform's normalized table.
"""
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from extract import kalshi, polymarket
from extract.polymarket import MIN_VOLUME, PRICES_DIR, load_markets
from transform.schemas import UTC_TIME, markets_schema, prices_schema

PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLYMARKET_MARKETS_DIR = PROJECT_ROOT / "data" / "raw" / "polymarket" / "markets"
KALSHI_MARKETS_DIR = PROJECT_ROOT / "data" / "raw" / "kalshi" / "markets"
MIN_OPEN_DURATION = pd.Timedelta(days=1)  # shorter markets are easy to manipulate and have no 1-day horizon
KALSHI_OUTCOMES = {"yes": 1, "no": 0}  # any other result ("scalar", "") is not a clear yes or no


def to_utc(times, **kwargs):
    """Parse times as UTC in microseconds, so every time column has the same type."""
    return pd.to_datetime(times, utc=True, **kwargs).dt.as_unit("us")


def polymarket_outcome(market):
    """Return 1 if the first outcome won, 0 if it lost, None if there's no clear result."""
    if market.get("umaResolutionStatus") != "resolved":
        return None  # not final yet (e.g. "proposed"), so the result could still change
    first_price = float(json.loads(market["outcomePrices"])[0])
    if first_price > 0.99:
        return 1
    if first_price < 0.01:
        return 0
    return None  # e.g. 0.5 / 0.5: the market was cancelled and split evenly


def normalize_polymarket_markets(raw_markets):
    """Build the standard markets table from raw Polymarket markets, keeping only clear results."""
    rows = []
    for market in raw_markets:
        outcome = polymarket_outcome(market)
        if outcome is None:
            continue
        events = market.get("events") or []
        rows.append({
            "market_id": f"poly:{market['id']}",
            "platform": "polymarket",
            "event_id": f"poly:{events[0]['id']}" if events else None,
            "question": market["question"],
            "category": market.get("category"),  # almost always empty on Polymarket now
            "open_time": market.get("startDate") or market["createdAt"],
            # closedTime, not endDate: markets can resolve before their deadline
            "close_time": market["closedTime"],
            "outcome": outcome,
            "volume_usd": float(market["volumeNum"]),
        })

    markets = pd.DataFrame(rows)
    # Declare text columns as text: a column that is all empty (category usually is) would
    # otherwise get a generic type, and an empty table would then fail its schema check
    text_columns = ["market_id", "platform", "event_id", "question", "category"]
    markets[text_columns] = markets[text_columns].astype("str")
    markets["open_time"] = to_utc(markets["open_time"], format="ISO8601")
    markets["close_time"] = to_utc(markets["close_time"], format="ISO8601")
    return markets


def normalize_polymarket_prices(markets, prices_dir=PRICES_DIR):
    """Build the standard prices table (daily + hourly) for the markets in a normalized table."""
    tables = []
    for market_id in markets["market_id"]:
        raw_id = market_id.removeprefix("poly:")
        for fidelity in ["daily", "hourly"]:
            price_file = prices_dir / fidelity / f"{raw_id}.json"
            if not price_file.exists():  # e.g. a market with no token had nothing to download
                continue
            history = json.loads(price_file.read_text())["history"]
            if history:
                table = pd.DataFrame(history)  # columns "t" (unix seconds) and "p" (price)
                table["market_id"] = market_id
                table["fidelity"] = fidelity
                tables.append(table)

    if not tables:  # e.g. a quiet day with no new markets: an empty table with the right columns
        return pd.DataFrame({
            "market_id": pd.Series(dtype=str),
            "time": pd.Series(dtype=UTC_TIME),
            "price": pd.Series(dtype=float),
            "fidelity": pd.Series(dtype=str),
        })

    prices = pd.concat(tables, ignore_index=True)
    prices["time"] = to_utc(prices["t"], unit="s")
    # Prices can tick slightly above 1 (e.g. 1.005) just before resolution
    prices["price"] = prices["p"].astype(float).clip(0, 1)
    return prices[["market_id", "time", "price", "fidelity"]]


def kalshi_candle(candle):
    """One Kalshi candle as (end time, last trade price).

    The two tiers name the price differently: close in the historical tier, close_dollars in the
    live tier. A period without a trade has no price (null in the historical tier, left out in the
    live tier): both come back as None.
    """
    price = candle.get("price") or {}
    close = price["close"] if "close" in price else price.get("close_dollars")
    return candle["end_period_ts"], None if close is None else float(close)


def kalshi_volume_usd(market):
    """Dollars traded, from the number of contracts traded (Kalshi publishes no dollar volume).

    Every Kalshi contract trade moves $1 in total across the YES and NO sides (a YES share at p
    and a NO share at 1 - p), while Polymarket's dollar volume counts what one side paid for the
    share traded, which averages about half a dollar per share. Half a dollar per contract treats
    YES and NO alike and never depends on the result. (Valuing contracts at the YES price instead
    would favour markets whose price rose, which are mostly markets that settled yes.)
    """
    return kalshi.DOLLARS_PER_CONTRACT * float(market.get("volume_fp") or 0)


def kalshi_question(market, events_dir):
    """The market's title or, if it has none, its event's title followed by the name of the outcome."""
    if market.get("title"):
        return market["title"]
    event_file = events_dir / f"{market['event_ticker']}.json"  # saved by the extractor for untitled markets
    event_title = json.loads(event_file.read_text())["event"]["title"] if event_file.exists() else ""
    return f"{event_title} {market.get('yes_sub_title') or ''}".strip()


def normalize_kalshi_markets(raw_markets, events_dir=kalshi.EVENTS_DIR, min_volume=MIN_VOLUME):
    """Build the standard markets table from raw Kalshi markets, keeping only clear yes/no results
    with at least min_volume dollars traded (the same $1M bar as Polymarket's)."""
    rows = []
    for market in raw_markets:
        outcome = KALSHI_OUTCOMES.get(market.get("result"))
        volume_usd = kalshi_volume_usd(market)
        if market.get("market_type") != "binary" or outcome is None or volume_usd < min_volume:
            continue
        rows.append({
            "market_id": f"kalshi:{market['ticker']}",
            "platform": "kalshi",
            "event_id": f"kalshi:{market['event_ticker']}",
            "question": kalshi_question(market, events_dir),
            "category": market.get("category"),  # the series' category, added by kalshi.load_markets
            "open_time": market["open_time"],
            # When trading stopped, which is earlier than planned for a market that closed early
            "close_time": market["close_time"],
            "outcome": outcome,
            "volume_usd": volume_usd,
        })

    # Named columns, so an empty list still gives a table with the standard columns
    markets = pd.DataFrame(rows, columns=list(markets_schema.columns))
    text_columns = ["market_id", "platform", "event_id", "question", "category"]
    markets[text_columns] = markets[text_columns].astype("str")
    markets["open_time"] = to_utc(markets["open_time"], format="ISO8601")
    markets["close_time"] = to_utc(markets["close_time"], format="ISO8601")
    markets["outcome"] = markets["outcome"].astype(int)
    markets["volume_usd"] = markets["volume_usd"].astype(float)
    return markets


def normalize_kalshi_prices(markets, prices_dir=kalshi.PRICES_DIR):
    """Build the standard prices table (daily + hourly) for the markets in a normalized table.

    Each candle gives its last trade price, timed at the candle's end, so a snapshot can only use
    trades made at or before its target time. A candle without a trade is skipped, not filled in
    with an earlier price, so the snapshot rule's 1-day staleness limit still applies.
    """
    rows = []
    for market_id in markets["market_id"]:
        ticker = market_id.removeprefix("kalshi:")
        for fidelity in ["daily", "hourly"]:
            price_file = prices_dir / fidelity / f"{ticker}.json"
            if not price_file.exists():  # e.g. a download that failed: retried on the next run
                continue
            for candle in json.loads(price_file.read_text())["candlesticks"]:
                end_ts, close = kalshi_candle(candle)
                if close is not None:
                    rows.append((market_id, end_ts, close, fidelity))

    prices = pd.DataFrame(rows, columns=["market_id", "t", "price", "fidelity"])
    prices["time"] = to_utc(prices["t"].astype("int64"), unit="s")
    prices["price"] = prices["price"].astype(float).clip(0, 1)
    prices[["market_id", "fidelity"]] = prices[["market_id", "fidelity"]].astype("str")
    return prices[["market_id", "time", "price", "fidelity"]]


def drop_short_markets(markets, min_duration=MIN_OPEN_DURATION):
    """Remove markets that were open for less than min_duration."""
    open_for = markets["close_time"] - markets["open_time"]
    return markets[open_for >= min_duration].reset_index(drop=True)


def build_polymarket_tables(verbose=False):
    """Polymarket's (markets, prices) tables from its latest raw download, not validated yet."""
    latest = sorted(d for d in POLYMARKET_MARKETS_DIR.iterdir() if d.is_dir())[-1]
    raw_markets = load_markets(latest)
    markets = normalize_polymarket_markets(raw_markets)
    clear_result_count = len(markets)
    markets = drop_short_markets(markets)
    prices = normalize_polymarket_prices(markets)

    if verbose:
        print(f"Raw markets ({latest.name}): {len(raw_markets)}")
        print(f"With a clear final result:  {clear_result_count}")
        print(f"Open at least 1 day:        {len(markets)}")
        print(f"Price rows:                 {len(prices):,} "
              f"({prices['market_id'].nunique()} markets have prices)")

    return markets, prices


def latest_kalshi_listing(markets_dir):
    """The newest dated folder whose listing finished, and the names of the newer, unfinished ones
    skipped for it. An unfinished listing is missing whole series, so it is never used."""
    folders = sorted(d for d in markets_dir.iterdir() if d.is_dir()) if markets_dir.exists() else []
    finished = [d for d in folders if (d / kalshi.COMPLETE_FILE).exists()]
    if not finished:
        raise RuntimeError(f"No finished Kalshi listing in {markets_dir}: run python -m extract.kalshi "
                           "(again, if a run was stopped) until it finishes")
    return finished[-1], [d.name for d in folders if d > finished[-1]]


def build_kalshi_tables(verbose=False):
    """Kalshi's (markets, prices) tables from its latest finished market listing and the saved candles, not validated yet."""
    latest, skipped = latest_kalshi_listing(KALSHI_MARKETS_DIR)
    raw_markets = kalshi.load_markets(latest)
    # The folders are read now, not when this module was imported, so tests can point them elsewhere
    markets = normalize_kalshi_markets(raw_markets, events_dir=kalshi.EVENTS_DIR)
    big_enough_count = len(markets)
    markets = drop_short_markets(markets)
    prices = normalize_kalshi_prices(markets, prices_dir=kalshi.PRICES_DIR)

    if verbose:
        if skipped:
            print(f"Skipped the unfinished Kalshi listing in {', '.join(skipped)}; using {latest.name}")
        # The extractor already kept only yes/no markets open at least a day with enough contracts
        print(f"Kalshi candidate markets ({latest.name}): {len(raw_markets)}")
        print(f"With at least ${MIN_VOLUME:,} traded: {big_enough_count}")
        print(f"Open at least 1 day:        {len(markets)}")
        print(f"Price rows:                 {len(prices):,} "
              f"({prices['market_id'].nunique()} markets have prices)")

    return markets, prices


PLATFORM_TABLES = {"polymarket": build_polymarket_tables, "kalshi": build_kalshi_tables}


def build_normalized_tables(verbose=False, platforms=("polymarket",)):
    """Normalize the given platforms' latest raw data and return validated (markets, prices) tables.

    Later steps call this, so they never need to know which platforms exist. Only Polymarket by
    default; platforms=("polymarket", "kalshi") builds both into the same two tables.
    """
    tables = [PLATFORM_TABLES[platform](verbose) for platform in platforms]
    markets = pd.concat([markets for markets, _ in tables], ignore_index=True)
    prices = pd.concat([prices for _, prices in tables], ignore_index=True)
    return markets_schema.validate(markets), prices_schema.validate(prices)


@dataclass
class Updates:
    """What a pipeline run found, ready for snapshots and loading."""
    eligible_markets: int  # all downloaded markets that pass our filters, new or not
    markets: pd.DataFrame  # new markets: not in the database yet
    retried: pd.DataFrame  # markets already in the database whose missing snapshots we try again
    prices: pd.DataFrame  # prices of the new and the retried markets
    failed_downloads: list  # markets whose price download failed this run


def normalize_polymarket_updates(existing_market_ids, retry_market_ids=()):
    """Download the latest market list, then price history for (1) eligible markets that aren't
    in the database yet and (2) markets marked for a retry, downloaded again from scratch."""
    polymarket.fetch_resolved_markets()  # the full list is cheap (~1 minute), prices are not
    raw_markets = load_markets(polymarket.RAW_DIR)
    markets = drop_short_markets(normalize_polymarket_markets(raw_markets))
    new = markets[~markets["market_id"].isin(existing_market_ids)]
    retried = markets[markets["market_id"].isin(retry_market_ids)]

    def raw_for(table):
        ids = set(table["market_id"])
        return [m for m in raw_markets if f"poly:{m['id']}" in ids]

    failed = polymarket.fetch_all_price_histories(raw_for(new))
    # refresh=True: the files from the earlier attempt were empty or incomplete, so don't reuse them
    failed += polymarket.fetch_all_price_histories(raw_for(retried), refresh=True)
    failed = {f"poly:{market_id}" for market_id in failed}

    # A new market whose prices failed isn't loaded, so the next run sees it as new and tries again.
    # A retried market stays in the run either way: its attempt still counts.
    new = new[~new["market_id"].isin(failed)].reset_index(drop=True)
    retried = retried.reset_index(drop=True)
    with_prices = pd.concat([new, retried[~retried["market_id"].isin(failed)]], ignore_index=True)
    prices = normalize_polymarket_prices(with_prices, prices_dir=polymarket.PRICES_DIR)
    return Updates(len(markets), new, retried, prices, sorted(failed))


def collect_updates(existing_market_ids, retry_market_ids=()):
    """Every platform's new and retried markets. The pipeline calls this, so it never names a platform."""
    return normalize_polymarket_updates(existing_market_ids, retry_market_ids)


def normalize_polymarket_scheduled_ends(raw_markets):
    """Each market's scheduled end (its endDate), as known in the raw download. Not stored in the
    markets table: close_time is when a market actually closed, which can be much earlier or later."""
    ends = pd.DataFrame({
        "market_id": pd.Series([f"poly:{m['id']}" for m in raw_markets], dtype=str),
        "scheduled_end": [m.get("endDate") for m in raw_markets],
    })
    ends["scheduled_end"] = to_utc(ends["scheduled_end"], format="ISO8601", errors="coerce")
    return ends.dropna(subset=["scheduled_end"])


def scheduled_end_times():
    """Every platform's scheduled end times from the latest raw download (read-only)."""
    latest = sorted(d for d in POLYMARKET_MARKETS_DIR.iterdir() if d.is_dir())[-1]
    return normalize_polymarket_scheduled_ends(load_markets(latest))


if __name__ == "__main__":
    markets, prices = build_normalized_tables(verbose=True)
    print("\nBoth tables pass their schemas.")
    print(f"First outcome won in {markets['outcome'].mean():.1%} of markets")
    print(prices.groupby("fidelity")["market_id"].agg(["count", "nunique"]))
