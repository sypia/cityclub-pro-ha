"""Entrée du CP750 (DCP ou HDMI) et sorties de la matrice HDMI (Hall, Bar, Salle, Cabine)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import EntreeCityClub
from .cp750 import ENTREES
from .entite_cp750 import EntiteCP750, EntiteMatrice
from .matrice import ENTREES as ENTREES_MATRICE, SORTIES


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    if entry.runtime_data.cp750:
        ajouter([EntreeCP750(entry.runtime_data.cp750, "entree")])
    if m := entry.runtime_data.matrice:
        ajouter([SortieMatrice(m, s) for s in SORTIES])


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


class SortieMatrice(EntiteMatrice, SelectEntity):
    """Une sortie de la matrice : l'entrée qu'elle montre, parmi celles permises."""

    _attr_icon = "mdi:video-switch"

    def __init__(self, coordinateur, sortie: str) -> None:
        super().__init__(coordinateur, sortie)
        self._sortie = sortie
        self._attr_options = [ENTREES_MATRICE[n] for n in SORTIES[sortie][1]]

    @property
    def current_option(self) -> str | None:
        v = (self.coordinator.data or {}).get(self._sortie)
        return v if v in self._attr_options else None

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.choisir(self._sortie, option)
