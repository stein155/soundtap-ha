"""Tests for the media player."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from homeassistant.components.media_player import (
    ATTR_GROUP_MEMBERS,
    ATTR_INPUT_SOURCE,
    ATTR_INPUT_SOURCE_LIST,
    ATTR_MEDIA_ANNOUNCE,
    ATTR_MEDIA_ARTIST,
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_EXTRA,
    ATTR_MEDIA_TITLE,
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
    DOMAIN as MP_DOMAIN,
    SERVICE_JOIN,
    SERVICE_PLAY_MEDIA,
    SERVICE_SELECT_SOURCE,
    SERVICE_UNJOIN,
    MediaPlayerEntityFeature,
)
from homeassistant.components.media_source import PlayMedia
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_ENTITY_PICTURE,
    SERVICE_MEDIA_NEXT_TRACK,
    SERVICE_MEDIA_PAUSE,
    SERVICE_MEDIA_PLAY,
    SERVICE_MEDIA_STOP,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    SERVICE_VOLUME_MUTE,
    SERVICE_VOLUME_SET,
    STATE_OFF,
    STATE_PLAYING,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
import pytest

from .conftest import NOW, FakeSoundTap, push, setup_speaker

pytestmark = pytest.mark.usefixtures("mock_client")

KEUKEN = "media_player.keuken"
WOONKAMER = "media_player.woonkamer"


async def _call(hass: HomeAssistant, service: str, data: dict) -> None:
    await hass.services.async_call(MP_DOMAIN, service, data, blocking=True)


async def test_state(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    entry = await setup_speaker(hass, fake)
    state = hass.states.get(KEUKEN)
    assert state is not None
    assert state.state == STATE_PLAYING
    assert state.attributes[ATTR_MEDIA_TITLE] == "Song"
    assert state.attributes[ATTR_MEDIA_ARTIST] == "Artist"
    assert state.attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.3
    assert state.attributes[ATTR_MEDIA_VOLUME_MUTED] is False
    assert state.attributes[ATTR_INPUT_SOURCE] == "Radio 1"
    assert state.attributes[ATTR_INPUT_SOURCE_LIST] == ["Radio 1", "Radio 2", "Bluetooth", "AUX"]
    assert ATTR_ENTITY_PICTURE in state.attributes
    features = state.attributes["supported_features"]
    assert features & MediaPlayerEntityFeature.MEDIA_ANNOUNCE
    assert features & MediaPlayerEntityFeature.GROUPING
    # Radio cannot skip.
    assert not features & MediaPlayerEntityFeature.NEXT_TRACK

    device = dr.async_get(hass).async_get_device(identifiers={("soundtap", "SN0123456789")})
    assert device is not None
    assert device.model == "st10"
    assert device.sw_version == "app-v0.1.0"
    assert device.name == "Keuken"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_push_updates_state(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)

    await push(
        hass,
        fake,
        {
            "now": {
                **NOW,
                "source": "SPOTIFY",
                "track": "Other",
                "location": "spotify:track:1",
                "playStatus": "PAUSE_STATE",
            },
            "volume": 55,
            "muted": True,
        },
    )
    state = hass.states.get(KEUKEN)
    assert state.state == "paused"
    assert state.attributes[ATTR_MEDIA_TITLE] == "Other"
    assert state.attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.55
    assert state.attributes[ATTR_MEDIA_VOLUME_MUTED] is True
    assert state.attributes[ATTR_INPUT_SOURCE] == "Spotify"
    assert state.attributes["supported_features"] & MediaPlayerEntityFeature.NEXT_TRACK

    # A snapshot without volume keeps the last volume; without muted means not muted.
    await push(hass, fake, {"now": {**NOW, "source": "STANDBY", "playStatus": ""}})
    state = hass.states.get(KEUKEN)
    assert state.state == STATE_OFF
    assert state.attributes.get(ATTR_MEDIA_VOLUME_LEVEL) is None or (
        state.attributes[ATTR_MEDIA_VOLUME_LEVEL] == 0.55
    )


async def test_presets_reread_on_revision(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    fake.presets_data = [{"slot": 3, "name": "Jazz", "stationId": "s3", "location": "x"}]
    await push(hass, fake, {"now": NOW, "presets": "rev2"})
    assert hass.states.get(KEUKEN).attributes[ATTR_INPUT_SOURCE_LIST] == [
        "Jazz",
        "Bluetooth",
        "AUX",
    ]


async def test_stream_loss_marks_unavailable(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    with patch("custom_components.soundtap.coordinator.RECONNECT_MIN", 3600):
        await push(hass, fake, None)  # the stream closes
    assert hass.states.get(KEUKEN).state == STATE_UNAVAILABLE


async def test_commands(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    target = {ATTR_ENTITY_ID: KEUKEN}

    await _call(hass, SERVICE_TURN_OFF, target)
    await _call(hass, SERVICE_TURN_ON, target)
    await _call(hass, SERVICE_VOLUME_SET, {**target, ATTR_MEDIA_VOLUME_LEVEL: 0.42})
    await _call(hass, SERVICE_VOLUME_MUTE, {**target, ATTR_MEDIA_VOLUME_MUTED: True})
    await _call(hass, SERVICE_MEDIA_PAUSE, target)
    await _call(hass, SERVICE_MEDIA_PLAY, target)
    await _call(hass, SERVICE_MEDIA_STOP, target)
    await _call(hass, SERVICE_SELECT_SOURCE, {**target, ATTR_INPUT_SOURCE: "Radio 2"})
    await _call(hass, SERVICE_SELECT_SOURCE, {**target, ATTR_INPUT_SOURCE: "Bluetooth"})

    assert fake.calls == [
        ("set_power", (False,)),
        ("set_power", (True,)),
        ("set_volume", (42,)),
        ("set_mute", (True,)),
        ("key", ("PAUSE",)),
        ("key", ("PLAY",)),
        ("key", ("STOP",)),
        ("play_preset", (2,)),
        ("select_user_source", ("BLUETOOTH",)),
    ]

    with pytest.raises(ServiceValidationError):
        await _call(hass, SERVICE_SELECT_SOURCE, {**target, ATTR_INPUT_SOURCE: "Nope"})


async def test_next_track_on_spotify(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    fake.now = {**NOW, "source": "SPOTIFY"}
    await setup_speaker(hass, fake)
    await _call(hass, SERVICE_MEDIA_NEXT_TRACK, {ATTR_ENTITY_ID: KEUKEN})
    assert fake.calls == [("key", ("NEXT_TRACK",))]


async def test_command_error(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    fake.unreachable = True
    with pytest.raises(HomeAssistantError):
        await _call(hass, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: KEUKEN})


async def test_play_url(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    await _call(
        hass,
        SERVICE_PLAY_MEDIA,
        {
            ATTR_ENTITY_ID: KEUKEN,
            ATTR_MEDIA_CONTENT_TYPE: "music",
            ATTR_MEDIA_CONTENT_ID: "http://192.168.1.5/song.mp3",
        },
    )
    assert fake.calls == [("play_url", ("http://192.168.1.5/song.mp3",))]


async def test_announce_on_two_speakers(
    hass: HomeAssistant, speakers: dict[str, FakeSoundTap]
) -> None:
    """A doorbell chime from the media folder goes to both speakers' notify API at once."""
    await async_process_ha_core_config(hass, {"internal_url": "http://192.168.1.10:8123"})
    assert await async_setup_component(hass, "media_source", {})
    keuken, woonkamer = speakers["192.168.1.20"], speakers["192.168.1.21"]
    await setup_speaker(hass, keuken)
    await setup_speaker(hass, woonkamer)

    # Each speaker answers only once both were asked: a lock shared between the two
    # entities, or a call made one after the other, would never finish.
    both_asked = asyncio.Barrier(2)
    real_notify = FakeSoundTap.notify

    async def notify(self: FakeSoundTap, url: str, volume: int | None = None) -> None:
        async with asyncio.timeout(5):
            await both_asked.wait()
        await real_notify(self, url, volume)

    resolved = PlayMedia(url="/media/local/doorbell.mp3?authSig=abc", mime_type="audio/mpeg")
    with (
        patch(
            "custom_components.soundtap.media_player.media_source.async_resolve_media",
            return_value=resolved,
        ),
        patch.object(FakeSoundTap, "notify", notify),
    ):
        await _call(
            hass,
            SERVICE_PLAY_MEDIA,
            {
                ATTR_ENTITY_ID: [KEUKEN, WOONKAMER],
                ATTR_MEDIA_CONTENT_TYPE: "music",
                ATTR_MEDIA_CONTENT_ID: "media-source://media_source/local/doorbell.mp3",
                ATTR_MEDIA_ANNOUNCE: True,
                ATTR_MEDIA_EXTRA: {"volume": 40},
            },
        )

    url = "http://192.168.1.10:8123/media/local/doorbell.mp3?authSig=abc"
    assert keuken.calls == [("notify", (url, 40))]
    assert woonkamer.calls == [("notify", (url, 40))]


