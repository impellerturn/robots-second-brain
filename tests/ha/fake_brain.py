"""In-process brain client for HA tests. The harness blocks real sockets."""

from __future__ import annotations

import asyncio
from typing import Any

from rsb_core.addon_api import AddonApp, AddonConfig, CommandError

try:
    from custom_components.robots_second_brain.addon_client import AddonClientError
except ImportError:  # pragma: no cover - unit collection without the HA package path
    from robots_second_brain.addon_client import AddonClientError


class FakeAddonClient:
    """Same calls as AddonClient, answered by the brain code in this process."""

    def __init__(
        self,
        session: Any,
        base_url: str,
        *,
        auth_token: str | None = None,
        timeout_seconds: float = 30.0,
        verify_ssl: bool = True,
    ) -> None:
        del session, base_url, timeout_seconds, verify_ssl
        token = (auth_token or "test-access-token").strip() or "test-access-token"
        self._token = token
        self._brain = AddonApp(
            config=AddonConfig(
                match_backend="embedded",
                auth_token=token,
                bridge_token="test-bridge-token",
            )
        )

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            return self._brain.handle(
                method,
                path,
                body=body,
                headers=self._headers(),
            )
        except CommandError as exc:
            raise AddonClientError(str(exc), status=exc.status) from exc

    async def health(self) -> dict[str, Any]:
        return self._brain.ready()

    async def get_state(self) -> dict[str, Any]:
        return self._call("GET", "/v1/state")

    async def get_editor(self) -> dict[str, Any]:
        return self._call("GET", "/v1/editor")

    async def command(self, name: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._call, "POST", f"/v1/commands/{name}", body or {}
        )

    async def ingest_live(self, body: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "POST", "/v1/ingest/live", body)

    async def compute(self, op: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._call, "POST", f"/v1/compute/{op}", body or {}
        )
