# Polymarket and Kalshi: calibration measured the same way

*Generated 2026-11-27 20:03 UTC by `src/analysis/platform_comparison.py` from the local database (read-only). Every number below is computed from the stored snapshots and results; none is typed by hand. 95% intervals come from resampling whole events (1,000 resamples), because markets in one event share an outcome. The tables behind the report are in `docs/data/platform_comparison/`.*

## Summary

- **Raw scores.** Kalshi's Brier score (lower is better) is higher than Polymarket's at every horizon (Kalshi vs Polymarket: 1d 0.218 vs 0.145; 7d 0.194 vs 0.127; 30d 0.120 vs 0.089); the 95% interval of the difference excludes zero at every horizon.
- **They hold different markets.** 87% of Kalshi's 1-day snapshots are single games or matches, against 54% of Polymarket's, and the median Kalshi market is open 4.0 days against 13.3. One day before close 30% of Polymarket's prices are already near-certain (99% or more, or 1% or less), against 5% of Kalshi's; without them the 1-day Brier scores are 0.229 and 0.206.
- **Where the 1-day gap comes from.** The Brier gap of +0.073 (Kalshi − Polymarket) splits into +0.003 from reliability (miscalibration), +0.052 from resolution (Kalshi 0.033, Polymarket 0.085) and +0.017 from uncertainty (0.246 vs 0.229). So it is mostly about how hard the questions were to call, not about miscalibration. The largest part is resolution at 1d, uncertainty at 7d, uncertainty at 30d; reliability's part is at most +0.003 at any horizon.
- **Like for like.** Within single games or matches, Kalshi vs Polymarket: 1d 0.239 vs 0.229 (difference +0.009, 95% interval +0.002 to +0.016); 7d 0.231 vs 0.234 (difference -0.003, 95% interval -0.015 to +0.009); 30d 0.200 vs 0.218 (difference -0.018, 95% interval -0.052 to +0.018). At every horizon the gap is much smaller than across all markets; its interval excludes zero only at 1d. At 1 day reliability in this group is 0.0065 on Kalshi and 0.0028 on Polymarket.
- **20–30% at 7 days.** YES happened 29.2% of the time on Kalshi against an average price of 24.4% (+4.9 pts, 95% interval +0.5 pts to +9.4 pts), and 37.1% against 25.0% on Polymarket (+12.1 pts, +7.5 pts to +16.7 pts). Historical and in-sample, before fees and spreads.
- **What this does not show.** The platforms list different questions over different periods, their prices are measured differently (Kalshi: last trade; Polymarket: its price-history series) and both samples are filtered on final traded volume, so these are descriptions of two samples, not a ranking of the exchanges or a tradable result.

## 1. The two samples