async def test_announce_without_volume(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    await _call(
        hass,
        SERVICE_PLAY_MEDIA,
        {
            ATTR_ENTITY_ID: KEUKEN,
            ATTR_MEDIA_CONTENT_TYPE: "music",
            ATTR_MEDIA_CONTENT_ID: "http://192.168.1.5/chime.mp3",
            ATTR_MEDIA_ANNOUNCE: True,
        },
    )
    assert fake.calls == [("notify", ("http://192.168.1.5/chime.mp3", None))]


async def test_grouping(hass: HomeAssistant, speakers: dict[str, FakeSoundTap]) -> None:
    keuken, woonkamer = speakers["192.168.1.20"], speakers["192.168.1.21"]
    await setup_speaker(hass, keuken)
    await setup_speaker(hass, woonkamer)

    await _call(hass, SERVICE_JOIN, {ATTR_ENTITY_ID: KEUKEN, ATTR_GROUP_MEMBERS: [WOONKAMER]})
    assert keuken.calls == [("invite", ("192.168.1.21",))]

    # The leader reports its follower; the follower plays MULTIROOM and names its leader.
    await push(hass, keuken, {"now": NOW, "followers": ["sn9876543210"]})
    woonkamer.leader_host = "192.168.1.20"
    await push(hass, woonkamer, {"now": {**NOW, "source": "MULTIROOM"}})

    assert hass.states.get(KEUKEN).attributes[ATTR_GROUP_MEMBERS] == [KEUKEN, WOONKAMER]
    assert hass.states.get(WOONKAMER).attributes[ATTR_GROUP_MEMBERS] == [KEUKEN, WOONKAMER]

    await _call(hass, SERVICE_UNJOIN, {ATTR_ENTITY_ID: WOONKAMER})
    assert woonkamer.calls == [("leave_group", ())]

    # Unjoining the leader lets its followers go.
    await _call(hass, SERVICE_UNJOIN, {ATTR_ENTITY_ID: KEUKEN})
    assert woonkamer.calls == [("leave_group", ()), ("leave_group", ())]


async def test_join_refuses_other_players(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    with pytest.raises(ServiceValidationError):
        await _call(
            hass, SERVICE_JOIN, {ATTR_ENTITY_ID: KEUKEN, ATTR_GROUP_MEMBERS: ["media_player.tv"]}
        )


async def test_announce_at_current_volume(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    await _call(
        hass,
        SERVICE_PLAY_MEDIA,
        {
            ATTR_ENTITY_ID: KEUKEN,
            ATTR_MEDIA_CONTENT_TYPE: "music",
            ATTR_MEDIA_CONTENT_ID: "http://192.168.1.5/chime.mp3",
            ATTR_MEDIA_ANNOUNCE: True,
            ATTR_MEDIA_EXTRA: {"volume": "current"},
        },
    )
    assert fake.calls == [("notify", ("http://192.168.1.5/chime.mp3", -1))]


async def test_streamed_leader(hass: HomeAssistant, speakers: dict[str, FakeSoundTap]) -> None:
    """A speaker that names its leader in the stream is grouped without asking for it."""
    keuken, woonkamer = speakers["192.168.1.20"], speakers["192.168.1.21"]
    await setup_speaker(hass, keuken)
    await setup_speaker(hass, woonkamer)

    await push(hass, keuken, {"now": NOW, "followers": ["sn9876543210"]})
    await push(hass, woonkamer, {"now": {**NOW, "source": "MULTIROOM"}, "leader": "192.168.1.20"})
    # GET /api/multiroom/leader would answer nothing: the stream is what grouped it.
    assert woonkamer.leader_host == ""
    assert hass.states.get(WOONKAMER).attributes[ATTR_GROUP_MEMBERS] == [KEUKEN, WOONKAMER]

    await push(hass, woonkamer, {"now": NOW})
    assert hass.states.get(WOONKAMER).attributes[ATTR_GROUP_MEMBERS] == [WOONKAMER]
