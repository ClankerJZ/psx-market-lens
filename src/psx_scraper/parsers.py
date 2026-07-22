"""HTML parsers for permissioned PSX Data Portal responses."""
from __future__ import annotations

from bs4 import BeautifulSoup


def _value(cell):
    if cell is None:
        return None
    return (cell.get("data-value") or cell.get("data-search") or cell.get_text(" ", strip=True)).strip()


def _number(value):
    if value is None:
        return None
    cleaned = value.replace(",", "").replace("%", "").strip()
    if cleaned in {"", "-", "--", "N/A"}:
        return None
    return float(cleaned)


def _integer(value):
    number = _number(value)
    return None if number is None else int(number)


def _rows_by_header(html):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        return []
    headers = [th.get("data-name") or th.get_text(" ", strip=True).lower() for th in table.select("thead th")]
    rows = []
    for tr in table.select("tbody tr"):
        cells = tr.find_all("td", recursive=False)
        if not cells:
            continue
        values = {_header: _value(cell) for _header, cell in zip(headers, cells)}
        rows.append((tr, values))
    return rows


def parse_market_watch_html(html: str) -> list[dict]:
    output = []
    for _, row in _rows_by_header(html):
        output.append({
            "symbol": row.get("symbol"),
            "sector": row.get("sector"),
            "listed_in": row.get("listed"),
            "ldcp": _number(row.get("ldcp")),
            "open": _number(row.get("open")),
            "high": _number(row.get("high")),
            "low": _number(row.get("low")),
            "current": _number(row.get("close")),
            "change": _number(row.get("change")),
            "change_pct": _number(row.get("percentChange")),
            "volume": _integer(row.get("volume")),
        })
    return output


def parse_historical_html(html: str, trade_date: str) -> list[dict]:
    output = []
    for tr, row in _rows_by_header(html):
        output.append({
            "trade_date": trade_date,
            "security_type": tr.get("data-type") or "unknown",
            "symbol": row.get("symbol"),
            "ldcp": _number(row.get("ldcp")),
            "open": _number(row.get("open")),
            "high": _number(row.get("high")),
            "low": _number(row.get("low")),
            "close": _number(row.get("close")),
            "change": _number(row.get("change")),
            "change_pct": _number(row.get("percentChange")),
            "volume": _integer(row.get("volume")),
        })
    return output
