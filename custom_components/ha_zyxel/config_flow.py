"""Config flow for Zyxel integration."""
from __future__ import annotations

from collections.abc import Collection, Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries, core
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import (
    ZyxelAuthenticationError,
    ZyxelBusyError,
    ZyxelConnectionError,
    close_router,
    create_router,
    fetch_status,
)
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_HOST,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .modules import ALL_MODULES, CONF_MODULES, has_status_module, selected_modules

_LOGGER = logging.getLogger(__name__)

# Block excessive nr7101 debug logging
nr7101_logger = logging.getLogger("nr7101.nr7101")
nr7101_logger.setLevel(logging.WARNING)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST, default=DEFAULT_HOST): str,
        vol.Required(CONF_USERNAME, default=DEFAULT_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


def _entry_title(host: str) -> str:
    return f"Zyxel device: ({host})"


def _followed_title(entry: config_entries.ConfigEntry, host: str) -> str:
    """Keep a title the user chose; follow the host otherwise."""
    if entry.title == _entry_title(entry.data[CONF_HOST]):
        return _entry_title(host)
    return entry.title


def _with_scheme(host: str) -> str:
    """Default to https:// when the user typed a bare host name or address."""
    if not host.startswith("http://") and not host.startswith("https://"):
        return f"https://{host}"
    return host


async def validate_input(
    hass: core.HomeAssistant, data, modules: Collection[str] | None = None
):
    """Validate that the user input allows us to connect."""

    try:
        # Create router instance and test connection
        router = await hass.async_add_executor_job(
            create_router,
            data[CONF_HOST],
            data[CONF_USERNAME],
            data[CONF_PASSWORD]
        )

        try:
            await hass.async_add_executor_job(fetch_status, router, modules)
        finally:
            await hass.async_add_executor_job(close_router, router)
    except (ZyxelAuthenticationError, ZyxelConnectionError):
        raise
    except Exception as ex:
        _LOGGER.error("Unable to connect to Zyxel device: %s", ex)
        raise ZyxelConnectionError from ex

    return {"title": _entry_title(data[CONF_HOST])}


async def _async_check(
    hass: core.HomeAssistant, data: dict[str, Any], modules=None
) -> str | None:
    """Try to connect once; return the form error key, or None on success."""
    try:
        await validate_input(hass, data, modules)
    except ZyxelAuthenticationError:
        return "invalid_auth"
    except ZyxelBusyError:
        return "router_busy"
    except ZyxelConnectionError as err:
        _LOGGER.error("Connection attempt failed: %s", err)
        return "cannot_connect"
    except Exception as err:  # pylint: disable=broad-except
        _LOGGER.exception("Unexpected error: %s", err)
        return "unknown"
    return None


async def _async_connect(
    hass: core.HomeAssistant, data: dict[str, Any], modules=None
) -> str | None:
    """Like _async_check, retrying an http:// host over https://.

    On success ``data[CONF_HOST]`` holds the address that worked.
    """
    error = await _async_check(hass, data, modules)
    if error and not data[CONF_HOST].startswith("https://"):
        _LOGGER.info("User specified http but it failed, trying https...")
        data[CONF_HOST] = data[CONF_HOST].replace("http://", "https://", 1)
        error = await _async_check(hass, data, modules)
    return error


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Zyxel devices."""

    VERSION = 1

    @staticmethod
    @core.callback
    def async_get_options_flow(config_entry):
        """Return the options flow."""
        return OptionsFlowHandler()

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            user_input[CONF_HOST] = _with_scheme(user_input[CONF_HOST])
            error = await _async_connect(self.hass, user_input)
            if error is None:
                return self.async_create_entry(
                    title=_entry_title(user_input[CONF_HOST]), data=user_input
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]):
        """The router rejected the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Ask for the new username and password."""
        entry = self._get_reauth_entry()
        errors = {}

        if user_input is not None:
            data = {**entry.data, **user_input}
            # A router that now redirects http:// to https:// fails the login
            # over http as if the password were wrong; retry like the setup does.
            error = await _async_connect(
                self.hass, data, selected_modules(entry.options)
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry,
                    title=_followed_title(entry, data[CONF_HOST]),
                    data_updates={**user_input, CONF_HOST: data[CONF_HOST]},
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=entry.data[CONF_USERNAME]
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            description_placeholders={"host": entry.data[CONF_HOST]},
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None):
        """Change the address or credentials of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors = {}

        if user_input is not None:
            data = {
                **entry.data,
                **user_input,
                CONF_HOST: _with_scheme(user_input[CONF_HOST]),
            }
            # Left empty: keep the stored password.
            if not user_input.get(CONF_PASSWORD):
                data[CONF_PASSWORD] = entry.data[CONF_PASSWORD]
            error = await _async_connect(
                self.hass, data, selected_modules(entry.options)
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, title=_followed_title(entry, data[CONF_HOST]), data=data
                )
            errors["base"] = error

        current = {**entry.data, **(user_input or {})}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=current[CONF_HOST]): str,
                    vol.Required(CONF_USERNAME, default=current[CONF_USERNAME]): str,
                    vol.Optional(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Let the user change how often, and what, the router is polled."""

    async def async_step_init(self, user_input=None):
        """Show and save the polling interval and the polled modules."""
        errors = {}
        if user_input is not None:
            if has_status_module(user_input.get(CONF_MODULES, [])):
                return self.async_create_entry(data=user_input)
            errors["base"] = "no_status_module"

        current = {
            CONF_SCAN_INTERVAL: self.config_entry.options.get(
                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
            ),
            CONF_MODULES: list(selected_modules(self.config_entry.options)),
            **(user_input or {}),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL, default=current[CONF_SCAN_INTERVAL]
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    ),
                    vol.Required(
                        CONF_MODULES, default=current[CONF_MODULES]
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=list(ALL_MODULES),
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                            translation_key=CONF_MODULES,
                        )
                    ),
                }
            ),
            errors=errors,
        )
