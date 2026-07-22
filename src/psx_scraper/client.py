"""HTTP client for PSX-approved proof-of-concept collection."""
from __future__ import annotations

import httpx


class PSXClient:
    def __init__(
        self,
        base_url: str = "https://dps.psx.com.pk",
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            headers={
                "User-Agent": "PSX-Permissioned-PoC/0.1 (+authorized research prototype)",
                "Accept": "text/html,application/json",
                "X-Requested-With": "XMLHttpRequest",
            },
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def symbols(self) -> list[dict]:
        response = self._client.get("/symbols")
        response.raise_for_status()
        return response.json()

    def market_watch(self) -> str:
        response = self._client.get("/market-watch")
        response.raise_for_status()
        return response.text

    def historical(self, trade_date: str) -> str:
        response = self._client.post("/historical", data={"date": trade_date})
        response.raise_for_status()
        return response.text