Every resolved market in the database with at least $1M traded and open at least a day (the project's filters), and its snapshots: the latest price at or before 1, 7 and 30 days before close, at most a day old. A *two-sided pair* is an event with exactly two markets and opposite results, usually the two teams of one game: Kalshi lists each side as its own yes/no market, where Polymarket has one market per game (this project uses its first outcome).

|  | Polymarket | Kalshi |
|---|---|---|
| Markets | 10,839 | 12,416 |
| Events | 6,403 | 7,070 |
| First close | 2023-03-23 | 2023-12-29 |
| Last close | 2026-10-20 | 2026-11-26 |
| Median days open | 13.3 | 4.0 |
| Median volume (USD) | $1.91M | $1.77M |
| YES rate | 35.6% | 43.8% |
| Markets in a two-sided pair | 566 (5%) | 7,758 (62%) |
| Single game or match markets | 5,847 | 10,779 |
| Other sports markets | 925 | 1,051 |
| Not sports markets | 4,067 | 586 |
| Snapshots at 1d | 10,765 | 12,105 |
| Snapshots at 7d | 6,662 | 4,146 |
| Snapshots at 30d | 3,515 | 1,046 |
| Markets with no snapshot | 71 | 257 |
| Closed in 2023 | 4 | 4 |
| Closed in 2024 | 695 | 9 |
| Closed in 2025 | 3,365 | 2,367 |
| Closed in 2026 | 6,775 | 10,036 |

## 2. Calibration per platform and horizon

Brier score = average of (price − outcome)², lower is better. *Near-certain* = a price of 99% or more, or 1% or less; such a price adds almost nothing to the score when it turns out right, so the score on the rest shows how the still-uncertain prices did. The near-certain markets differ by platform and horizon, so the rest is not the same set of questions either.

| Platform | Horizon | Markets | Events | Brier [95%] | Mean price | YES rate | Near-certain | Brier on the rest [95%] | Note |
|---|---|---|---|---|---|---|---|---|---|
| Polymarket | 1d | 10,765 | 6,345 | 0.145 [0.139, 0.151] | 34.4% | 35.5% | 3,211 (29.8%) | 0.206 [0.201, 0.211] |  |
| Polymarket | 7d | 6,662 | 3,191 | 0.127 [0.120, 0.135] | 26.8% | 29.2% | 2,169 (32.6%) | 0.187 [0.179, 0.194] |  |
| Polymarket | 30d | 3,515 | 1,205 | 0.089 [0.081, 0.099] | 18.3% | 19.2% | 1,310 (37.3%) | 0.141 [0.130, 0.152] |  |
| Kalshi | 1d | 12,105 | 6,948 | 0.218 [0.212, 0.224] | 45.2% | 44.0% | 592 (4.9%) | 0.229 [0.225, 0.233] |  |
| Kalshi | 7d | 4,146 | 2,199 | 0.194 [0.183, 0.206] | 42.5% | 40.9% | 312 (7.5%) | 0.209 [0.199, 0.219] |  |
| Kalshi | 30d | 1,046 | 424 | 0.120 [0.102, 0.143] | 28.4% | 29.3% | 136 (13.0%) | 0.138 [0.120, 0.159] |  |

![Calibration curves of Polymarket and Kalshi, 1, 7 and 30 days before close](platform_comparison.png)

*Each point is one 10-point price bucket: its average price against how often YES happened. Vertical bars are 95% intervals from resampling events. Points on the gray diagonal are perfectly calibrated.*

### 1 day before close

| Price bucket | Polymarket: n | Polymarket: mean price | Polymarket: YES rate [95%] | Kalshi: n | Kalshi: mean price | Kalshi: YES rate [95%] |
|---|---|---|---|---|---|---|
| 0–10% | 3,724 | 1.1% | 1.7% [1.2%, 2.1%] | 1,229 | 3.2% | 4.5% [3.3%, 5.9%] |
| 10–20% | 534 | 14.9% | 25.1% [21.4%, 28.8%] | 783 | 14.5% | 24.1% [21.2%, 27.0%] |
| 20–30% | 661 | 25.3% | 31.6% [28.1%, 34.9%] | 1,021 | 24.8% | 30.2% [27.4%, 32.8%] |
| 30–40% | 925 | 35.4% | 39.5% [36.4%, 42.6%] | 1,293 | 34.8% | 40.5% [37.9%, 43.3%] |
| 40–50% | 1,388 | 45.2% | 48.7% [45.9%, 51.5%] | 2,118 | 44.8% | 48.2% [46.1%, 50.2%] |
| 50–60% | 1,314 | 54.3% | 52.8% [50.3%, 55.7%] | 2,408 | 54.3% | 50.0% [48.1%, 51.8%] |
| 60–70% | 772 | 64.5% | 60.1% [56.4%, 63.8%] | 1,546 | 64.0% | 53.5% [51.1%, 56.1%] |
| 70–80% | 524 | 74.7% | 71.8% [67.9%, 75.7%] | 934 | 74.1% | 66.0% [63.1%, 69.1%] |
| 80–90% | 306 | 84.7% | 81.0% [76.4%, 85.5%] | 518 | 84.0% | 70.7% [66.9%, 74.3%] |
| 90–100% | 617 | 97.7% | 96.9% [95.4%, 98.3%] | 255 | 94.8% | 85.1% [80.6%, 89.2%] |

### 7 days before close

| Price bucket | Polymarket: n | Polymarket: mean price | Polymarket: YES rate [95%] | Kalshi: n | Kalshi: mean price | Kalshi: YES rate [95%] |
|---|---|---|---|---|---|---|
| 0–10% | 3,183 | 1.6% | 3.0% [2.4%, 3.7%] | 697 | 2.9% | 2.7% [1.7%, 4.1%] |
| 10–20% | 423 | 14.5% | 24.8% [21.1%, 28.8%] | 308 | 14.7% | 22.7% [18.1%, 27.3%] |
| 20–30% | 372 | 25.0% | 37.1% [32.5%, 42.0%] | 407 | 24.4% | 29.2% [25.0%, 33.6%] |
| 30–40% | 379 | 35.1% | 41.4% [36.2%, 46.8%] | 440 | 34.8% | 36.4% [31.9%, 40.9%] |
| 40–50% | 624 | 45.3% | 48.7% [44.9%, 52.7%] | 529 | 44.6% | 45.9% [41.9%, 50.1%] |
| 50–60% | 620 | 53.7% | 55.0% [51.0%, 59.0%] | 540 | 54.3% | 50.7% [47.0%, 54.6%] |
| 60–70% | 354 | 64.5% | 64.1% [59.2%, 68.9%] | 487 | 64.3% | 57.9% [53.4%, 62.4%] |
| 70–80% | 272 | 74.6% | 70.6% [65.0%, 76.1%] | 364 | 74.3% | 67.0% [62.5%, 71.9%] |
| 80–90% | 156 | 84.8% | 86.5% [81.0%, 91.4%] | 228 | 83.9% | 70.2% [64.0%, 76.4%] |
| 90–100% | 279 | 96.2% | 89.6% [85.8%, 93.1%] | 146 | 95.0% | 84.2% [78.1%, 89.8%] |

### 30 days before close

| Price bucket | Polymarket: n | Polymarket: mean price | Polymarket: YES rate [95%] | Kalshi: n | Kalshi: mean price | Kalshi: YES rate [95%] |
|---|---|---|---|---|---|---|
| 0–10% | 2,139 | 1.7% | 1.9% [1.3%, 2.6%] | 429 | 3.2% | 2.3% [1.0%, 4.2%] |
| 10–20% | 294 | 14.4% | 20.1% [15.8%, 24.6%] | 124 | 14.4% | 21.0% [14.7%, 28.1%] |
| 20–30% | 247 | 24.8% | 30.4% [25.0%, 36.4%] | 106 | 24.2% | 28.3% [20.2%, 36.3%] |
| 30–40% | 161 | 34.7% | 39.8% [32.2%, 47.3%] | 66 | 34.7% | 37.9% [26.2%, 49.1%] |
| 40–50% | 147 | 45.2% | 40.1% [32.2%, 48.1%] | 60 | 44.1% | 36.7% [25.5%, 49.2%] |
| 50–60% | 149 | 54.3% | 57.0% [48.4%, 65.0%] | 62 | 54.4% | 53.2% [39.7%, 65.5%] |
| 60–70% | 111 | 64.8% | 68.5% [59.7%, 77.1%] | 63 | 64.6% | 65.1% [54.1%, 76.9%] |
| 70–80% | 93 | 74.7% | 71.0% [62.2%, 79.8%] | 54 | 74.4% | 79.6% [68.9%, 89.6%] |
| 80–90% | 71 | 85.3% | 77.5% [67.6%, 86.2%] | 29 | 85.1% | 86.2% [72.0%, 96.8%] |
| 90–100% | 103 | 95.3% | 92.2% [87.3%, 96.8%] | 53 | 96.5% | 96.2% [90.5%, 100.0%] |

## 3. Like for like: the same numbers within groups of similar markets

### The grouping rule

Applied to each market's question text, identically on both platforms (Kalshi's `category` is not used by the rule, only to check it):

