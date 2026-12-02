"""Tests for the poster build: the numbers it picks from the data tables and the text it writes.

Small made-up tables, plus checks on the committed tables; no browser and no chart export.
"""
import pandas as pd
import pytest

from report.build_poster import (COLORS, LIMITS, STORY_HOOK, band_label, bottom_line, day_month, interval_side,
                                 load_data, long_date, more_than, page_html, page_one_body, page_one_headline,
                                 page_one_html, page_one_note, page_one_numbers, page_one_steps, page_two_body,
                                 page_two_headline, page_two_html, page_two_notes, page_two_numbers, page_three_body,
                                 page_three_headline, page_three_html, page_three_lessons, page_three_notes,
                                 page_three_numbers, pct, points, poster_html, settled_and_needed, short_date,
                                 signed_pct, text_html, whole)


def curve_row(platform, group, horizon, bin_, happened_rate, ci_low, ci_high, markets=100):
    avg_price = 0.05 + 0.1 * bin_  # the middle of the 10-point bin
    return {"platform": platform, "group": group, "horizon_days": horizon, "bin": bin_, "markets": markets,
            "avg_price": avg_price, "happened_rate": happened_rate, "ci_low": ci_low, "ci_high": ci_high}


def fake_data():
    """Tables shaped like the committed ones, with rows the poster must ignore mixed in."""
    summary = {"as_of_utc": "2026-12-01T01:21:52+00:00",
               "verdict": "PENDING: 4 of 100 settled Group A positions needed for the spec's verdict.",
               "historical": {"markets": 390, "win_rate": 0.333, "avg_price": 0.25},
               "audit": {"first_success": "2026-10-22T12:21:05+00:00", "election_positions": 3}}
    sample = pd.DataFrame({
        "platform": ["polymarket", "kalshi"], "markets": [12000, 2000], "markets_without_snapshot": [10, 20],
        "two_sided_pair_markets": [150, 1200],
        "first_close": ["2023-03-23 23:20:14+00:00", "2023-12-29 21:00:00+00:00"],
        "last_close": ["2026-10-20 16:05:21+00:00", "2026-11-26 19:43:51+00:00"],
    })
    rows = [curve_row("polymarket", "all", 7, b, 0.1 * b + 0.2, 0.1 * b + 0.15, 0.1 * b + 0.25) for b in range(3)]
    rows += [curve_row("polymarket", "all", 7, b, 0.1 * b + 0.05, 0.1 * b, 0.1 * b + 0.1) for b in range(3, 10)]
    rows.reverse()  # the poster must sort the price groups itself
    rows += [curve_row("kalshi", "all", 7, 0, 0.5, 0.4, 0.6, markets=999),  # other platform, horizon, group
             curve_row("polymarket", "single_game", 7, 0, 0.5, 0.4, 0.6, markets=999),
             curve_row("kalshi", "single_game", 1, 8, 0.5, 0.4, 0.6, markets=999)]
    # One day before close (page 3): Kalshi's favourites all well below their price, Polymarket's only in one group
    for b in range(10):
        price = 0.05 + 0.1 * b
        kalshi = price + 0.05 if b < 5 else price - 0.10
        polymarket = price + 0.03 if b < 5 else price - (0.08 if b == 6 else 0.02)
        rows.append(curve_row("kalshi", "all", 1, b, kalshi, kalshi - 0.03, kalshi + 0.03, markets=200))
        rows.append(curve_row("polymarket", "all", 1, b, polymarket, polymarket - 0.03, polymarket + 0.03,
                              markets=300))
    band = pd.DataFrame({
        "platform": ["kalshi", "polymarket", "polymarket"], "group": ["all", "single_game", "all"],
        "horizon_days": [7, 7, 7], "markets": [407, 202, 372], "yes_rate": [0.292, 0.347, 0.371],
        "mean_price": [0.244, 0.251, 0.250],
        "yes_rate_minus_price": [0.049, 0.096, 0.121], "yes_rate_minus_price_low": [0.003, 0.029, 0.075],
        "yes_rate_minus_price_high": [0.094, 0.158, 0.170],
    })
    performance = pd.DataFrame({  # page 2 reads the "1 contract" and "$100" rows; "$1,000" must be ignored
        "scenario": ["1 contract", "$100", "$1,000"], "positions": [6] * 3, "settled": [4] * 3, "open": [1] * 3,
        "void": [1] * 3, "wins": [1] * 3, "losses": [3] * 3, "win_rate": [0.1] * 3, "avg_price": [0.24, 0.26, 0.28],
        "gross_roi": [-0.6, -0.5, -0.4], "gross_roi_low": [-1.0, -1.0, -0.9], "gross_roi_high": [-0.05, 0.2, 0.3],
        "below_minimum_size": [6, 0, 0],
    })
    positions = pd.DataFrame({
        "category": ["Sports", "Other", "Elections", "Elections", "Elections", "Sports"],
        "recorded_at": ["2026-10-23 17:25:57+00:00", "2026-10-28 00:44:00+00:00", "2026-10-28 10:00:43+00:00",
                        "2026-10-28 10:00:43+00:00", "2026-11-22 07:28:00+00:00", "2026-11-23 08:14:19+00:00"],
        "status": ["settled", "settled", "settled", "settled", "open", "void"],
        "outcome": [0.0, 0.0, 1.0, 0.0, None, None],
    })
    favourites = pd.DataFrame({
        "platform": ["polymarket"] * 3 + ["kalshi"] * 3, "horizon_days": [1] * 6,
        "volume_third": ["lowest", "middle", "highest"] * 2, "markets": [65, 78, 79, 151, 162, 169],
        "mean_price": [0.84, 0.85, 0.85, 0.84, 0.85, 0.84], "yes_rate": [0.83, 0.77, 0.73, 0.76, 0.70, 0.60],
        "yes_rate_minus_price": [-0.01, -0.08, -0.12, -0.08, -0.15, -0.24],
        "yes_rate_minus_price_low": [-0.11, -0.18, -0.21, -0.14, -0.21, -0.31],
        "yes_rate_minus_price_high": [0.07, 0.01, -0.02, -0.01, -0.07, -0.16],
    })
    sports = pd.DataFrame({"markets": ["Single game or match", "Other"], "positions": [2, 4], "settled": [1, 3],
                           "median_hours_to_close": [1.63, 165.8]})
    return {"summary": summary, "sample": sample, "curves": pd.DataFrame(rows), "band": band,
            "performance": performance, "positions": positions, "favourites": favourites, "sports": sports}


