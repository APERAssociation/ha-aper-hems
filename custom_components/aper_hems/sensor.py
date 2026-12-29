"""The sensors of the plugin: the planning of the HEMS, what it commanded, the solar forecast. Their values are worked out in
__init__.py, which shows them here (show)."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_FRIENDLY_NAME, ATTR_ICON, UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import share
from .const import DOMAIN

PLANNING = "planning"
ACTION = "action"
CAR = "car"
COMMANDS = "commands"
CHARGER_COMMANDS = "charger_commands"
FORECAST = "solar_forecast"

# Each sensor: its first entity id (free to change in Home Assistant afterwards), its icon
SENSORS = {
    PLANNING: ("sensor.aper_hems_planning", "mdi:calendar-clock"),
    ACTION: ("sensor.aper_hems_planning_action", "mdi:battery-clock"),
    CAR: ("sensor.aper_hems_planning_car", "mdi:car-electric"),
    COMMANDS: ("sensor.aper_hems_commandes", "mdi:battery-sync"),
    CHARGER_COMMANDS: ("sensor.aper_hems_commandes_borne", "mdi:ev-station"),
    FORECAST: ("sensor.aper_hems_prevision_solaire", "mdi:solar-power-variant"),
}
# The last command is still true after a restart; a planning or a forecast is asked again
RESTORED = (COMMANDS, CHARGER_COMMANDS)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities(share.own(hass, entry)["sensors"].values())


def create(entry: ConfigEntry, planning_id: str | None) -> dict[str, AperSensor]:
    """planning_id: the entity id chosen for the planning in the versions before 1.27, so that the automations of the member go on."""
    ids = {key: entity_id for key, (entity_id, _) in SENSORS.items()}
    if planning_id:
        ids.update({PLANNING: planning_id, ACTION: f"{planning_id}_action", CAR: f"{planning_id}_car"})
    return {key: AperSensor(entry, key, ids[key]) for key in SENSORS}


class AperSensor(RestoreEntity, SensorEntity):
    """A value shown by the plugin, with its details as attributes."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # 24 hours of quarters of an hour: too big for the history
    _unrecorded_attributes = frozenset({"planning"})

    def __init__(self, entry: ConfigEntry, key: str, entity_id: str) -> None:
        self._key = key
        self.entity_id = entity_id
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_icon = SENSORS[key][1]
        self._attr_native_value = None
        self._attr_extra_state_attributes = {}
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="APER HEMS", manufacturer="APER",
                                            entry_type=DeviceEntryType.SERVICE)
        if key == FORECAST:
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
            self._attr_attribution = "Weather data by Open-Meteo.com"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._key not in RESTORED or self._attr_native_value is not None:
            return
        last = await self.async_get_last_state()
        if last is not None and last.state not in ("unknown", "unavailable"):
            self._attr_native_value = last.state
            self._attr_extra_state_attributes = {k: v for k, v in last.attributes.items() if k not in (ATTR_FRIENDLY_NAME, ATTR_ICON)}

    @callback
    def show(self, value, attributes: dict) -> None:
        self._attr_native_value = value
        self._attr_extra_state_attributes = attributes
        # Not added yet, or disabled by the member: nothing to write
        if self.hass is not None and self.platform is not None and self.enabled:
            self.async_write_ha_state()
