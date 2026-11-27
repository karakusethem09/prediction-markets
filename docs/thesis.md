# Are Prediction-Market Prices Calibrated Probabilities?

*Evidence from Polymarket and Kalshi, and a pre-specified test of the long-shot gap*

**karakusethem09** · November 2026

**Abstract.** Prediction-market contracts pay one dollar if an event happens, so their prices are often read as probabilities. This study measured how well those probabilities matched outcomes on 10,768 resolved Polymarket markets with at least $1M traded, using each market's price 1, 7 and 30 days before close and intervals that resample whole events. On the 3,513 markets priced at all three horizons, prices missed outcome frequencies by 1.2 to 2.0 percentage points on average. Fitted on prices between 5% and 95%, the calibration slope was 0.74, 0.72 and 0.82 at the three horizons, every 95% interval below 1: prices were more spread out in log-odds than outcomes justified. Contracts priced 20–30% a week before close settled YES 37.1% of the time against an average price of 25.0%; the edge was +12.1 points with entries timed from the actual close and +8.3 points with entries timed from the scheduled end. Kalshi's Brier scores (12,105, 4,146 and 1,046 snapshots) were higher, a difference much smaller within single games. A pre-specified forward test at real asking prices has recorded 29 positions; 2 of the 20 settled ones won, a return of −58.7% (95% range −100.0% to 5.3%). Its verdict needs 100 settled positions.

## 1 Question

A prediction market trades, for each question it lists, a contract that pays $1 if the event happens and nothing if it does not, so a contract trading at 70 cents can be read as a 70% chance that the event happens. A set of probability forecasts is *calibrated* if, among all the forecasts of p%, about p% of the events happen. A single outcome says almost nothing about a probability, so calibration is a property of many forecasts taken together.

This report asks two questions. The first is whether the prices of Polymarket and Kalshi behave as calibrated probabilities across thousands of resolved markets. The second grew out of the first: the Polymarket calibration curves showed that contracts priced at 20–30 cents a week before close settled YES more often than their price implied. The report follows that observation from its first in-sample appearance, through attempts to break it on historical data, to a forward test whose rules were fixed before any of its data existed. That test is not finished.

Nothing here is a trading recommendation. Every historical return uses recorded prices rather than prices a buyer could have paid, and every forward-test position is a paper position: the collector reads public market data and has no account, wallet or order placement (`docs/forward_test_spec.md`).

## 2 Data

### 2.1 Polymarket

The extractor asked Polymarket's public market API for closed markets with at least $1M traded and a scheduled end from July 2020 onward, and saved for each the daily price history of its first listed outcome and an hourly history for the last 15 days before close (`src/extract/polymarket.py`). The download of 2026-10-20, used by all the historical analyses, held 11,438 markets; keeping only markets with a clear final result that were open for at least a day left 10,839 markets, backed by 3.1 million price observations (`README.md`). A result is clear when the resolution is final and the first outcome's settlement price is above 0.99 (it happened) or below 0.01 (it did not); a market split 50/50 is dropped (`src/transform/normalize.py`). "YES" and "happened" always refer to the first listed outcome. The kept markets closed between 2023-03-23 and 2026-10-20 and belong to 6,403 events (`docs/platform_comparison.md`, section 1).

An *event* is the platform's own grouping of related markets, such as all candidate markets of one election or several markets about one game; a market without an event counts as its own event. Markets in one event depend on the same underlying event, so their results are related, and can be opposite, as for two candidates in one race; they cannot be treated as independent evidence.

### 2.2 The snapshot rule

A resolved market's last price is already near 0 or 1, so the analysis never uses it. For each market it takes a *snapshot* at 1, 7 and 30 days before the market actually closed: the latest price recorded at or before that moment, never after it, and only if that price is at most one day old (`src/transform/snapshots.py`). A horizon is skipped when the market was not yet open at the target time. The close time is when trading actually stopped (`closedTime`), not the scheduled deadline, because many markets resolve early.

With this rule, 10,768 Polymarket markets in 6,345 events had at least one snapshot (`notebooks/calibration.ipynb`, cell 1): 10,765 at 1 day, 6,662 at 7 days and 3,515 at 30 days. Only 3,513 markets, in 1,205 events, had all three. Short markets, many of them single sports games, dominate the 1-day group, so horizons are compared on those 3,513 markets.

### 2.3 Kalshi

Kalshi's public API serves settled markets from a historical and a live tier; the extractor listed both, kept plain yes/no markets that settled yes or no and were open at least a day, and downloaded daily candles for each market's whole life and hourly candles for its last 15 days (`src/extract/kalshi.py`). Three differences from Polymarket matter below. Kalshi publishes volume in contracts; the project values each contract at $0.50, so the shared $1M bar means 2M contracts. A Kalshi price is the last trade of an hourly or daily candle, and a candle without a trade is skipped (`src/transform/normalize.py`). And Kalshi usually lists each side of a game as its own market, while Polymarket usually has one market per game; the comparison report calls an event with exactly two single-game markets that name the two sides of one game a *two-sided pair*, identified from wording only (`docs/platform_comparison.md`, section 1).

Table 1 summarizes both samples as they stood in the local database used for the comparison. Kalshi's archive is almost entirely recent: 99.9% of its markets closed in 2025 or later.

| | Polymarket | Kalshi |
|---|---:|---:|
| Markets (events) | 10,839 (6,403) | 12,416 (7,070) |
| First and last close | 2023-03-23 to 2026-10-20 | 2023-12-29 to 2026-11-26 |
| Median days open | 13.3 | 4.0 |
| Median volume (USD) | $1.91M | $1.77M |
| YES rate | 35.6% | 43.8% |
| Single game or match markets | 5,847 | 10,779 |
| Markets in a two-sided pair | 150 (1%) | 7,318 (59%) |
| Snapshots at 1 / 7 / 30 days | 10,765 / 6,662 / 3,515 | 12,105 / 4,146 / 1,046 |
| Markets with no snapshot | 71 | 257 |

*Table 1. The two samples. Source: `docs/platform_comparison.md`, section 1.*

### 2.4 Forward-test data

The forward test (section 3.7) collected its own data from 2026-10-22 onward: at each run the collector read Polymarket's list of open markets and, for each market reaching its entry moment, the full order book of the first-listed outcome, keeping the raw responses (`docs/forward_test_collector.md`). Its published results are a committed bundle in `docs/data/forward_test_election_2026/`, as of 2026-11-26 10:07:46 UTC.

