"""Drivers of the charging stations: how to start, stop and set the current of each brand.

The plugin drives the station the planning of the HEMS charges the car on: started when the planning says "charge", stopped
otherwise, its current set every minute. Each brand has its own rules (which statuses allow a start); a brand without a
driver is not driven.
"""

from __future__ import annotations

import asyncio

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

from ..const import (
    CONF_CHARGER_CURRENT_ENTITY,
    CONF_CHARGER_PLUGGED_ENTITY,
    CONF_CHARGER_SWITCH_ENTITY,
)


class ChargerDriver:
    """A station driven through its on/off switch and its current setting (a number entity, in A)."""

    # The statuses (as its status entity gives them, in lower case) in which a charge may be started; empty: any
    START_STATUSES: tuple[str, ...] = ()
    # A station that waits for the order to start (OCPP): plugged in, nothing planned now, its charge started anyway and paused
    # at the next minute, so that the car sees a station that answers (an Audi waiting says the charge failed)
    START_ON_PLUG = False
    # A charge that ended by itself, to be started again (none unless the brand says)
    RESTART_STATUSES: tuple[str, ...] = ()
    # The statuses of a charge in progress (started, the car taking energy or not), and of one actually charging
    CHARGING_STATUSES: tuple[str, ...] = ()
    RUNNING_STATUSES: tuple[str, ...] = ()
    # The statuses of a station without a car: the car was unplugged, a new cycle starts
    UNPLUGGED_STATUSES: tuple[str, ...] = ()
    # The statuses of a car that wants no more energy (full, or its own schedule): nothing more until it is unplugged
    DONE_STATUSES: tuple[str, ...] = ()
    # Started and stopped through its on/off switch (without one, it is not driven)
    NEEDS_SWITCH = True
    # Switches between one and three phases when told (set_phases)
    SWITCHES_PHASES = False

    def __init__(self, hass: HomeAssistant, charger: dict) -> None:
        self.hass = hass
        self.charger = charger
        self.switch = charger.get(CONF_CHARGER_SWITCH_ENTITY)
        self.current = charger.get(CONF_CHARGER_CURRENT_ENTITY)
        self.status_entity = charger.get(CONF_CHARGER_PLUGGED_ENTITY)

    def required_entities(self) -> list[tuple[str, str | None]]:
        """The entities it is driven through, with their name in the report of the test."""
        return [("interrupteur marche/arrêt", self.switch), ("consigne d'ampérage", self.current), ("statut", self.status_entity)]

    def _state(self, entity_id):
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in ("unavailable", "unknown", ""):
            return None
        return state.state

    def status(self) -> str | None:
        value = self._state(self.status_entity)
        return value.strip().lower() if value else None

    def switch_on(self) -> bool | None:
        value = self._state(self.switch)
        return None if value is None else value == "on"

    def current_a(self) -> float | None:
        value = self._state(self.current)
        try:
            return None if value is None else float(value)
        except ValueError:
            return None

    def can_start(self) -> bool:
        """Whether a charge may be started now (the car plugged in, no charge in progress). A status unknown (its entity
        unavailable, the cloud of the station down): tried all the same, never blocked until a unplug it could not see."""
        status = self.status()
        return not self.START_STATUSES or status is None or status in self.START_STATUSES

    def is_unplugged(self) -> bool:
        return self.status() in self.UNPLUGGED_STATUSES

    def is_done(self) -> bool:
        return self.status() in self.DONE_STATUSES

    def is_charging(self) -> bool:
        """Whether a charge is in progress (to stop it)."""
        status = self.status()
        if self.CHARGING_STATUSES and status is not None:
            return status in self.CHARGING_STATUSES
        return bool(self.switch_on())

    def is_running(self) -> bool:
        """Whether it charges now (when a start is wanted: nothing to do)."""
        status = self.status()
        if self.RUNNING_STATUSES and status is not None:
            return status in self.RUNNING_STATUSES
        return bool(self.switch_on())

    async def start(self) -> None:
        await self.hass.services.async_call("switch", "turn_on", {"entity_id": self.switch}, blocking=True)

    async def stop(self) -> None:
        await self.hass.services.async_call("switch", "turn_off", {"entity_id": self.switch}, blocking=True)

    async def set_current(self, amperes: int) -> None:
        domain = self.current.split(".")[0]
        await self.hass.services.async_call(domain, "set_value", {"entity_id": self.current, "value": amperes}, blocking=True)

    async def set_phases(self, phases: int) -> None:
        """Locked to one or three phases."""
        raise NotImplementedError

    def phase_mode(self) -> str | None:
        """How the station chooses its phases now, in its own words; None when it cannot be read: its phases are then never changed."""
        return None

    async def restore_phases(self, mode: str) -> None:
        """Exactly the mode phase_mode() gave before the first change."""
        raise NotImplementedError


