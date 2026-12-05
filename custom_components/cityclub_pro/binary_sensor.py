"""« Chauffage demandé » : allumé de « début − avance » jusqu'à la fin de la séance."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from . import EntreeCityClub
from .const import AVANCE_DEFAUT, CONF_AVANCE
from .entite import EntiteCityClub
from .sensor import blocs_chauffage


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    avance = int(entry.options.get(CONF_AVANCE, AVANCE_DEFAUT))
    ajouter([ChauffageDemande(entry.runtime_data.coordinateur, "chauffage_demande", avance)])


class ChauffageDemande(EntiteCityClub, BinarySensorEntity):
    """Le chauffage doit tourner : une séance commence bientôt ou est en cours."""

    _attr_translation_key = "chauffage_demande"
    _attr_device_class = BinarySensorDeviceClass.HEAT

    def __init__(self, coordinateur, cle: str, avance: int) -> None:
        super().__init__(coordinateur, cle)
        self._avance = avance
        self._minuteur = None

    @property
    def is_on(self) -> bool:
        maintenant = dt_util.now()
        return any(a <= maintenant < b for a, b in blocs_chauffage(self.coordinator.data or [], self._avance))

    def _prochain_changement(self) -> datetime | None:
        maintenant = dt_util.now()
        bornes = [t for a, b in blocs_chauffage(self.coordinator.data or [], self._avance) for t in (a, b) if t > maintenant]
        return min(bornes) if bornes else None

    @callback
    def _programmer(self) -> None:
        """L'état change à heure fixe, entre deux lectures du site : on se réveille pile à ce moment."""
        if self._minuteur:
            self._minuteur()
            self._minuteur = None
        t = self._prochain_changement()
        if t:
            self._minuteur = async_track_point_in_time(self.hass, self._reveil, t + timedelta(seconds=1))

    @callback
    def _reveil(self, _: datetime) -> None:
        self._minuteur = None
        self.async_write_ha_state()
        self._programmer()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._programmer()
        super()._handle_coordinator_update()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._programmer()
        self.async_on_remove(lambda: self._minuteur and self._minuteur())