## 3 Methods

### 3.1 Calibration curves and scores

A *calibration curve* sorts markets into 10 price buckets of 10 percentage points each and plots each bucket's average price against how often its markets happened. Points on the diagonal are calibrated; a point above it means the event happened more often than priced.

The *Brier score* is the average squared difference between the price and the outcome (1 if the event happened, 0 if not); 0 is perfect and lower is better. The *Brier skill score* compares it with always forecasting the sample's overall YES rate: 1 is perfect, 0 no better than that constant. The *calibration error* is the average absolute gap, in percentage points, between each bucket's average price and its YES rate, weighted by bucket size (`src/analysis/calibration.py`).

The *calibration slope* b comes from a logistic recalibration, P(happened) = sigmoid(a + b · logit(price)), fitted only on prices between 5% and 95%; prices outside that range are left out of the fit, while every other measure uses all prices (`src/analysis/bootstrap.py`). Perfect calibration in this model needs both a = 0 and b = 1, and the reports give the slope only. A slope below 1 means the prices are more spread out in log-odds than the outcomes justify: they are too extreme on either side of the point where the fitted curve crosses the diagonal, a point that depends on the unreported intercept. By itself the slope does not show that every price below 50% was too low and every price above 50% too high; that is a question for the buckets. The range was limited because in testing the way near-certain prices were squashed at the edge of the logit scale moved the slope on long-running markets from 0.97 to 1.21 (`README.md`).

A price is *near-certain* if it is 99% or more, or 1% or less. Such a price adds almost nothing to the Brier score when it turns out right, so a horizon with many of them scores well even if its uncertain prices are no better. Brier scores are therefore also reported without them, on "the rest".

### 3.2 Event-level bootstrap

Standard confidence intervals treat every market as independent, which twenty candidate markets in one election are not. All intervals here therefore come from an *event-level bootstrap*. A 95% bootstrap interval is the range between the 2.5th and 97.5th percentiles of a statistic recomputed on many resamples of the data drawn with replacement; here each draw is a whole event with all its markets (`src/analysis/bootstrap.py`). The calibration notebook and the platform comparison used 1,000 resamples, the first long-shot report and the forward-test report 10,000, and the long-shot deep dive 5,000. The platform comparison resampled each platform independently and marks a cell with fewer than 30 events as too small (`docs/platform_comparison.md`).

### 3.3 Like-for-like comparisons

Horizons were compared on the 3,513 markets with all three snapshots, because the 1-day group contains thousands of short markets that were not open 30 days earlier. Platforms were compared within groups, because their market mix differs sharply (Table 1): the comparison report put every market of both platforms into *single game or match*, *other sports* or *not sports* with one rule applied to the question text, written before any result was computed. Checked by hand, the rule agreed with the label on 40 of 40 random markets on each platform, and on 58 of 60 Kalshi and 59 of 60 Polymarket markets in a sample of 20 per platform and group; of the 11,867 markets Kalshi itself files under Sports, it put 37 (0.3%) in *not sports* (`docs/platform_comparison.md`, section 3).

### 3.4 Murphy decomposition

To ask why two Brier scores differ, the platform comparison split each into parts over the same 10 price buckets. *Reliability* measures how far each bucket's average price is from its YES rate: the miscalibration part, 0 when perfect. *Resolution* measures how much the buckets' YES rates differ from the overall rate, that is, how well the prices sort what happened from what did not; higher is better. *Uncertainty*, the YES rate times one minus the YES rate, is set by the outcomes alone. Reliability minus resolution plus uncertainty equals the binned Brier score, with each price replaced by its bucket's average; the ordinary score adds a small within-bucket term. The largest numerical discrepancy from this identity in any cell was 5.6e-17 (`docs/platform_comparison.md`, section 4).

### 3.5 The long-shot study

The historical study bought, on paper, one YES contract whenever the recorded price was in [0.20, 0.30) (*Group A*, lower bound included) or in [0.50, 0.60) (*Group B*), held it to resolution and collected $1 if the event happened; return on capital (ROI) is total profit divided by total amount paid (`docs/combined_yes_strategy.md`, section 2). The bands were taken from the 7-day calibration chart of the full history, which includes the markets being tested. The first version entered 7 days before each market's *actual* close, a moment not knowable in advance, since many markets close early because the event happened. A stricter rule entered 7 days before the *scheduled* end (`endDate`), with the same snapshot rule, and only if the market was still trading then (section 13 of the same report); the scheduled ends come from the latest raw download and may have changed while a market traded (same section, caveats). Costs of $0.01 and $0.02 per contract were added as illustrative assumptions, not verified fees.

### 3.6 Why a pre-specified forward test

The long-shot band was chosen after looking at the data that then measured it. A finding selected that way tends to look better in-sample than on new data, partly by chance and partly because later choices were made with the same data in view; splitting the history into periods does not repair this, since the band was read off a chart that included the later period. The remaining test is to fix every rule before the data exists and then collect it. Here *pre-specified* means that the rules were written down in the repository (`docs/forward_test_spec.md`) and frozen before the test collected any data; there is no external registry. This removes the freedom to adjust the rules to the outcome and fixes in advance which result counts as support. It guarantees no more than the repository's own record: no third party holds a timestamped copy, and fixed rules are not necessarily the right test.

### 3.7 The forward-test rules

The forward test was approved on 2026-10-21, before any of its data was collected; changing a rule means starting a new, separately labelled test (`docs/forward_test_spec.md`). Its universe is open Polymarket markets with a binary outcome, an order book, and at least $100,000 traded at the moment of entry; only information available at entry is used. A market is entered at the first collector run at which its scheduled end (`endDate`) is 7 days or less away; if more than a day has passed (6 days or less remain), it is recorded as missed, not entered late (since an audit correction of 2026-10-28, only if no successful collector run happened in that first day). At entry the collector records the YES token's full order book: best bid, best ask and its size, midpoint, last trade price, spread, tick size, minimum order size, and the average price to buy $100 and $1,000 worth by walking up the asks, together with the market's volume and liquidity at entry; one record per market, whatever its price. A *Group A* trade is a market whose **best ask**, the price a buyer actually pays, is in [0.20, 0.30). The paper position is one YES contract, bought at the best ask and held to settlement, paying $1 if YES and $0 if NO. A market that settles at 50/50 or is cancelled is void: excluded, with its cost returned.