def test_number_and_date_formats():
    assert pct(0.333) == "33.3%" and pct(0.25, 0) == "25%" and pct(-0.645) == "−64.5%"  # a real minus sign
    assert signed_pct(0.0144) == "+1.4%" and signed_pct(-0.601) == "−60.1%"
    assert points(0.121) == "+12.1" and points(-0.05) == "−5.0"
    assert whole(10768) == "10,768"
    assert short_date(pd.Timestamp("2026-10-22T12:21:05+00:00")) == "22\u00a0Oct\u00a02026"
    assert long_date(pd.Timestamp("2026-12-01T01:21:52+00:00")) == "1\u00a0December\u00a02026"
    assert day_month(pd.Timestamp("2026-11-03")) == "3\u00a0Nov"
    assert band_label() == "20–30%"
    assert more_than(10768) == 10000 and more_than(10000) == 9000  # "more than" stays true


# ---------- page 1 ----------

def test_page_one_picks_polymarket_at_7_days_from_the_tables():
    numbers = page_one_numbers(fake_data())
    assert numbers["curve"]["bin"].tolist() == list(range(10))  # sorted, other rows left out
    assert numbers["curve_markets"] == 1000
    assert numbers["polymarket_markets"] == 11990 and numbers["kalshi_markets"] == 1980  # markets with a snapshot
    assert numbers["band_markets"] == 372 and numbers["band_yes_rate"] == 0.371 and numbers["band_price"] == 0.25
    assert numbers["band_gap_low"] == 0.075  # the polymarket "all" row, not single games or Kalshi
    assert numbers["long_shot_groups"] == 5  # price groups below 50%
    assert numbers["long_shot_groups_above"] == 3  # whose interval lies above the price
    assert numbers["live"] == {"settled": 4, "wins": 1, "avg_price": 0.24, "below_price": True}