- **Single game or match:** the question names one game, match or fight, or something decided within one: `A vs. B`, `A at B Winner?`, `Will A win on <date>?`, a bare `Philadelphia wins`, point spreads, totals (`O/U 2.5`, `over 45.5 points`), exact scores, both teams to score, halves, `to advance`, a player's goals in a match. Wording that names a playoff **series** is not a single game.
- **Other sports:** not a single game, but names a league, competition, award, tournament, transfer or esport (NBA, World Cup, Champions League, MVP, Masters, `Championship`, `Draft`, `play for`, ...).
- **Not sports:** everything else, including questions that mention sport without being decided by play (adverts during the Super Bowl, halftime shows, who attends a game, debates, elections).

Season-long futures that end in one final game (e.g. the Super Bowl winner) count as other sports, and so do golf tournaments and races (many competitors over one or more days). Esports matches count as sport, as on Kalshi. The rule was written by reading questions from both platforms, before any of the results below were computed.

### How the rule was checked

**By hand.** Markets drawn at random with a fixed seed after the rule was written, and labelled by reading the question before comparing with the rule. The random sample shows the overall error rate; the stratified one checks every group, including the small ones.

| Sample | Platform | Checked | Rule agrees | Rule wrong |
|---|---|---|---|---|
| random: 40 per platform | Kalshi | 40 | 40 | 0 |
| random: 40 per platform | Polymarket | 40 | 40 | 0 |
| stratified: 20 per platform and rule group | Kalshi | 60 | 58 | 2 |
| stratified: 20 per platform and rule group | Polymarket | 60 | 59 | 1 |

Where the rule was wrong:

| Platform | Question | By hand | Rule |
|---|---|---|---|
| Kalshi | Will Viktor Hovland win the RBC Heritage? | Other sports | Not sports |
| Kalshi | Will Akshay Bhatia win the Charles Schwab Challenge? | Other sports | Not sports |
| Polymarket | Will Frank Crivello win the 2025 National Heads-Up Poker Championship? | Not sports | Other sports |

**Against Kalshi's own category** (all 12,416 Kalshi markets): of 11,867 markets Kalshi files under Sports, the rule puts 37 (0.3%) in *not sports*, for example *Will Si Woo Kim win the RBC Heritage?*; *Will Alex Smalley win the Charles Schwab Challenge?*; *Will J.J. Spaun win the Charles Schwab Challenge?*; of the 549 in other categories it calls 0 sport. Within Kalshi's *not sports* group that makes 6.3% sports markets.

|  | Single game or match | Other sports | Not sports |
|---|---|---|---|
| Other categories | 0 | 0 | 549 |
| Sports | 10,779 | 1,051 | 37 |

**Against Polymarket's own game marker** (a `sportsMarketType` such as moneyline, spreads or totals, or an event with a `gameId`, in the raw download of 2026-10-20): of 5,791 markets marked as games, the rule calls 5,773 single games, 18 other sports and 0 not sports (for example *Will Patrick Mahomes be the top Fantasy Quarterback?*; *Will Drake London be the top Fantasy Wide Receiver?*; *Will Travis Etienne Jr. be the top Fantasy Running Back?*). It also calls 74 markets without the marker single games, for example *US Open: Novak Djokovic vs Carlos Alcaraz*; *Will Wolves win on 2025-09-20?*; *Boxing: Canelo Álvarez vs. Terence Crawford*: the marker is missing on some game markets, so these are not necessarily rule errors.

|  | Single game or match | Other sports | Not sports |
|---|---|---|---|
| Marked as a game | 5,773 | 18 | 0 |
| Not marked | 74 | 907 | 4,067 |

### Results per group

