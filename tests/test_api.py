"""Tests for the HTTP client: the routes and bodies it sends, and the event stream."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.soundtap.api import (
    SoundTapClient,
    SoundTapConnectionError,
    SoundTapError,
)

BASE = "http://192.168.1.20"


@pytest.fixture
async def client(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> SoundTapClient:
    return SoundTapClient(async_get_clientsession(hass), "192.168.1.20")


@pytest.mark.parametrize(
    ("call", "method", "path", "body"),
    [
        (lambda c: c.set_power(False), "POST", "/api/power", {"on": False}),
        (lambda c: c.set_volume(130), "POST", "/api/volume", {"volume": 100}),
        (lambda c: c.set_mute(True), "POST", "/api/mute", {"muted": True}),
        (lambda c: c.key("NEXT_TRACK"), "POST", "/api/key", {"key": "NEXT_TRACK"}),
        (lambda c: c.play_preset(3), "POST", "/api/play/3", None),
        (lambda c: c.select_user_source("AUX"), "POST", "/api/user-source", {"source": "AUX"}),
        (
            lambda c: c.play_url("http://x/a.mp3"),
            "POST",
            "/api/upnp/play",
            {"url": "http://x/a.mp3"},
        ),
        (
            lambda c: c.notify("http://x/c.mp3", 40),
            "POST",
            "/api/speaker/notify",
            {"url": "http://x/c.mp3", "volume": 40},
        ),
        (
            lambda c: c.notify("http://x/c.mp3"),
            "POST",
            "/api/speaker/notify",
            {"url": "http://x/c.mp3"},
        ),
        (
            lambda c: c.invite("192.168.1.21"),
            "POST",
            "/api/multiroom/invite",
            {"ip": "192.168.1.21"},
        ),
        (lambda c: c.leave_group(), "POST", "/api/multiroom/follow", {"host": ""}),
        (lambda c: c.update(), "POST", "/api/core-update", {"confirm": True}),
        (lambda c: c.update(core=False), "POST", "/api/update", {"confirm": True}),
    ],
)
async def test_commands(  # noqa: PLR0917
    client: SoundTapClient,
    aioclient_mock: AiohttpClientMocker,
    call,
    method: str,
    path: str,
    body: dict | None,
) -> None:
    aioclient_mock.request(method, BASE + path, json={})
    await call(client)
    assert aioclient_mock.call_count == 1
    sent_method, sent_url, sent_body, _headers = aioclient_mock.mock_calls[0]
    assert sent_method == method
    assert str(sent_url) == BASE + path
    assert sent_body == body


async def test_reads(client: SoundTapClient, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(BASE + "/api/info", json={"id": "SN1", "name": "Keuken"})
    aioclient_mock.get(BASE + "/api/multiroom/leader", json={"host": "192.168.1.21"})
    assert (await client.info())["id"] == "SN1"
    assert await client.leader() == "192.168.1.21"


async def test_error_status(client: SoundTapClient, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(
        BASE + "/api/user-source",
        status=400,
        json={"error": "source unavailable", "code": "invalid_request"},
    )
    with pytest.raises(SoundTapError, match="source unavailable"):
        await client.select_user_source("AUX")


async def test_connection_error(
    client: SoundTapClient, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(BASE + "/api/info", exc=TimeoutError)
    with pytest.raises(SoundTapConnectionError):
        await client.info()


async def test_absolute_url(client: SoundTapClient) -> None:
    assert client.absolute_url("/api/logo?id=s1") == BASE + "/api/logo?id=s1"
    assert client.absolute_url("https://cdn/x.jpg") == "https://cdn/x.jpg"


async def test_events(client: SoundTapClient, aioclient_mock: AiohttpClientMocker) -> None:
    stream = (
        b"retry: 3000\n\n"
        b'event: state\ndata: {"now":{"source":"TUNEIN"},"volume":20}\n\n'
        b"event: ping\ndata:\n\n"
        b'event: state\ndata: {"volume":21,"muted":true}\n\n'
    )
    aioclient_mock.get(BASE + "/api/events", content=stream)
    got = [snapshot async for snapshot in client.events()]
    assert got == [
        {"now": {"source": "TUNEIN"}, "volume": 20},
        {"volume": 21, "muted": True},
    ]
