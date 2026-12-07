"""Permitted HTML table extraction and safe DOM parsing utilities."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

import pandas as pd


class _HTMLTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_cell = False
        self.tables: list[list[list[str]]] = []
        self._cur_table: list[list[str]] = []
        self._cur_row: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._cur_table = []
        elif tag == "tr":
            self._cur_row = []
        elif tag in ("td", "th"):
            self.in_cell = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self.in_cell:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self.in_cell:
            self._cur_row.append(" ".join("".join(self._buf).split()))
            self.in_cell = False
        elif tag == "tr" and self._cur_row:
            self._cur_table.append(self._cur_row)
        elif tag == "table" and self._cur_table:
            self.tables.append(self._cur_table)


def extract_html_tables(html_source: str | Path) -> list[pd.DataFrame]:
    text = Path(html_source).read_text(encoding="utf-8") if isinstance(html_source, Path) else html_source
    parser = _HTMLTableParser()
    parser.feed(text)
    frames: list[pd.DataFrame] = []
    for table in parser.tables:
        if len(table) >= 2:
            frames.append(pd.DataFrame(table[1:], columns=table[0]))
    return frames
