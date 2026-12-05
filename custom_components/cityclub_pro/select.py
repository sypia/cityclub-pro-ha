"""Entrée du CP750 (DCP ou HDMI)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import EntreeCityClub
from .cp750 import ENTREES
from .entite_cp750 import EntiteCP750


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    if entry.runtime_data.cp750:
        ajouter([EntreeCP750(entry.runtime_data.cp750, "entree")])


class EntreeCP750(EntiteCP750, SelectEntity):
    _attr_options = list(ENTREES.values())
    _attr_icon = "mdi:video-input-hdmi"

    @property
    def current_option(self) -> str | None:
        return ENTREES.get((self.coordinator.data or {}).get("entree") or "")

    @property
    def extra_state_attributes(self) -> dict:
        return {"code": (self.coordinator.data or {}).get("entree")}

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.entree(option)
