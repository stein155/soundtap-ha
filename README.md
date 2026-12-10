# SoundTap for Home Assistant

A Home Assistant integration for Bose SoundTouch speakers that run
[SoundTap](https://github.com/stein155/soundtap): the SoundTouch 10, 20 and 300 and the Wireless
Link. Each speaker becomes one device with a full media player.

SoundTap has no Bose API on port 8090, so Home Assistant's built-in SoundTouch integration does
not work with it. Without this integration, a SoundTap speaker shows up in Home Assistant through
DLNA (`dlna_dmr`) and the speaker's MQTT bridge. This integration replaces both with one device.
Using it is optional: DLNA and MQTT keep working.

It talks to the speaker's own HTTP API on port 80 and follows its event stream, so changes made
on the speaker, in the SoundTap app or on another phone show at once, without polling.

## Install

1. In HACS, open the menu, choose **Custom repositories**, and add this repository's URL with
   the type **Integration**.
2. Install **SoundTap** and restart Home Assistant.
3. Open **Settings > Devices & services**. Every SoundTap speaker on the network is found on its
   own (`_soundtap._tcp`) and shows under **Discovered**; choose **Add** on each. No IP address
   is needed.

**Add integration > SoundTap** works too: it lists the speakers it finds on the network to pick
from. Only for a speaker it does not find, choose the last option and enter its IP address.
`soundtap.local` can be entered too. That name belongs to whichever speaker won it, so the
integration stores the address of the speaker that answered. When a speaker gets a new address
from the router, discovery updates it.

No password is asked: SoundTap trusts the home network
([ADR 0055](https://github.com/stein155/soundtap/blob/main/docs/decisions/0055-household-token-and-windows.md)).
Do not make a speaker reachable from outside your home network.

## Entities

Per speaker:

- **Media player**
  - on and standby; on resumes what played last
  - volume, volume steps, mute
  - play, pause, stop; next and previous on Spotify, AirPlay, Bluetooth and a media server's
    folder
  - source: the six presets and the inputs the speaker has (Bluetooth, AUX, and on the
    SoundTouch 300 TV and HDMI). Spotify and AirPlay show as the source while they play, but
    are started from the phone.
  - title, artist, album, station and cover art
  - play a URL or a file from Home Assistant's media browser (`media_player.play_media`)
  - announcements (`announce: true`), text-to-speech included
  - grouping: `media_player.join` and `media_player.unjoin` start and end a SoundTap group
- **Update**: the SoundTap release the speaker runs and the newest one it is offered; install it from HA.
  Installing asks the speaker to fetch and check the signed release itself; no button press on
  the speaker is needed.

## Announcements

An announcement plays a clip over what the speaker is doing. The speaker turns the music down,
plays the clip and carries on; nothing has to be restored afterwards. A clip from Home
Assistant's media folder works, as does any `http(s)` URL the speaker can reach.

The volume of the clip goes in `extra`. Without it the speaker uses its notification default.
The speaker keeps the volume between 10 and 70 (the Wireless Link up to 100). `volume: current`
plays the clip at the speaker's own volume, at 10 or more; an older SoundTap plays it at its
default instead.

Each speaker is asked on its own, so several play at the same moment:

```yaml
automation:
  - alias: Doorbell chime
    triggers:
      - trigger: state
        entity_id: binary_sensor.doorbell
        to: "on"
    actions:
      - action: media_player.play_media
        target:
          entity_id:
            - media_player.keuken
            - media_player.woonkamer
        data:
          media_content_type: music
          media_content_id: media-source://media_source/local/doorbell.mp3
          announce: true
          extra:
            volume: 40
```

Text to speech works the same way through `tts.speak` with the speaker as `media_player_entity_id`.

## Development

```sh
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff format --check . && .venv/bin/ruff check .
.venv/bin/pytest
```

The tests run against a fake speaker and never contact the network.

## License

GPL-3.0-only, the same as SoundTap. See [LICENSE](LICENSE).
