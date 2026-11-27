"""Tests for the thesis build: the Markdown-to-HTML steps and the forward-test figure's layout.

Pure functions on small inputs only; no browser and no image export.
"""
import pandas as pd
import pytest

from analysis.forward_test_figure import CATEGORIES, layout_rows, result_of
from report.build_thesis import captioned, contents, line_breaks, title_block, to_html


def test_a_figure_and_its_caption_become_one_figure():
    page = '<p><img alt="x" src="a.png" /></p>\n<p><em>Figure 1. A caption.</em></p>'
    assert captioned(page) == '<figure><img alt="x" src="a.png" /><figcaption>Figure 1. A caption.</figcaption></figure>'


def test_an_uncaptioned_table_is_not_swallowed_by_the_next_captioned_one():
    page = ("<table><tr><td>commands</td></tr></table>\n<p>Some text.</p>\n"
            "<table><tr><td>1</td></tr></table>\n<p><em>Table 11. Sources.</em></p>")
    result = captioned(page)
    assert result.startswith("<table><tr><td>commands</td></tr></table>\n<p>Some text.</p>")
    assert result.count('<figure class="table">') == 1
    assert '<figure class="table"><table><tr><td>1</td></tr></table><figcaption>Table 11. Sources.</figcaption></figure>' in result


def test_dates_and_price_ranges_never_break_but_tags_are_left_alone():
    page = '<h2 id="x-2026-10-22">On 2026-10-22, asks in [0.20, 0.30)</h2>'
    result = line_breaks(page)
    assert result.startswith('<h2 id="x-2026-10-22">')  # the attribute is untouched
    assert '<span class="nowrap">2026-10-22</span>' in result
    assert '<span class="nowrap">[0.20, 0.30)</span>' in result


def test_file_paths_in_code_can_wrap_after_slashes_and_underscores():
    assert line_breaks("<code>docs/a_b.md</code>") == "<code>docs/<wbr>a_<wbr>b.md</code>"


def test_the_title_block_needs_title_subtitle_author_and_abstract():
    page = ("<h1>Title</h1>\n<p><em>Subtitle</em></p>\n<p><strong>me</strong> · 2026</p>\n"
            "<p><strong>Abstract.</strong> Text.</p>\n<h2>1 Question</h2>")
    header, rest = title_block(page)
    assert '<p class="subtitle">Subtitle</p>' in header and '<p class="abstract"><strong>Abstract.</strong> Text.</p>' in header
    assert rest.strip() == "<h2>1 Question</h2>"
    with pytest.raises(SystemExit):
        title_block("<h1>Title</h1>\n<p>No subtitle or abstract</p>")


def test_contents_list_only_the_sections():
    tokens = [{"level": 2, "id": "1-question", "name": "1 Question",
               "children": [{"level": 3, "id": "11-sub", "name": "1.1 Sub", "children": []}]}]
    assert contents(tokens) == ('<nav class="contents"><h2>Contents</h2><ol>'
                                '<li><a href="#1-question">1 Question</a></li></ol></nav>')


def test_to_html_embeds_images(tmp_path):
    (tmp_path / "a.png").write_bytes(b"\x89PNG")
    text = ("# Title\n\n*Subtitle*\n\n**me** · 2026\n\n**Abstract.** Text.\n\n## 1 Question\n\n"
            "![alt](a.png)\n\n*Figure 1. Caption.*\n")
    page = to_html(text, tmp_path)
    assert 'src="data:image/png;base64,iVBORw=="' in page
    assert "<figcaption>Figure 1. Caption.</figcaption>" in page
    assert "<title>Title</title>" in page


def test_figure_rows_are_grouped_by_category_and_ordered_by_entry():
    positions = pd.DataFrame({
        "market_id": ["a", "b", "c", "d"],
        "category": ["Sports", "Elections", "Elections", "Crypto"],
        "recorded_at": pd.to_datetime(["2026-10-23", "2026-10-28", "2026-10-25", "2026-10-24"], utc=True),
        "status": ["settled", "settled", "open", "void"],
        "outcome": [1.0, 0.0, None, None],
    })
    rows = layout_rows(positions)
    assert rows["market_id"].tolist() == ["c", "b", "a", "d"]  # Elections first, earliest entry first
    assert rows["y"].tolist() == [3, 2, 1, 0]  # the first row is drawn at the top
    assert rows["result"].tolist() == ["open", "lost", "won", "void"]
    assert CATEGORIES[0] == "Elections"


def test_result_of_a_position():
    assert result_of({"status": "settled", "outcome": 1}) == "won"
    assert result_of({"status": "settled", "outcome": 0}) == "lost"
    assert result_of({"status": "open", "outcome": None}) == "open"
