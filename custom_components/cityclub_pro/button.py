"""Boutons + et − du volume du CP750 (0,1 par appui) et préréglage 1 de la matrice HDMI."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import EntreeCityClub
from .entite_cp750 import EntiteCP750, EntiteMatrice


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    if c := entry.runtime_data.cp750:
        ajouter([PasCP750(c, "volume_plus", 1, "mdi:volume-plus"), PasCP750(c, "volume_moins", -1, "mdi:volume-minus")])
    if m := entry.runtime_data.matrice:
        ajouter([PresetMatrice(m, "preset")])


class PasCP750(EntiteCP750, ButtonEntity):
    def __init__(self, coordinateur, cle: str, delta: int, icone: str) -> None:
        super().__init__(coordinateur, cle)
        self._delta = delta
        self._attr_icon = icone

    async def async_press(self) -> None:
        await self.coordinator.pas(self._delta)


class PresetMatrice(EntiteMatrice, ButtonEntity):
    _attr_icon = "mdi:video-switch-outline"

    async def async_press(self) -> None:
        await self.coordinator.preset()