When at least 100 Group A trades have settled, the specification measures the win rate against the average asking price and the return at the best ask, with a 95% range from resampling whole events; the same returns at the $100 and $1,000 fill prices; the ask–midpoint gap for 20–30 cent contracts; and the same trades selected by midpoint in [0.20, 0.30) instead of by ask. The decision rule reads: the forward test **supports** the historical finding only if the return at the best ask is positive *and* the lower end of its 95% range is above zero; a positive but uncertain return is reported as **inconclusive**, not as success. The collector was scheduled on GitHub Actions every 3 hours from the first online run at 2026-10-22 12:21 UTC and every 12 hours from 2026-11-07; GitHub ran 61 of the 133 three-hourly slots and 36 of the 36 twelve-hourly ones, and the database logged 98 successful runs (`docs/election_2026_data_audit.md`).

## 4 Results

### 4.1 Polymarket calibration

Figure 1 shows the calibration curves for the 3,513 markets with all three snapshots, and Table 2 gives the buckets for all markets with a snapshot at each horizon. The points of Figure 1 lie close to the diagonal.

![Calibration curves of Polymarket, 1, 7 and 30 days before close, on the 3,513 markets priced at all three horizons](calibration.png)

*Figure 1. Polymarket calibration curves 1, 7 and 30 days before close, on the 3,513 markets with a price at all three horizons (data as of October 20, 2026), as the panel titles state. Each point is one 10-point price bucket; bars are 95% intervals from resampling whole events; the gray diagonal is perfect calibration. Source: `docs/calibration.png`, described in `README.md`. No script in the repository writes this file, and the chart stored in `notebooks/calibration.ipynb` (cell 3) shows all markets instead.*

| Price bucket | 1d: n | 1d: price | 1d: YES | 7d: n | 7d: price | 7d: YES | 30d: n | 30d: price | 30d: YES |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0–10% | 3,724 | 1.1% | 1.7% | 3,183 | 1.6% | 3.0% | 2,139 | 1.7% | 1.9% |
| 10–20% | 534 | 14.9% | 25.1% | 423 | 14.5% | 24.8% | 294 | 14.4% | 20.1% |
| 20–30% | 661 | 25.3% | 31.6% | 372 | 25.0% | 37.1% | 247 | 24.8% | 30.4% |
| 30–40% | 925 | 35.4% | 39.5% | 379 | 35.1% | 41.4% | 161 | 34.7% | 39.8% |
| 40–50% | 1,388 | 45.2% | 48.7% | 624 | 45.3% | 48.7% | 147 | 45.2% | 40.1% |
| 50–60% | 1,314 | 54.3% | 52.8% | 620 | 53.7% | 55.0% | 149 | 54.3% | 57.0% |
| 60–70% | 772 | 64.5% | 60.1% | 354 | 64.5% | 64.1% | 111 | 64.8% | 68.5% |
| 70–80% | 524 | 74.7% | 71.8% | 272 | 74.6% | 70.6% | 93 | 74.7% | 71.0% |
| 80–90% | 306 | 84.7% | 81.0% | 156 | 84.8% | 86.5% | 71 | 85.3% | 77.5% |
| 90–100% | 617 | 97.7% | 96.9% | 279 | 96.2% | 89.6% | 103 | 95.3% | 92.2% |

*Table 2. Polymarket price buckets, all markets with a snapshot at each horizon (n = markets; price = average price; YES = share that happened). Source: `notebooks/calibration.ipynb`, cell 5.*

On the 3,513 long-running markets, the calibration error was 1.2 percentage points at 1 day (95% interval 0.9 to 2.1), 1.9 at 7 days (1.5 to 3.0) and 2.0 at 30 days (1.4 to 3.2). Their Brier score fell from 0.089 at 30 days to 0.067 at 7 days and 0.046 at 1 day, and the skill score rose from 0.424 to 0.566 to 0.701 (`notebooks/calibration.ipynb`, cells 7 and 12). Read naively, prices became much sharper towards the close. Table 3 shows how much of that came from prices that were already near-certain.

| Sample | Horizon | Markets | Brier | Near-certain prices | Brier on the rest (markets) |
|---|---:|---:|---:|---:|---:|
| All three horizons | 30d | 3,513 | 0.089 | 1,308 (37.2%) | 0.141 (2,205) |
| All three horizons | 7d | 3,513 | 0.067 | 1,833 (52.2%) | 0.138 (1,680) |
| All three horizons | 1d | 3,513 | 0.046 | 2,322 (66.1%) | 0.136 (1,191) |
| All markets | 30d | 3,515 | 0.089 | 1,310 (37.3%) | 0.141 (2,205) |
| All markets | 7d | 6,662 | 0.127 | 2,169 (32.6%) | 0.187 (4,493) |
| All markets | 1d | 10,765 | 0.145 | 3,211 (29.8%) | 0.206 (7,554) |

*Table 3. Brier scores with and without near-certain prices (99% or more, or 1% or less). Source: `notebooks/calibration.ipynb`, cell 9.*

On the long-running markets the share of near-certain prices rose from 37.2% at 30 days to 66.1% at 1 day. The notebook concludes that most of the fall in the Brier score came from more prices reaching near-certainty. The scores on the remaining prices, 0.141 at 30 days and 0.136 at 1 day, are close, but they are computed on different markets (2,205 and 1,191), so they do not show how the same uncertain prices changed. The stored data cannot tell why a price was near-certain. A market can stay open after its event has been decided, or it can have been an easy call from the start; if many are of the first kind, the Brier scores overstate how good the forecasts were (`notebooks/calibration.ipynb`, cell 8).

The small average error hides a systematic pattern. Fitted on the prices between 5% and 95% of all markets with a snapshot, the calibration slope was 0.74 one day before close (95% interval 0.68 to 0.79), 0.72 at 7 days (0.66 to 0.80) and 0.82 at 30 days (0.71 to 0.93), every interval below 1 even with related markets resampled together (`notebooks/calibration.ipynb`, cell 11). The buckets show a clean direction only at 1 day, when every bucket below 50% happened more often than its price and every bucket above 50% less often (Table 2); the 534 markets priced 10–20% averaged 14.9% and happened 25.1% of the time. At 7 days the 50–60% and 80–90% buckets happened more often than priced, and at 30 days the 40–50% bucket less often and the 50–60% and 60–70% buckets more often. The 1-day pattern is the reverse of the well-known favourite–longshot bias, in which unlikely outcomes are overpriced.