| Platform | Group | Horizon | Markets | Events | Brier [95%] | Mean price | YES rate | Near-certain | Brier on the rest [95%] | Note |
|---|---|---|---|---|---|---|---|---|---|---|
| Polymarket | Single game or match | 1d | 5,779 | 4,509 | 0.229 [0.224, 0.234] | 47.1% | 47.8% | 15 (0.3%) | 0.230 [0.225, 0.235] |  |
| Polymarket | Single game or match | 7d | 2,115 | 1,622 | 0.234 [0.226, 0.243] | 48.3% | 50.4% | 1 (0.0%) | 0.234 [0.226, 0.243] |  |
| Polymarket | Single game or match | 30d | 455 | 212 | 0.218 [0.198, 0.239] | 39.3% | 41.3% | 0 (0.0%) | 0.218 [0.198, 0.239] |  |
| Polymarket | Other sports | 1d | 924 | 132 | 0.026 [0.018, 0.036] | 9.4% | 7.8% | 639 (69.2%) | 0.083 [0.063, 0.110] |  |
| Polymarket | Other sports | 7d | 918 | 127 | 0.032 [0.024, 0.042] | 8.7% | 7.3% | 594 (64.7%) | 0.088 [0.069, 0.112] |  |
| Polymarket | Other sports | 30d | 851 | 108 | 0.038 [0.029, 0.049] | 6.1% | 6.7% | 534 (62.7%) | 0.098 [0.079, 0.124] |  |
| Polymarket | Not sports | 1d | 4,062 | 1,706 | 0.052 [0.046, 0.057] | 22.2% | 24.4% | 2,557 (62.9%) | 0.138 [0.126, 0.150] |  |
| Polymarket | Not sports | 7d | 3,629 | 1,444 | 0.089 [0.081, 0.098] | 18.9% | 22.4% | 1,574 (43.4%) | 0.154 [0.142, 0.165] |  |
| Polymarket | Not sports | 30d | 2,209 | 886 | 0.083 [0.073, 0.093] | 18.6% | 19.5% | 776 (35.1%) | 0.125 [0.112, 0.138] |  |
| Kalshi | Single game or match | 1d | 10,585 | 6,453 | 0.239 [0.234, 0.243] | 48.1% | 46.7% | 49 (0.5%) | 0.240 [0.235, 0.244] |  |
| Kalshi | Single game or match | 7d | 3,017 | 1,802 | 0.231 [0.223, 0.241] | 48.8% | 46.2% | 11 (0.4%) | 0.232 [0.224, 0.241] |  |
| Kalshi | Single game or match | 30d | 215 | 124 | 0.200 [0.174, 0.229] | 46.3% | 44.2% | 0 (0.0%) | 0.200 [0.174, 0.229] |  |
| Kalshi | Other sports | 1d | 1,037 | 243 | 0.085 [0.068, 0.106] | 21.1% | 20.8% | 338 (32.6%) | 0.122 [0.105, 0.141] |  |
| Kalshi | Other sports | 7d | 667 | 155 | 0.098 [0.076, 0.133] | 18.7% | 20.4% | 158 (23.7%) | 0.124 [0.098, 0.158] |  |
| Kalshi | Other sports | 30d | 412 | 80 | 0.100 [0.073, 0.143] | 12.7% | 16.0% | 78 (18.9%) | 0.123 [0.094, 0.168] |  |
| Kalshi | Not sports | 1d | 483 | 254 | 0.053 [0.039, 0.070] | 34.5% | 35.6% | 205 (42.4%) | 0.091 [0.068, 0.120] |  |
| Kalshi | Not sports | 7d | 462 | 244 | 0.087 [0.065, 0.108] | 35.7% | 35.7% | 143 (31.0%) | 0.125 [0.098, 0.154] |  |
| Kalshi | Not sports | 30d | 419 | 220 | 0.099 [0.079, 0.124] | 34.6% | 34.6% | 58 (13.8%) | 0.115 [0.092, 0.141] |  |

Every group and horizon has at least 30 events.

The Brier gap between the platforms within single games or matches, split as in section 4 (Kalshi − Polymarket, 95% intervals):

| Horizon | Brier gap | from reliability | from resolution | from uncertainty | from within-bucket term |
|---|---|---|---|---|---|
| 1d | +0.0093 [+0.0025, +0.0162] | +0.0037 [+0.0012, +0.0060] | +0.0051 [+0.0006, +0.0100] | -0.0006 [-0.0012, +0.0003] | +0.0011 [+0.0002, +0.0019] |
| 7d | -0.0030 [-0.0155, +0.0090] | +0.0028 [-0.0014, +0.0065] | -0.0050 [-0.0130, +0.0033] | -0.0014 [-0.0022, -0.0005] | +0.0006 [-0.0010, +0.0021] |
| 30d | -0.0177 [-0.0521, +0.0182] | +0.0032 [-0.0085, +0.0234] | -0.0243 [-0.0614, +0.0054] | +0.0042 [-0.0044, +0.0135] | -0.0008 [-0.0047, +0.0034] |

## 4. Why the Brier scores differ: the Murphy decomposition

