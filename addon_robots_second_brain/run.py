#!/usr/bin/env python3
"""RobotsSecondBrain Addon HTTP entrypoint (F42)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from aiohttp import web

# Allow running from repo checkout without installing the package.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from rsb_core.addon_api import AddonApp, AddonConfig, CommandError  # noqa: E402

_LOGGER = logging.getLogger("rsb_addon")


def _load_options() -> dict:
    for candidate in (
        Path("/data/options.json"),
        Path(os.environ.get("RSB_OPTIONS", "")) if os.environ.get("RSB_OPTIONS") else None,
        Path(__file__).with_name("options.json"),
    ):
        if candidate and candidate.is_file():
            return json.loads(candidate.read_text(encoding="utf-8"))
    return {
        "match_backend": os.environ.get("RSB_MATCH_BACKEND", "remote"),
        "match_url": os.environ.get("RSB_MATCH_URL", ""),
        "match_mode": os.environ.get("RSB_MATCH_MODE", "particle"),
        "bridge_token": os.environ.get("RSB_BRIDGE_TOKEN", ""),
        "auth_token": os.environ.get("RSB_AUTH_TOKEN", ""),
        "bind_host": os.environ.get("RSB_BIND_HOST", "127.0.0.1"),
        "log_level": os.environ.get("RSB_LOG_LEVEL", "info"),
    }


def build_app() -> tuple[web.Application, AddonApp]:
    opts = _load_options()
    logging.basicConfig(
        level=getattr(logging, str(opts.get("log_level", "info")).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    storage = os.environ.get("RSB_STORAGE", "/data/rsb")
    Path(storage).mkdir(parents=True, exist_ok=True)
    bridge = str(opts.get("bridge_token") or "").strip()
    auth = str(opts.get("auth_token") or "").strip()
    match_url = str(opts.get("match_url") or "").strip() or None
    cfg = AddonConfig(
        match_backend=opts.get("match_backend") or "remote",
        match_url=match_url,
        match_mode=opts.get("match_mode") or "particle",
        bridge_token=bridge,
        auth_token=auth or None,
        storage_dir=storage,
        bind_host=str(opts.get("bind_host") or "127.0.0.1"),
    )
    if not cfg.bridge_token:
        raise SystemExit("bridge_token is required (set addon option or RSB_BRIDGE_TOKEN)")
    brain = AddonApp(config=cfg)

    async def health(_request: web.Request) -> web.Response:
        return web.json_response(brain.ready())

    async def state(_request: web.Request) -> web.Response:
        return web.json_response(brain.get_state())

    async def editor(_request: web.Request) -> web.Response:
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

    # Valetudo maps + compute bodies easily exceed aiohttp's 1 MiB default.
    app = web.Application(client_max_size=32 * 1024 * 1024)
    app.router.add_get("/health", health)
    app.router.add_get("/ready", health)
    app.router.add_get("/v1/state", state)
    app.router.add_get("/v1/editor", editor)
    app.router.add_post("/v1/ingest/live", ingest_live)
    app.router.add_post("/v1/commands/{name}", command)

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

    app.router.add_post("/v1/compute/{op}", compute)
    app["brain"] = brain
    return app, brain


def main() -> None:
    app, brain = build_app()
    host = brain.config.bind_host
    port = int(os.environ.get("RSB_PORT", "8099"))
    _LOGGER.info(
        "RSB Addon listening on %s:%s (match_backend=%s)",
        host,
        port,
        brain.config.match_backend,
    )
    web.run_app(app, host=host, port=port, print=None)


if __name__ == "__main__":
    main()
