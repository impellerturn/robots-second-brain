"""HTTP client from the thin HA integration to the RSB Addon (F43)."""

from __future__ import annotations

import logging
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

_LOGGER = logging.getLogger(__name__)


class AddonClientError(Exception):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class AddonClient:
    """Calls Addon Command/State/Editor API. No Valetudo here."""

    def __init__(
        self,
        session: ClientSession,
        base_url: str,
        *,
        auth_token: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._session = session
        self._base = base_url.rstrip("/")
        self._token = auth_token
        self._timeout = ClientTimeout(total=timeout_seconds)

    def _headers(self) -> dict[str, str]:
        if not self._token:
            return {}
        return {"Authorization": f"Bearer {self._token}"}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base}{path}"
        try:
            async with self._session.request(
                method,
                url,
                json=json_body,
                headers=self._headers(),
                timeout=self._timeout,
            ) as resp:
                data: Any
                try:
                    data = await resp.json(content_type=None)
                except Exception:  # noqa: BLE001
                    data = {"raw": await resp.text()}
                if resp.status >= 400:
                    raise AddonClientError(
                        f"addon {method} {path} -> {resp.status}: {data}",
                        status=resp.status,
                    )
                if not isinstance(data, dict):
                    return {"data": data}
                return data
        except ClientError as exc:
            raise AddonClientError(f"addon unreachable: {exc}") from exc

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def get_state(self) -> dict[str, Any]:
        return await self._request("GET", "/v1/state")

    async def get_editor(self) -> dict[str, Any]:
        return await self._request("GET", "/v1/editor")

    async def command(self, name: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/v1/commands/{name}",
            json_body=body or {},
        )

    async def ingest_live(self, body: dict[str, Any]) -> dict[str, Any]:
        """Push live map fingerprint/stats; Addon decides rematch (F44)."""
        return await self._request("POST", "/v1/ingest/live", json_body=body)

    async def compute(self, op: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Ask the addon process to run planning math (route, zones, match, …)."""
        return await self._request("POST", f"/v1/compute/{op}", json_body=body or {})
