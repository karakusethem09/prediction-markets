"""Download settled Kalshi markets and their price histories, saving raw API responses to disk.

Kalshi keeps its data in two tiers: markets that settled before a cutoff date are served only by the
historical endpoints, newer ones only by the live endpoints, and the cutoff moves forward over time.
Markets are therefore listed from both tiers, and each market's prices are asked from the tier it
should be in, then from the other one if that tier doesn't have it. Public market data needs no
account or key.

    python -m extract.kalshi    # the full download; safe to stop and run again the same day, it resumes
"""
import gzip
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from extract.polymarket import HOURLY_WINDOW_DAYS, MIN_VOLUME, get_with_retry

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"  # serves every category, not only elections
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MARKETS_DIR = PROJECT_ROOT / "data" / "raw" / "kalshi" / "markets"  # one dated folder per market listing
COMPLETE_FILE = "complete.json"  # written into a dated folder once its listing has finished
STARTED_FILE = "started.json"  # written into a dated folder when its listing starts
# No date folder here: a settled market's history never changes, so a file downloaded once is kept
PRICES_DIR = PROJECT_ROOT / "data" / "raw" / "kalshi" / "prices"
EVENTS_DIR = PROJECT_ROOT / "data" / "raw" / "kalshi" / "events"

# Kalshi counts volume in contracts and publishes no dollar volume. transform.normalize values each
# contract at half a dollar (see kalshi_volume_usd there), so the shared $1M bar means 2M contracts.
# No market (or series) below that can qualify, so smaller ones are never downloaded.
DOLLARS_PER_CONTRACT = 0.5
MIN_CONTRACTS = int(MIN_VOLUME / DOLLARS_PER_CONTRACT)
# transform.normalize drops markets open for less than a day (drop_short_markets); the same rule is
# applied before downloading, because Kalshi has thousands of 15-minute markets above 2M contracts
MIN_OPEN_DURATION = timedelta(days=1)
PAGE_SIZE = 1000  # markets per request (the API's maximum)
MAX_PERIODS = 5000  # candles per request: the API refuses a longer time range with HTTP 400
CANDLE_MINUTES = {"daily": 1440, "hourly": 60}  # the same two fidelities as Polymarket
DAY = 24 * 60 * 60
PAUSE = 0.3  # seconds between requests, to be polite (Kalshi publishes no limit for public data)

# Where each tier lists settled markets, and the parameters it needs besides series_ticker and paging
LISTINGS = {
    # Without mve_filter the live tier also lists combo markets, which bundle other markets together
    "live": (f"{BASE_URL}/markets", {"status": "settled", "mve_filter": "exclude"}),
    # The historical tier refuses mve_filter together with series_ticker, so is_candidate drops combos
    "historical": (f"{BASE_URL}/historical/markets", {}),
}


def listing_folder(markets_dir=MARKETS_DIR, today=None):
    """The dated folder this run lists into: always today's, so a stopped run resumes there only on
    the same day. A listing stopped on an earlier day is left unfinished (start_listing says so):
    its saved pages, a series' last page included, would miss every market settled since."""
    return markets_dir / (today or date.today()).isoformat()


# Chosen once, when the module is loaded, so a long run that goes past midnight never switches folders
RAW_DIR = listing_folder()


def write_atomically(path, content):
    """Write bytes to a temporary file first, then rename it, so a run stopped mid-write never
    leaves a broken file that a later run would trust because it exists."""
    temporary = path.with_name(path.name + ".partial")
    temporary.write_bytes(content)
    temporary.replace(path)


def utc_now():
    """The current time in UTC, to the second, as ISO text."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_listing():
    """Save when this listing started, unless an earlier run today already did. Returns that time.

    The first run of a new listing also says if the one before it never finished, since that one
    is left as it is.
    """
    started_file = RAW_DIR / STARTED_FILE
    if not started_file.exists():
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        earlier = sorted(d for d in RAW_DIR.parent.iterdir() if d.is_dir() and d.name < RAW_DIR.name)
        if earlier and not (earlier[-1] / COMPLETE_FILE).exists():
            print(f"The unfinished listing in {earlier[-1].name} is abandoned and a new one starts: "
                  "pages saved on an earlier day miss the markets settled since")
        write_atomically(started_file, json.dumps({"started": utc_now()}).encode())
    return json.loads(started_file.read_text())["started"]


def save_gzip_json(path, data):
    """Save data as gzipped JSON (listing pages shrink 20 to 65 times), written atomically."""
    write_atomically(path, gzip.compress(json.dumps(data).encode()))


def read_gzip_json(path):
    """Read a file saved by save_gzip_json."""
    return json.loads(gzip.decompress(path.read_bytes()))


def fetch_series():
    """Return every series with its total volume (one ~22 MB response, saved once per listing)."""
    series_file = RAW_DIR / "series.json.gz"
    if not series_file.exists():
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        save_gzip_json(series_file, get_with_retry(f"{BASE_URL}/series", {"include_volume": "true"}))
        time.sleep(PAUSE)
    return read_gzip_json(series_file)["series"]


def busy_series(series, min_contracts=MIN_CONTRACTS):
    """Keep the series that traded at least min_contracts in total: a smaller one can't hold a market that big."""
    return [s for s in series if float(s.get("volume_fp") or 0) >= min_contracts]


