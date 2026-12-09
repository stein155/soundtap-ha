"""Tests for the update entity."""

from __future__ import annotations

from homeassistant.components.update import (
    ATTR_INSTALLED_VERSION,
    ATTR_LATEST_VERSION,
    DOMAIN as UPDATE_DOMAIN,
    SERVICE_INSTALL,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON
from homeassistant.core import HomeAssistant
import pytest

from .conftest import FakeSoundTap, setup_speaker

pytestmark = pytest.mark.usefixtures("mock_client")

ENTITY = "update.keuken_soundtap"


async def test_update(hass: HomeAssistant, fake: FakeSoundTap) -> None:
    await setup_speaker(hass, fake)
    state = hass.states.get(ENTITY)
    assert state is not None
    assert state.state == STATE_ON
    assert state.attributes[ATTR_INSTALLED_VERSION] == "0.1.0"
    assert state.attributes[ATTR_LATEST_VERSION] == "0.1.1"

    await hass.services.async_call(
        UPDATE_DOMAIN, SERVICE_INSTALL, {ATTR_ENTITY_ID: ENTITY}, blocking=True
    )
    assert fake.calls == [("update", (None,))]
