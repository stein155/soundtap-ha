"""Config flow for SoundTap."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import voluptuous as vol

from .api import SoundTapClient, SoundTapConnectionError, SoundTapError
from .const import DOMAIN, LOGGER

STEP_USER_SCHEMA = vol.Schema({vol.Required(CONF_HOST): str})


class SoundTapConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a SoundTap speaker by address or from the network.

    The speaker trusts the home network, so no credentials are asked. Should SoundTap
    get a web login, the password or a paired client token goes into this entry's data
    and into SoundTapClient(token=...).
    """

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._host: str | None = None
        self._name: str | None = None

    async def _async_info(self, host: str) -> dict[str, Any]:
        client = SoundTapClient(async_get_clientsession(self.hass), host)
        return await client.info()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the speaker's address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                info = await self._async_info(host)
            except SoundTapConnectionError:
                errors["base"] = "cannot_connect"
            except SoundTapError:
                errors["base"] = "not_soundtap"
            except Exception:  # noqa: BLE001
                LOGGER.exception("Unexpected error reading %s", host)
                errors["base"] = "unknown"
            else:
                if not info.get("id"):
                    errors["base"] = "not_soundtap"
                else:
                    await self.async_set_unique_id(info["id"])
                    # soundtap.local moves between speakers; keep the address of this one.
                    address = info.get("ip") or host
                    self._abort_if_unique_id_configured(updates={CONF_HOST: address})
                    return self.async_create_entry(
                        title=info.get("name") or address,
                        data={CONF_HOST: address},
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Handle a speaker found as _soundtap._tcp."""
        device_id = discovery_info.properties.get("id")
        if not device_id:
            return self.async_abort(reason="not_soundtap")
        host = str(discovery_info.ip_address)
        await self.async_set_unique_id(device_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})

        try:
            info = await self._async_info(host)
        except SoundTapError:
            return self.async_abort(reason="cannot_connect")
        if info.get("id") != device_id:
            return self.async_abort(reason="not_soundtap")

        self._host = host
        self._name = info.get("name") or discovery_info.properties.get("name") or host
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered speaker."""
        assert self._host is not None
        if user_input is not None:
            return self.async_create_entry(
                title=self._name or self._host, data={CONF_HOST: self._host}
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={"name": self._name or self._host, "host": self._host},
        )
