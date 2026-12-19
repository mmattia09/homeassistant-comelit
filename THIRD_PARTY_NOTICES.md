# Third-party notices

This project is MIT-licensed (see `LICENSE`). It reuses or derives from the
works below, under their own licenses.

## Code reused or derived

### comelit-vip, by Jorge Lima: MIT

<https://github.com/jfmlima/comelit-vip>

This project started as a copy of comelit-vip 0.1.0: the ViP client in
`custom_components/comelit_local/viper/`, the Home Assistant integration
around it and the tests. Renamed to the `comelit_local` domain and changed
since; see the git history. The brand icon was redrawn for this project
(`assets/icon.svg`) and is not taken from comelit-vip. Its license text is in
`LICENSES/MIT-comelit-vip.txt`.

### homebridge-comelit-doorbell, by zmanuel1234: Apache License 2.0

<https://github.com/zmanuel1234/homebridge-comelit-doorbell>

Ported from TypeScript to Python, with changes:

- the in-call sequence: echoing the INVITE, answering CAPABILITIES with the
  app's capabilities, answering with SETUP_ACK, opening the door inside the
  call, and hanging up with RELEASE (`viper/ctp.py`, `InboundCall` and the
  inbound-call methods in `viper/session.py`);
- the doctor mode and next-visitor behaviour (`hub.py`, `switch.py`);
- the order that opens a call's sound (audio request, VOICESTATUS 1, audio
  request again, then video) and where the panel takes our sound
  (`viper/call.py`);
- asking for video inside an unanswered ring, and closing it before the ring
  is answered (`RingCall` in `viper/call.py`);
- the knowledge that a 6741W starts each call with an old picture.

The full license text is in `LICENSES/Apache-2.0.txt`. Its NOTICE file reads,
in part: "This product is a modified version of homebridge-comelit-intercom
1.1.1, published to npm by danimal4326 [...] this project is distributed
under the Apache License 2.0". The original package carries the notice
"Copyright 2026 Antonio Ibáñez".

## Protocol knowledge only (no code copied)

These projects were read to understand the protocol and the devices. Nothing
from them is copied; their licenses (GPL, AGPL, or none stated) do not allow
it in an MIT project.

- ttmx/comelit-vip (GPL-3.0): audio and talk-back on the ViP protocol
- nicolas-fricke/ha-component-comelit-intercom (GPL-3.0)
- davidebr90/pycomeca (AGPL-3.0)
- jorgefspereira/home_assistant_comelit_intercom (no license)

Other protocol research credited by comelit-vip: madchicken/comelit-client
(Apache-2.0), grdw/viper-client, antoiba86/hass-comelit-intercom-local
(Apache-2.0).

Comelit is a trademark of its owner. This project is not affiliated with or
endorsed by Comelit.