class WallboxDriver(ChargerDriver):
    """Wallbox (Pulsar Plus…) driven through OCPP: a charge may be started only when the connector is Preparing (the car
    plugged in, no transaction), Finishing (the last transaction ended, the car still plugged in) or SuspendedEVSE (paused by
    the station: its switch turned off, by the planning that stopped it a quarter of an hour before). In any other status, or
    once the car wants no more energy (SuspendedEV), nothing more is tried until the car is unplugged (Available)."""

    START_STATUSES = ("preparing", "finishing", "suspendedevse")
    START_ON_PLUG = True
    # A charge that ended by itself, the car still plugged in (no transaction any more)
    RESTART_STATUSES = ("preparing", "finishing")
    CHARGING_STATUSES = ("charging", "suspendedev", "suspendedevse")
    RUNNING_STATUSES = ("charging",)
    UNPLUGGED_STATUSES = ("available",)
    DONE_STATUSES = ("suspendedev",)


class EaseeDriver(ChargerDriver):
    """Easee (Home, Charge…) driven through the actions of its Home Assistant integration (easee), on the device of its
    entities: paused and resumed (action_command), its current as the dynamic limit of the charger (set_charger_dynamic_limit,
    read on the sensor "dynamic_charger_limit"), its phases locked to one or three (set_charger_phase_mode). Its statuses
    (chargerOpMode): awaiting_start (the car plugged in, waiting: a charge may be started, or resumed after a pause),
    charging, ready_to_charge (the car takes no energy: SuspendedEV), completed (the car stopped charging), disconnected.
    Once the car wants no more energy (completed, or ready_to_charge for a while), nothing more is tried until the car is
    unplugged (disconnected)."""

    START_STATUSES = ("awaiting_start", "ready_to_charge", "awaiting_authorization", "awaiting_authentication")
    CHARGING_STATUSES = ("charging", "ready_to_charge")
    RUNNING_STATUSES = ("charging",)
    UNPLUGGED_STATUSES = ("disconnected",)
    DONE_STATUSES = ("completed", "ready_to_charge")
    NEEDS_SWITCH = False
    SWITCHES_PHASES = True
    # Its firmware waits about five minutes before a start at 6 A (as seen by evcc): started at 7 A at least
    START_MIN_CURRENT = 7
    # A change of phases during a charge: the car keeps the phases it took at the start of its session (the pilot signal does
    # not carry them; a car stayed at 16 A on one phase with the station locked on three), so the charge is paused, the
    # phases changed, then resumed: about ten seconds, as the plugin Pilote did
    PHASE_MODES = {1: "1_phase", 2: "auto_phase", 3: "3_phase"}
    PHASE_PAUSE_SECONDS = 3
    PHASE_SWITCH_SECONDS = 5
    PHASE_RESUME_SECONDS = 2

    def __init__(self, hass: HomeAssistant, charger: dict) -> None:
        super().__init__(hass, charger)
        self.device_id: str | None = None

    def required_entities(self) -> list[tuple[str, str | None]]:
        return [("consigne d'ampérage (capteur dynamic_charger_limit)", self.current), ("statut", self.status_entity)]

    def status(self) -> str | None:
        value = super().status()
        return value.replace(" ", "_").replace("-", "_") if value else None

    # Its switch (when chosen) only says whether the charger is enabled, not whether it charges: the status alone
    def is_charging(self) -> bool:
        return self.status() in self.CHARGING_STATUSES

    def is_running(self) -> bool:
        return self.status() in self.RUNNING_STATUSES

    def _device(self) -> str:
        """The device of the station in Home Assistant (its actions are called on it), from one of its entities."""
        if self.device_id is None:
            from homeassistant.helpers import entity_registry as er

            registry = er.async_get(self.hass)
            for entity_id in (self.status_entity, self.current, self.switch):
                entry = registry.async_get(entity_id) if entity_id else None
                if entry is not None and entry.device_id:
                    self.device_id = entry.device_id
                    break
        if self.device_id is None:
            raise RuntimeError("appareil Easee introuvable : choisissez des entités de l'intégration Easee")
        return self.device_id

    async def _call(self, service: str, **data) -> None:
        await self.hass.services.async_call("easee", service, {"device_id": self._device(), **data}, blocking=True)

    async def start(self) -> None:
        # The charger disabled (its switch "is_enabled", when chosen): enabled first
        if self.switch and self.switch_on() is False:
            await super().start()
        known = self.current_a()
        if known is not None and known < self.START_MIN_CURRENT:
            await self.set_current(self.START_MIN_CURRENT)
        command = "start" if self.status() in ("awaiting_authorization", "awaiting_authentication") else "resume"
        await self._call("action_command", action_command=command)

    async def stop(self) -> None:
        await self._call("action_command", action_command="pause")

    async def set_current(self, amperes: int) -> None:
        await self._call("set_charger_dynamic_limit", current=amperes)

    def _phase_sensor(self) -> str | None:
        """Its "phase mode" sensor, when the member enabled it (off by default in the integration)."""
        from homeassistant.helpers import entity_registry as er

        entries = er.async_entries_for_device(er.async_get(self.hass), self._device())
        return next((e.entity_id for e in entries if e.platform == "easee" and e.translation_key == "phase_mode"), None)

    def phase_mode(self) -> str | None:
        # An attribute of its status sensor (config.phaseMode: 1 locked to one phase, 2 automatic, 3 locked to three)
        state = self.hass.states.get(self.status_entity) if self.status_entity else None
        value = state.attributes.get("config_phaseMode") if state is not None else None
        try:
            if value is not None:
                return self.PHASE_MODES.get(int(value))
        except (TypeError, ValueError):
            return None
        try:
            return {"single": "1_phase", "auto": "auto_phase", "three": "3_phase"}.get(self._state(self._phase_sensor()))
        except Exception:  # noqa: BLE001 - no device, no registry: not known
            return None

    async def restore_phases(self, mode: str) -> None:
        # Only once a charge is over: nothing to pause
        await self._call("set_charger_phase_mode", phase_mode=mode)

    async def set_phases(self, phases: int) -> None:
        mode = self.PHASE_MODES[phases]
        # While the car charges: paused, switched, resumed
        running = self.is_running()
        if running:
            await self._call("action_command", action_command="pause")
            await asyncio.sleep(self.PHASE_PAUSE_SECONDS)
        await self._call("set_charger_phase_mode", phase_mode=mode)
        if running:
            await asyncio.sleep(self.PHASE_SWITCH_SECONDS)
            await self._call("action_command", action_command="resume")
            await asyncio.sleep(self.PHASE_RESUME_SECONDS)
            # A station that asks for an authorization again opens the session with "start"
            if self.status() in ("awaiting_authorization", "awaiting_authentication"):
                await self._call("action_command", action_command="start")


DRIVERS: dict[str, type[ChargerDriver]] = {
    "wallbox": WallboxDriver,
    "easee": EaseeDriver,
}


def driver_for(hass: HomeAssistant, charger: dict, brand: str | None) -> ChargerDriver | None:
    """The driver of the brand of the station, None when there is none (or no switch to drive, for a brand that needs one)."""
    driver = DRIVERS.get(brand or "")
    if driver is None or (driver.NEEDS_SWITCH and not charger.get(CONF_CHARGER_SWITCH_ENTITY)):
        return None
    return driver(hass, charger)