def test_page_one_text_describes_the_same_markets_as_the_chart():
    numbers = page_one_numbers(fake_data())
    assert page_one_headline(numbers) == ("In past Polymarket markets, 20–30% contracts settled YES 37% of the time, "
                                          "at an average price of 25%.")
    steps = page_one_steps(numbers)
    assert [title for title, _ in steps] == ["Measure", "Spot a pattern", "Freeze and test live", "Compare platforms"]
    assert [text.split()[:2] for _, text in steps] == [["I", "compared"], ["I", "noticed"], ["I", "froze"],
                                                        ["I", "added"]]
    assert "11,990 Polymarket markets, 2023 to 2026" in steps[0][1] and "1,980 Kalshi markets" in steps[3][1]
    body = page_one_body(numbers)
    assert "in 3 of the 5 groups below 50%" in body
    assert "I chose the 20–30% band after looking at these data" in body  # said plainly
    assert "counted back from each market's actual close, known only afterwards" in body
    assert len(body.split()) <= 65
    note = page_one_note(numbers)
    assert "1,000 resolved Polymarket markets that closed 23\u00a0Mar\u00a02023 to 20\u00a0Oct\u00a02026" in note
    assert "not a joint test" in note and "Big figures" not in note


def test_the_bottom_line_follows_the_live_result():
    live = {"settled": 23, "wins": 2, "avg_price": 0.245, "below_price": True}
    assert bottom_line(live) == ("Bottom line: past prices drift at both ends, but my pattern has not repeated in the "
                                 "live test so far (2 of 23 settled positions won). No tradable edge is established.")
    caught_up = bottom_line({**live, "wins": 8, "below_price": False})
    assert "is in line with the pattern I picked so far (8 of 23 settled positions won)" in caught_up
    assert caught_up.endswith("No tradable edge is established.")


def test_page_one_html_has_every_part_and_no_leftovers():
    page = page_one_html(page_one_numbers(fake_data()), "poster/chart.svg")
    assert '<img src="poster/chart.svg"' in page
    assert page.count('<div class="step-number">') == 4 and "What I did" in page
    assert (f'<p class="story"><strong class="hook">{STORY_HOOK}</strong> And does a 95% favourite really win 95 '
            "times out of 100? To find out, I compared the prices of more than 11,000 settled markets with what "
            "actually happened.</p>") in page  # the count from the data
    assert ">372<" in page and ">37.1%<" in page and ">25.0%<" in page
    assert "390" not in page and "Group\u00a0A rule" not in page  # one sample only on page 1
    assert '<p class="bottom-line">Bottom line:' in page and "Next page →" in page
    assert "{" not in page and "nan" not in page  # no unfilled f-string field or missing number


# ---------- page 2 ----------

def test_the_verdict_line_gives_settled_and_needed_positions():
    assert settled_and_needed("PENDING: 23 of 100 settled Group A positions needed for the spec's verdict.") == (23, 100)
    with pytest.raises(SystemExit):  # once the verdict is in, page 2 must be reworded, not quietly drawn
        settled_and_needed("SUPPORTED: the forward test supports the historical finding.")


