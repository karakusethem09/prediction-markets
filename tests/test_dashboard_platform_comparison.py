"""Tests for the "Polymarket and Kalshi" page: its table helpers, and the page itself (Streamlit's AppTest, no browser).

The page reads only the platform-comparison tables. The page tests write a synthetic set with the real analysis
code (analysis.platform_comparison) into a temporary folder: never real data, never a database."""
import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from analysis import platform_comparison as pc

PAGE = Path(__file__).resolve().parents[1] / "app" / "pages" / "platform_comparison.py"
QUESTIONS = {"single_game": "Town {i} wins", "other_sports": "Will Team {i} win the 2026 NBA Finals?",
             "not_sports": "Will candidate {i} win the {i} election?"}
# Two markets per event; Kalshi's 40 not-sports markets are 20 events, fewer than pc.MIN_EVENTS
COUNTS = {"polymarket": {"single_game": 200, "other_sports": 200, "not_sports": 200},
          "kalshi": {"single_game": 200, "other_sports": 200, "not_sports": 40}}


def made_up_tables(seed=0):
    """Markets per platform and group as in COUNTS, each with a 1, 7 and 30-day snapshot."""
    rng = np.random.default_rng(seed)
    markets, snapshots = [], []
    for platform, groups in COUNTS.items():
        for group, n in groups.items():
            for i in range(n):
                market_id, price = f"{platform}:{group}:{i}", rng.uniform(0, 1)
                close = pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=int(rng.integers(0, 300)))
                markets.append({"market_id": market_id, "platform": platform, "event_id": f"{platform}:{group}:e{i // 2}",
                                "question": QUESTIONS[group].format(i=i),
                                "category": "Politics" if group == "not_sports" else "Sports",
                                "open_time": close - pd.Timedelta(days=40), "close_time": close,
                                "outcome": int(rng.uniform() < price), "volume_usd": 1e6 + 1e3 * i})
                for horizon in pc.HORIZONS_DAYS:
                    snapshots.append({"market_id": market_id, "horizon_days": horizon,
                                      "price": float(np.clip(price + rng.normal(0, 0.05), 0, 1))})
    return pd.DataFrame(markets), pd.DataFrame(snapshots)


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    folder = tmp_path_factory.mktemp("platform_comparison")
    pc.write_bundle(pc.analyze(*made_up_tables(), n_boot=20), folder)
    return folder


@pytest.fixture
def copy_of_bundle(bundle, tmp_path):
    """A copy the test may change."""
    return Path(shutil.copytree(bundle, tmp_path / "bundle"))


