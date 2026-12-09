"""Base entity for SoundTap."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo

from . import SoundTapRuntimeData
from .const import DOMAIN, MANUFACTURER


def device_info(data: SoundTapRuntimeData) -> DeviceInfo:
    """Return the device a speaker's entities belong to."""
    info = data.info
    return DeviceInfo(
        identifiers={(DOMAIN, info["id"])},
        name=info.get("name") or None,
        manufacturer=MANUFACTURER,
        model=info.get("model") or None,
        sw_version=data.version.get("version") or None,
        configuration_url=data.client.base_url,
    )
