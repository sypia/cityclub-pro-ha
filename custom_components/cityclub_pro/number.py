"""Volume du CP750 (0 à 10, par pas de 0,1)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import EntreeCityClub
from .entite_cp750 import EntiteCP750


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    if entry.runtime_data.cp750:
        ajouter([VolumeCP750(entry.runtime_data.cp750, "volume")])


class VolumeCP750(EntiteCP750, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 0.1
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:volume-high"

    @property
    def native_value(self) -> float | None:
        f = (self.coordinator.data or {}).get("fader")
        return None if f is None else f / 10

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.volume(round(value * 10))
