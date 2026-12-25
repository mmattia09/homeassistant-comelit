"""Opening during a ring, doctor mode, next visitor, and the ringing/connected sensors."""

from __future__ import annotations

import pytest
from fake_panel import ENTRANCE, FakePanel, until
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_OFF, STATE_ON
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_restore_cache

from custom_components.comelit_local.const import (
    BUS_EVENT,
    CONF_AUTO_OPEN_DELAY,
    CONF_FOLLOW_CALLS,
    CONF_RTSP_PORT,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.comelit_local.viper.ctp import OP_RELEASE, OP_SETUP_ACK

UNIQUE_ID = "aa:bb:cc:dd:ee:ff"


@pytest.fixture(autouse=True)
def _short_waits(monkeypatch):
    monkeypatch.setattr("custom_components.comelit_local.viper.session.IN_CALL_OPEN_TIMEOUT", 0.05)
    monkeypatch.setattr("custom_components.comelit_local.hub.HANG_UP_AFTER_OPEN", 0.05)


@pytest.fixture
async def panel(socket_enabled):
    """A panel listening on a free port."""
    panel = FakePanel()
    await panel.start()
    try:
        yield panel
    finally:
        await panel.stop()


async def _setup(hass, panel, monkeypatch, **options) -> MockConfigEntry:
    monkeypatch.setattr("custom_components.comelit_local.config_flow.async_discover", _no_discovery)
    monkeypatch.setattr("custom_components.comelit_local.hub.async_discover", _no_discovery)
    monkeypatch.setattr("custom_components.comelit_local.hub.RECONNECT_BACKOFF", (0,))
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        unique_id=UNIQUE_ID,
        data={CONF_HOST: panel.host, CONF_PORT: panel.port, CONF_TOKEN: "t" * 32},
        options={CONF_RTSP_PORT: 0, CONF_AUTO_OPEN_DELAY: 0, **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def entry(hass, panel, monkeypatch):
    """The integration, following rings, set up against that panel."""
    entry = await _setup(hass, panel, monkeypatch)
    try:
        yield entry
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


def _entity(hass, domain: str, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{UNIQUE_ID}_{key}")
    assert entity_id, f"no {domain} for {key}"
    return entity_id


def _door_button(hass) -> str:
    return _entity(hass, "button", f"door_0_{ENTRANCE}_1")


async def _no_discovery(host: str, **kwargs):
    return None


async def test_open_while_ringing_answers_inside_the_call(hass, entry, panel):
    ringing = _entity(hass, "binary_sensor", "ringing")
    connection = await panel.ring()
    await until(lambda: hass.states.get(ringing).state == STATE_ON)

    await hass.services.async_call("button", "press", {"entity_id": _door_button(hass)}, blocking=True)

    assert panel.in_call_opened == [(ENTRANCE, 1)]
    assert panel.opened == []  # not the separate release the panel would refuse
    await until(lambda: panel.hang_ups == 1)
    await panel.release(connection)
    await until(lambda: hass.states.get(ringing).state == STATE_OFF)


async def test_open_without_a_ring_is_a_plain_release(hass, entry, panel):
    await hass.services.async_call("button", "press", {"entity_id": _door_button(hass)}, blocking=True)

    assert panel.opened == [(ENTRANCE, 1)]
    assert panel.in_call == []


async def test_busy_release_retries_inside_a_ring(hass, entry, panel):
    """A ring that starts while a release is on its way: the panel answers busy."""
    hub = entry.runtime_data
    panel.open_cause = 8
    connection = await panel.ring()
    await until(lambda: hub.session.inbound_call(connection) is not None)
    hub._ringing.clear()  # the ring is not known yet when the release is sent
    hub._ringing[connection] = hub.session.inbound_call(connection).event

    await hass.services.async_call("button", "press", {"entity_id": _door_button(hass)}, blocking=True)

    assert panel.in_call_opened == [(ENTRANCE, 1)]


async def test_doctor_mode_opens_every_ring(hass, entry, panel):
    doctor = _entity(hass, "switch", "doctor_mode")
    events: list[dict] = []
    hass.bus.async_listen(BUS_EVENT, lambda event: events.append(event.data))

    await hass.services.async_call("switch", "turn_on", {"entity_id": doctor}, blocking=True)
    for expected in (1, 2):
        connection = await panel.ring()
        await until(lambda n=expected: len(panel.in_call_opened) == n)
        await until(lambda c=connection: entry.runtime_data.session.inbound_call(c) is None)
        # The next ring has the same connection id: the panel must have read this hang-up first.
        await until(lambda n=expected: panel.hang_ups == n)
        await hass.async_block_till_done()

    assert panel.in_call_opened == [(ENTRANCE, 1), (ENTRANCE, 1)]
    assert hass.states.get(doctor).state == STATE_ON
    opened = [event for event in events if event["type"] == "auto_opened"]
    assert [event["reason"] for event in opened] == ["doctor_mode", "doctor_mode"]


async def test_next_visitor_opens_once_and_turns_off(hass, entry, panel):
    switch = _entity(hass, "switch", "next_visitor")
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)

    connection = await panel.ring()
    await until(lambda: panel.in_call_opened == [(ENTRANCE, 1)])
    await until(lambda: hass.states.get(switch).state == STATE_OFF)
    await until(lambda: entry.runtime_data.session.inbound_call(connection) is None)

    await panel.ring(connection=b"\x77\x0d", call_id=b"\x00\x00\x00\x02")
    await until(lambda: len(panel.sent_in_call(OP_SETUP_ACK)) == 1 and entry.runtime_data.ringing)
    assert panel.in_call_opened == [(ENTRANCE, 1)]


async def test_floor_call_is_not_opened(hass, entry, panel):
    await hass.services.async_call("switch", "turn_on", {"entity_id": _entity(hass, "switch", "doctor_mode")}, blocking=True)

    await panel.ring(tag=b"FF")
    await until(lambda: panel.sent_in_call(0x0003))
    await hass.async_block_till_done()

    assert panel.in_call_opened == []
    assert hass.states.get(_entity(hass, "binary_sensor", "ringing")).state == STATE_OFF


async def test_switch_off_before_the_delay_cancels(hass, panel, monkeypatch):
    entry = await _setup(hass, panel, monkeypatch, **{CONF_AUTO_OPEN_DELAY: 1})
    try:
        hub = entry.runtime_data
        hub.set_next_visitor(True)
        await panel.ring()
        await until(lambda: hub.ringing)
        hub.set_next_visitor(False)
        await until(lambda: not hub._background, passes=600)
        assert panel.in_call_opened == []
        assert panel.sent_in_call(OP_SETUP_ACK) == []
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_without_following_rings_the_switches_are_unavailable(hass, panel, monkeypatch):
    entry = await _setup(hass, panel, monkeypatch, **{CONF_FOLLOW_CALLS: False})
    try:
        assert hass.states.get(_entity(hass, "switch", "doctor_mode")).state == "unavailable"
        await panel.ring()
        await until(lambda: entry.runtime_data.ringing)
        assert panel.in_call == [] or all(op not in (0x0001, 0x0003) for _f, op, _b in panel.in_call)
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_doctor_mode_survives_a_restart(hass, panel, monkeypatch):
    er.async_get(hass).async_get_or_create("switch", DOMAIN, f"{UNIQUE_ID}_doctor_mode", suggested_object_id="doctor")
    mock_restore_cache(hass, [State("switch.doctor", STATE_ON)])
    entry = await _setup(hass, panel, monkeypatch)
    try:
        assert hass.states.get("switch.doctor").state == STATE_ON
        assert entry.runtime_data.doctor_mode
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_connected_sensor_follows_the_link(hass, entry, panel):
    connected = _entity(hass, "binary_sensor", "connected")
    assert hass.states.get(connected).state == STATE_ON

    await panel.stop()
    await until(lambda: hass.states.get(connected).state == STATE_OFF)


async def test_hang_up_after_open_uses_release(hass, entry, panel):
    await panel.ring()
    await until(lambda: entry.runtime_data.ringing)
    await hass.services.async_call("button", "press", {"entity_id": _door_button(hass)}, blocking=True)
    await until(lambda: panel.hang_ups == 1)

    assert any(op == OP_RELEASE for _f, op, _b in panel.in_call)