On the long-running markets the slope was 0.82 (0.70 to 0.93) at 30 days, but 0.90 (0.78 to 1.04) at 7 days and 0.97 (0.80 to 1.17) at 1 day, two intervals that include 1 (`notebooks/calibration.ipynb`, cell 12). Resampling events rather than markets widened the intervals only slightly; for these markets at 1 day the interval would have been 0.83 to 1.11 with every market treated as independent. The notebook therefore attributed the low slopes close to the deadline to shorter markets and named a topic split as the next test.

The platform comparison's output tables contain that split for Polymarket, with the slope fitted the same way, though its report does not discuss the slope. In single games or matches the slope was 0.69 (0.61 to 0.76) at 1 day and 0.70 (0.58 to 0.83) at 7 days. In *not sports* markets it was 0.86 (0.73 to 1.02) at 1 day, an interval that includes 1, but 0.74 (0.64 to 0.84) at 7 days and 0.83 (0.71 to 0.98) at 30 days (`docs/data/platform_comparison/calibration.csv`). So the slope is below 1, with an interval that excludes 1, in single games at 1 and 7 days and in markets outside sport at 7 and 30 days.

### 4.2 The long-shot band in the history

The 20–30% bucket at 7 days stood out in Table 2: 372 markets at an average price of 25.0% happened 37.1% of the time (95% interval 32.5% to 42.0%; `docs/platform_comparison.md`, section 2). Table 4 follows the corresponding paper trade through successively stricter versions.

| Version of the Group A test | Positions | Win rate | Avg price | Edge | ROI [95%] |
|---|---:|---:|---:|---:|---:|
| Latest 100 qualifying markets, 7 days before actual close | 28 | 46.4% | 0.253 | +21.2 pts | 83.9% [11.2%, 159.1%] |
| All eligible markets, 7 days before actual close | 372 | 37.1% | 0.250 | +12.1 pts | 48.3% [30.2%, 68.0%] |
| Only markets that closed on schedule | 245 | 35.1% | 0.250 | +10.1 pts | 40.5% [17.3%, 64.5%] |
| 7 days before the scheduled end | 390 | 33.3% | 0.250 | +8.3 pts | 33.3% [14.9%, 52.2%] |
| Same, with an assumed $0.02 per contract in costs | 390 | | | | 23.4% |

*Table 4. Group A, one contract per position, recorded prices, before fees. Edge = win rate minus average price. Source: `docs/combined_yes_strategy.md`, except two intervals taken from newer reports: row 2's from `docs/platform_comparison.md` (section 5, 1,000 resamples) and row 4's from `docs/group_a_deep_dive.md` (5,000 resamples). With 10,000 resamples the earlier report gave 29.6% to 67.2% and 14.9% to 52.4%.*

The first row rested on 28 positions; on the full history the return was 48.3%. Under the original entry rule, markets that closed more than a day early had an edge of +19.2 points and markets that closed on schedule +2.8 points (`docs/combined_yes_strategy.md`, section 13): early closes often happen because the event happened, and an entry timed from the actual close exploits that. Timed from the scheduled end instead, Group A won 130 of 390 positions (33.3%) against a break-even rate of 25.0%, a profit of $32.46 on $97.54 invested, with an interval above zero. The 390 positions under this rule are a different set from the 372 under the actual-close rule, entered at different times, so the two edges, +8.3 and +12.1 points, are not a controlled estimate of how much the look-ahead added. Group B returned −3.2% under the scheduled-end rule, with an interval from −9.6% to 3.5% that includes zero.

The deep dive probed Group A with definitions, including the split into an earlier and a later period, fixed before its results were computed (Table 5). Every point estimate was positive, but several intervals include zero: those of the higher-volume half and of entry 14 days before the scheduled end, and several single-period ones. The return was larger in lower-volume markets (41.2%) than in higher-volume ones (25.1%), and thin markets usually cost more to trade. The later period is a separate split of the history, not an untouched hold-out, because the band was chosen from a chart that included it.

| Segment | Markets | ROI [95%] | Earlier period: ROI [95%] (markets) | Later period: ROI [95%] (markets) |
|---|---:|---:|---:|---:|
| All Group A | 390 | 33.3% [14.9%, 52.2%] | 26.4% [5.8%, 45.8%] (320) | 64.5% [19.5%, 111.0%] (70) |
| Single game or match | 279 | 28.8% [6.9%, 51.0%] | 23.1% [−0.3%, 47.9%] (222) | 50.8% [1.5%, 100.5%] (57) |
| Other markets | 111 | 45.0% [9.6%, 81.3%] | 34.1% [−2.4%, 73.7%] (98) | 130.6% [14.9%, 236.5%] (13) |
| Higher volume (> $2.06M) | 195 | 25.1% [−0.1%, 50.6%] | 14.9% [−11.3%, 40.6%] (170) | 93.8% [15.1%, 172.3%] (25) |
| Lower volume (≤ $2.06M) | 195 | 41.2% [15.1%, 67.8%] | 38.9% [9.5%, 68.1%] (150) | 48.7% [−5.8%, 105.1%] (45) |
| Entry 3 days before | 563 | 25.9% [10.6%, 41.2%] | 24.0% [7.0%, 41.1%] (464) | 34.3% [−0.0%, 71.7%] (99) |
| Entry 14 days before | 264 | 21.3% [−1.0%, 44.0%] | 24.5% [−0.1%, 49.8%] (229) | 1.1% [−53.5%, 59.9%] (35) |

*Table 5. Group A robustness checks, entry 7 days before the scheduled end unless stated. Earlier period: markets that closed before 2026-07-01; later period: on or after it. Source: `docs/group_a_deep_dive.md`.*

The platform comparison measured the band on both platforms with one method, 7 days before the actual close (Table 6). On Polymarket this repeats the data the band came from. Kalshi's sample played no part in choosing the band, but it is equally historical and filtered on final volume; its gap was +4.9 points, with an interval that only just excludes zero. Of Kalshi's 407 snapshots in the band, 209 are one side of a two-sided pair whose other side was also priced at 7 days, and 113 of those other sides sit in the 70–80% band, so those games appear in both bands (`docs/platform_comparison.md`, section 5).

