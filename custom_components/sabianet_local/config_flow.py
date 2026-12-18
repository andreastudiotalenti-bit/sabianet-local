"""Config flow: ask for the address of the SabiaNet panel."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SabianetClient, SabianetConnectionError
from .const import DEFAULT_HOST, DOMAIN
from .protocol import SabianetError, decode_status


class SabianetConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        host = DEFAULT_HOST
        if user_input is not None:
            client = SabianetClient(async_get_clientsession(self.hass), user_input[CONF_HOST])
            host = client.host
            try:
                status = await client.get_status()
            except SabianetConnectionError:
                errors["base"] = "cannot_connect"
            except SabianetError:
                errors["base"] = "not_sabianet"
            else:
                brand = str((status.get("system") or {}).get("brand", ""))
                if "sabiana" not in brand.lower():
                    errors["base"] = "not_sabianet"
                elif not decode_status(status):
                    errors["base"] = "no_units"
                else:
                    await self.async_set_unique_id(host.lower())
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=f"SabiaNet {host}", data={CONF_HOST: host}
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST, default=host): str}),
            errors=errors,
        )
