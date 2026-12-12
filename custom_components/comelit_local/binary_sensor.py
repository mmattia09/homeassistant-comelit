"""Binary sensors: somebody ringing, and the link to the intercom."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ComelitVipEntry
from .entity import ComelitVipEntity
from .hub import ComelitVipHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComelitVipEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ringing and connection sensors."""
    hub = entry.runtime_data
    async_add_entities([ComelitVipRinging(hub), ComelitVipConnected(hub)])


class ComelitVipRinging(ComelitVipEntity, BinarySensorEntity):
    """On while a call from an entrance panel is up."""

    _attr_translation_key = "ringing"

    def __init__(self, hub: ComelitVipHub) -> None:
        """Initialize the entity."""
        super().__init__(hub, "ringing")

    @property
    def is_on(self) -> bool:
        """Return whether somebody is ringing."""
        return self.hub.ringing

    def _handle_hub_event(self, kind: str, data: dict) -> None:
        if kind in ("connection", "ringing"):
            self.async_write_ha_state()


class ComelitVipConnected(ComelitVipEntity, BinarySensorEntity):
    """On while Home Assistant is connected and registered for calls."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "connected"

    def __init__(self, hub: ComelitVipHub) -> None:
        """Initialize the entity."""
        super().__init__(hub, "connected")

    @property
    def available(self) -> bool:
        """Stay available, so the sensor itself can say the link is down."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether the link to the intercom is up."""
        return self.hub.available
