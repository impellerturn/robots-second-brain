"""UI config flow for RobotsSecondBrain."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_ADDON_TOKEN,
    CONF_ADDON_URL,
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


async def _validate_connection(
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


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            vacuum = user_input[CONF_VACUUM_ENTITY]
            await self.async_set_unique_id(f"{DOMAIN}_{vacuum}")
            self._abort_if_unique_id_configured()

            check = await _validate_connection(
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
                        CONF_VALETUDO_PASSWORD: user_input.get(CONF_VALETUDO_PASSWORD, ""),
                    },
                    options={
                        CONF_MIN_CONFIDENCE_POST: DEFAULT_MIN_CONFIDENCE_POST,
                        CONF_MIN_CONFIDENCE_EARLY: DEFAULT_MIN_CONFIDENCE_EARLY,
                        CONF_ENABLE_EARLY_MATCH: DEFAULT_ENABLE_EARLY_MATCH,
                        CONF_GPU_MATCH_URL: DEFAULT_GPU_MATCH_URL,
                        CONF_GPU_MATCH_MODE: DEFAULT_GPU_MATCH_MODE,
                        CONF_ADDON_URL: DEFAULT_ADDON_URL,
                        CONF_ADDON_TOKEN: "",
                        CONF_BRIDGE_TOKEN: "",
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
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Options for match thresholds and workflow 2."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ADDON_URL,
                    default=opts.get(CONF_ADDON_URL, DEFAULT_ADDON_URL),
                ): str,
                vol.Optional(
                    CONF_ADDON_TOKEN,
                    default=opts.get(CONF_ADDON_TOKEN, ""),
                ): str,
                vol.Optional(
                    CONF_BRIDGE_TOKEN,
                    default=opts.get(CONF_BRIDGE_TOKEN, ""),
                ): str,
                vol.Required(
                    CONF_MIN_CONFIDENCE_POST,
                    default=opts.get(CONF_MIN_CONFIDENCE_POST, DEFAULT_MIN_CONFIDENCE_POST),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
                vol.Required(
                    CONF_MIN_CONFIDENCE_EARLY,
                    default=opts.get(CONF_MIN_CONFIDENCE_EARLY, DEFAULT_MIN_CONFIDENCE_EARLY),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
                vol.Required(
                    CONF_ENABLE_EARLY_MATCH,
                    default=opts.get(CONF_ENABLE_EARLY_MATCH, DEFAULT_ENABLE_EARLY_MATCH),
                ): bool,
                vol.Optional(
                    CONF_GPU_MATCH_URL,
                    default=opts.get(CONF_GPU_MATCH_URL, DEFAULT_GPU_MATCH_URL),
                ): str,
                vol.Optional(
                    CONF_GPU_MATCH_MODE,
                    default=opts.get(CONF_GPU_MATCH_MODE, DEFAULT_GPU_MATCH_MODE),
                ): vol.In(["particle", "grid"]),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