With the same 10 price buckets as the curves: **reliability** is how far each bucket's average price is from how often its markets happened (0 = perfectly calibrated; this is the miscalibration part). **Resolution** is how much the buckets' YES rates differ from the overall YES rate (higher is better: the prices sort what happens from what doesn't). **Uncertainty** is YES rate × (1 − YES rate), set by the questions alone (0.25 when half happen). Binned Brier = reliability − resolution + uncertainty exactly, where the binned Brier replaces every price by its bucket's average price; the ordinary Brier adds a small within-bucket term. The *Rel − Res + Unc − binned* column checks this identity numerically, with the binned Brier computed market by market (largest gap in any cell of this report: 5.6e-17).

Chance alone makes reliability positive: even perfectly calibrated prices give buckets whose YES rate misses their price a little. *Of which noise* is the bootstrap's estimate of that part (the average resampled reliability minus the estimate); reliability not clearly above it is as calibrated as the sample can show.

| Platform | Horizon | Markets | Brier | Reliability | of which noise | Resolution | Uncertainty | Binned Brier | Rel − Res + Unc − binned | Within-bucket term |
|---|---|---|---|---|---|---|---|---|---|---|
| Polymarket | 1d | 10,765 | 0.1448 | 0.0013 | 0.0002 | 0.0845 | 0.2291 | 0.1459 | 0.0e+00 | -0.0011 |
| Polymarket | 7d | 6,662 | 0.1275 | 0.0022 | 0.0003 | 0.0802 | 0.2068 | 0.1288 | -2.8e-17 | -0.0013 |
| Polymarket | 30d | 3,515 | 0.0893 | 0.0010 | 0.0005 | 0.0661 | 0.1552 | 0.0900 | 0.0e+00 | -0.0007 |
| Kalshi | 1d | 12,105 | 0.2180 | 0.0047 | 0.0001 | 0.0326 | 0.2464 | 0.2184 | -5.6e-17 | -0.0004 |
| Kalshi | 7d | 4,146 | 0.1935 | 0.0033 | 0.0005 | 0.0508 | 0.2416 | 0.1941 | 0.0e+00 | -0.0006 |
| Kalshi | 30d | 1,046 | 0.1203 | 0.0013 | 0.0015 | 0.0873 | 0.2070 | 0.1209 | 0.0e+00 | -0.0006 |

The Brier gap (Kalshi − Polymarket) split into those parts, with 95% intervals from the two platforms' independent resamples. The parts add up to the gap; resolution *lowers* the Brier score, so its part is minus the difference in resolution.

| Horizon | Brier gap | from reliability | from resolution | from uncertainty | from within-bucket term |
|---|---|---|---|---|---|
| 1d | +0.0732 [+0.0651, +0.0813] | +0.0033 [+0.0018, +0.0049] | +0.0519 [+0.0464, +0.0577] | +0.0173 [+0.0132, +0.0221] | +0.0007 [+0.0000, +0.0013] |
| 7d | +0.0661 [+0.0523, +0.0809] | +0.0011 [-0.0008, +0.0038] | +0.0294 [+0.0204, +0.0396] | +0.0349 [+0.0267, +0.0426] | +0.0007 [-0.0002, +0.0015] |
| 30d | +0.0310 [+0.0102, +0.0543] | +0.0003 [-0.0009, +0.0043] | -0.0212 [-0.0374, -0.0080] | +0.0518 [+0.0305, +0.0728] | +0.0001 [-0.0013, +0.0015] |

Kalshi's higher uncertainty partly reflects its YES rate being closer to 50% (44.0% vs 35.5% at 1 day), which two-sided pairs push towards one half. The same decomposition per group:

| Platform | Group | Horizon | Markets | Brier | Reliability | of which noise | Resolution | Uncertainty | Binned Brier | Rel − Res + Unc − binned | Within-bucket term | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Polymarket | Single game or match | 1d | 5,779 | 0.2294 | 0.0028 | 0.0004 | 0.0218 | 0.2495 | 0.2304 | -2.8e-17 | -0.0011 |  |
| Polymarket | Single game or match | 7d | 2,115 | 0.2341 | 0.0032 | 0.0010 | 0.0184 | 0.2500 | 0.2348 | 2.8e-17 | -0.0007 |  |
| Polymarket | Single game or match | 30d | 455 | 0.2182 | 0.0048 | 0.0046 | 0.0292 | 0.2425 | 0.2181 | -5.6e-17 | 0.0002 |  |
| Polymarket | Other sports | 1d | 924 | 0.0256 | 0.0032 | 0.0010 | 0.0492 | 0.0719 | 0.0258 | -3.5e-18 | -0.0002 |  |
| Polymarket | Other sports | 7d | 918 | 0.0321 | 0.0020 | 0.0016 | 0.0374 | 0.0677 | 0.0323 | -1.4e-17 | -0.0002 |  |
| Polymarket | Other sports | 30d | 851 | 0.0377 | 0.0022 | 0.0015 | 0.0265 | 0.0625 | 0.0381 | 6.9e-18 | -0.0004 |  |
| Polymarket | Not sports | 1d | 4,062 | 0.0516 | 0.0021 | 0.0004 | 0.1344 | 0.1847 | 0.0524 | 0.0e+00 | -0.0008 |  |
| Polymarket | Not sports | 7d | 3,629 | 0.0894 | 0.0039 | 0.0005 | 0.0866 | 0.1738 | 0.0911 | 0.0e+00 | -0.0017 |  |
| Polymarket | Not sports | 30d | 2,209 | 0.0827 | 0.0012 | 0.0008 | 0.0745 | 0.1568 | 0.0835 | 2.8e-17 | -0.0008 |  |
| Kalshi | Single game or match | 1d | 10,585 | 0.2386 | 0.0065 | 0.0002 | 0.0167 | 0.2489 | 0.2386 | -2.8e-17 | 0.0000 |  |
| Kalshi | Single game or match | 7d | 3,017 | 0.2311 | 0.0061 | 0.0007 | 0.0234 | 0.2485 | 0.2312 | 2.8e-17 | -0.0000 |  |
| Kalshi | Single game or match | 30d | 215 | 0.2005 | 0.0080 | 0.0078 | 0.0535 | 0.2466 | 0.2011 | -2.8e-17 | -0.0006 |  |
| Kalshi | Other sports | 1d | 1,037 | 0.0851 | 0.0033 | 0.0013 | 0.0819 | 0.1649 | 0.0863 | 2.8e-17 | -0.0011 |  |
| Kalshi | Other sports | 7d | 667 | 0.0975 | 0.0031 | 0.0024 | 0.0666 | 0.1623 | 0.0989 | 1.4e-17 | -0.0013 |  |
| Kalshi | Other sports | 30d | 412 | 0.1001 | 0.0072 | 0.0036 | 0.0415 | 0.1345 | 0.1002 | 0.0e+00 | -0.0001 |  |
| Kalshi | Not sports | 1d | 483 | 0.0526 | 0.0044 | 0.0024 | 0.1797 | 0.2293 | 0.0540 | 6.9e-18 | -0.0014 |  |
| Kalshi | Not sports | 7d | 462 | 0.0866 | 0.0021 | 0.0034 | 0.1446 | 0.2296 | 0.0871 | 1.4e-17 | -0.0005 |  |
| Kalshi | Not sports | 30d | 419 | 0.0991 | 0.0020 | 0.0037 | 0.1278 | 0.2263 | 0.1005 | 2.8e-17 | -0.0014 |  |

## 5. Price bands 7 days before close

> **Historical and in-sample.** These are recorded snapshot prices 7 days before each market's *actual* close, with no fees or spread; the 20–30% band was picked earlier from Polymarket's own history (`docs/combined_yes_strategy.md`), so on Polymarket this repeats the data it came from. This describes the past; it is not a test of any trading rule, and it is not a test of the forward-test hypothesis.

*Return on YES* = buy one YES share at each snapshot price, hold it to the result: total profit ÷ total paid. YES rate − price is the average profit per share.

### The 20–30% band ([0.20, 0.30): 0.20 included, 0.30 excluded)

| Platform | Markets | Events | YES rate | Mean price | YES rate − price [95%] | Return on YES [95%] | Note |
|---|---|---|---|---|---|---|---|
| Polymarket | 372 | 325 | 37.1% | 25.0% | +12.1 pts [+7.5 pts, +16.7 pts] | 48.3% [30.1%, 66.7%] |  |
| Kalshi | 407 | 379 | 29.2% | 24.4% | +4.9 pts [+0.5 pts, +9.4 pts] | 20.1% [1.9%, 38.9%] |  |

Per group:

| Platform | Group | Markets | Events | YES rate | Mean price | YES rate − price [95%] | Return on YES [95%] | Note |
|---|---|---|---|---|---|---|---|---|
| Polymarket | Single game or match | 202 | 175 | 34.7% | 25.1% | +9.6 pts [+2.8 pts, +16.4 pts] | 38.1% [11.1%, 65.2%] |  |
| Polymarket | Other sports | 23 | 21 | 30.4% | 24.8% | +5.7 pts [-12.8 pts, +26.6 pts] | 22.8% [-50.6%, 111.9%] | too small: 21 events |
| Polymarket | Not sports | 147 | 129 | 41.5% | 25.0% | +16.5 pts [+9.2 pts, +23.5 pts] | 66.2% [36.7%, 94.6%] |  |
| Kalshi | Single game or match | 348 | 322 | 31.3% | 24.5% | +6.9 pts [+2.2 pts, +12.1 pts] | 28.0% [9.1%, 49.3%] |  |
| Kalshi | Other sports | 38 | 37 | 15.8% | 23.6% | -7.8 pts [-18.4 pts, +5.0 pts] | -33.0% [-77.7%, 20.9%] |  |
| Kalshi | Not sports | 21 | 20 | 19.0% | 23.9% | -4.9 pts [-19.5 pts, +13.5 pts] | -20.3% [-80.8%, 55.4%] | too small: 20 events |

**Too small to say anything:** Polymarket other sports at 7d (21 events); Kalshi not sports at 7d (20 events). With fewer than 30 events an interval from resampling events is itself unreliable, so these numbers are shown only for completeness.

On Kalshi a game's two sides are separate markets. Of the 407 Kalshi snapshots in this band, 232 have the other side of their game priced at 7 days too, and 126 of those sit in the 70–80% band: their results there are the same games seen from the other side, with the opposite sign.

### All bands, 7 days before close

| Platform | Price band | Markets | Events | YES rate | Mean price | YES rate − price [95%] | Return on YES [95%] | Note |
|---|---|---|---|---|---|---|---|---|
| Polymarket | [0.00, 0.10) | 3,183 | 1,018 | 3.0% | 1.6% | +1.4 pts [+0.9 pts, +2.0 pts] | 88.2% [53.6%, 126.7%] |  |
| Polymarket | [0.10, 0.20) | 423 | 329 | 24.8% | 14.5% | +10.3 pts [+6.6 pts, +14.2 pts] | 70.6% [45.1%, 97.8%] |  |
| Polymarket | [0.20, 0.30) | 372 | 325 | 37.1% | 25.0% | +12.1 pts [+7.5 pts, +16.7 pts] | 48.3% [30.1%, 66.7%] |  |
| Polymarket | [0.30, 0.40) | 379 | 336 | 41.4% | 35.1% | +6.3 pts [+1.1 pts, +11.5 pts] | 18.0% [3.1%, 32.9%] |  |
| Polymarket | [0.40, 0.50) | 624 | 580 | 48.7% | 45.3% | +3.4 pts [-0.8 pts, +7.2 pts] | 7.6% [-1.7%, 16.1%] |  |
| Polymarket | [0.50, 0.60) | 620 | 596 | 55.0% | 53.7% | +1.3 pts [-2.5 pts, +5.3 pts] | 2.4% [-4.7%, 9.9%] |  |
| Polymarket | [0.60, 0.70) | 354 | 351 | 64.1% | 64.5% | -0.4 pts [-5.5 pts, +4.4 pts] | -0.5% [-8.4%, 6.8%] |  |
| Polymarket | [0.70, 0.80) | 272 | 269 | 70.6% | 74.6% | -4.0 pts [-9.4 pts, +1.5 pts] | -5.4% [-12.7%, 2.0%] |  |
| Polymarket | [0.80, 0.90) | 156 | 152 | 86.5% | 84.8% | +1.7 pts [-3.5 pts, +6.7 pts] | 2.0% [-4.1%, 7.9%] |  |
| Polymarket | [0.90, 1.00] | 279 | 253 | 89.6% | 96.2% | -6.6 pts [-10.3 pts, -3.1 pts] | -6.9% [-10.8%, -3.3%] |  |
| Kalshi | [0.00, 0.10) | 697 | 296 | 2.7% | 2.9% | -0.2 pts [-1.3 pts, +1.0 pts] | -7.3% [-44.4%, 32.8%] |  |
| Kalshi | [0.10, 0.20) | 308 | 282 | 22.7% | 14.7% | +8.0 pts [+3.3 pts, +12.8 pts] | 54.6% [22.3%, 86.6%] |  |
| Kalshi | [0.20, 0.30) | 407 | 379 | 29.2% | 24.4% | +4.9 pts [+0.5 pts, +9.4 pts] | 20.1% [1.9%, 38.9%] |  |
| Kalshi | [0.30, 0.40) | 440 | 427 | 36.4% | 34.8% | +1.6 pts [-2.9 pts, +6.1 pts] | 4.5% [-8.4%, 17.6%] |  |
| Kalshi | [0.40, 0.50) | 529 | 520 | 45.9% | 44.6% | +1.3 pts [-2.4 pts, +5.7 pts] | 3.0% [-5.4%, 12.7%] |  |
| Kalshi | [0.50, 0.60) | 540 | 470 | 50.7% | 54.3% | -3.6 pts [-7.2 pts, +0.1 pts] | -6.6% [-13.2%, 0.2%] |  |
| Kalshi | [0.60, 0.70) | 487 | 476 | 57.9% | 64.3% | -6.4 pts [-10.5 pts, -1.9 pts] | -9.9% [-16.3%, -3.0%] |  |
| Kalshi | [0.70, 0.80) | 364 | 363 | 67.0% | 74.3% | -7.3 pts [-12.2 pts, -2.6 pts] | -9.8% [-16.4%, -3.4%] |  |
| Kalshi | [0.80, 0.90) | 228 | 227 | 70.2% | 83.9% | -13.7 pts [-19.7 pts, -7.5 pts] | -16.3% [-23.5%, -9.0%] |  |
| Kalshi | [0.90, 1.00] | 146 | 144 | 84.2% | 95.0% | -10.7 pts [-16.7 pts, -5.4 pts] | -11.3% [-17.6%, -5.8%] |  |

Every band has at least 30 events.

## 6. Check: one side of each two-sided pair

Kalshi lists both sides of a game, so 62% of its markets are mirror images of another market in the data (Polymarket: 5%). Keeping only the first market of each such pair (by `market_id`, which ignores prices and results) and every other market as it is:

| Platform | Group | Horizon | Markets | Brier [95%] | YES rate | Near-certain | Brier on the rest | Reliability | Resolution | Uncertainty |
|---|---|---|---|---|---|---|---|---|---|---|
| Polymarket | All markets | 1d | 10,484 | 0.143 [0.137, 0.149] | 35.1% | 30.3% | 0.205 | 0.0013 | 0.0850 | 0.2279 |
| Polymarket | All markets | 7d | 6,501 | 0.125 [0.117, 0.133] | 28.7% | 33.2% | 0.185 | 0.0020 | 0.0805 | 0.2048 |
| Polymarket | All markets | 30d | 3,461 | 0.088 [0.080, 0.097] | 18.8% | 37.7% | 0.140 | 0.0010 | 0.0649 | 0.1527 |
| Polymarket | Single game or match | 1d | 5,580 | 0.229 [0.224, 0.234] | 47.7% | 0.3% | 0.229 | 0.0026 | 0.0224 | 0.2495 |
| Polymarket | Single game or match | 7d | 2,026 | 0.234 [0.226, 0.242] | 50.6% | 0.0% | 0.234 | 0.0032 | 0.0187 | 0.2500 |
| Polymarket | Single game or match | 30d | 445 | 0.219 [0.198, 0.241] | 41.8% | 0.0% | 0.219 | 0.0059 | 0.0299 | 0.2433 |
| Kalshi | All markets | 1d | 8,332 | 0.206 [0.199, 0.212] | 41.6% | 6.9% | 0.220 | 0.0037 | 0.0408 | 0.2430 |
| Kalshi | All markets | 7d | 3,033 | 0.178 [0.166, 0.192] | 37.7% | 10.0% | 0.198 | 0.0029 | 0.0590 | 0.2349 |
| Kalshi | All markets | 30d | 931 | 0.110 [0.093, 0.131] | 27.0% | 13.5% | 0.127 | 0.0017 | 0.0881 | 0.1969 |
| Kalshi | Single game or match | 1d | 6,970 | 0.233 [0.229, 0.238] | 45.3% | 0.7% | 0.235 | 0.0055 | 0.0204 | 0.2478 |
| Kalshi | Single game or match | 7d | 2,030 | 0.228 [0.220, 0.237] | 44.4% | 0.5% | 0.229 | 0.0065 | 0.0254 | 0.2469 |
| Kalshi | Single game or match | 30d | 171 | 0.195 [0.166, 0.228] | 39.2% | 0.0% | 0.195 | 0.0194 | 0.0611 | 0.2383 |

At 1 day this leaves out 3,773 Kalshi snapshots and 281 Polymarket ones. Kalshi's Brier score on all markets moves 1d 0.218 → 0.206; 7d 0.194 → 0.178; 30d 0.120 → 0.110 (both sides → one side). The two sides of a pair score almost the same (first side 0.2466, second side 0.2457 on Kalshi at 1 day, over 3,773 pairs), so the score moves because games then count once instead of twice next to the other markets, not because one side is priced better.

## Limitations

- **Different market mix.** Kalshi's sample is 87% single games or matches, Polymarket's 54%; the groups in section 3 narrow this, but even within a group the questions differ (which sports and leagues, how long before the game a market opens). The grouping is a text rule with the errors counted in section 3.
- **Different prices.** A Kalshi snapshot is the last trade of an hourly or daily candle (a candle without a trade is skipped, so the price can be up to a day old); Polymarket's comes from its price-history endpoint. Neither is a bid or ask that could have been traded. A last trade can sit at the bid or at the ask; such noise can make prices look more extreme than the information behind them, which shows up as worse reliability.
- **Different volume filters.** Kalshi publishes contracts, not dollars; the project counts each contract as $0.50, so the shared $1M bar means 2M contracts on Kalshi. Median volume is $1.77M on Kalshi and $1.91M on Polymarket by this measure, which does not mean the same on both.
- **Filtered on final volume.** Both platforms keep only markets whose *final* volume passed the bar, and much of a game's volume is traded after the snapshot, during the game. If upsets and close games trade more, the filter keeps them more often, which would make favourites look overpriced. Single games priced 80%–90% one day before close were followed by YES: Polymarket 83% in the lowest third and 73% in the highest (65 and 79 markets, average prices 84% and 85%); Kalshi 76% in the lowest third and 60% in the highest (151 and 169 markets, average prices 84% and 84%). This data cannot separate that selection from real mispricing.
- **Close time is not when the result was known.** Horizons are counted back from `close_time`, which can be well after the outcome was settled in the real world. For example, Kalshi's 2024 presidential-election markets closed on 2025-01-20 (inauguration day), so even their 30-day snapshot (2024-12-21) came after the November 2024 election had been decided. Such snapshots are near-certain and flatter the Brier score; section 2 shows the score without near-certain prices. In the other direction, a market that closes early because its event happened (a game ending) is measured from that actual close, which nobody knew in advance.
- **Different periods.** Kalshi's archive is almost entirely from 2025 on (99.9% of its markets closed in 2025 or later, through 2026-11-26); Polymarket's runs from 2023-03-23 to 2026-10-20.
- **Two-sided pairs.** Both sides of most Kalshi games are in the data, so its curve is partly mirror-symmetric and its YES rate is pulled towards 50%. The event bootstrap keeps the intervals honest about this; section 6 shows the numbers with one side only.
- **No fees, no spread.** Every return in section 5 is before fees, spreads and price impact.
- **In-sample.** Everything here describes markets that have already resolved, and the 20–30% band was chosen after looking at Polymarket's history. Nothing was fixed in advance, so none of it is a test.
- **Small cells.** Cells with fewer than 30 events are marked; reliability is inflated by noise, most in small cells (the *of which noise* column).
