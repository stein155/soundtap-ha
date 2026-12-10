"""Update entity for SoundTap's own releases."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SoundTapConfigEntry, SoundTapRuntimeData
from .api import SoundTapError
from .const import DOMAIN
from .coordinator import SoundTapReleaseCoordinator
from .entity import device_info

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SoundTapConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the update entity."""
    async_add_entities([SoundTapUpdate(entry.runtime_data)])


class SoundTapUpdate(CoordinatorEntity[SoundTapReleaseCoordinator], UpdateEntity):
    """The SoundTap release a speaker runs, and the newest one it is offered.

    Installing uses POST /api/core-update (POST /api/update on older speakers): the
    speaker fetches a signed release itself and needs no key press for it.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "firmware"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_title = "SoundTap"

    def __init__(self, data: SoundTapRuntimeData) -> None:
        """Initialize the entity."""
        super().__init__(data.releases)
        self._client = data.client
        self._attr_unique_id = f"{data.info['id']}-update"
        self._attr_device_info = device_info(data)

    @property
    def available(self) -> bool:
        """Return whether the release state could be read."""
        return super().available and self.coordinator.data is not None

    @property
    def supported_features(self) -> UpdateEntityFeature:
        """Return install only where the speaker can update itself."""
        features = UpdateEntityFeature.PROGRESS | UpdateEntityFeature.RELEASE_NOTES
        if self.coordinator.data and self.coordinator.data.updatable:
            features |= UpdateEntityFeature.INSTALL
        return features

    @property
    def installed_version(self) -> str | None:
        """Return the running release."""
        return self.coordinator.data.installed

    @property
    def latest_version(self) -> str | None:
        """Return the newest release offered."""
        return self.coordinator.data.latest

    @property
    def in_progress(self) -> bool:
        """Return whether an update installs."""
        return self.coordinator.data.progress is not None

    @property
    def update_percentage(self) -> int | None:
        """Return how far the update is."""
        return self.coordinator.data.progress

    @property
    def release_summary(self) -> str | None:
        """Return the release title."""
        return self.coordinator.data.title

    async def async_release_notes(self) -> str | None:
        """Return the release notes."""
        return self.coordinator.data.notes

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Install the newest release; the speaker picks it and checks its signature."""
        try:
            await self._client.update(core=self.coordinator.data.core)
        except SoundTapError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_request_refresh()
