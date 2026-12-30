"""Volume du CP750 (0 à 10, par pas de 0,1), et minutes de chauffage avant et après une séance."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import EntreeCityClub
from .entite import EntiteCityClub
from .entite_cp750 import EntiteCP750


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    c = entry.runtime_data.coordinateur
    ajouter([MinutesSeance(c, "avance", 240), MinutesSeance(c, "apres", 120)])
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


class MinutesSeance(EntiteCityClub, NumberEntity):
    """« Avant la séance » et « Après la séance » : gardés avec les séances en mémoire."""

    _attr_native_min_value = 0
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinateur, cle: str, maximum: int) -> None:
        super().__init__(coordinateur, cle)
        self._cle = cle
        self._attr_translation_key = cle
        self._attr_native_max_value = maximum
        self._attr_icon = "mdi:timer" if cle == "avance" else "mdi:timer-off"

    @property
    def native_value(self) -> int:
        return getattr(self.coordinator, self._cle)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.regler(self._cle, int(value))