| Platform | Group | Markets | YES rate | Mean price | YES rate − price [95%] | Return on YES [95%] |
|---|---|---:|---:|---:|---:|---:|
| Polymarket | All | 372 | 37.1% | 25.0% | +12.1 pts [+7.5, +17.0] | 48.3% [30.2%, 68.0%] |
| Polymarket | Single game or match | 202 | 34.7% | 25.1% | +9.6 pts [+2.9, +15.8] | 38.1% [11.5%, 63.0%] |
| Polymarket | Not sports | 147 | 41.5% | 25.0% | +16.5 pts [+8.6, +24.1] | 66.2% [34.1%, 97.2%] |
| Kalshi | All | 407 | 29.2% | 24.4% | +4.9 pts [+0.3, +9.4] | 20.1% [1.2%, 38.5%] |
| Kalshi | Single game or match | 348 | 31.3% | 24.5% | +6.9 pts [+2.0, +11.7] | 28.0% [8.4%, 47.5%] |
| Kalshi | Other sports | 38 | 15.8% | 23.6% | −7.8 pts [−19.0, +5.0] | −33.0% [−78.4%, 20.8%] |

*Table 6. The [0.20, 0.30) band 7 days before the actual close, recorded prices, before fees and spreads. Polymarket other sports (21 events) and Kalshi not sports (20 events) are omitted as too small. Source: `docs/platform_comparison.md`, section 5.*

Across all bands at 7 days, on Polymarket every band below 0.40 had a positive gap whose interval excludes zero, and the top band a negative one (−6.6 points, −10.6 to −3.2); on Kalshi every band from 0.60 upward had a negative gap whose interval excludes zero, down to −13.7 points (−19.5 to −8.0) in the 0.80–0.90 band (`docs/platform_comparison.md`, section 5). On Polymarket, then, the 20–30% band is one of several bands with a gap of the same sign, not an isolated case.

### 4.3 Polymarket and Kalshi

Kalshi's Brier score was higher than Polymarket's at every horizon, and the interval of the difference excludes zero at every horizon (Table 7; `docs/platform_comparison.md`, summary).

| Platform | Horizon | Markets | Events | Brier [95%] | Near-certain | Brier on the rest [95%] |
|---|---:|---:|---:|---:|---:|---:|
| Polymarket | 1d | 10,765 | 6,345 | 0.145 [0.139, 0.151] | 29.8% | 0.206 [0.201, 0.211] |
| Polymarket | 7d | 6,662 | 3,191 | 0.127 [0.121, 0.135] | 32.6% | 0.187 [0.180, 0.195] |
| Polymarket | 30d | 3,515 | 1,205 | 0.089 [0.080, 0.099] | 37.3% | 0.141 [0.129, 0.152] |
| Kalshi | 1d | 12,105 | 6,948 | 0.218 [0.212, 0.224] | 4.9% | 0.229 [0.224, 0.234] |
| Kalshi | 7d | 4,146 | 2,199 | 0.194 [0.182, 0.205] | 7.5% | 0.209 [0.199, 0.218] |
| Kalshi | 30d | 1,046 | 424 | 0.120 [0.101, 0.140] | 13.0% | 0.138 [0.119, 0.157] |

*Table 7. Brier scores by platform and horizon. Source: `docs/platform_comparison.md`, section 2.*

The samples hold different markets: 87% of Kalshi's 1-day snapshots are single games or matches, against 54% of Polymarket's, and the median Kalshi market was open 4.0 days against 13.3. Figure 2 shows both sets of curves.

![Calibration curves of Polymarket and Kalshi, 1, 7 and 30 days before close](platform_comparison.png)

*Figure 2. Calibration curves of Polymarket (circles) and Kalshi (squares), all markets with a snapshot at each horizon. Each point is a 10-point price bucket; bars are 95% intervals from resampling events. Source: `docs/platform_comparison.png`, from `src/analysis/platform_comparison.py`.*

The Murphy decomposition splits the gap (Table 8). At 1 day, of a Brier gap of +0.0732 (Kalshi minus Polymarket), reliability, the miscalibration part, contributed +0.0033; lower resolution contributed +0.0519 (Kalshi 0.0326, Polymarket 0.0845); higher uncertainty +0.0173 (0.2464 against 0.2291); and the within-bucket term +0.0007. The 1-day gap is therefore mostly lower resolution plus higher uncertainty, not binned miscalibration; at 7 and 30 days the largest part was uncertainty. Only uncertainty is fixed by the YES rate; lower resolution can come from closer contests, less information in the prices or the platform itself, and the decomposition cannot tell these apart (`docs/platform_comparison.md`, section 4).

| Horizon | Brier gap [95%] | Reliability | Resolution | Uncertainty | Within-bucket |
|---|---:|---:|---:|---:|---:|
| 1d | +0.0732 [+0.0642, +0.0812] | +0.0033 | +0.0519 | +0.0173 | +0.0007 |
| 7d | +0.0661 [+0.0524, +0.0793] | +0.0011 | +0.0294 | +0.0349 | +0.0007 |
| 30d | +0.0310 [+0.0110, +0.0540] | +0.0003 | −0.0212 | +0.0518 | +0.0001 |

*Table 8. The Kalshi − Polymarket Brier gap split into parts that add up to it (all markets). Resolution lowers the Brier score, so its part is minus the difference in resolution. Source: `docs/platform_comparison.md`, section 4.*

Within single games or matches, Kalshi's Brier score was 0.239 against Polymarket's 0.229 at 1 day, 0.231 against 0.234 at 7 days and 0.200 against 0.218 at 30 days (`docs/platform_comparison.md`, section 3). Only the 1-day difference has an interval that excludes zero (Table 9), and with one side of each two-sided pair it is +0.0034, with an interval that includes zero. The gap is much smaller within single games than across all markets, which is consistent with the different market mix accounting for much of it; the decomposition alone cannot separate market mix from differences in information or from the platform itself. Within single games at 1 day, the reliability part of the gap was +0.0037 (+0.0013 to +0.0059).

