"""Fixtures: a fake SoundTap speaker that answers like the HTTP API."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Generator
import copy
from typing import Any
from unittest.mock import patch

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.soundtap.api import SoundTapConnectionError
from custom_components.soundtap.const import DOMAIN

INFO = {
    "id": "SN0123456789",
    "deviceId": "A0B1C2D3E4F5",
    "name": "Keuken",
    "model": "st10",
    "ip": "192.168.1.20",
}
VERSION = {
    "version": "app-v0.1.0",
    "os": "0.1.0",
    "app": "0.1.0",
    "commit": "",
    "updatable": True,
    "updateMode": "firmware",
    "api": 1,
    "capabilities": ["keypad", "bluetooth", "aux"],
}
RELEASES = {
    "current": "app-v0.1.0",
    "updatable": True,
    "stable": {
        "tag": "app-v0.1.1",
        "name": "SoundTap app 0.1.1",
        "notes": "Fixes.",
        "publishedAt": "2026-12-01T00:00:00Z",
    },
}
NOW = {
    "source": "TUNEIN",
    "track": "Song",
    "artist": "Artist",
    "station": "Radio 1",
    "stationId": "s1",
    "location": "/v1/playback/station/s1",
    "art": "/api/logo?id=s1",
    "playStatus": "PLAY_STATE",
}
PRESETS = [
    {"slot": 1, "name": "Radio 1", "stationId": "s1", "location": "/v1/playback/station/s1"},
    {"slot": 2, "name": "Radio 2", "stationId": "s2", "location": "/v1/playback/station/s2"},
]


class FakeSoundTap:
    """Stands in for SoundTapClient; records every command it is sent."""

    def __init__(self, info: dict[str, Any] | None = None) -> None:
        self.host = "192.168.1.20"
        self.port = 80
        self.info_data = copy.deepcopy(info or INFO)
        self.host = self.info_data["ip"]
        self.version_data = copy.deepcopy(VERSION)
        self.releases_data = copy.deepcopy(RELEASES)
        self.now = copy.deepcopy(NOW)
        self.volume_data = {"volume": 30, "muted": False}
        self.presets_data = copy.deepcopy(PRESETS)
        self.sources = ["BLUETOOTH", "AUX"]
        self.leader_host = ""
        self.calls: list[tuple[str, Any]] = []
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.unreachable = False

    @property
    def base_url(self) -> str:
        return f"http://{self.host}"

    def absolute_url(self, path: str) -> str:
        return self.base_url + path if path.startswith("/") else path

    def _check(self) -> None:
        if self.unreachable:
            raise SoundTapConnectionError("unreachable")

    async def info(self) -> dict[str, Any]:
        self._check()
        return self.info_data

    async def version(self) -> dict[str, Any]:
        self._check()
        return self.version_data

    async def releases(self) -> dict[str, Any]:
        self._check()
        return self.releases_data

    async def now_playing(self) -> dict[str, Any]:
        self._check()
        return self.now

    async def volume(self) -> dict[str, Any]:
        self._check()
        return self.volume_data

    async def presets(self) -> list[dict[str, Any]]:
        self._check()
        return self.presets_data

    async def user_sources(self) -> list[str]:
        self._check()
        return self.sources

    async def leader(self) -> str:
        return self.leader_host

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            snapshot = await self.queue.get()
            if snapshot is None:
                return
            yield snapshot

    async def _record(self, name: str, *args: Any) -> None:
        self._check()
        self.calls.append((name, args))

    async def set_power(self, on: bool) -> None:
        await self._record("set_power", on)

    async def set_volume(self, level: int) -> None:
        await self._record("set_volume", level)

    async def set_mute(self, muted: bool) -> None:
        await self._record("set_mute", muted)

    async def key(self, key: str) -> None:
        await self._record("key", key)

    async def play_preset(self, slot: int) -> None:
        await self._record("play_preset", slot)

    async def select_user_source(self, source: str) -> None:
        await self._record("select_user_source", source)

    async def play_url(self, url: str, name: str | None = None) -> None:
        await self._record("play_url", url)

    async def notify(self, url: str, volume: int | None = None) -> None:
        await self._record("notify", url, volume)

    async def invite(self, ip: str) -> None:
        await self._record("invite", ip)

    async def leave_group(self) -> None:
        await self._record("leave_group")

    async def update(self, tag: str | None = None) -> None:
        await self._record("update", tag)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture
def speakers() -> dict[str, FakeSoundTap]:
    """Fake speakers by address."""
    second = FakeSoundTap({**INFO, "id": "SN9876543210", "name": "Woonkamer", "ip": "192.168.1.21"})
    first = FakeSoundTap()
    return {first.host: first, second.host: second}


@pytest.fixture
def fake(speakers: dict[str, FakeSoundTap]) -> FakeSoundTap:
    """The first fake speaker."""
    return speakers["192.168.1.20"]


@pytest.fixture
def mock_client(speakers: dict[str, FakeSoundTap]) -> Generator[None]:
    """Replace the HTTP client with the fake speakers."""

    def factory(_session: Any, host: str, **_kwargs: Any) -> FakeSoundTap:
        if host not in speakers:
            fake = FakeSoundTap()
            fake.unreachable = True
            return fake
        return speakers[host]

    with (
        patch("custom_components.soundtap.SoundTapClient", side_effect=factory),
        patch("custom_components.soundtap.config_flow.SoundTapClient", side_effect=factory),
    ):
        yield


def make_entry(fake: FakeSoundTap) -> MockConfigEntry:
    """Return a config entry for a fake speaker."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=fake.info_data["id"],
        title=fake.info_data["name"],
        data={CONF_HOST: fake.host},
    )


async def setup_speaker(hass: HomeAssistant, fake: FakeSoundTap) -> MockConfigEntry:
    """Add and set up one fake speaker."""
    entry = make_entry(fake)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def push(hass: HomeAssistant, fake: FakeSoundTap, snapshot: dict[str, Any]) -> None:
    """Push one state snapshot over the fake event stream and let it land."""
    await fake.queue.put(snapshot)
    for _ in range(5):
        await asyncio.sleep(0)
    await hass.async_block_till_done()
