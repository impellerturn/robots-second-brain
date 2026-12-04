"""Lightweight aiohttp session doubles (compatible with aiohttp 3.14 / Py3.14)."""

from __future__ import annotations

from typing import Any


class FakeResponse:
    def __init__(
        self,
        *,
        status: int = 200,
        payload: dict[str, Any] | None = None,
        body: str = "",
        content_type: str = "application/json",
        json_error: Exception | None = None,
    ) -> None:
        self.status = status
        self._payload = payload
        self._body = body
        self.content_type = content_type
        self.content_length = len(body) if body else (1 if payload is not None else 0)
        self._json_error = json_error

    async def text(self) -> str:
        return self._body

    async def json(self, content_type: str | None = None) -> Any:
        if self._json_error is not None:
            raise self._json_error
        return self._payload if self._payload is not None else {}

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeSession:
    """Drop-in for aiohttp.ClientSession.request used by ValetudoApi.

    ``add`` stores a sticky response (last entry reused). ``add_once`` /
    ``add_sequence`` consume entries for retry tests (F38).
    """

    def __init__(self) -> None:
        # key → list of (response|None, exception|None, sticky: bool)
        self.routes: dict[tuple[str, str], list[tuple[Any, Any, bool]]] = {}
        self.call_count: dict[tuple[str, str], int] = {}

    def add(
        self,
        method: str,
        url: str,
        *,
        response: FakeResponse | None = None,
        exception: BaseException | None = None,
    ) -> None:
        """Sticky route: every call returns the same response/exception."""
        key = (method.upper(), url)
        self.routes[key] = [(response, exception, True)]

    def add_once(
        self,
        method: str,
        url: str,
        *,
        response: FakeResponse | None = None,
        exception: BaseException | None = None,
    ) -> None:
        """One-shot entry (popped after use). Append to existing queue."""
        key = (method.upper(), url)
        self.routes.setdefault(key, []).append((response, exception, False))

    def add_sequence(
        self,
        method: str,
        url: str,
        steps: list[tuple[FakeResponse | None, BaseException | None]],
    ) -> None:
        """Replace route with a finite sequence of one-shots."""
        key = (method.upper(), url)
        self.routes[key] = [(resp, exc, False) for resp, exc in steps]

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        key = (method.upper(), url)
        self.call_count[key] = self.call_count.get(key, 0) + 1
        if key not in self.routes or not self.routes[key]:
            raise AssertionError(f"unexpected request {method} {url}")
        queue = self.routes[key]
        response, exception, sticky = queue[0]
        if not sticky:
            queue.pop(0)
        if exception is not None:
            raise exception
        assert response is not None
        return response