def test_page_two_uses_one_interval_method_and_the_tradable_scenario():
    numbers = page_two_numbers(fake_data())
    assert (numbers["settled"], numbers["needed"], numbers["wins"]) == (4, 100, 1)
    assert numbers["avg_price"] == 0.24 and numbers["roi"] == -0.6  # one contract each
    assert (numbers["roi_100"], numbers["roi_100_low"], numbers["roi_100_high"]) == (-0.5, -1.0, 0.2)  # the $100 row
    assert numbers["below_minimum"] == 6
    # Wilson score intervals for both bars: 130 of 390 in the past, 1 of 4 live
    assert numbers["past_win_rate_low"] == pytest.approx(0.2884, abs=1e-4)
    assert numbers["past_win_rate_high"] == pytest.approx(0.3815, abs=1e-4)
    assert numbers["win_rate_low"] == pytest.approx(0.0456, abs=1e-4)
    assert numbers["win_rate_high"] == pytest.approx(0.6994, abs=1e-4)
    assert numbers["page_one_markets"] == 372
    assert (numbers["game_settled"], numbers["game_hours"]) == (1, 1.63)
    assert numbers["election_positions"] == 3
    assert numbers["election_day_count"] == 2 and numbers["election_day"] == pd.Timestamp("2026-10-28", tz="UTC")
    assert numbers["table"]["result"].tolist() == ["lost", "lost", "won", "lost", "open", "void"]
    assert numbers["first_entry"].day == 23 and numbers["last_entry"] == pd.Timestamp("2026-11-23 08:14:19+00:00")


def test_where_an_interval_lies_against_the_price():
    assert interval_side(0.02, 0.27, 0.245) == "includes"
    assert interval_side(0.0, 0.2, 0.245) == "below"
    assert interval_side(0.3, 0.4, 0.245) == "above"


def test_page_two_headline_and_sub_line_follow_the_data():
    numbers = page_two_numbers(fake_data())  # 10% won at 24%, interval 4.6% to 69.9%: includes the price
    headline, deck = page_two_headline(numbers)
    assert headline == "So far the live test points the other way: 1 of 4 settled positions won."
    assert deck == "The sample is small, and the 95% interval still includes the break-even share."
    headline, deck = page_two_headline({**numbers, "win_rate_low": 0.01, "win_rate_high": 0.2})
    assert deck == "The sample is small, but the 95% interval already lies below the break-even share."
    headline, deck = page_two_headline({**numbers, "win_rate": 0.4, "win_rate_low": 0.3, "win_rate_high": 0.5})
    assert headline == "So far the live test is in line with the pattern: 1 of 4 settled positions won."
    assert deck == "The sample is small, but the 95% interval already lies above the break-even share."


def test_page_two_text_states_the_caveats_from_the_files():
    numbers = page_two_numbers(fake_data())
    body = page_two_body(numbers)
    assert "3 of the 6 positions are election markets, 2 bought on 28\u00a0Oct" in body
    assert "races decided on the same election day are not independent." in body
    assert "The 1 settled single-game positions closed a median of 1.6 hours after entry" in body
    assert "checkpoint at 100 settled positions (96 to go): a pre-set point to judge the rule, not proof" in body
    assert "verdict comes" not in body
    assert len(body.split()) <= 90
    note_a, note_b = page_two_notes(numbers)
    assert "390 past markets that fit the frozen rule" in note_a and "(page 1: 372)" in note_a
    assert "Wilson score intervals" in note_a and "independent" in note_a and "fees not included" in note_a
    assert "6 positions entered 23\u00a0Oct\u00a02026 to 23\u00a0Nov\u00a02026, results as of 1\u00a0Dec\u00a02026" in note_b


def test_page_two_html_shows_the_tradable_return_first():
    page = page_two_html(page_two_numbers(fake_data()), "poster/a.svg", "poster/b.svg")
    assert '<img src="poster/a.svg"' in page and '<img src="poster/b.svg"' in page
    assert '<span style="width: 4.0%"></span>' in page  # 4 of 100 settled
    assert ">10.0%<" in page and "won (1 of 4); average price paid 24.0%" in page
    assert ">−50.0%<" in page and "return at $100 a position (95%: −100.0% to +20.0%)" in page
    assert page.index(">−50.0%<") < page.index(">−60.0%<")  # the tradable scenario comes before one contract
    assert "6 of 6 are below the exchange’s minimum order" in page
    assert "{" not in page and "nan" not in page


