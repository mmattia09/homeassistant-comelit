"""Switches that open the door to visitors automatically.

Doctor mode opens on every ring from an entrance panel while it is on. The
next-visitor switch opens once and turns itself off. Both answer the ring, so
the wall monitor and phones stop ringing when they open.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ComelitVipEntry
from .entity import ComelitVipEntity
from .hub import ComelitVipHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComelitVipEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the auto-open switches, if the intercom has a door to open."""
    hub = entry.runtime_data
    if hub.config is None or not hub.config.doors:
        return
    async_add_entities([ComelitVipDoctorMode(hub), ComelitVipNextVisitor(hub)])


class _AutoOpenSwitch(ComelitVipEntity, SwitchEntity, RestoreEntity):
    """A switch backed by one of the hub's auto-open flags."""

    _flag: str

    def __init__(self, hub: ComelitVipHub, key: str) -> None:
        super().__init__(hub, key)
        self._attr_translation_key = key

    async def async_added_to_hass(self) -> None:
        """Restore the last state, then follow the hub."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_ON:
            self._set(True)

    @property
    def available(self) -> bool:
        """Return whether the switch can act: connected, and following rings."""
        return self.hub.available and self.hub.follow_calls

    @property
    def is_on(self) -> bool:
        """Return whether the flag is set."""
        return getattr(self.hub, self._flag)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the flag on."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the flag off."""
        self._set(False)

    def _set(self, value: bool) -> None:
        raise NotImplementedError

    def _handle_hub_event(self, kind: str, data: dict) -> None:
        if kind == "connection" or (kind == "mode" and self._flag in data):
            self.async_write_ha_state()


class ComelitVipDoctorMode(_AutoOpenSwitch):
    """Open the door on every ring while on."""

    _flag = "doctor_mode"

    def __init__(self, hub: ComelitVipHub) -> None:
        """Initialize the entity."""
        super().__init__(hub, "doctor_mode")

    def _set(self, value: bool) -> None:
        self.hub.set_doctor_mode(value)


class ComelitVipNextVisitor(_AutoOpenSwitch):
    """Open the door on the next ring, then turn off."""

    _flag = "next_visitor"

    def __init__(self, hub: ComelitVipHub) -> None:
        """Initialize the entity."""
        super().__init__(hub, "next_visitor")

    def _set(self, value: bool) -> None:
        self.hub.set_next_visitor(value)
