# Changelog

Release notes are published with each [GitHub release](https://github.com/mmattia09/homeassistant-comelit/releases).
This file keeps a summary.

## 0.2.4 - 2026-12-25

Temporary fixes, until the door can be opened inside the live view's own call:

- Opening a door or firing an actuator with the live view open no longer fails with "busy with a call" (cause 8): the view is hung up, the door opens, and the view resumes a few seconds later.
- A live view left open in Home Assistant ends after 5 minutes, so it no longer keeps the monitor busy. Opening the camera again, or a ring, starts it again. Other devices that pull the exposed stream have no limit.

Tested against a simulated monitor, not yet on real hardware.

## 0.2.3 - 2026-12-19

- The camera opens while somebody rings. The monitor refuses a new call during a ring (cause 8, busy), so the live view, stills and clips now take the video from the ringing call, without answering it. With sound on, talking answers the ring.
- Opening the door with the live view open keeps the view; closing it hangs up.
- Stills skip the first picture of a call, which a 6741W keeps from its previous call.
- Stopping or reloading the integration with the live view open now always hangs up.

## 0.2.2 - 2026-12-12

- The camera no longer disappears when the RTSP port is taken (often by go2rtc or Frigate on the same host): the relay moves to a free port and logs a warning.
- The default RTSP port is now 8564 instead of 8554, go2rtc's and Frigate's default.
- README: keep dashboard cards on `camera_view: auto` and leave "Preload stream" off, so the entrance is not kept in a call.

## 0.2.1 - 2026-12-12

- Two-way audio from Home Assistant 2026.11's **Start talking** button: with sound on, the camera declares two-way audio and the voice reaches the entrance through the relay's backchannel (not yet tried in a real Home Assistant).
- Diagnostics also redact free-text descriptions (which can hold an address), device ids and direct-link URLs.
- Workflows no longer keep the GitHub token in the checkout.
- README: warning about turning on sound and exposing the stream together.

## 0.2.0 - 2026-12-12

First release.

- Doors and actuators from the monitor's address book, with opening during a ring.
- Ring, floor call and call-ended events; ringing and connection sensors.
- Doctor mode and next-visitor switches.
- Entrance camera: stills, clips and an on-demand H.264 stream through a built-in RTSP relay.
- Optional sound in the live view: listening to the entrance and talking back (ONVIF backchannel).

Tested on a 6741W (firmware 2.1.0): setup, opening the door, rings, live video and sound. Opening during a ring, doctor mode and next visitor are tested only against a simulated monitor.
