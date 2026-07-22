import sqlite3

from psx_scraper.service import collect_historical, collect_snapshot


class FakeClient:
    def historical(self, trade_date):
        return """<table><thead><tr><th data-name='symbol'>SYMBOL</th><th data-name='close'>CLOSE</th></tr></thead><tbody><tr data-type='equity'><td data-value='ABC'>ABC</td><td data-value='10.5'>10.5</td></tr></tbody></table>"""

    def market_watch(self):
        return """<table><thead><tr><th data-name='symbol'>SYMBOL</th><th data-name='close'>CURRENT</th></tr></thead><tbody><tr><td data-value='ABC'>ABC</td><td data-value='10.6'>10.6</td></tr></tbody></table>"""


def test_collection_services_store_parsed_rows(tmp_path):
    db = tmp_path / "psx.db"
    assert collect_historical(FakeClient(), db, "2026-07-21") == 1
    assert collect_snapshot(FakeClient(), db, "2026-07-22T06:00:00Z") == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute("select symbol, close from daily_bars").fetchone() == ("ABC", 10.5)
        assert conn.execute("select symbol, current from market_snapshots").fetchone() == ("ABC", 10.6)
