"""Build docs/thesis.pdf from docs/thesis.md.

Turns the Markdown into one self-contained HTML page with print styles (A4, serif text, numbered pages,
figures and tables that are never split across pages) and prints that page to PDF with a headless Chrome
or Chromium. The thesis text quotes the forward-test bundle as of one date, so Figure 3 is redrawn from the
bundle only on request: after the weekly bundle update, redraw it together with updating the text.

    python src/report/build_thesis.py                   # writes docs/thesis.pdf
    python src/report/build_thesis.py --redraw-figure   # first redraws docs/forward_test_positions.png
    python src/report/build_thesis.py --html out.html   # also keeps the HTML, to check the layout in a browser

The browser is found the way kaleido finds it for the charts (set BROWSER_PATH to choose another).
"""
import argparse
import base64
import html
import mimetypes
import re
import subprocess
import tempfile
from pathlib import Path

import markdown
from choreographer.browsers.chromium import Chromium

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE = PROJECT_ROOT / "docs" / "thesis.md"
OUTPUT = PROJECT_ROOT / "docs" / "thesis.pdf"

CSS = """
@page {
  size: A4;
  margin: 22mm 21mm 20mm 21mm;
  @bottom-center { content: counter(page) " / " counter(pages); font: 9pt Charter, Georgia, serif; color: #555; }
}
@page :first { @bottom-center { content: none; } }
html { font-size: 10.5pt; }
body { font-family: Charter, "Bitstream Charter", Georgia, "Times New Roman", serif; line-height: 1.42;
       color: #111; background: #fff; margin: 0; hyphens: auto; text-align: justify;
       font-variant-numeric: lining-nums; }
p { margin: 0 0 0.6em; orphans: 3; widows: 3; }
header { text-align: center; margin-bottom: 1.4em; }
header h1 { font-size: 20pt; line-height: 1.2; margin: 0 0 0.3em; }
header .subtitle { font-size: 12.5pt; font-style: italic; margin: 0 0 0.9em; }
header .author { font-size: 10.5pt; margin: 0 0 1.4em; }
header .abstract { text-align: justify; font-size: 9.8pt; margin: 0 6mm; }
nav.contents { margin: 0 6mm 1.6em; font-size: 9.8pt; }
nav.contents h2 { font-size: 11pt; margin: 0 0 0.3em; border: 0; }
nav.contents ol { list-style: none; margin: 0; padding: 0; columns: 2; column-gap: 8mm; }
nav.contents li { margin: 0 0 0.15em; }
nav.contents a { color: inherit; text-decoration: none; }
h2, h3 { font-weight: bold; line-height: 1.25; text-align: left; break-after: avoid; break-inside: avoid; }
h2 { font-size: 14pt; margin: 1.3em 0 0.5em; }
h3 { font-size: 11.5pt; margin: 1.1em 0 0.4em; }
h2#appendix-a-reproducibility { break-before: page; }
code { font-family: Menlo, "DejaVu Sans Mono", monospace; font-size: 0.84em; overflow-wrap: anywhere;
       hyphens: manual; }
figure { margin: 1em 0 1.1em; break-inside: avoid; }
figure img { width: 100%; display: block; }
figcaption { font-size: 8.8pt; line-height: 1.35; color: #333; margin-top: 0.45em; text-align: left; }
figure.table figcaption { margin-top: 0.4em; }
table { width: 100%; border-collapse: collapse; font-size: 8.4pt; line-height: 1.3; margin: 0.9em 0 1.1em;
        font-variant-numeric: tabular-nums lining-nums; hyphens: manual; text-align: left; }
figure.table table { margin: 0; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th, td { padding: 2.2pt 4pt; vertical-align: top; }
th { font-weight: bold; border-bottom: 0.8pt solid #111; }
table { border-top: 1.1pt solid #111; border-bottom: 1.1pt solid #111; }
tbody tr + tr td { border-top: 0.3pt solid #ccc; }
td[style*="right"] { white-space: nowrap; }  /* numbers stay on one line; headers may wrap */
strong { font-weight: bold; }
.nowrap { white-space: nowrap; }
"""

TOC_LEVEL = 2  # list the numbered sections and appendices, not their subsections


def find_browser():
    """Path of a Chrome or Chromium browser, or a clear error if there is none."""
    path = Chromium.find_browser(skip_local=False)
    if not path:
        raise SystemExit("No Chrome or Chromium found: install one, or set BROWSER_PATH to its executable.")
    return path


def inline_images(page, folder):
    """Replace every <img src="file"> that points into folder with an embedded data: URI."""
    def embed(match):
        path = folder / html.unescape(match.group(1))
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f'src="data:{mime};base64,{data}"'
    return re.sub(r'src="(?!data:|https?:)([^"]+)"', embed, page)


def in_text(page, change):
    """Apply change() to the text between tags only, never to a tag or its attributes."""
    return "".join(part if part.startswith("<") else change(part) for part in re.split(r"(<[^>]+>)", page))


