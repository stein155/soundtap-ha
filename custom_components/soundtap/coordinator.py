"""State of a SoundTap speaker, kept current by its event stream."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SoundTapClient, SoundTapError
from .const import (
    DOMAIN,
    LOGGER,
    RECONNECT_MAX,
    RECONNECT_MIN,
    RELEASES_INTERVAL,
    SOURCE_MULTIROOM,
    UPDATE_PROGRESS_INTERVAL,
)

if TYPE_CHECKING:
    from . import SoundTapConfigEntry


@dataclass(frozen=True)
class SoundTapState:
    """What the speaker plays and how loud."""

    now: dict[str, Any] = field(default_factory=dict)
    volume: int | None = None
    muted: bool = False
    presets: tuple[dict[str, Any], ...] = ()
    presets_revision: str | None = None
    # Device ids of the speakers that follow this one; None when the speaker could
    # not read its group.
    followers: tuple[str, ...] | None = None
    # The address this speaker follows while it plays in another speaker's group.
    leader: str = ""


class SoundTapCoordinator(DataUpdateCoordinator[SoundTapState]):
    """Hold a speaker's state; the event stream pushes every change."""

    config_entry: SoundTapConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SoundTapConfigEntry,
        client: SoundTapClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.host}",
            update_interval=None,
        )
        self.client = client

    async def _async_update_data(self) -> SoundTapState:
        """Read the whole state; used before the stream runs."""
        try:
            now = await self.client.now_playing()
            volume = await self.client.volume()
            presets = await self.client.presets()
            leader = ""
            if now.get("source") == SOURCE_MULTIROOM:
                leader = await self.client.leader()
        except SoundTapError as err:
            raise UpdateFailed(str(err)) from err
        previous = self.data or SoundTapState()
        return replace(
            previous,
            now=now,
            volume=volume.get("volume"),
            muted=bool(volume.get("muted")),
            presets=tuple(presets),
            leader=leader,
        )

    async def async_listen(self) -> None:
        """Follow the event stream until the entry unloads, reconnecting as needed."""
        delay = RECONNECT_MIN
        while True:
            try:
                async for snapshot in self.client.events():
                    await self._async_apply(snapshot)
                    delay = RECONNECT_MIN
                err: SoundTapError = SoundTapError("event stream closed")
            except SoundTapError as stream_err:
                err = stream_err
            if self.last_update_success:
                LOGGER.info("Lost the event stream of %s: %s", self.client.host, err)
                self.async_set_update_error(err)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _async_apply(self, snapshot: dict[str, Any]) -> None:
        """Merge one pushed snapshot into the state.

        A field the speaker could not read is left out of the snapshot; the last known
        value stays. `muted` is left out when it is false.
        """
        state = self.data or SoundTapState()
        changes: dict[str, Any] = {}

        now = snapshot.get("now")
        if isinstance(now, dict):
            changes["now"] = now
        if "volume" in snapshot:
            changes["volume"] = snapshot["volume"]
            changes["muted"] = bool(snapshot.get("muted", False))
        if "followers" in snapshot:
            changes["followers"] = tuple(snapshot["followers"] or ())

        revision = snapshot.get("presets")
        if revision and revision != state.presets_revision:
            try:
                changes["presets"] = tuple(await self.client.presets())
                changes["presets_revision"] = revision
            except SoundTapError as err:
                LOGGER.debug("Could not read presets: %s", err)

        source = (now or state.now).get("source")
        if "leader" in snapshot:
            # Newer speakers name the leader in the stream; it is left out when there is none.
            changes["leader"] = snapshot["leader"] or ""
        elif source == SOURCE_MULTIROOM:
            if not state.leader or state.now.get("source") != SOURCE_MULTIROOM:
                try:
                    changes["leader"] = await self.client.leader()
                except SoundTapError as err:
                    LOGGER.debug("Could not read the group leader: %s", err)
        elif state.leader:
            changes["leader"] = ""

        self.async_set_updated_data(replace(state, **changes))


@dataclass(frozen=True)
class SoundTapRelease:
    """The running release and the newest one the speaker is offered."""

    installed: str | None
    latest: str | None
    title: str | None
    notes: str | None
    updatable: bool
    progress: int | None
    core: bool = False


class SoundTapReleaseCoordinator(DataUpdateCoordinator[SoundTapRelease]):
    """Read the release state for the update entity."""

    config_entry: SoundTapConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SoundTapConfigEntry,
        client: SoundTapClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.host} releases",
            update_interval=RELEASES_INTERVAL,
        )
        self.client = client

    async def _async_update_data(self) -> SoundTapRelease:
        try:
            version = await self.client.version()
            releases = await self.client.releases()
        except SoundTapError as err:
            raise UpdateFailed(str(err)) from err

        progress = version.get("updateProgress")
        self.update_interval = (
            UPDATE_PROGRESS_INTERVAL if progress is not None else RELEASES_INTERVAL
        )
        core = releases.get("core")
        if isinstance(core, dict) and core.get("current"):
            # SoundTap as one release, installed with POST /api/core-update.
            installed = _bare(core["current"])
            stable = core.get("latest") or {}
        else:
            installed = _bare(releases.get("current") or version.get("version"))
            stable = releases.get("stable") or {}
        latest = _bare(stable.get("tag")) or installed
        return SoundTapRelease(
            installed=installed,
            latest=latest,
            title=stable.get("name") or None,
            notes=stable.get("notes") or None,
            updatable=bool(releases.get("updatable")),
            progress=progress,
            core=isinstance(core, dict) and bool(core.get("current")),
        )


def _bare(version: str | None) -> str | None:
    """Drop the os-v, app-v or v a release tag starts with, so it compares with a version."""
    if not version:
        return None
    return version.strip().removeprefix("app-").removeprefix("os-").removeprefix("v")
