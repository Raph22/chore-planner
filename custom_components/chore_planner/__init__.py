"""The Chore Planner integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import ChorePlannerCoordinator
from .services import async_setup_services, async_unload_services
from .store import ChorePlannerStore

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["binary_sensor", "button", "calendar", "select", "sensor"]

type ChorePlannerConfigEntry = ConfigEntry[ChorePlannerRuntimeData]


@dataclass
class ChorePlannerRuntimeData:
    """Runtime data for the Chore Planner integration."""

    store: ChorePlannerStore
    coordinator: ChorePlannerCoordinator


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Chore Planner integration."""
    await async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ChorePlannerConfigEntry) -> bool:
    """Set up Chore Planner from a config entry."""
    await async_setup_services(hass)

    store = ChorePlannerStore(hass)
    await store.async_load()

    # Runtime state initialization is handled by the coordinator's
    # _async_update_data on first refresh (and every subsequent refresh).
    coordinator = ChorePlannerCoordinator(hass, store, entry)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = ChorePlannerRuntimeData(store=store, coordinator=coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Reload integration when options change
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    return True


async def _async_options_updated(hass: HomeAssistant, entry: ChorePlannerConfigEntry) -> None:
    """Reload the integration when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ChorePlannerConfigEntry) -> bool:
    """Unload a Chore Planner config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.store.async_save()
        remaining_entries = [
            existing
            for existing in hass.config_entries.async_entries(DOMAIN)
            if existing is not entry
        ]
        if not remaining_entries:
            await async_unload_services(hass)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ChorePlannerConfigEntry) -> None:
    """Clean up storage when the integration is removed."""
    if hasattr(entry, "runtime_data") and entry.runtime_data:
        await entry.runtime_data.store.async_remove()
    else:
        store = ChorePlannerStore(hass)
        await store.async_remove()
