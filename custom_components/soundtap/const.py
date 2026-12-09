"""Constants for the SoundTap integration."""

from __future__ import annotations

from datetime import timedelta
import logging

DOMAIN = "soundtap"
LOGGER = logging.getLogger(__package__)

MANUFACTURER = "Bose"

# The API level this integration is written for (GET /api/version, field api).
SUPPORTED_API = 1

# How often the release list is read for the update entity. The speaker caches it and
# asks GitHub itself, so there is no reason to ask often.
RELEASES_INTERVAL = timedelta(hours=6)
# While an update installs, its progress is read this often.
UPDATE_PROGRESS_INTERVAL = timedelta(seconds=5)

# Delay before the event stream is opened again after it dropped.
RECONNECT_MIN = 3
RECONNECT_MAX = 60

# Sources the speaker reports in now playing.
SOURCE_STANDBY = ("", "STANDBY", "INVALID_SOURCE")
SOURCE_MULTIROOM = "MULTIROOM"

# Sources whose next and previous keys move to another track.
SKIP_SOURCES = ("SPOTIFY", "AIRPLAY", "BLUETOOTH")

# Readable names for the sources a speaker reports or offers.
SOURCE_NAMES = {
    "TUNEIN": "Radio",
    "SPOTIFY": "Spotify",
    "AIRPLAY": "AirPlay",
    "BLUETOOTH": "Bluetooth",
    "AUX": "AUX",
    "UPNP": "Media server",
    "MULTIROOM": "Group",
    "TV": "TV",
    "HDMI": "HDMI",
    "PRODUCT": "TV",
}
