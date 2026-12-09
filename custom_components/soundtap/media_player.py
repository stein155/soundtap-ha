"""Media player for a SoundTap speaker."""

from __future__ import annotations

from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    ATTR_MEDIA_ANNOUNCE,
    ATTR_MEDIA_EXTRA,
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    BrowseMedia,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    async_process_play_media_url,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SoundTapConfigEntry, SoundTapRuntimeData
from .api import SoundTapError
from .const import DOMAIN, SKIP_SOURCES, SOURCE_MULTIROOM, SOURCE_NAMES, SOURCE_STANDBY
from .coordinator import SoundTapCoordinator
from .entity import device_info

PARALLEL_UPDATES = 0

BASE_FEATURES = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
    | MediaPlayerEntityFeature.GROUPING
)

PLAY_STATES = {
    "PLAY_STATE": MediaPlayerState.PLAYING,
    "PAUSE_STATE": MediaPlayerState.PAUSED,
    "BUFFERING_STATE": MediaPlayerState.BUFFERING,
    "STOP_STATE": MediaPlayerState.IDLE,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SoundTapConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the speaker's media player."""
    async_add_entities([SoundTapMediaPlayer(entry.runtime_data)])


def _loaded(hass: HomeAssistant) -> list[SoundTapRuntimeData]:
    return [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]


def _host_only(address: str) -> str:
    """Strip a port from host:port; IPv6 addresses come in brackets."""
    if address.startswith("["):
        return address[1 : address.find("]")]
    if address.count(":") == 1:
        return address.split(":", 1)[0]
    return address


class SoundTapMediaPlayer(CoordinatorEntity[SoundTapCoordinator], MediaPlayerEntity):
    """One SoundTap speaker."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_media_content_type = MediaType.MUSIC

    def __init__(self, data: SoundTapRuntimeData) -> None:
        """Initialize the entity."""
        super().__init__(data.coordinator)
        self._data = data
        self._client = data.client
        self._attr_unique_id = data.info["id"]
        self._attr_device_info = device_info(data)

    @property
    def _now(self) -> dict[str, Any]:
        return self.coordinator.data.now

    @property
    def _source_id(self) -> str:
        return str(self._now.get("source") or "")

    # State

    @property
    def state(self) -> MediaPlayerState:
        """Return the player state; standby is off."""
        if self._source_id in SOURCE_STANDBY:
            return MediaPlayerState.OFF
        return PLAY_STATES.get(str(self._now.get("playStatus") or ""), MediaPlayerState.ON)

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Return the features; next and previous only where the source can skip."""
        features = BASE_FEATURES
        if self._now.get("canSkip") or self._source_id in SKIP_SOURCES:
            features |= (
                MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK
            )
        return features

    @property
    def volume_level(self) -> float | None:
        """Return the volume, 0 to 1."""
        volume = self.coordinator.data.volume
        return None if volume is None else volume / 100

    @property
    def is_volume_muted(self) -> bool:
        """Return whether the speaker is muted."""
        return self.coordinator.data.muted

    @property
    def media_title(self) -> str | None:
        """Return the track, else the station."""
        return self._now.get("track") or self._now.get("station") or None

    @property
    def media_artist(self) -> str | None:
        """Return the artist."""
        return self._now.get("artist") or None

    @property
    def media_album_name(self) -> str | None:
        """Return the album."""
        return self._now.get("album") or None

    @property
    def media_channel(self) -> str | None:
        """Return the station while a track plays on it."""
        if self._now.get("track"):
            return self._now.get("station") or None
        return None

    @property
    def media_image_url(self) -> str | None:
        """Return the cover or station logo as a full URL."""
        art = self._now.get("art")
        return self._client.absolute_url(art) if art else None

    # Sources

    def _preset_labels(self) -> dict[str, dict[str, Any]]:
        labels: dict[str, dict[str, Any]] = {}
        for preset in self.coordinator.data.presets:
            name = preset.get("name") or f"Preset {preset.get('slot')}"
            if name in labels:
                name = f"{name} ({preset.get('slot')})"
            labels[name] = preset
        return labels

    def _input_labels(self) -> dict[str, str]:
        return {SOURCE_NAMES.get(s, s.title()): s for s in self._data.user_sources}

    @property
    def source_list(self) -> list[str]:
        """Return the presets and the speaker's inputs."""
        return [*self._preset_labels(), *self._input_labels()]

    @property
    def source(self) -> str | None:
        """Return the preset that plays, else the input or service."""
        source = self._source_id
        if source in SOURCE_STANDBY:
            return None
        for label, input_id in self._input_labels().items():
            if input_id == source:
                return label
        location = self._now.get("location")
        if location:
            for label, preset in self._preset_labels().items():
                if preset.get("location") == location:
                    return label
        return SOURCE_NAMES.get(source, source.title())

    # Grouping

    @property
    def group_members(self) -> list[str] | None:
        """Return the group as entity ids, the leader first."""
        state = self.coordinator.data
        if state.leader and self._source_id == SOURCE_MULTIROOM:
            leader = self._data_for_host(_host_only(state.leader))
            if leader is None:
                return None
            members = [self._entity_id_for(leader.info["id"])]
            members += self._follower_entities(leader.coordinator.data.followers)
            return [m for m in members if m]
        followers = self._follower_entities(state.followers)
        if not followers:
            return [self.entity_id] if self.entity_id else None
        return [self.entity_id, *followers]

    def _follower_entities(self, followers: tuple[str, ...] | None) -> list[str]:
        out = []
        for device_id in followers or ():
            entity_id = self._entity_id_for(device_id)
            if entity_id:
                out.append(entity_id)
        return out

    def _entity_id_for(self, device_id: str) -> str | None:
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id(MEDIA_PLAYER_DOMAIN, DOMAIN, device_id)
        if entity_id:
            return entity_id
        # The group reports ids the way the speaker's snapcast host name has them.
        for data in _loaded(self.hass):
            if data.info["id"].lower() == device_id.lower():
                return registry.async_get_entity_id(MEDIA_PLAYER_DOMAIN, DOMAIN, data.info["id"])
        return None

    def _data_for_host(self, host: str) -> SoundTapRuntimeData | None:
        for data in _loaded(self.hass):
            if host in (data.client.host, data.info.get("ip")):
                return data
        return None

    def _data_for_entity(self, entity_id: str) -> SoundTapRuntimeData:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None and entry.platform == DOMAIN and entry.config_entry_id:
            config_entry = self.hass.config_entries.async_get_entry(entry.config_entry_id)
            if config_entry is not None and config_entry in (
                self.hass.config_entries.async_loaded_entries(DOMAIN)
            ):
                return config_entry.runtime_data
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_a_soundtap_player",
            translation_placeholders={"entity_id": entity_id},
        )

    # Commands

    async def _call(self, method: Any, *args: Any) -> None:
        try:
            await method(*args)
        except SoundTapError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_turn_on(self) -> None:
        """Wake the speaker; it resumes what played last."""
        await self._call(self._client.set_power, True)

    async def async_turn_off(self) -> None:
        """Put the speaker in standby."""
        await self._call(self._client.set_power, False)

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume, 0 to 1."""
        await self._call(self._client.set_volume, round(volume * 100))

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        await self._call(self._client.set_mute, mute)

    async def async_media_play(self) -> None:
        """Play."""
        await self._call(self._client.key, "PLAY")

    async def async_media_pause(self) -> None:
        """Pause."""
        await self._call(self._client.key, "PAUSE")

    async def async_media_stop(self) -> None:
        """Stop; the speaker stays on."""
        await self._call(self._client.key, "STOP")

    async def async_media_next_track(self) -> None:
        """Next track."""
        await self._call(self._client.key, "NEXT_TRACK")

    async def async_media_previous_track(self) -> None:
        """Previous track."""
        await self._call(self._client.key, "PREV_TRACK")

    async def async_select_source(self, source: str) -> None:
        """Play a preset or switch to an input."""
        preset = self._preset_labels().get(source)
        if preset is not None:
            await self._call(self._client.play_preset, int(preset["slot"]))
            return
        input_id = self._input_labels().get(source)
        if input_id is not None:
            await self._call(self._client.select_user_source, input_id)
            return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_source",
            translation_placeholders={"source": source},
        )

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Play a URL or a media source item, or announce it over what plays."""
        if media_source.is_media_source_id(media_id):
            item = await media_source.async_resolve_media(self.hass, media_id, self.entity_id)
            media_id = item.url
        media_id = async_process_play_media_url(self.hass, media_id)

        if kwargs.get(ATTR_MEDIA_ANNOUNCE):
            extra = kwargs.get(ATTR_MEDIA_EXTRA) or {}
            volume = extra.get("volume")
            if volume == "current":
                # The speaker's own volume (an older SoundTap plays its default).
                volume = -1
            elif volume is not None:
                volume = int(volume)
            await self._call(self._client.notify, media_id, volume)
            return

        await self._call(self._client.play_url, media_id)

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Browse Home Assistant's media sources for audio."""
        return await media_source.async_browse_media(
            self.hass,
            media_content_id,
            content_filter=lambda item: item.media_content_type.startswith("audio/"),
        )

    async def async_join_players(self, group_members: list[str]) -> None:
        """Let the other speakers follow this one."""
        for entity_id in group_members:
            if entity_id == self.entity_id:
                continue
            data = self._data_for_entity(entity_id)
            ip = data.info.get("ip") or data.client.host
            await self._call(self._client.invite, ip)

    async def async_unjoin_player(self) -> None:
        """Leave the group; a speaker that leads lets every follower go.

        Only a follower can leave a group: the leader cannot drop it. So a leader asks
        each of its followers that Home Assistant knows to stop following.
        """
        state = self.coordinator.data
        if self._source_id == SOURCE_MULTIROOM or not state.followers:
            await self._call(self._client.leave_group)
            return
        for device_id in state.followers:
            for data in _loaded(self.hass):
                if data.info["id"].lower() == device_id.lower():
                    await self._call(data.client.leave_group)
