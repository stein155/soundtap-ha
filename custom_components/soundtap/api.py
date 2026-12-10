"""Client for the HTTP API of a SoundTap speaker.

Every call here is a route in the speaker's own API reference, `GET /api/openapi.json`.
The home network is trusted by SoundTap (ADR 0055): none of these routes needs a token.
A paired client token, sent as `X-SoundTap-Client-Token`, is only needed for routes that
otherwise wait for a key held on the speaker; this client does not call those, but takes
an optional token so a later login can be added in one place.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import contextlib
import json
import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

CLIENT_TOKEN_HEADER = "X-SoundTap-Client-Token"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)
# A notification may wake the speaker; the speaker itself allows 10 s for it.
NOTIFY_TIMEOUT = aiohttp.ClientTimeout(total=20)
# The event stream sends a ping every 5 s; a stream that stays silent for this long
# belongs to a speaker that went away without closing the connection.
EVENTS_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=10, sock_read=20)


class SoundTapError(Exception):
    """The speaker answered with an error."""


class SoundTapConnectionError(SoundTapError):
    """The speaker could not be reached."""


class SoundTapClient:
    """Talk to one speaker."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        *,
        port: int = 80,
        token: str | None = None,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self.host = host
        self.port = port
        self._token = token

    @property
    def base_url(self) -> str:
        """Return the speaker's base URL."""
        host = f"[{self.host}]" if ":" in self.host else self.host
        if self.port == 80:
            return f"http://{host}"
        return f"http://{host}:{self.port}"

    def absolute_url(self, path: str) -> str:
        """Turn a path the speaker reports, such as cover art, into a full URL."""
        if path.startswith("/"):
            return self.base_url + path
        return path

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._token:
            headers[CLIENT_TOKEN_HEADER] = self._token
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        client_timeout: aiohttp.ClientTimeout = REQUEST_TIMEOUT,
    ) -> Any:
        url = self.base_url + path
        try:
            async with self._session.request(
                method, url, json=body, headers=self._headers(), timeout=client_timeout
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    message = text
                    with contextlib.suppress(ValueError, AttributeError):
                        message = json.loads(text).get("error", text)
                    raise SoundTapError(f"{method} {path}: HTTP {resp.status}: {message}")
                if not text:
                    return None
                return json.loads(text)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SoundTapConnectionError(f"{method} {path}: {err}") from err
        except ValueError as err:
            raise SoundTapError(f"{method} {path}: invalid JSON") from err

    # Identity and version

    async def info(self) -> dict[str, Any]:
        """GET /api/info: id, deviceId, name, model, ip."""
        return await self._request("GET", "/api/info")

    async def version(self) -> dict[str, Any]:
        """GET /api/version: version, api level, capabilities, update progress."""
        return await self._request("GET", "/api/version")

    async def releases(self) -> dict[str, Any]:
        """GET /api/releases: the running release and the newest one offered."""
        return await self._request("GET", "/api/releases")

    async def update(self, core: bool = True) -> Any:
        """Install the newest signed release; needs no key press.

        POST /api/core-update installs SoundTap as one release. A speaker from before
        that release answers only POST /api/update, which installs the newest app.
        """
        path = "/api/core-update" if core else "/api/update"
        return await self._request("POST", path, {"confirm": True})

    # Playback state

    async def now_playing(self) -> dict[str, Any]:
        """GET /api/now."""
        return await self._request("GET", "/api/now")

    async def volume(self) -> dict[str, Any]:
        """GET /api/volume: volume 0..100 and muted."""
        return await self._request("GET", "/api/volume")

    async def presets(self) -> list[dict[str, Any]]:
        """GET /api/presets."""
        return await self._request("GET", "/api/presets") or []

    async def user_sources(self) -> list[str]:
        """GET /api/user-sources: the inputs this speaker has, such as BLUETOOTH and AUX."""
        return await self._request("GET", "/api/user-sources") or []

    async def leader(self) -> str:
        """GET /api/multiroom/leader: the address this speaker follows, or ''."""
        data = await self._request("GET", "/api/multiroom/leader") or {}
        return data.get("host", "")

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """GET /api/events: yield each state snapshot the speaker pushes.

        Server-sent events: `event: state` carries a JSON snapshot, `event: ping`
        arrives every 5 s. The generator ends when the stream closes.
        """
        url = self.base_url + "/api/events"
        headers = self._headers()
        headers["Accept"] = "text/event-stream"
        try:
            async with self._session.get(url, headers=headers, timeout=EVENTS_TIMEOUT) as resp:
                if resp.status != 200:
                    raise SoundTapError(f"GET /api/events: HTTP {resp.status}")
                event = ""
                data: list[str] = []
                async for raw in resp.content:
                    line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line == "":
                        if event == "state" and data:
                            try:
                                yield json.loads("\n".join(data))
                            except ValueError:
                                _LOGGER.debug("Skipping invalid state event")
                        event, data = "", []
                        continue
                    if line.startswith(":"):
                        continue
                    field, _, value = line.partition(":")
                    value = value.removeprefix(" ")
                    if field == "event":
                        event = value
                    elif field == "data":
                        data.append(value)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SoundTapConnectionError(f"GET /api/events: {err}") from err

    # Commands

    async def set_power(self, on: bool) -> None:
        """POST /api/power: on wakes and resumes, off is standby."""
        await self._request("POST", "/api/power", {"on": on})

    async def set_volume(self, level: int) -> None:
        """POST /api/volume with a level from 0 to 100."""
        await self._request("POST", "/api/volume", {"volume": max(0, min(100, level))})

    async def set_mute(self, muted: bool) -> None:
        """POST /api/mute."""
        await self._request("POST", "/api/mute", {"muted": muted})

    async def key(self, key: str) -> None:
        """POST /api/key: PLAY, PAUSE, PLAY_PAUSE, STOP, NEXT_TRACK or PREV_TRACK."""
        await self._request("POST", "/api/key", {"key": key})

    async def play_preset(self, slot: int) -> None:
        """POST /api/play/{slot}, slot 1 to 6."""
        await self._request("POST", f"/api/play/{slot}")

    async def select_user_source(self, source: str) -> None:
        """POST /api/user-source: one of the names /api/user-sources lists."""
        await self._request("POST", "/api/user-source", {"source": source})

    async def play_url(self, url: str, name: str | None = None) -> None:
        """POST /api/upnp/play: play an http(s) media URL."""
        body: dict[str, Any] = {"url": url}
        if name:
            body["name"] = name
        await self._request("POST", "/api/upnp/play", body)

    async def notify(self, url: str, volume: int | None = None) -> None:
        """POST /api/speaker/notify: play a clip over the current source.

        The speaker lowers what plays, plays the clip on top and carries on. Without a
        volume the speaker uses its own default for notifications.
        """
        body: dict[str, Any] = {"url": url}
        if volume:
            body["volume"] = int(volume)
        await self._request("POST", "/api/speaker/notify", body, NOTIFY_TIMEOUT)

    async def invite(self, ip: str) -> None:
        """POST /api/multiroom/invite: the speaker at ip follows this one."""
        await self._request("POST", "/api/multiroom/invite", {"ip": ip})

    async def leave_group(self) -> None:
        """POST /api/multiroom/follow with an empty host: stop following."""
        await self._request("POST", "/api/multiroom/follow", {"host": ""})