# ---------- page 3 ----------

def test_page_three_picks_both_platforms_one_day_before_close():
    numbers = page_three_numbers(fake_data())
    kalshi, polymarket = numbers["kalshi"], numbers["polymarket"]
    assert kalshi["curve"]["bin"].tolist() == list(range(10))  # the single-game row is left out
    assert kalshi["markets"] == 2000 and polymarket["markets"] == 3000
    assert kalshi["band"]["avg_price"] == pytest.approx(0.85) and kalshi["band"]["happened_rate"] == pytest.approx(0.75)
    assert (kalshi["favourite_groups_below"], kalshi["favourite_groups"]) == (5, 5)
    assert (polymarket["favourite_groups_below"], polymarket["favourite_groups"]) == (1, 5)
    assert numbers["pair_share"] == 0.6  # 1,200 of Kalshi's 2,000 markets
    assert kalshi["first_close"].year == 2023 and kalshi["last_close"].month == 11
    assert numbers["live"]["below_price"]


def test_page_three_text_is_tied_to_this_sample():
    numbers = page_three_numbers(fake_data())
    assert page_three_headline(numbers) == ("One day before close, Kalshi favourites priced 80–90% won 75% of the "
                                            "time, at an average price of 85%.")
    body = page_three_body(numbers)
    assert body.startswith("In this sample the 95% interval lies below the price in 5 of Kalshi's 5 price groups "
                           "above 50% and in 1 of 5 on Polymarket.")
    assert "large and clear" not in body
    assert "Of all Kalshi markets in the sample, 60.0% are one side of a two-sided game" in body
    assert "I have not tested this on new markets." in body
    assert len(body.split()) <= 70
    lessons = page_three_lessons(numbers)
    assert len(lessons) == 3 and lessons[1] == "A historical pattern is a hypothesis. My live test has not supported it so far."
    caught_up = page_three_lessons({**numbers, "live": {**numbers["live"], "below_price": False}})
    assert "is in line with it so far" in caught_up[1]
    assert "not independent evidence" in lessons[2]
    note_a, note_b = page_three_notes(numbers)
    assert "Polymarket: 3,000 markets that closed 23\u00a0Mar\u00a02023 to 20\u00a0Oct\u00a02026" in note_a
    assert "Kalshi: 2,000 markets that closed 29\u00a0Dec\u00a02023 to 26\u00a0Nov\u00a02026" in note_a
    assert "Single games only" in note_b and "(Polymarket 65, 78, 79 markets; Kalshi 151, 162, 169)" in note_b


def test_the_limits_name_every_caveat_the_owner_asked_for():
    for phrase in ["chosen after looking at these data", "filtered on final traded volume", "known only after the event",
                   "not prices anyone could have traded at", "fees and spreads are not included",
                   "different mixes of markets over different periods", "not a joint test"]:
        assert phrase in LIMITS, phrase


def test_page_three_html_has_every_part_and_no_leftovers():
    page = page_three_html(page_three_numbers(fake_data()), "poster/a.svg", "poster/b.svg")
    assert '<img src="poster/a.svg"' in page and '<img src="poster/b.svg"' in page
    assert ">75.0%<" in page and ">83.0%<" in page
    assert ">60.0%<" in page and "highest-volume 80–\u206090% games won; average price 84.0%" in page  # the result
    assert "<h3>What I learned</h3>" in page and page.count("<li>") == 3
    assert "<strong>Limits.</strong>" in page
    assert "{" not in page and "nan" not in page


# ---------- every page ----------