| Horizon | Single games, both sides of each pair | Single games, one side of each pair |
|---|---:|---:|
| 1d | +0.0093 [+0.0027, +0.0162] | +0.0034 [−0.0036, +0.0105] |
| 7d | −0.0030 [−0.0146, +0.0074] | −0.0057 [−0.0175, +0.0061] |
| 30d | −0.0177 [−0.0522, +0.0151] | −0.0236 [−0.0578, +0.0155] |

*Table 9. Kalshi − Polymarket Brier difference within single games or matches, with 95% intervals. Source: `docs/platform_comparison.md`, section 6.*

The comparison's output tables also give Kalshi's calibration slope, fitted the same way: 0.61 (0.56 to 0.67) at 1 day, 0.68 (0.60 to 0.77) at 7 days and 0.90 (0.74 to 1.09) at 30 days, an interval that includes 1, and 0.55 (0.49 to 0.60) within Kalshi single games at 1 day (`docs/data/platform_comparison/calibration.csv`; not discussed in the generated report). Kalshi's prices are last trades, which can sit at the bid or the ask, and such noise makes prices look more extreme than the information behind them (`docs/platform_comparison.md`, limitations), so these slopes are not directly comparable with Polymarket's.

One check bears on both the calibration and the long-shot findings. Both samples keep only markets whose *final* volume passed $1M, and much of a game's volume is traded after the snapshot, during play. If upsets and close games attract more trading, the filter keeps them more often, which would make favourites look overpriced and, by the same token, long shots underpriced. Among single games priced 80–90% a day before close, YES happened 83% of the time in the lowest volume third and 73% in the highest on Polymarket (65 and 79 markets), and 76% against 60% on Kalshi (151 and 169 markets). The report states that this data cannot separate such selection from real mispricing (`docs/platform_comparison.md`, limitations).

### 4.4 The forward test (interim)

**The forward test has no verdict.** Its specification judges the hypothesis after 100 settled Group A positions; as of 2026-11-26 10:07:46 UTC there were 20 (`docs/election_2026_forward_test_results.md`). Everything in this subsection is provisional and descriptive.

The collector logged 98 successful runs between 2026-10-22 12:21:05 UTC and 2026-11-26 08:54:36 UTC and recorded 955 markets, 524 of them with a real order-book quote (`docs/election_2026_data_audit.md`). It recorded 29 Group A positions in 28 events, entered between 2026-10-23 and 2026-11-24. Of these, 12 are election markets, entered in 3 runs; 10 positions were entered in a single run, started at 2026-10-28 10:00:43 UTC, when markets scheduled to end at 2026-11-04 04:59:00 UTC crossed their 7-day mark. Figure 3 shows every position.

![Timeline of the 29 Group A forward-test positions from entry to official close](forward_test_positions.png)

*Figure 3. Each Group A paper position as a line from entry to official close (dotted while unresolved as of 2026-11-26), grouped by the results report's category; the end marker shows the official result. Sports positions settled within hours of entry, so they appear as points. Source: `docs/data/forward_test_election_2026/positions.csv`, drawn by `src/analysis/forward_test_figure.py`.*

Of the 20 settled positions, 2 won and 18 lost: a win rate of 10.0% against an average entry ask of 0.242. At the best ask, one contract each, they lost $2.85 on $4.85 invested, a return of −58.7% with a 95% range from resampling events of −100.0% to 5.3%. That range includes zero. Another 8 positions were unresolved and 1 was void. Table 10 sets these figures beside the historical study.

| Measure | Forward test (interim) | Historical Group A |
|---|---:|---:|
| Price used | best ask at entry | recorded price |
| Settled positions (events) | 20 (20) | 390 (356) |
| Win rate | 10.0% | 33.3% |
| Average entry price | 0.242 | 0.250 |
| Edge (win rate − average price) | −14.2 pts | +8.3 pts |
| Return, one contract each [95%] | −58.7% [−100.0%, 5.3%] | 33.3% [14.9%, 52.2%] |

*Table 10. The forward test so far against historical Group A (entry 7 days before the scheduled end). Sources: `docs/election_2026_forward_test_results.md`; `docs/data/forward_test_election_2026/summary.json`.*

If the true win rate were the historical 33.3%, 2 or fewer wins in 20 independent positions would happen with probability 0.018; the results report calls this a warning sign, not a verdict, because the positions are not independent. The bundle's performance table gives the win rate itself a 95% range of 0.0% to 25.0% (`docs/data/forward_test_election_2026/performance.csv`), whose upper end lies just above the average ask of 0.242.

At $100 per position the average price paid was 0.2461 and the return −54.2% (−100.0% to 16.7%); at $1,000, 0.2755 and −57.0% (−100.0% to 8.7%); the report gives no interval for the differences between scenarios. Every such order would have filled completely against the recorded books, but one contract is below the exchange's minimum order of 5 contracts on all 29 positions, so the one-contract figure is an accounting unit. The median spread at entry was 0.010, and the best ask sat on average 1.2 cents above the midpoint. In an exploratory comparison, the report also selected the recorded markets by midpoint and valued them at the midpoint, as a historical study would: those 24 positions, 17 of them settled, returned −51.9% (−100.0% to 18.2%), against −58.7% for the 29 Group A positions (20 settled) at the ask, a difference of +6.8 points. The two sets overlap on 23 markets but are not the same, the midpoint is only a proxy for a recorded price, and no interval exists for the difference.

Split by the deep dive's question rule, the 9 single-game or match positions (8 settled, 1 win) returned −47.1% and were held a median of 1.6 hours from entry to official close; the 20 others (12 settled, 1 win) returned −66.2% and were held a median of 166.3 hours. A sports market's scheduled end is set days after the match, so an entry 7 days before that end can fall just before or during the match (`docs/election_2026_forward_test_results.md`). The 12 election positions had 10 settled, with 1 win and a return of −58.3%.

The data behind these numbers was audited. For 26 of the 29 positions the quote was re-derived exactly from the archived raw order book, with 0 mismatches; the raw books of the other 3 had expired. Stored settlements agreed with the exchange's per-token result on 29 of 29 positions, and all 29 met the Group A rules on re-check. GitHub started runs a median of 8.5 hours apart, with a longest gap of 16.1 hours, so every gap was shorter than the 24-hour entry window and the audit found 0 confirmed missed opportunities, although 72 of 169 scheduled slots produced no run (`docs/election_2026_data_audit.md`).