@pytest.fixture(scope="module")
def page():
    """The page's module, imported without drawing the page (it draws only when run as __main__)."""
    spec = importlib.util.spec_from_file_location("platform_comparison_page", PAGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def open_page(folder, monkeypatch):
    monkeypatch.setenv("PLATFORM_COMPARISON_DIR", str(folder))
    st.cache_data.clear()
    return AppTest.from_file(str(PAGE), default_timeout=60).run()


def choose(app, key, value):
    next(b for b in app.get("button_group") if b.key == key).set_value(value)
    return app.run()


def table_with_column(app, column):
    """The page table that has this column (found by content, not by position on the page)."""
    return next(df.value for df in app.dataframe if column in df.value.columns)


@pytest.fixture
def no_database(monkeypatch):
    """Rendering must be read-only by construction: any database connection fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("the platform comparison page must not connect to a database")
    monkeypatch.setattr(psycopg, "connect", refuse)


def calibration_row(**values):
    row = {"platform": "polymarket", "group": "all", "horizon_days": 1, "markets": 1200, "events": 800,
           "too_small": False, "brier": 0.1452, "brier_low": 0.1391, "brier_high": 0.1513, "mean_price": 0.34,
           "yes_rate": 0.35, "near_certain": 300, "near_certain_share": 0.25, "brier_rest": 0.2061,
           "brier_rest_low": 0.2004, "brier_rest_high": 0.2117}
    return row | values


def gap_row(group, horizon, brier, low, high):
    parts = {f"{part}{end}": 0.0 for part in ["reliability", "resolution", "uncertainty", "within_bin"]
             for end in ["", "_low", "_high"]}
    return {"group": group, "horizon_days": horizon, "brier": brier, "brier_low": low, "brier_high": high, **parts}


# ---------- the table helpers ----------

def test_sample_table_shows_the_report_rows_with_one_line_per_horizon_and_year(page):
    sample = pd.DataFrame([
        {"platform": "polymarket", "markets": 10839, "events": 6403,
         "first_close": pd.Timestamp("2023-03-23 23:20", tz="UTC"), "last_close": pd.Timestamp("2026-10-20", tz="UTC"),
         "median_days_open": 13.2577, "median_volume_usd": 1914466.4, "yes_rate": 0.35631,
         "two_sided_pair_markets": 150, "markets_without_snapshot": 71, "snapshots_1d": 10765, "snapshots_7d": 6662,
         "snapshots_30d": 3515, "markets_single_game": 5847, "markets_other_sports": 925, "markets_not_sports": 4067,
         "closed_2025": 3365, "closed_2026": 6775, "closed_2025_or_later": 10140}])
    table = page.sample_table(sample).set_index("")["Polymarket"]
    assert table["Markets"] == "10,839" and table["Closed between"] == "2023-03-23 – 2026-10-20"
    assert table["Median days open"] == "13.3" and table["Median volume (USD)"] == "$1.91M"
    assert table["YES rate"] == "35.6%" and table["Single game or match markets"] == "5,847"
    assert table["Snapshots at 1d / 7d / 30d"] == "10,765 / 6,662 / 3,515"
    assert table["Closed in 2025 / 2026"] == "3,365 / 6,775"  # not the 2025-or-later total
    assert "Kalshi" not in page.sample_table(sample).columns  # only the platforms in the table


def test_cell_table_puts_the_platforms_side_by_side_in_a_fixed_order(page):
    cell = pd.DataFrame([calibration_row(platform="kalshi", markets=12105, brier=0.218),
                         calibration_row(platform="polymarket")])
    table = page.cell_table(cell)
    assert list(table.columns) == ["Measure", "Polymarket", "Kalshi"]
    assert list(table["Measure"]) == page.CELL_MEASURES  # no Note row: nothing is flagged
    shown = table.set_index("Measure")
    assert shown.loc["Markets", "Kalshi"] == "12,105" and shown.loc["Events", "Polymarket"] == "800"
    assert shown.loc["Brier [95%]", "Polymarket"] == "0.145 [0.139, 0.151]"
    assert shown.loc["Near-certain", "Polymarket"] == "300 (25.0%)"
    assert shown.loc["Brier on the rest [95%]", "Polymarket"] == "0.206 [0.200, 0.212]"
    assert page.cell_table(cell.iloc[:0]).empty


def test_cell_table_labels_a_cell_the_tables_flag_as_too_small(page):
    cell = pd.DataFrame([calibration_row(), calibration_row(platform="kalshi", events=20, too_small=True)])
    shown = page.cell_table(cell).set_index("Measure")
    assert shown.loc["Note", "Kalshi"] == "too small: 20 events" and shown.loc["Note", "Polymarket"] == ""


def test_curves_fall_back_to_all_markets_only_when_the_group_has_none(page):
    curves = pd.DataFrame({"platform": "kalshi", "group": ["all", "all", "single_game"], "horizon_days": [1, 7, 1],
                           "avg_price": [0.1, 0.2, 0.3]})
    rows, shown = page.selected_curves(curves, "single_game", 1)
    assert shown == "single_game" and list(rows["avg_price"]) == [0.3]
    rows, shown = page.selected_curves(curves, "not_sports", 7)
    assert shown == "all" and list(rows["avg_price"]) == [0.2]


def test_curve_figure_draws_the_diagonal_and_bars_that_end_at_the_tables_interval(page):
    rows = pd.DataFrame({"platform": ["polymarket", "kalshi"], "bin_label": "20–30%", "markets": [40, 50],
                         "avg_price": [0.25, 0.24], "happened_rate": [0.30, 0.28], "ci_low": [0.2, 0.19],
                         "ci_high": [0.41, 0.37]})
    fig = page.curve_figure(rows)
    diagonal, polymarket, kalshi = fig.data
    assert list(diagonal.x) == [0, 1] and list(diagonal.y) == [0, 1]
    assert (polymarket.name, kalshi.name) == ("Polymarket", "Kalshi")
    assert polymarket.y[0] + polymarket.error_y.array[0] == pytest.approx(0.41)
    assert polymarket.y[0] - polymarket.error_y.arrayminus[0] == pytest.approx(0.2)


def test_decomposition_table_is_empty_for_a_group_the_tables_do_not_split(page):
    gaps = pd.DataFrame([gap_row("all", 1, 0.0732, 0.0642, 0.0812), gap_row("single_game", 1, 0.0093, 0.0027, 0.0162)])
    table = page.decomposition_table(gaps, "all")
    assert list(table["Horizon"]) == ["1d"] and table["Brier gap"].iloc[0] == "+0.0732 [+0.0642, +0.0812]"
    assert page.decomposition_table(gaps, "other_sports").empty
    assert page.decomposition_table(pd.DataFrame(), "all").empty


def test_one_side_table_shows_both_sides_next_to_one_side(page):
    gaps = pd.DataFrame([gap_row("all", 1, 0.07, 0.06, 0.08), gap_row("single_game", 1, 0.0093, 0.0027, 0.0162)])
    one_side = pd.DataFrame([gap_row("single_game", 1, 0.0034, -0.0036, 0.0105),
                             gap_row("single_game", 7, -0.0057, -0.0175, 0.0061)])
    table = page.one_side_table(gaps, one_side)
    assert table.to_dict("records") == [
        {"Horizon": "1d", "Both sides": "+0.0093 [+0.0027, +0.0162]", "One side of each pair": "+0.0034 [-0.0036, +0.0105]"},
        {"Horizon": "7d", "Both sides": "n/a", "One side of each pair": "-0.0057 [-0.0175, +0.0061]"}]


# ---------- the page ----------

def test_page_shows_every_section_from_the_tables_without_a_database(bundle, monkeypatch, no_database):
    app = open_page(bundle, monkeypatch)

    assert not app.exception
    assert [h.value for h in app.subheader] == [
        "The two samples", "Calibration", "Why the Brier scores differ", "The 20–30% band, 7 days before close",
        "Full report"]
    assert "not a ranking of the exchanges" in app.markdown[0].value
    sample = pd.read_csv(bundle / "sample.csv").set_index("platform")
    shown = table_with_column(app, "").set_index("")
    assert shown.loc["Markets", "Kalshi"] == f"{sample.loc['kalshi', 'markets']:,}"
    assert len(app.get("plotly_chart")) == 1
    links = next(m.value for m in app.markdown if m.value.startswith("Full method"))
    assert "blob/main/docs/platform_comparison.md" in links and "blob/main/docs/thesis.pdf" in links


def test_every_selector_value_shows_that_cell_from_the_tables(bundle, monkeypatch, no_database):
    app = open_page(bundle, monkeypatch)
    calibration = pd.read_csv(bundle / "calibration.csv")
    split_groups = set(pd.read_csv(bundle / "brier_gap_decomposition.csv")["group"])
    for horizon in pc.HORIZONS_DAYS:
        for group in ["all", *pc.GROUPS]:
            choose(app, "horizon", horizon)
            choose(app, "group", group)
            assert not app.exception
            shown = table_with_column(app, "Measure").set_index("Measure")
            for r in calibration[(calibration.group == group) & (calibration.horizon_days == horizon)].itertuples():
                name = pc.PLATFORMS[r.platform]
                assert shown.loc["Markets", name] == f"{r.markets:,}"
                assert shown.loc["Brier [95%]", name] == f"{r.brier:.3f} [{r.brier_low:.3f}, {r.brier_high:.3f}]"
            has_split = any("from resolution" in t.value.columns for t in app.dataframe)
            assert has_split == (group in split_groups)
            if not has_split:
                assert any("split the Brier gap only for" in m.value for m in app.markdown)


def test_rows_the_tables_flag_as_too_small_are_labelled(bundle, monkeypatch, no_database):
    app = choose(open_page(bundle, monkeypatch), "group", "not_sports")
    shown = table_with_column(app, "Measure").set_index("Measure")
    assert shown.loc["Note", "Kalshi"] == "too small: 20 events" and shown.loc["Note", "Polymarket"] == ""
    assert any(m.value.startswith("**Too small to say anything:** Kalshi not sports at 1d (20 events)")
               for m in app.markdown)
    band = table_with_column(app, "Return on YES [95%]")
    flagged = pd.read_csv(bundle / "long_shot_band_7d.csv")["too_small"]
    assert flagged.any()  # the made-up band is thin, so some rows are flagged
    assert list(band["Note"].str.startswith("too small:")) == list(flagged)


def test_curves_for_all_markets_only_leave_the_group_to_the_numbers(copy_of_bundle, monkeypatch, no_database):
    curves = pd.read_csv(copy_of_bundle / "calibration_curves.csv")
    curves[curves["group"] == "all"].to_csv(copy_of_bundle / "calibration_curves.csv", index=False)
    app = choose(open_page(copy_of_bundle, monkeypatch), "group", "single_game")

    assert not app.exception
    assert any("calibration curves for all markets only" in c.value for c in app.caption)
    calibration = pd.read_csv(copy_of_bundle / "calibration.csv").set_index(["platform", "group", "horizon_days"])
    shown = table_with_column(app, "Measure").set_index("Measure")
    assert shown.loc["Markets", "Kalshi"] == f"{calibration.loc[('kalshi', 'single_game', 1), 'markets']:,}"


def test_missing_tables_leave_their_sections_out(copy_of_bundle, monkeypatch, no_database):
    for name in ["sample.csv", "calibration_curves.csv", "brier_gap_decomposition.csv", "long_shot_band_7d.csv",
                 "one_side_of_each_pair_gaps.csv"]:
        (copy_of_bundle / name).unlink()
    app = open_page(copy_of_bundle, monkeypatch)

    assert not app.exception
    assert [h.value for h in app.subheader] == ["Calibration", "Full report"]
    assert any(m.value == "No calibration curves in these tables." for m in app.markdown)
    assert not app.expander


def test_without_tables_the_page_says_so(tmp_path, monkeypatch, no_database):
    app = open_page(tmp_path / "empty", monkeypatch)
    assert not app.exception
    assert [i.value for i in app.info] == ["No platform comparison tables available."]
    assert not app.dataframe  # no numbers are invented
    assert any("thesis.pdf" in m.value for m in app.markdown)


def test_the_calibration_page_links_to_the_comparison_and_the_thesis():
    text = (PAGE.parents[1] / "dashboard.py").read_text()
    assert 'st.page_link("pages/platform_comparison.py"' in text
    assert "st.page_link(THESIS_URL" in text and 'blob/main/docs/thesis.pdf"' in text