def test_every_page_gets_the_footer_and_later_pages_a_running_head():
    as_of = pd.Timestamp("2026-12-01T01:21:52+00:00")
    first = page_html("<p>one</p>", 1, 3, as_of)
    third = page_html("<p>three</p>", 3, 3, as_of, "Both platforms")
    assert first.startswith('<section class="page"><p>one</p><footer>') and "running-head" not in first
    assert '<span class="name">3 · Both platforms</span>' in third
    for page, number in [(first, 1), (third, 3)]:
        assert f"Page {number} of 3" in page and "Data as of 1\u00a0December\u00a02026" in page
        assert "karakusethem09" in page and 'href="https://github.com/karakusethem09/prediction-markets"' in page


def contrast_with_white(hex_color):
    """WCAG contrast ratio of a colour against white."""
    def linear(channel):
        channel /= 255
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
    return 1.05 / (luminance + 0.05)


def test_the_poster_uses_near_black_and_strong_blues_only():
    assert set(COLORS) == {"text", "blue", "bright", "navy", "grid", "band"}  # no grey text colours
    for name in ["text", "blue", "bright", "navy"]:  # everything used for text or marks reads crisply on white
        assert contrast_with_white(COLORS[name]) >= 4.5, name


def test_text_html_escapes_and_keeps_ranges_together():
    assert text_html("A & B: 20–30%") == "A &amp; B: 20–\u206030%"
    assert text_html("Kalshi – Polymarket") == "Kalshi – Polymarket"  # a dash between words may still break


def test_poster_html_joins_the_pages_in_order():
    document = poster_html(['<section class="page">one</section>', '<section class="page">two</section>'])
    assert document.startswith("<!doctype html>")
    assert document.index("one") < document.index("two")
    assert "<title>Are prediction-market prices honest probabilities?</title>" in document


# ---------- the committed data ----------

def test_the_committed_tables_agree_with_each_other():
    """On the real data: the highlighted group is the band table's row, and the chart covers every 7-day snapshot."""
    data = load_data()
    numbers = page_one_numbers(data)
    curve = numbers["curve"]
    in_band = curve[(curve["avg_price"] >= 0.20) & (curve["avg_price"] < 0.30)]
    assert len(in_band) == 1 and int(in_band["markets"].iloc[0]) == numbers["band_markets"]
    assert in_band["happened_rate"].iloc[0] == pytest.approx(numbers["band_yes_rate"])  # same markets, same share
    polymarket = data["sample"].set_index("platform").loc["polymarket"]
    assert numbers["curve_markets"] == polymarket["snapshots_7d"]


def test_the_committed_forward_test_files_agree_with_each_other():
    """On the real data: the positions drawn in chart B add up to the counts in performance.csv and the verdict."""
    data = load_data()
    numbers = page_two_numbers(data)
    results = numbers["table"]["result"].value_counts()
    performance = data["performance"].set_index("scenario").loc["1 contract"]
    for result, column in [("won", "wins"), ("lost", "losses"), ("open", "open"), ("void", "void")]:
        assert results.get(result, 0) == performance[column], result
    assert len(numbers["table"]) == numbers["positions"]
    assert settled_and_needed(data["summary"]["verdict"])[0] == numbers["settled"]
    games = numbers["table"]["category"].eq("Sports").sum()
    assert data["sports"].set_index("markets").loc["Single game or match", "positions"] <= games


def test_the_committed_comparison_tables_give_page_three_what_it_needs():
    """On the real data: both curves cover every 1-day snapshot and each platform has three volume thirds."""
    data = load_data()
    numbers = page_three_numbers(data)
    sample = data["sample"].set_index("platform")
    for platform in ["polymarket", "kalshi"]:
        assert numbers[platform]["markets"] == sample.loc[platform, "snapshots_1d"]
        assert numbers[platform]["favourite_groups"] == 5
    thirds = numbers["by_volume"].groupby("platform")["volume_third"].apply(sorted)
    assert thirds.to_dict() == {platform: ["highest", "lowest", "middle"] for platform in ["kalshi", "polymarket"]}