## 5 Discussion

The calibration evidence supports a qualified reading of Polymarket's prices as probabilities. On long-running markets the average gap between price and outcome frequency was 1.2 to 2.0 percentage points across the three horizons, but two qualifications travel with that. The falling Brier score went together with a rising share of near-certain prices, which the data cannot classify as results already known or as easy forecasts, and the scores on the remaining prices come from different markets at each horizon, so they cannot show whether the uncertain prices improved. And the calibration slope, fitted on prices between 5% and 95%, was below 1 at every horizon, with low prices too low and high prices too high a day before close: the reverse of the favourite–longshot bias usually reported for betting markets, and the context in which the long-shot finding has to be read. Kalshi's slopes were also below 1 at 1 and 7 days, with an interval that includes 1 at 30 days, and are not directly comparable with Polymarket's.

The platform comparison describes two samples; it ranks nobody. Kalshi's raw Brier scores were higher at every horizon; the gap was mostly lower resolution plus higher uncertainty and became much smaller within single games, which is consistent with the difference in market mix but does not prove it, since the decomposition cannot separate mix from information or the platform itself. With different questions, periods, price measures and volume filters on the two platforms, a statement that one is better calibrated would go beyond the data.

The long-shot gap is a recurring historical pattern, and it is in-sample. On Polymarket's recorded prices the point estimate for 20–30% contracts was positive in every version of the test and every split of the deep dive, but several intervals include zero, among them the higher-volume half and entry 14 days before the scheduled end. The edge was +12.1 points under the actual-close rule and +8.3 points under the scheduled-end rule, on different sets of positions; an assumed $0.02 of cost per contract would have reduced the scheduled-end return from 33.3% to 23.4%; and on Kalshi the gap was +4.9 points with an interval that barely excludes zero. All of these share three weaknesses: the band was chosen after looking, the prices were recorded rather than executable, and the samples were selected on final volume. The volume check in section 4.3 shows how such a filter could manufacture an apparent long-shot premium among single games; the deep dive's volume split points the other way, and the historical data cannot settle which effect dominates.

Against this background the forward test has started poorly. A win rate of 10.0% (2 of 20) is well below both the historical win rate and the average ask, and a binomial probability of 0.018 would make the difference hard to dismiss as bad luck if the positions were independent draws at the historical rate. They are not, and the documents give three reasons for caution. The sample is small: one win more or fewer moves the win rate by 5.0 points, and the return's 95% range, −100.0% to 5.3%, includes zero. The outcomes are related: 10 of the settled positions were election markets, all entered in the single run of 2026-10-28 and all decided by the US elections of 2026-11-03, a dependence across events that the event-level bootstrap does not capture. And the sports positions were not week-long holdings: a match market's scheduled end lies days after the match, so the 7-day entry can fall just before or during play, and those positions settled a median of 1.6 hours after entry. The historical reports do not say how long their sports positions were held, so whether the two samples timed sports entries alike cannot be checked.

Some explanations can be looked at, though not settled, with the forward test's own data. The midpoint comparison is exploratory, on overlapping rather than identical positions and without an interval, so it does not measure what buying at the ask cost. The universe differs: the forward test enters markets with $100,000 traded at entry, so it can include markets that never reach $1M and is free of the final-volume selection. The period differs too: the test began weeks before a US general election. The results report lists two further explanations, that election favourites were simply priced well in 2026 and that the historical edge came from recorded prices that could not be traded, as speculation, which is the right status for them.

What the evidence supports is narrower than the starting question. Recorded Polymarket prices were close to calibrated on average, with a calibration slope below 1, and recorded prices of 20–30% long shots were followed by YES more often than priced in the history of both platforms. The evidence does not show that this gap was ever available to a buyer. The only test that used real asking prices on markets that played no part in choosing the band has so far pointed the other way, on a sample too small and too correlated to carry a verdict.

## 6 Limitations

**Selection on final volume.** Both historical samples keep only markets whose final volume reached $1M, which is known only after resolution and includes trading after the snapshot. If upsets attract volume, the filter favours them, and the data cannot separate that from mispricing. The forward test filters on volume at entry, so its universe differs from the history's.

**Recorded, not executable, prices.** Polymarket snapshots come from its price-history series and Kalshi's from last trades. A last trade was executed, but at a price that was not necessarily available to a new buyer at the snapshot time, and neither series is a quote a buyer could have traded at. No historical return includes spreads, fees or price impact beyond the illustrative cost scenarios.

**In-sample choices.** The 20–30% band was read off the 7-day calibration chart of the full history, which includes every market later used to test it. The deep dive's segments and period split were fixed before its results were computed, according to that report, but after the band had been chosen, so its later period is a separate split, not a hold-out.

**Close time is not when the result was known.** Horizons count back from the actual close, which can come long after the outcome was settled in the world: Kalshi's 2024 presidential-election markets closed on 2025-01-20, so even their 30-day snapshot came after the election had been decided. Such snapshots are near-certain and flatter the Brier score. Polymarket can also change a market's scheduled end while it trades, which affects the long-shot study's corrected entry rule.

**Related markets across events.** The bootstrap resamples whole events, but related markets in different events, such as races decided on one election night, are treated as independent, so the intervals may understate uncertainty when related events move together.

**Text-based grouping.** Polymarket leaves almost all markets without a category, so the sports split rests on a wording rule. Its checked error rate is low but not zero, and pairs whose two titles word a game differently are not detected as two-sided pairs.

**First listed outcome and two-sided games.** "Happened" refers to the first listed outcome, so the curves show each market from one side; on Kalshi the two sides of many games enter as separate markets.

**Different periods.** Kalshi's archive is almost all from 2025 and 2026; Polymarket's runs from 2023-03-23 to 2026-10-20.

**The forward test is small and unfinished.** It has 20 of the 100 settled positions its rule requires, 8 open positions, 3 positions whose quotes rest on the stored entry alone, no verified fee model, and one-contract positions below the exchange's minimum order. Its specification expected roughly 2 Group A trades per day; it recorded 29 between 2026-10-23 and 2026-11-24, so reaching 100 settled positions is likely to take longer than the specification's estimate of about 2 months.

**The decision rule names two outcomes.** The specification defines when the test *supports* the historical finding and calls a positive but uncertain return *inconclusive*. It does not name an outcome for a negative return, or for an interval wholly below zero; such a result plainly fails the support condition, but its label is not specified.