def fetch_series_markets(series_ticker):
    """List one series' settled markets from both tiers, saving every page. Returns how many were listed.

    Pages already saved are reused, so a run stopped earlier the same day picks up where it left off.
    """
    folder = RAW_DIR / series_ticker
    folder.mkdir(parents=True, exist_ok=True)
    total = 0

    for tier, (url, tier_params) in LISTINGS.items():
        page_number = 0
        cursor = None  # no cursor yet: the first request gets the first page
        while True:
            page_file = folder / f"{tier}_{page_number:04d}.json.gz"
            if page_file.exists():  # downloaded by an earlier run of this listing: reuse it
                page = read_gzip_json(page_file)
            else:
                params = {"series_ticker": series_ticker, "limit": PAGE_SIZE, **tier_params}
                if cursor:
                    params["cursor"] = cursor
                page = get_with_retry(url, params)
                save_gzip_json(page_file, page)
                time.sleep(PAUSE)

            total += len(page["markets"])
            cursor = page.get("cursor")
            if not cursor:  # the last page has an empty cursor
                break
            page_number += 1

    return total


def fetch_all_series_markets():
    """List the settled markets of every busy series. Returns (markets listed, series that failed).

    Once every series is listed, the listing's start and finish times (UTC) are saved with it: a
    market that settled in between may or may not be in it.
    """
    started = start_listing()
    series = busy_series(fetch_series())
    total = 0
    failed = []

    for i, s in enumerate(series, start=1):
        try:
            listed = fetch_series_markets(s["ticker"])
            total += listed
            print(f"series {i}/{len(series)} {s['ticker']}: {listed:,} markets (total {total:,})")
        except (requests.HTTPError, RuntimeError) as error:
            # Its saved pages are kept, so the next run today continues this series from where it failed
            print(f"    series {s['ticker']} failed: {error}")
            failed.append(s["ticker"])

    complete_file = RAW_DIR / COMPLETE_FILE
    # Every series listed to its last page: a later day's run starts a new listing. Written only
    # once, so a rerun today (to retry failed price downloads) doesn't move the finish time
    if not failed and not complete_file.exists():
        write_atomically(complete_file, json.dumps({"series": len(series), "markets": total,
                                                    "started": started, "finished": utc_now()}).encode())
    return total, failed


def unix_seconds(text):
    """An ISO time from the API (always UTC, ending in Z) as Unix seconds."""
    return int(datetime.fromisoformat(text).timestamp())


def open_duration(market):
    """How long the market was open, from its open time to its close time."""
    return datetime.fromisoformat(market["close_time"]) - datetime.fromisoformat(market["open_time"])


def is_candidate(market, min_contracts=MIN_CONTRACTS):
    """A plain yes/no market that settled yes or no, traded at least min_contracts and was open at least a day."""
    return (
        market.get("market_type") == "binary"
        and market.get("result") in ("yes", "no")  # not "scalar" (e.g. a cancelled game paid out at 0.50)
        and not market.get("mve_collection_ticker")  # not a combo of other markets
        and float(market.get("volume_fp") or 0) >= min_contracts
        and open_duration(market) >= MIN_OPEN_DURATION
    )


def load_markets(folder):
    """Read every saved listing page in a day's folder and return the candidate markets, each once.

    A market doesn't say which series it belongs to, so each gets the series_ticker it was listed
    under (the live price endpoint needs it) and that series' category, from the series list.
    """
    series = read_gzip_json(folder / "series.json.gz")["series"]
    categories = {s["ticker"]: s.get("category") for s in series}
    markets = {}

    for page_file in sorted(folder.glob("*/*.json.gz")):
        series_ticker = page_file.parent.name
        for market in read_gzip_json(page_file)["markets"]:
            # A market that changed tier while its series was being listed appears in both: keep it once
            if is_candidate(market) and market["ticker"] not in markets:
                markets[market["ticker"]] = {**market, "series_ticker": series_ticker,
                                             "category": categories.get(series_ticker)}

    return list(markets.values())


def time_windows(start_ts, end_ts, minutes):
    """Split [start_ts, end_ts] into windows of at most MAX_PERIODS candles each.

    Both ends of a request are inclusive, so each window starts one second after the previous one ends
    (otherwise a candle ending exactly on the boundary would come back twice).
    """
    step = MAX_PERIODS * minutes * 60
    windows = []
    while start_ts <= end_ts:
        windows.append((start_ts, min(start_ts + step, end_ts)))
        start_ts += step + 1
    return windows


def fetch_cutoff():
    """When the historical tier ends: markets that settled before this time are served only there."""
    cutoff = get_with_retry(f"{BASE_URL}/historical/cutoff", {})["market_settled_ts"]
    time.sleep(PAUSE)
    return unix_seconds(cutoff)


