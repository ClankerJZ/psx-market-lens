from psx_scraper.parsers import parse_historical_html, parse_market_watch_html


MARKET_HTML = """
<table><thead><tr>
<th data-name="symbol">SYMBOL</th><th data-name="sector">SECTOR</th>
<th data-name="listed">LISTED IN</th><th data-name="ldcp">LDCP</th>
<th data-name="open">OPEN</th><th data-name="high">HIGH</th>
<th data-name="low">LOW</th><th data-name="close">CURRENT</th>
<th data-name="change">CHANGE</th><th data-name="percentChange">CHANGE (%)</th>
<th data-name="volume">VOLUME</th></tr></thead><tbody>
<tr><td data-value="ABC"><a>ABC</a></td><td data-value="0801">0801</td>
<td data-value="KSE100,ALLSHR">KSE100,ALLSHR</td><td data-value="10.5">10.50</td>
<td data-value="10.6">10.60</td><td data-value="11">11.00</td>
<td data-value="10.2">10.20</td><td data-value="10.9">10.90</td>
<td data-value="0.4">0.40</td><td data-value="3.81">3.81%</td>
<td data-value="123456">123,456</td></tr>
</tbody></table>
"""

HISTORICAL_HTML = """
<table id="historicalTable"><thead><tr>
<th data-name="symbol">SYMBOL</th><th data-name="ldcp">LDCP</th>
<th data-name="open">OPEN</th><th data-name="high">HIGH</th>
<th data-name="low">LOW</th><th data-name="close">CLOSE</th>
<th data-name="change">CHANGE</th><th data-name="percentChange">CHANGE (%)</th>
<th data-name="volume">VOLUME</th></tr></thead><tbody>
<tr data-type="equity"><td data-value="ABC"><strong>ABC</strong></td>
<td data-value="10.5">10.50</td><td data-value="10.6">10.60</td>
<td data-value="11">11.00</td><td data-value="10.2">10.20</td>
<td data-value="10.9">10.90</td><td data-value="0.4">0.40</td>
<td data-value="3.81">3.81%</td><td data-value="123456">123,456</td></tr>
</tbody></table>
"""


def test_market_watch_parser_uses_data_values():
    rows = parse_market_watch_html(MARKET_HTML)
    assert rows == [{
        "symbol": "ABC", "sector": "0801", "listed_in": "KSE100,ALLSHR",
        "ldcp": 10.5, "open": 10.6, "high": 11.0, "low": 10.2,
        "current": 10.9, "change": 0.4, "change_pct": 3.81,
        "volume": 123456,
    }]


def test_historical_parser_adds_trade_date_and_security_type():
    rows = parse_historical_html(HISTORICAL_HTML, "2026-07-21")
    assert rows == [{
        "trade_date": "2026-07-21", "security_type": "equity", "symbol": "ABC",
        "ldcp": 10.5, "open": 10.6, "high": 11.0, "low": 10.2,
        "close": 10.9, "change": 0.4, "change_pct": 3.81,
        "volume": 123456,
    }]


def test_parsers_ignore_empty_tables():
    assert parse_market_watch_html("<table><tbody></tbody></table>") == []
    assert parse_historical_html("<p>No data</p>", "2026-07-20") == []
