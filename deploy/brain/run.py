#!/usr/bin/env python3
"""RobotsSecondBrain container entrypoint — TLS + mandatory tokens, stateless brain."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import sys
from pathlib import Path

from aiohttp import web

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from rsb_core.addon_api import AddonApp, AddonConfig, CommandError  # noqa: E402

_LOGGER = logging.getLogger("rsb_brain")

_MIN_TOKEN_LEN = 16


def _load_options() -> dict:
    for candidate in (
        Path(os.environ.get("RSB_OPTIONS", "")) if os.environ.get("RSB_OPTIONS") else None,
        Path("/data/options.json"),
    ):
        if candidate and candidate.is_file():
            return json.loads(candidate.read_text(encoding="utf-8"))
    return {
        "match_backend": os.environ.get("RSB_MATCH_BACKEND", "embedded"),
        "match_url": os.environ.get("RSB_MATCH_URL", ""),
        "match_mode": os.environ.get("RSB_MATCH_MODE", "particle"),
        "bridge_token": os.environ.get("RSB_BRIDGE_TOKEN", ""),
        "auth_token": os.environ.get("RSB_AUTH_TOKEN", ""),
        "bind_host": os.environ.get("RSB_BIND_HOST", "0.0.0.0"),
        "log_level": os.environ.get("RSB_LOG_LEVEL", "info"),
    }


def _require_strong_token(name: str, value: str) -> str:
    token = (value or "").strip()
    if len(token) < _MIN_TOKEN_LEN:
        raise SystemExit(
            f"{name} must be set and at least {_MIN_TOKEN_LEN} characters "
            "(generate a random secret; do not use empty or short defaults)"
        )
    return token


def _ssl_context() -> ssl.SSLContext | None:
    cert = os.environ.get("RSB_TLS_CERT", "").strip()
    key = os.environ.get("RSB_TLS_KEY", "").strip()
    if not cert and not key:
        allow_plain = os.environ.get("RSB_ALLOW_INSECURE_HTTP", "").strip() in {
            "1",
            "true",
            "yes",
        }
        if allow_plain:
            _LOGGER.warning(
                "TLS disabled via RSB_ALLOW_INSECURE_HTTP — loopback/dev only"
            )
            return None
        raise SystemExit(
            "TLS required: set RSB_TLS_CERT and RSB_TLS_KEY, "
            "or RSB_ALLOW_INSECURE_HTTP=1 for local smoke only"
        )
    if not cert or not key:
        raise SystemExit("Both RSB_TLS_CERT and RSB_TLS_KEY are required for TLS")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=cert, keyfile=key)
    return ctx


def build_app() -> tuple[web.Application, AddonApp]:
    opts = _load_options()
    logging.basicConfig(
        level=getattr(logging, str(opts.get("log_level", "info")).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    bridge = _require_strong_token("RSB_BRIDGE_TOKEN", str(opts.get("bridge_token") or ""))
    auth = _require_strong_token("RSB_AUTH_TOKEN", str(opts.get("auth_token") or ""))
    match_url = str(opts.get("match_url") or "").strip() or None
    cfg = AddonConfig(
        match_backend=str(opts.get("match_backend") or "embedded"),
        match_url=match_url,
        match_mode=str(opts.get("match_mode") or "particle"),  # type: ignore[arg-type]
        bridge_token=bridge,
        auth_token=auth,
        bind_host=str(opts.get("bind_host") or "0.0.0.0"),
    )
    brain = AddonApp(config=cfg)

    async def health(_request: web.Request) -> web.Response:
        return web.json_response(brain.ready())

    async def state(request: web.Request) -> web.Response:
        headers = {"Authorization": request.headers.get("Authorization", "")}
        try:
            brain._auth(headers)
        except CommandError as exc:
            return web.json_response({"error": str(exc)}, status=exc.status)
        return web.json_response(brain.get_state())

    async def editor(request: web.Request) -> web.Response:
        headers = {"Authorization": request.headers.get("Authorization", "")}
        try:
            brain._auth(headers)
        except CommandError as exc:
            return web.json_response({"error": str(exc)}, status=exc.status)
        return web.json_response(brain.get_editor())

    async def ingest_live(request: web.Request) -> web.Response:
        try:
            body = await request.json() if request.can_read_body else {}
        except json.JSONDecodeError as exc:
            raise web.HTTPBadRequest(text="invalid json") from exc
        headers = {"Authorization": request.headers.get("Authorization", "")}
        try:
            result = brain.handle(
                "POST",
                "/v1/ingest/live",
                body=body if isinstance(body, dict) else {},
                headers=headers,
            )
        except CommandError as exc:
            return web.json_response({"error": str(exc)}, status=exc.status)
        return web.json_response(result)

    async def command(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        try:
            body = await request.json() if request.can_read_body else {}
        except json.JSONDecodeError as exc:
            raise web.HTTPBadRequest(text="invalid json") from exc
        headers = {"Authorization": request.headers.get("Authorization", "")}
        try:
            result = brain.handle(
                "POST",
                f"/v1/commands/{name}",
                body=body if isinstance(body, dict) else {},
                headers=headers,
            )
        except CommandError as exc:
            return web.json_response({"error": str(exc)}, status=exc.status)
        return web.json_response(result)

    async def compute(request: web.Request) -> web.Response:
        op = request.match_info["op"]
        try:
            body = await request.json() if request.can_read_body else {}
        except json.JSONDecodeError as exc:
            raise web.HTTPBadRequest(text="invalid json") from exc
        headers = {"Authorization": request.headers.get("Authorization", "")}
        try:
            result = await asyncio.to_thread(
                brain.handle,
                "POST",
                f"/v1/compute/{op}",
                body=body if isinstance(body, dict) else {},
                headers=headers,
            )
        except CommandError as exc:
            return web.json_response({"error": str(exc)}, status=exc.status)
        return web.json_response(result)

    app = web.Application(client_max_size=32 * 1024 * 1024)
    app.router.add_get("/health", health)
    app.router.add_get("/ready", health)
    app.router.add_get("/v1/state", state)
    app.router.add_get("/v1/editor", editor)
    app.router.add_post("/v1/ingest/live", ingest_live)
    app.router.add_post("/v1/commands/{name}", command)
    app.router.add_post("/v1/compute/{op}", compute)
    app["brain"] = brain
    return app, brain


def main() -> None:
    app, brain = build_app()
    host = brain.config.bind_host
    port = int(os.environ.get("RSB_PORT", "8443"))
    ssl_ctx = _ssl_context()
    _LOGGER.info(
        "RSB brain listening on %s:%s tls=%s match_backend=%s stateless=1",
        host,
        port,
        ssl_ctx is not None,
        brain.config.match_backend,
    )
    web.run_app(app, host=host, port=port, ssl_context=ssl_ctx, print=None)


if __name__ == "__main__":
    main()
