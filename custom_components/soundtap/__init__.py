"""The SoundTap integration: Bose SoundTouch speakers running SoundTap."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SoundTapClient, SoundTapError
from .const import LOGGER, SUPPORTED_API
from .coordinator import SoundTapCoordinator, SoundTapReleaseCoordinator

PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER, Platform.UPDATE]


@dataclass
class SoundTapRuntimeData:
    """What a loaded entry holds."""

    client: SoundTapClient
    info: dict[str, Any]
    version: dict[str, Any]
    user_sources: list[str]
    coordinator: SoundTapCoordinator
    releases: SoundTapReleaseCoordinator


type SoundTapConfigEntry = ConfigEntry[SoundTapRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: SoundTapConfigEntry) -> bool:
    """Set up a speaker from a config entry."""
    client = SoundTapClient(async_get_clientsession(hass), entry.data[CONF_HOST])
    try:
        info = await client.info()
        version = await client.version()
        user_sources = await client.user_sources()
    except SoundTapError as err:
        raise ConfigEntryNotReady(f"Could not reach {client.host}: {err}") from err

    if version.get("api") != SUPPORTED_API:
        LOGGER.warning(
            "Speaker %s reports API level %s; this integration is written for level %s",
            client.host,
            version.get("api"),
            SUPPORTED_API,
        )

    coordinator = SoundTapCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    releases = SoundTapReleaseCoordinator(hass, entry, client)
    # The release list is not needed to play; a failure here only marks the update entity.
    await releases.async_refresh()

    entry.runtime_data = SoundTapRuntimeData(
        client=client,
        info=info,
        version=version,
        user_sources=user_sources,
        coordinator=coordinator,
        releases=releases,
    )

    entry.async_create_background_task(
        hass, coordinator.async_listen(), f"soundtap events {client.host}"
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SoundTapConfigEntry) -> bool:
    """Unload a config entry; its background task is cancelled with it."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
