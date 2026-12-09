"""Tests for the config flow."""

from __future__ import annotations

from collections.abc import Generator
from ipaddress import ip_address
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest

from custom_components.soundtap.const import DOMAIN

from .conftest import FakeSoundTap, make_entry

pytestmark = pytest.mark.usefixtures("mock_client", "no_discovery")

FOUND = {
    "SN0123456789": ("Keuken", "192.168.1.20"),
    "SN9876543210": ("Zolder", "192.168.1.21"),
}


@pytest.fixture
def no_discovery() -> Generator[AsyncMock]:
    """Find no speakers on the network unless a test says otherwise."""
    with patch(
        "custom_components.soundtap.config_flow.async_discover", return_value={}
    ) as discover:
        yield discover


async def test_user_flow_picks_found_speaker(hass: HomeAssistant, no_discovery: AsyncMock) -> None:
    """Found speakers are offered; picking one adds it without an address."""
    no_discovery.return_value = FOUND
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"device": "SN9876543210"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Zolder"
    assert result["data"] == {CONF_HOST: "192.168.1.21"}
    assert result["result"].unique_id == "SN9876543210"


async def test_user_flow_hides_added_speakers(
    hass: HomeAssistant, fake: FakeSoundTap, no_discovery: AsyncMock
) -> None:
    """A speaker already added is not offered again; none left says so above the address form."""
    no_discovery.return_value = {"SN0123456789": FOUND["SN0123456789"]}
    make_entry(fake).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "all_added"


async def test_user_flow_manual_choice(hass: HomeAssistant, no_discovery: AsyncMock) -> None:
    """The last option leads to the address form."""
    no_discovery.return_value = FOUND
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": "manual"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.20"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_discovery_error_falls_back(
    hass: HomeAssistant, no_discovery: AsyncMock
) -> None:
    no_discovery.side_effect = OSError("no multicast")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "manual"


def _zeroconf(address: str, device_id: str) -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(address),
        ip_addresses=[ip_address(address)],
        hostname=f"soundtap-{device_id.lower()}.local.",
        name="Keuken._soundtap._tcp.local.",
        port=80,
        type="_soundtap._tcp.local.",
        properties={"id": device_id, "name": "Keuken", "model": "st10", "fw": "0.1.0", "api": "1"},
    )


async def test_user_flow(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.20"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Keuken"
    assert result["data"] == {CONF_HOST: "192.168.1.20"}
    assert result["result"].unique_id == "SN0123456789"


async def test_user_flow_shared_name_keeps_own_address(
    hass: HomeAssistant, speakers: dict[str, FakeSoundTap], fake: FakeSoundTap
) -> None:
    """soundtap.local answers for whichever speaker won it; the entry keeps that one's IP."""
    speakers["soundtap.local"] = fake
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "soundtap.local"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: "192.168.1.20"}


async def test_user_flow_cannot_connect(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.99"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    # The form can be sent again and then succeeds.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.20"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_already_configured(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    make_entry(fake).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.20"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_flow(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=_zeroconf("192.168.1.20", "SN0123456789"),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Keuken"
    assert result["data"] == {CONF_HOST: "192.168.1.20"}


async def test_zeroconf_updates_address(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    """A speaker that got a new lease is found again at its new address."""
    entry = make_entry(fake)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={CONF_HOST: "192.168.1.50"})

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=_zeroconf("192.168.1.20", "SN0123456789"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.168.1.20"


async def test_zeroconf_id_mismatch(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    """An announcement that carries another speaker's id is refused."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=_zeroconf("192.168.1.20", "SOMEONEELSE"),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_soundtap"