def tiers_to_try(market, cutoff):
    """The market's candle URL in each tier, the one it should be in first."""
    urls = {
        "historical": f"{BASE_URL}/historical/markets/{market['ticker']}/candlesticks",
        "live": f"{BASE_URL}/series/{market['series_ticker']}/markets/{market['ticker']}/candlesticks",
    }
    settled = unix_seconds(market.get("settlement_ts") or market["close_time"])
    order = ["historical", "live"] if settled < cutoff else ["live", "historical"]
    return [(tier, urls[tier]) for tier in order]


def fetch_candles(url, start_ts, end_ts, minutes):
    """Every candle of one market in [start_ts, end_ts], asked for in windows the API accepts."""
    candles = []
    for window_start, window_end in time_windows(start_ts, end_ts, minutes):
        params = {"start_ts": window_start, "end_ts": window_end, "period_interval": minutes}
        candles += get_with_retry(url, params)["candlesticks"]
        time.sleep(PAUSE)
    return candles


def fetch_from_either_tier(tiers, start_ts, end_ts, minutes):
    """Candles from the first tier that has the market. Returns (tier, candles).

    The cutoff moves forward, so a market listed in the live tier can be in the historical one by the
    time its prices are downloaded: a 404 from one tier means "try the other".
    """
    for i, (tier, url) in enumerate(tiers):
        try:
            return tier, fetch_candles(url, start_ts, end_ts, minutes)
        except requests.HTTPError as error:
            not_here = error.response is not None and error.response.status_code == 404
            if not not_here or i == len(tiers) - 1:
                raise
            time.sleep(PAUSE)


def fetch_event(market):
    """Save the market's event, unless saved already: its title is the question when the market has none."""
    event_file = EVENTS_DIR / f"{market['event_ticker']}.json"
    if not event_file.exists():
        EVENTS_DIR.mkdir(parents=True, exist_ok=True)
        event = get_with_retry(f"{BASE_URL}/events/{market['event_ticker']}", {})
        write_atomically(event_file, json.dumps(event).encode())
        time.sleep(PAUSE)


def fetch_price_history(market, cutoff):
    """Download a market's daily candles for its whole life and hourly candles for its last 15 days."""
    close_ts = unix_seconds(market["close_time"])
    windows = {
        # The day the market closed ends after the close, so the daily range runs one day further
        "daily": (unix_seconds(market["open_time"]), close_ts + DAY),
        # The same 15 days of hourly prices as Polymarket, for accurate 1- and 7-day horizons
        "hourly": (close_ts - HOURLY_WINDOW_DAYS * DAY, close_ts),
    }
    tiers = tiers_to_try(market, cutoff)

    for kind, (start_ts, end_ts) in windows.items():
        out_file = PRICES_DIR / kind / f"{market['ticker']}.json"
        if out_file.exists():  # downloaded on an earlier run: skip it
            continue
        tier, candles = fetch_from_either_tier(tiers, start_ts, end_ts, CANDLE_MINUTES[kind])
        tiers.sort(key=lambda t: t[0] != tier)  # the next request goes straight to the tier that worked
        # A .partial file left by a stopped write is never read, and is overwritten here
        write_atomically(out_file, json.dumps({"ticker": market["ticker"], "tier": tier,
                                               "candlesticks": candles}).encode())

    if not market.get("title"):
        fetch_event(market)


def fetch_all_price_histories(markets):
    """Download price histories for all markets. Returns the tickers of markets that failed."""
    for kind in CANDLE_MINUTES:
        (PRICES_DIR / kind).mkdir(parents=True, exist_ok=True)
    cutoff = fetch_cutoff()
    failed = []

    for i, market in enumerate(markets, start=1):
        try:
            fetch_price_history(market, cutoff)
        except (requests.HTTPError, RuntimeError) as error:
            # One bad market shouldn't stop a multi-hour run; a file is saved only once its
            # download is complete, so the next run asks again for whatever is missing
            print(f"    market {market['ticker']} failed: {error}")
            failed.append(market["ticker"])

        if i % 100 == 0:
            print(f"prices: {i}/{len(markets)} markets done")

    return failed


if __name__ == "__main__":
    n, failed_series = fetch_all_series_markets()
    print(f"\nDone: {n:,} settled markets listed in {RAW_DIR}")
    if failed_series:
        print(f"{len(failed_series)} series failed (rerun to retry them): {failed_series}")

    markets = load_markets(RAW_DIR)
    print(f"{len(markets):,} of them are yes/no markets open at least a day, "
          f"with at least {MIN_CONTRACTS:,} contracts (${MIN_VOLUME:,}) traded\n")

    failed = fetch_all_price_histories(markets)
    print(f"\nDone: price histories saved in {PRICES_DIR}")
    if failed:
        print(f"{len(failed)} markets failed (rerun to retry them): {failed}")
