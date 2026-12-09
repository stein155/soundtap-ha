"""Config flow for SoundTap."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components import zeroconf
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import voluptuous as vol
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from .api import SoundTapClient, SoundTapConnectionError, SoundTapError
from .const import DOMAIN, LOGGER

STEP_MANUAL_SCHEMA = vol.Schema({vol.Required(CONF_HOST): str})

SERVICE_TYPE = "_soundtap._tcp.local."
CONF_DEVICE = "device"
MANUAL = "manual"
# How long the add dialog listens for speakers before it shows what it found.
BROWSE_TIME = 2.0
RESOLVE_TIMEOUT_MS = 2000


async def async_discover(hass: Any) -> dict[str, tuple[str, str]]:
    """Return the SoundTap speakers on the network: device id to (name, address)."""
    aiozc = await zeroconf.async_get_async_instance(hass)
    names: set[str] = set()

    def on_change(
        zeroconf: Any, service_type: str, name: str, state_change: ServiceStateChange
    ) -> None:
        if state_change is not ServiceStateChange.Removed:
            names.add(name)

    browser = AsyncServiceBrowser(aiozc.zeroconf, SERVICE_TYPE, handlers=[on_change])
    try:
        await asyncio.sleep(BROWSE_TIME)
    finally:
        await browser.async_cancel()

    found: dict[str, tuple[str, str]] = {}
    for name in names:
        info = AsyncServiceInfo(SERVICE_TYPE, name)
        if not await info.async_request(aiozc.zeroconf, RESOLVE_TIMEOUT_MS):
            continue
        addresses = info.parsed_addresses()
        props = {
            k.decode(): v.decode() if isinstance(v, bytes) else v
            for k, v in info.properties.items()
        }
        device_id = props.get("id")
        if not device_id or not addresses:
            continue
        label = props.get("name") or name.removesuffix("." + SERVICE_TYPE)
        found[device_id] = (label, addresses[0])
    return found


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
        self._found: dict[str, tuple[str, str]] = {}

    async def _async_info(self, host: str) -> dict[str, Any]:
        client = SoundTapClient(async_get_clientsession(self.hass), host)
        return await client.info()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick a speaker found on the network, or go on to enter an address."""
        if user_input is not None:
            choice = user_input[CONF_DEVICE]
            if choice == MANUAL or choice not in self._found:
                return await self.async_step_manual()
            name, host = self._found[choice]
            await self.async_set_unique_id(choice)
            self._abort_if_unique_id_configured(updates={CONF_HOST: host})
            return self.async_create_entry(title=name, data={CONF_HOST: host})

        try:
            found = await async_discover(self.hass)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Looking for speakers failed", exc_info=True)
            found = {}
        configured = self._async_current_ids(include_ignore=False)
        self._found = {k: v for k, v in found.items() if k not in configured}
        if not self._found:
            if found:
                # Everything on the network is in already: say so above the address form.
                return await self.async_step_all_added()
            return await self.async_step_manual()

        options = [
            SelectOptionDict(value=device_id, label=f"{name} ({host})")
            for device_id, (name, host) in sorted(self._found.items(), key=lambda i: i[1][0])
        ]
        options.append(SelectOptionDict(value=MANUAL, label=MANUAL))
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE): SelectSelector(
                        SelectSelectorConfig(options=options, translation_key=CONF_DEVICE)
                    )
                }
            ),
        )

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the speaker's address."""
        return await self._async_address_step("manual", user_input)

    async def async_step_all_added(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for an address after finding only speakers that are added already."""
        return await self._async_address_step("all_added", user_input)

    async def _async_address_step(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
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
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(STEP_MANUAL_SCHEMA, user_input),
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