def line_breaks(page):
    """Better places to break lines: never inside a date (2026-10-22) or a price range ([0.20, 0.30)), and
    after / and _ in code, so long file paths wrap instead of stretching the justified line before them."""
    unbroken = r"(?<![\w-])\d{4}-\d{2}-\d{2}(?![\w-])|\[\d\.\d+, \d\.\d+[)\]]"  # dates, and ranges like [0.20, 0.30)
    page = in_text(page, lambda text: re.sub(unbroken, lambda m: f'<span class="nowrap">{m.group(0)}</span>', text))
    return re.sub(r"<code>(.*?)</code>", lambda m: "<code>" + re.sub(r"([/_])", r"\1<wbr>", m.group(1)) + "</code>",
                  page, flags=re.S)


def captioned(page):
    """Keep each figure and table together with the italic caption paragraph that follows it."""
    page = re.sub(r"<p>(<img [^>]*>)</p>\s*<p><em>(Figure .*?)</em></p>",
                  r"<figure>\1<figcaption>\2</figcaption></figure>", page, flags=re.S)
    return re.sub(r"(<table>(?:(?!</table>).)*</table>)\s*<p><em>(Table .*?)</em></p>",
                  r'<figure class="table">\1<figcaption>\2</figcaption></figure>', page, flags=re.S)


def title_block(page):
    """The title, subtitle, author line and abstract (the first four blocks) as one centred header."""
    match = re.match(r"\s*(<h1[^>]*>.*?</h1>)\s*<p><em>(.*?)</em></p>\s*<p>(.*?)</p>\s*<p>(<strong>Abstract\.</strong>.*?)</p>",
                     page, flags=re.S)
    if not match:
        raise SystemExit("docs/thesis.md must start with the title, an italic subtitle, the author line and the abstract.")
    title, subtitle, author, abstract = match.groups()
    header = (f'<header>{title}<p class="subtitle">{subtitle}</p><p class="author">{author}</p>'
              f'<p class="abstract">{abstract}</p></header>')
    return header, page[match.end():]


def contents(toc_tokens):
    """A list of the sections, linked to their headings."""
    def entries(tokens):
        for token in tokens:
            if token["level"] == TOC_LEVEL:
                yield f'<li><a href="#{token["id"]}">{token["name"]}</a></li>'
            yield from entries(token["children"])
    return f'<nav class="contents"><h2>Contents</h2><ol>{"".join(entries(toc_tokens))}</ol></nav>'


def to_html(text, folder):
    """The whole thesis as one self-contained HTML page."""
    converter = markdown.Markdown(extensions=["tables", "toc", "sane_lists"], output_format="html")
    body = converter.convert(text)
    header, rest = title_block(body)
    body = inline_images(line_breaks(header + contents(converter.toc_tokens) + captioned(rest)), folder)
    title = re.sub(r"<[^>]+>", "", re.search(r"<h1[^>]*>(.*?)</h1>", header, flags=re.S).group(1))
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f"<style>{CSS}</style></head><body>{body}</body></html>\n")


def print_to_pdf(page_file, pdf_file, browser):
    """Print an HTML file to PDF with headless Chrome, in a throwaway browser profile."""
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [browser, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", f"--user-data-dir={profile}", "--no-pdf-header-footer",
             "--run-all-compositor-stages-before-draw", f"--print-to-pdf={pdf_file}", page_file.as_uri()],
            check=True, capture_output=True, timeout=180,
        )
    if not pdf_file.exists() or pdf_file.stat().st_size == 0:
        raise SystemExit(f"The browser did not write {pdf_file}")


def page_count(pdf_file):
    """Number of pages, read from the PDF's page objects (Chrome writes them uncompressed)."""
    return len(re.findall(rb"/Type\s*/Page(?![a-z])", pdf_file.read_bytes()))


def build(source=SOURCE, output=OUTPUT, keep_html=None, redraw_figure=False):
    if redraw_figure:
        from analysis.forward_test_figure import main as draw_forward_test_figure
        draw_forward_test_figure()
    page = to_html(source.read_text(encoding="utf-8"), source.parent)
    with tempfile.TemporaryDirectory() as folder:
        page_file = Path(folder) / "thesis.html"
        page_file.write_text(page, encoding="utf-8")
        if keep_html:
            Path(keep_html).write_text(page, encoding="utf-8")
        print_to_pdf(page_file, output, find_browser())
    print(f"Wrote {output.relative_to(PROJECT_ROOT)} ({page_count(output)} pages)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--html", help="also save the HTML page to this file")
    parser.add_argument("--redraw-figure", action="store_true",
                        help="redraw docs/forward_test_positions.png from the committed forward-test bundle first")
    args = parser.parse_args()
    build(keep_html=args.html, redraw_figure=args.redraw_figure)
