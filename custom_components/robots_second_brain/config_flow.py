"""UI config flow for RobotsSecondBrain — install wizard."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .addon_client import AddonClient, AddonClientError
from .const import (
    CONF_ADDON_TOKEN,
    CONF_ADDON_URL,
    CONF_BRAIN_VERIFY_SSL,
    CONF_BRIDGE_TOKEN,
    CONF_ENABLE_EARLY_MATCH,
    CONF_GPU_MATCH_MODE,
    CONF_GPU_MATCH_URL,
    CONF_MIN_CONFIDENCE_EARLY,
    CONF_MIN_CONFIDENCE_POST,
    CONF_VALETUDO_HOST,
    CONF_VALETUDO_PASSWORD,
    CONF_VALETUDO_USERNAME,
    CONF_VACUUM_ENTITY,
    DEFAULT_ADDON_URL,
    DEFAULT_BRAIN_VERIFY_SSL,
    DEFAULT_ENABLE_EARLY_MATCH,
    DEFAULT_GPU_MATCH_MODE,
    DEFAULT_GPU_MATCH_URL,
    DEFAULT_MIN_CONFIDENCE_EARLY,
    DEFAULT_MIN_CONFIDENCE_POST,
    DEFAULT_NAME,
    DEFAULT_USERNAME,
    DOMAIN,
)
from .valetudo_api import ValetudoApi, ValetudoApiError

_DOCS_DEPLOY = (
    "https://github.com/impellerturn/robots-second-brain/blob/main/docs/deployment.md"
)
_DOCS_COMPOSE = (
    "https://github.com/impellerturn/robots-second-brain/blob/main/deploy/docker-compose.yml"
)


async def _validate_valetudo(
    hass: HomeAssistant,
    host: str,
    username: str,
    password: str,
) -> dict[str, str]:
    api = ValetudoApi(async_get_clientsession(hass), host, username, password)
    try:
        data = await api.get_map()
    except ValetudoApiError as err:
        return {"base": "cannot_connect", "details": str(err)}
    if not isinstance(data, dict) or "layers" not in data:
        return {"base": "invalid_map"}
    return {}


def _brain_url_ok(url: str) -> str | None:
    """Return error key or None if OK."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return "invalid_brain_url"
    host = (parsed.hostname or "").lower()
    loopback = host in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme == "http" and not loopback:
        return "http_not_loopback"
    return None


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Multi-step install: intro → brain → valetudo."""

    VERSION = 2

    def __init__(self) -> None:
        self._brain: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self.async_step_intro(user_input)

    async def async_step_intro(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return await self.async_step_brain()
        return self.async_show_form(
            step_id="intro",
            data_schema=vol.Schema({}),
            description_placeholders={
                "docs_deploy": _DOCS_DEPLOY,
                "docs_compose": _DOCS_COMPOSE,
            },
        )

    async def async_step_brain(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = str(user_input[CONF_ADDON_URL]).strip().rstrip("/")
            token = str(user_input.get(CONF_ADDON_TOKEN) or "").strip()
            bridge = str(user_input.get(CONF_BRIDGE_TOKEN) or "").strip()
            verify = bool(user_input.get(CONF_BRAIN_VERIFY_SSL, DEFAULT_BRAIN_VERIFY_SSL))
            url_err = _brain_url_ok(url)
            if url_err:
                errors["base"] = url_err
            elif len(token) < 16 or len(bridge) < 16:
                errors["base"] = "weak_token"
            else:
                client = AddonClient(
                    async_get_clientsession(self.hass),
                    url,
                    auth_token=token,
                    verify_ssl=verify,
                    timeout_seconds=30.0,
                )
                try:
                    ready = await client.health()
                except AddonClientError:
                    errors["base"] = "brain_unreachable"
                else:
                    if isinstance(ready, dict) and ready.get("ok") is False:
                        errors["base"] = "brain_not_ready"
                    else:
                        self._brain = {
                            CONF_ADDON_URL: url,
                            CONF_ADDON_TOKEN: token,
                            CONF_BRIDGE_TOKEN: bridge,
                            CONF_BRAIN_VERIFY_SSL: verify,
                        }
                        return await self.async_step_valetudo()

        schema = vol.Schema(
            {
                vol.Required(CONF_ADDON_URL, default=DEFAULT_ADDON_URL): str,
                vol.Required(CONF_ADDON_TOKEN, default=""): str,
                vol.Required(CONF_BRIDGE_TOKEN, default=""): str,
                vol.Required(
                    CONF_BRAIN_VERIFY_SSL, default=DEFAULT_BRAIN_VERIFY_SSL
                ): bool,
            }
        )
        return self.async_show_form(
            step_id="brain", data_schema=schema, errors=errors
        )

    async def async_step_valetudo(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            vacuum = user_input[CONF_VACUUM_ENTITY]
            await self.async_set_unique_id(f"{DOMAIN}_{vacuum}")
            self._abort_if_unique_id_configured()
            check = await _validate_valetudo(
                self.hass,
                user_input[CONF_VALETUDO_HOST],
                user_input.get(CONF_VALETUDO_USERNAME, DEFAULT_USERNAME),
                user_input.get(CONF_VALETUDO_PASSWORD, ""),
            )
            if check:
                errors["base"] = check["base"]
            else:
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME) or DEFAULT_NAME,
                    data={
                        CONF_VACUUM_ENTITY: vacuum,
                        CONF_VALETUDO_HOST: user_input[CONF_VALETUDO_HOST],
                        CONF_VALETUDO_USERNAME: user_input.get(
                            CONF_VALETUDO_USERNAME, DEFAULT_USERNAME
                        ),
                        CONF_VALETUDO_PASSWORD: user_input.get(
                            CONF_VALETUDO_PASSWORD, ""
                        ),
                        **self._brain,
                    },
                    options={
                        CONF_MIN_CONFIDENCE_POST: DEFAULT_MIN_CONFIDENCE_POST,
                        CONF_MIN_CONFIDENCE_EARLY: DEFAULT_MIN_CONFIDENCE_EARLY,
                        CONF_ENABLE_EARLY_MATCH: DEFAULT_ENABLE_EARLY_MATCH,
                        CONF_GPU_MATCH_URL: DEFAULT_GPU_MATCH_URL,
                        CONF_GPU_MATCH_MODE: DEFAULT_GPU_MATCH_MODE,
                        CONF_ADDON_URL: self._brain[CONF_ADDON_URL],
                        CONF_ADDON_TOKEN: self._brain[CONF_ADDON_TOKEN],
                        CONF_BRIDGE_TOKEN: self._brain[CONF_BRIDGE_TOKEN],
                        CONF_BRAIN_VERIFY_SSL: self._brain[CONF_BRAIN_VERIFY_SSL],
                    },
                )

        schema = vol.Schema(
            {
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
                vol.Required(CONF_VACUUM_ENTITY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="vacuum")
                ),
                vol.Required(CONF_VALETUDO_HOST): str,
                vol.Optional(CONF_VALETUDO_USERNAME, default=DEFAULT_USERNAME): str,
                vol.Optional(CONF_VALETUDO_PASSWORD, default=""): str,
            }
        )
        return self.async_show_form(
            step_id="valetudo", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Options for brain link, match mode, and thresholds."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        data = self.config_entry.data
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ADDON_URL,
                    default=opts.get(
                        CONF_ADDON_URL, data.get(CONF_ADDON_URL, DEFAULT_ADDON_URL)
                    ),
                ): str,
                vol.Optional(
                    CONF_ADDON_TOKEN,
                    default=opts.get(
                        CONF_ADDON_TOKEN, data.get(CONF_ADDON_TOKEN, "")
                    ),
                ): str,
                vol.Optional(
                    CONF_BRIDGE_TOKEN,
                    default=opts.get(
                        CONF_BRIDGE_TOKEN, data.get(CONF_BRIDGE_TOKEN, "")
                    ),
                ): str,
                vol.Required(
                    CONF_BRAIN_VERIFY_SSL,
                    default=opts.get(
                        CONF_BRAIN_VERIFY_SSL,
                        data.get(CONF_BRAIN_VERIFY_SSL, DEFAULT_BRAIN_VERIFY_SSL),
                    ),
                ): bool,
                vol.Required(
                    CONF_MIN_CONFIDENCE_POST,
                    default=opts.get(CONF_MIN_CONFIDENCE_POST, DEFAULT_MIN_CONFIDENCE_POST),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
                vol.Required(
                    CONF_MIN_CONFIDENCE_EARLY,
                    default=opts.get(
                        CONF_MIN_CONFIDENCE_EARLY, DEFAULT_MIN_CONFIDENCE_EARLY
                    ),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
                vol.Required(
                    CONF_ENABLE_EARLY_MATCH,
                    default=opts.get(
                        CONF_ENABLE_EARLY_MATCH, DEFAULT_ENABLE_EARLY_MATCH
                    ),
                ): bool,
                vol.Optional(
                    CONF_GPU_MATCH_MODE,
                    default=opts.get(CONF_GPU_MATCH_MODE, DEFAULT_GPU_MATCH_MODE),
                ): vol.In(["particle", "grid"]),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
