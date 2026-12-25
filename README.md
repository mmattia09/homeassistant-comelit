# Comelit Intercom Local for Home Assistant

<!-- ha-marketplace:exclude-start -->
<img src="assets/icon.svg" alt="" width="96" align="right">

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mmattia09&repository=homeassistant-comelit&category=integration)
[![GitHub Release](https://img.shields.io/github/release/mmattia09/homeassistant-comelit.svg)](https://github.com/mmattia09/homeassistant-comelit/releases)
[![Validate](https://github.com/mmattia09/homeassistant-comelit/actions/workflows/validate.yaml/badge.svg)](https://github.com/mmattia09/homeassistant-comelit/actions/workflows/validate.yaml)
[![Tests](https://github.com/mmattia09/homeassistant-comelit/actions/workflows/tests.yaml/badge.svg)](https://github.com/mmattia09/homeassistant-comelit/actions/workflows/tests.yaml)
[![License](https://img.shields.io/github/license/mmattia09/homeassistant-comelit.svg)](LICENSE)
<!-- ha-marketplace:exclude-end -->

A Home Assistant custom integration for **Comelit ViP Wi-Fi intercom monitors** (6741W and compatible). **Everything runs locally**: it talks to the monitor on your LAN, with no Comelit account, no Comelit cloud and no extra hardware, and keeps working without an internet connection.

> Only the video door entry system. Comelit Hub, Vedo alarms and other Comelit products are covered by other projects. Built on [comelit-vip](https://github.com/jfmlima/comelit-vip) by Jorge Lima, with the in-call sequence from [homebridge-comelit-doorbell](https://github.com/zmanuel1234/homebridge-comelit-doorbell). See [Credits](#-credits).

## ✨ Features

- 🚪 **Doors and actuators** - One button for each door and actuator in the monitor's address book
  - Works **while somebody rings**: the integration answers, opens inside the call and hangs up, as the Comelit app does
- 🔔 **Doorbell events** - `ring` from the entrance, `internal_call` for a floor call, `call_ended`, `auto_opened`
  - Also fired on the bus as `comelit_local_event`, ready for automations
- 📳 **Ringing sensor** - On while a visitor's call is up
- 🩺 **Doctor mode** - Every ring from the entrance opens the door; survives restarts
- 🙋 **Next visitor** - Opens the door for the next ring only, then turns itself off
- 📹 **Live video** - On-demand H.264 stream from the entrance camera, through a built-in RTSP relay, without anybody ringing
- 🔊 **Two-way audio** *(optional)* - Listen to the entrance and talk to it from a WebRTC client
- 📸 **Stills and clips** - A picture or a clip on every ring, saved in Home Assistant's media folder
- 🎥 **Frigate / go2rtc** *(optional)* - Expose the stream to other devices on your network
- 🔗 **Connection sensor** - Diagnostic: the link to the monitor is up and registered for calls
- 🔍 **Guided setup** - Reads the monitor's model, app users, doors and entrances by itself
- 🌍 **Multi-language** - English and Italian translations

## 📡 How it talks to the monitor

| Channel | Port | Direction | Use |
|---------|------|-----------|-----|
| **Discovery** | UDP 24199 | HA → Monitor | Reads the monitor's model and firmware |
| **Installer web page** | TCP 8080 | HA → Monitor | Reads the app users once, during setup; the password is not stored |
| **ViP** | TCP 64100 | Both ways | Rings and call events (push), doors, video and audio calls |
| **RTSP relay** | TCP 8564 | Clients → HA | Serves the entrance camera; loopback only unless you expose it |

The monitor delivers rings over a long-lived ViP connection, so events arrive within a second, with no polling. The registration is a one-hour lease, renewed every 15 minutes.

## 📋 Supported Devices

| Monitor | Status |
|---------|--------|
| **6741W** Mini hands-free Wi-Fi (Simplebus2), firmware 2.1.0 | ✅ Tested |
| 6701W, 6742W, 6842W and other ViP Wi-Fi monitors that work with the Comelit app | 🟡 Expected to work (same protocol), untested |

If yours works (or does not), please open an issue with the model and firmware.

## 📦 Prerequisites

1. A Comelit ViP Wi-Fi monitor on the same network as Home Assistant
2. The monitor's **installer password** (factory default `comelit`)
3. A **free app user slot** on the monitor for Home Assistant (see [Initial Setup](#initial-setup))
4. Home Assistant 2026.3.1 or newer

<!-- ha-marketplace:exclude-start -->
## 🚀 Installation

### Marketplace (Home Assistant 2026.11 and newer)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mmattia09&repository=homeassistant-comelit&category=integration)

Or add it by hand:

1. Go to **Settings** → **Marketplace**
2. In the upper-right corner, select **Add from link**
3. Under **GitHub link**, enter `mmattia09/homeassistant-comelit` and select **Add** (connect GitHub if asked)
4. Open **Comelit Intercom Local**, select **Download**, then restart Home Assistant

### HACS (Home Assistant 2026.10 and older)

1. Open **HACS** → three dots menu (⋮) → **Custom repositories**
2. Add `https://github.com/mmattia09/homeassistant-comelit` with category **Integration**
3. Search for **Comelit Intercom Local**, select **Download**, then restart Home Assistant

> Coming from HACS? After upgrading to Home Assistant 2026.11, HACS becomes the Marketplace and this repository keeps updating there; nothing to reinstall.

### Manual Installation

1. Download `comelit_local.zip` from the [latest release](https://github.com/mmattia09/homeassistant-comelit/releases/latest)
2. Extract it into `config/custom_components/comelit_local/`
3. Restart Home Assistant
<!-- ha-marketplace:exclude-end -->

## ⚙️ Configuration

### Initial Setup

1. **Give Home Assistant its own app user** on the monitor
   - Open the monitor's web page, `http://<monitor-ip>:8080/`, and log in with the installer password
   - Open **Users**, press the activation-code button on a **free slot**
   - Redeem the code once with the Comelit app on any spare phone or tablet
2. Go to **Settings** → **Devices & Services**
3. Click **+ Add Integration** and search for "Comelit Intercom Local"
4. Enter:
   - **Host** - The monitor's IP address (give it a fixed address in your router)
   - **Installer password** - Used only now, to read the users; it is not stored
   - **User token** *(optional)* - Only if you prefer to paste a token instead of reading it from the monitor
5. Pick the **app user** from step 1. Only its token is stored.

> **Why a dedicated user?** The monitor delivers each call to **one client per user slot**. If Home Assistant shares the slot your phone uses, the phone can stop ringing while Home Assistant is connected.

### Options (After Setup)

Go to **Settings** → **Devices & Services** → **Comelit Intercom Local** → **Configure**

| Option | Description | Default |
|--------|-------------|---------|
| **Take part in rings** | Needed to see the entrance and open the door while it rings, for doctor mode and for next visitor. The monitor and phones keep ringing | On |
| **Seconds before an automatic open** | Doctor mode and next visitor wait this long, so the monitor rings briefly first (0-30 s) | 2 s |
| **Sound in the live view** | Opens the entrance's microphone and loudspeaker while the stream runs | Off |
| **RTSP port** | Port of the built-in relay; if it is taken, a free one is used instead | 8564 |
| **Let other devices reach the stream** | Off: only Home Assistant can open the stream. On: any device on the network can | Off |
| **Address other devices should use** | The address shown to other devices, e.g. for Frigate | Empty |
| **Take a picture when somebody rings** | Saves a still on every ring from the entrance | Off |
| **Record a clip when someone rings** | Saves a clip on every ring from the entrance | Off |
| **Clip length** | Seconds per clip | 15 s |
| **Folder for clips** | Where clips are saved | `<media>/comelit_local` |

> **One call at a time:** every open stream holds a video call on the entrance panel, and while it lasts the wall monitor cannot be used. The relay ends the call 2 seconds after the last viewer leaves. As a temporary fix, a view left open in Home Assistant also ends after **5 minutes** (the picture stops); open the camera again to resume it. Devices that pull the exposed stream have no limit.
>
> So the stream opens **only on demand**: when you open the live view, press **Update snapshot**, or a still or clip is taken on a ring. Keep dashboard cards on `camera_view: auto` (they show the last still and start no call) and leave **Preload stream** off in the camera's settings; `camera_view: live` or preloading keeps the entrance in a call.

## 🏠 Entities Created

### Buttons
| Entity | Description |
|--------|-------------|
| `button.<name>_<door>` | Open a door (also while somebody rings) |
| `button.<name>_<actuator>` | Fire an actuator output |
| `button.<name>_update_snapshot` | Take a fresh still from the entrance camera |

### Event
| Entity | Description |
|--------|-------------|
| `event.<name>_doorbell` | `ring`, `internal_call`, `call_ended`, `auto_opened` |

### Binary Sensors
| Entity | Description |
|--------|-------------|
| `binary_sensor.<name>_ringing` | On while a visitor's call is up |
| `binary_sensor.<name>_connected` | Diagnostic: connected and registered for calls |

### Switches
| Entity | Description |
|--------|-------------|
| `switch.<name>_doctor_mode` | While on, every ring from the entrance opens the door |
| `switch.<name>_next_visitor` | Opens the door for the next ring only, then turns off |

> **⚠️ Doctor mode lets in anyone who rings.** Turn it on and off from an automation, for example only during office hours.

### Camera
| Entity | Description |
|--------|-------------|
| `camera.<name>_entrance` | Last still, plus the live stream on demand |

## 🔊 Live Video and Audio

The camera's stream is the built-in RTSP relay, `rtsp://127.0.0.1:8564/comelit` (one path per entrance: `/comelit/<address>`). Opening it starts a video call to the entrance; nobody needs to ring.

**While somebody rings**, the picture comes from the ringing call itself, with **Take part in rings** on (the default). Watching does not answer: the wall monitor and the phones keep ringing. The entrance sends no sound until the ring is answered; with sound on, **Start talking** answers it, as in the Comelit app, and sound then flows both ways. Closing the view of an answered ring hangs up.

- **Video** plays in any camera card. Home Assistant's built-in go2rtc serves it over WebRTC with low latency.
- **Sound** (option **Sound in the live view**) is G.711 A-law at 8 kHz. Home Assistant's HLS player shows the picture only; play the camera through **WebRTC** to hear it.
- **Talking back** (Home Assistant 2026.11 and newer): with sound on, the camera declares two-way audio, so its dialog shows a **Start talking** button below the live stream. Turn on the **Two-way audio** preview in **Settings** → **System** → **Labs**, and open Home Assistant over **HTTPS** (browsers allow the microphone only there) or in the companion app (iOS 2026.10.3, Android 2026.12.1 or newer, also over HTTP). Your voice goes through go2rtc to the relay's RTSP **ONVIF backchannel**, and from there to the entrance's loudspeaker.
- Other go2rtc clients, such as the WebRTC Camera card with `media: video,audio,microphone`, can talk through the same backchannel. The relay offers it when asked with `Require: www.onvif.org/ver20/backchannel`.
- **Clips** recorded with sound on get AAC audio.
- The entrance plays a short tone of its own when it opens the sound, a couple of seconds after the picture starts; talking back works from then on.

go2rtc running outside Home Assistant (an add-on, Frigate) needs **Let other devices reach the stream** on, then:

```yaml
streams:
  comelit_entrance: rtsp://<home-assistant-ip>:8564/comelit
```

> **Privacy:** opening the microphone records what is said at your entrance. Check that this is allowed where you live, and tell visitors where it is required.

## 📖 Events

Every event is also fired on the bus as `comelit_local_event`, with `entry_id` and:

| Field | Events | Meaning |
|-------|--------|---------|
| `type` | all | `ring`, `internal_call`, `call_ended`, `auto_opened` |
| `entrance` | `ring` | Name of the entrance panel that rang |
| `origin` | all | ViP address of the caller |
| `caller`, `callee` | `ring`, `internal_call` | ViP addresses of the call |
| `door` | `auto_opened` | Door that was opened |
| `reason` | `auto_opened` | `doctor_mode` or `next_visitor` |
| `timestamp` | all | ISO 8601, UTC |

## 🤖 Example Automations

### Notify on ring, with a button to open
```yaml
automation:
  - alias: "Doorbell"
    triggers:
      - trigger: state
        entity_id: event.intercom_doorbell
    conditions:
      - condition: state
        entity_id: event.intercom_doorbell
        attribute: event_type
        state: ring
    actions:
      - action: notify.mobile_app_your_phone
        data:
          message: "Someone is at the door"
          data:
            entity_id: camera.intercom_entrance
            actions:
              - action: OPEN_DOOR
                title: "Open"
  - alias: "Open from the notification"
    triggers:
      - trigger: event
        event_type: mobile_app_notification_action
        event_data:
          action: OPEN_DOOR
    actions:
      - action: button.press
        target:
          entity_id: button.intercom_front_door
```

### Doctor mode only during office hours
```yaml
automation:
  - alias: "Office hours: open for every visitor"
    triggers:
      - trigger: time
        at: "09:00:00"
        id: "on"
      - trigger: time
        at: "13:00:00"
        id: "off"
    conditions:
      - condition: time
        weekday: [mon, tue, wed, thu, fri]
    actions:
      - action: "switch.turn_{{ trigger.id }}"
        target:
          entity_id: switch.intercom_doctor_mode
```

### Log who was let in automatically
```yaml
automation:
  - alias: "Door opened automatically"
    triggers:
      - trigger: event
        event_type: comelit_local_event
        event_data:
          type: auto_opened
    actions:
      - action: logbook.log
        data:
          name: "Intercom"
          message: "{{ trigger.event.data.door }} opened ({{ trigger.event.data.reason }})"
```

## 🔒 Security & Privacy

- **No cloud** - Nothing leaves your network; no Comelit account
- **Token only** - The installer password is used during setup and never stored; only the app user's token is kept, in Home Assistant's storage
- **No credential logging** - Tokens never appear in logs; diagnostics redact tokens and e-mail addresses
- **Stream on loopback** - The RTSP relay listens on `127.0.0.1` unless you expose it, and then accepts at most 4 remote viewers. It has **no password**: expose it only on a trusted network
- **Sound and exposure together** - With both **Sound in the live view** and **Let other devices reach the stream** on, any device on your network can listen to the entrance and speak through its loudspeaker. Keep guests and IoT devices on a separate network
- **The ViP protocol is not encrypted** - Keep the monitor on a trusted network or VLAN and **never forward port 64100 or 8080 to the internet**; for remote access use Home Assistant's own
- **Change the installer password** from the factory default `comelit`
- **Backups are secrets** - A configuration backup of the monitor contains the Wi-Fi key and every user's token in clear text. Never share or commit it

## 📊 Status

| Feature | Status |
|---------|--------|
| Setup, opening doors | ✅ Tested on a 6741W (firmware 2.1.0) |
| Actuators, stills, clips | ✅ From comelit-vip, used on a 6741W |
| Rings and call ended, taking part in rings | ✅ Tested on a 6741W (firmware 2.1.0): the wall monitor keeps ringing |
| Live video through the RTSP relay | ✅ Tested on a 6741W (firmware 2.1.0) |
| Listening to the entrance and talking back | ✅ Tested on a 6741W (firmware 2.1.0) |
| Talking from Home Assistant's **Start talking** button (2026.11) | 🧪 Declared and tested against a simulated monitor; not yet tried in a real Home Assistant |
| Video while somebody rings | 🧪 Protocol verified on a 6741W by homebridge-comelit-doorbell; tested here against a simulated monitor, **not yet on real hardware** |
| Opening with the live view open, and its 5-minute limit | 🧪 Temporary fix, tested against a simulated monitor; **not yet on real hardware** |
| Opening during a ring, doctor mode, next visitor | 🧪 Protocol verified on a 6741W by homebridge-comelit-doorbell; tested here against a simulated monitor, **not yet on real hardware** |

## 🐛 Troubleshooting

### The phone stopped ringing
- Home Assistant is probably using the same app user as the phone. Give it its own slot (see [Initial Setup](#initial-setup)), then open the Comelit app once so the phone registers again

### "Busy" when opening the door while it rings
- Turn on **Take part in rings** in the options

### The live view freezes for a few seconds when opening the door
- Expected: the monitor refuses to open during a call, so the view is hung up, the door opens, and the view resumes

### The wall monitor does not work while the stream is open
- Expected: the stream is a call on the entrance panel. Close the stream; the call ends 2 seconds later

### No sound in the live view
- Turn on **Sound in the live view**, then play the camera through WebRTC (HLS has no A-law audio)

### Cannot connect
- Check that the monitor answers on `http://<monitor-ip>:8080/` from Home Assistant's host
- Check that nothing blocks TCP 64100 between Home Assistant and the monitor

### Debug Logging
```yaml
logger:
  logs:
    custom_components.comelit_local: debug
```

<!-- ha-marketplace:exclude-start -->
## 🧪 Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

The tests run the integration inside a real Home Assistant instance against a **simulated monitor** (`tests/fake_panel.py`), so they need no intercom and never touch a real one. Use only invented addresses and tokens in tests and fixtures.

`scripts/live_check.py` checks a real monitor from the command line, read-only by default; it never prints the token.

### Releases

1. Update `version` in `custom_components/comelit_local/manifest.json` and `pyproject.toml`, and `CHANGELOG.md`
2. Publish a GitHub release tagged `v<version>` (or run the **Release** workflow from the Actions tab)
3. The workflow checks the tag, runs the tests and attaches `comelit_local.zip`, which the Marketplace installs
<!-- ha-marketplace:exclude-end -->

## 🤝 Contributing

Contributions welcome! Please open issues or pull requests. **Do not paste tokens, backups or unredacted logs** in issues.

## ⚠️ Disclaimer

This integration is **not affiliated with or endorsed by Comelit Group S.p.A.** "Comelit" is a trademark of its owner, used here only to say which devices this works with.

This is a community project based on how the devices talk on the local network. Use at your own risk, especially with features that open doors.

## 📄 License

MIT License - see [LICENSE](LICENSE). Third-party code and its licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## 👏 Credits

- [comelit-vip](https://github.com/jfmlima/comelit-vip) by [Jorge Lima](https://github.com/jfmlima) (MIT) - the base of this integration
- [homebridge-comelit-doorbell](https://github.com/zmanuel1234/homebridge-comelit-doorbell) by [zmanuel1234](https://github.com/zmanuel1234) (Apache-2.0) - the in-call sequence and the audio setup
- Protocol knowledge from other community projects, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- This integration by [@mmattia09](https://github.com/mmattia09)
- Thanks to the Home Assistant community