## 7 Conclusion

Polymarket's prices, measured on 10,768 resolved markets with at least $1M traded, were close to calibrated on average on long-running markets, while the calibration slope, fitted on prices between 5% and 95%, was below 1 at every horizon; a day before close, low prices were too low and high prices too high. Kalshi's raw Brier scores were higher, with a gap that became much smaller within single games. On recorded historical prices, contracts priced 20–30% settled YES more often than priced on both platforms, but the band was chosen from the data that measured it, the edge was smaller under the stricter entry rule, and several intervals include zero.

Whether the gap was ever available to a buyer is still open. Three pieces of work would address the weaknesses identified here. The first is the frozen forward test, run unchanged until 100 Group A positions have settled and judged by its own rule: support requires a positive return at the best ask with a 95% lower bound above zero, and even then, in the specification's words, "a positive result would justify a closer look, not a trading decision". The second, because election clusters dominate its early sample, is a separately labelled follow-up that fixes in advance how correlated positions are counted, for example one position per event-day cluster, as the forward-test report recommends. The third is a historical analysis that filters markets on volume traded before the snapshot instead of final volume, so that the historical and forward samples answer the same question. Until then, the historical long-shot gap is best read as a description of recorded prices in a volume-filtered sample, not as an edge.

## Appendix A: Reproducibility

The code runs on Python 3.13; the packages are installed with `pip install -r requirements.txt` and the project itself with `pip install -e .`, and a PostgreSQL 16 database is started with `docker compose up -d` (`README.md`). Each report states which database it read. The calibration notebook, the Group A deep dive and the platform comparison read the local database, where Kalshi is stored. The first long-shot report read the online database through the dashboard's read-only login; its scheduled-end check reads full price histories from a second database, the local one by default, and the report does not record which was used. The forward-test results read the online database's forward-test tables, read-only.

| Step | Command |
|---|---|
| Download Polymarket markets and prices | `python src/extract/polymarket.py` |
| Download Kalshi markets and candles | `python -m extract.kalshi` |
| Normalize, take snapshots, load both platforms | `python src/load/postgres.py --platform all` |
| Calibration study | run `notebooks/calibration.ipynb` with the `.venv` kernel |
| Long-shot study | `python src/analysis/combined_yes_strategy.py --report docs/combined_yes_strategy.md` |
| Group A deep dive | `python src/analysis/group_a_deep_dive.py --report docs/group_a_deep_dive.md` |
| Platform comparison | `python src/analysis/platform_comparison.py` |
| One forward-test collection | `python -m forward_test --experiment group_a_7day` |
| Forward-test bundle and reports | `DATABASE_URL="$DASHBOARD_DATABASE_URL" python src/analysis/forward_test_results.py` |
| Figure 3 | `python src/analysis/forward_test_figure.py` |
| This report as a PDF | `python src/report/build_thesis.py` |

Every number in this report is copied from a file in the repository, values from CSV tables rounded to the precision shown; none was computed for it. `docs/data/thesis_sources.csv` lists each number with its source file and location, and Table 11 maps each part of the report to its sources.

| Section | Source files | Produced by |
|---|---|---|
| 2 Data | `README.md`, `docs/platform_comparison.md` (section 1), `notebooks/calibration.ipynb` (cell 1), `src/extract/`, `src/transform/` | `src/extract/*.py`, `src/load/postgres.py` |
| 3.7 Forward-test rules | `docs/forward_test_spec.md` | fixed on 2026-10-21 |
| 4.1 Polymarket calibration | `notebooks/calibration.ipynb` (cells 5–12), `docs/calibration.png`, `docs/data/platform_comparison/calibration.csv` | the notebook, `src/analysis/calibration.py`, `src/analysis/bootstrap.py`, `src/analysis/platform_comparison.py` |
| 4.2 Long-shot band | `docs/combined_yes_strategy.md`, `docs/group_a_deep_dive.md`, `docs/platform_comparison.md` (section 5) | `src/analysis/combined_yes_strategy.py`, `src/analysis/group_a_deep_dive.py`, `src/analysis/platform_comparison.py` |
| 4.3 Polymarket and Kalshi | `docs/platform_comparison.md`, `docs/platform_comparison.png`, `docs/data/platform_comparison/calibration.csv` | `src/analysis/platform_comparison.py` |
| 4.4 Forward test | `docs/election_2026_forward_test_results.md`, `docs/election_2026_data_audit.md`, `docs/data/forward_test_election_2026/`, `docs/forward_test_positions.png` | `src/analysis/forward_test_results.py`, `src/analysis/forward_test_figure.py` |

*Table 11. Where each part of the report comes from.*

## Appendix B: System overview

The project is an extract–transform–load pipeline with an analysis layer on top. The extract step (`src/extract/`) saves every raw API response before anything reads it, through one retry helper with exponential backoff. The transform step (`src/transform/`) builds platform-independent markets and price tables, validates them against schemas and applies the snapshot rule; only the extract step and each platform's normalize functions know which platform they handle. The load step (`src/load/postgres.py`) upserts everything into PostgreSQL in one transaction and logs every run.

A daily GitHub Actions workflow (`.github/workflows/pipeline.yml`) runs the tests against a throwaway database and, only if they pass, runs the incremental pipeline (`src/pipeline.py`) against a hosted database, after blocking data-quality checks such as one that no snapshot uses a price from after its target time (`src/transform/quality.py`). A Streamlit dashboard (`app/dashboard.py`) reads that database through a read-only login and labels its data LIVE, STALE or UPDATE FAILED from the run log; a second page (`app/pages/forward_test_election_2026.py`) shows the forward test from the committed bundle only. The forward-test collector (`src/forward_test/`) runs from its own workflow (`.github/workflows/forward_test.yml`), followed by a health check. The tests (`tests/`) mock every HTTP call and run on each push. The daily pipeline and the dashboard cover Polymarket only; Kalshi has been loaded into the local database alone.

This report is built from `docs/thesis.md` by `src/report/build_thesis.py`, which converts the Markdown to HTML with print styles and prints it to `docs/thesis.pdf` with headless Chrome or Chromium. Figure 3 is drawn from the committed bundle by `src/analysis/forward_test_figure.py`; it is redrawn only on request, so that it always matches the as-of date the text quotes.
