"""Capteurs calculés depuis les séances : « Mode séance », « Projecteur hall » et « Chauffage demandé ».

« Mode séance » et « Projecteur hall » reprennent le calcul que faisait Node-RED, avec les mêmes identifiants.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from . import EntreeCityClub
from .const import CAPACITE
from .coordinator import Seance
from .entite import EntiteCityClub
from .sensor import blocs_chauffage

MIN = timedelta(minutes=1)
HALL_AVANT, HALL_AVANT_CONCERT = 30 * MIN, 60 * MIN   # allumé avant la séance
HALL_DEBUT = 5 * MIN                                  # éteint après le début (reste allumé pendant un film et concert)
HALL_APRES, HALL_APRES_CONCERT = 30 * MIN, 90 * MIN   # éteint après la fin


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    c = entry.runtime_data.coordinateur
    ajouter([ModeSeance(c, "mode_seance"), ProjecteurHall(c, "projecteur_hall"), ChauffageDemande(c, "chauffage_demande")])


def est_concert(s: Seance) -> bool:
    """Titre « Film et concert : … », majuscules ou non."""
    return str(s.get("titre", "")).casefold().startswith("film et concert")


def spectateurs(s: Seance) -> int:
    """Billets vendus + places réservées hors vente (salle moins jauge). Séance sans places : salle pleine, faute de mieux."""
    return int(s.get("vendus") or 0) + max(0, CAPACITE - int(s.get("jauge") or 0))


def hall_allume(seances: list[Seance], t: datetime) -> bool:
    """Le projecteur du hall doit-il être allumé à l'instant t ?"""
    if any(s.debut - (HALL_AVANT_CONCERT if est_concert(s) else HALL_AVANT) <= t < s.debut for s in seances):
        return True
    if en_cours := [s for s in seances if s.debut <= t < s.fin]:
        s = en_cours[-1]
        return est_concert(s) or t < s.debut + HALL_DEBUT
    if finies := [s for s in seances if s.fin <= t]:
        s = max(finies, key=lambda x: x.fin)
        return t < s.fin + (HALL_APRES_CONCERT if est_concert(s) else HALL_APRES)
    return False


class CapteurSeances(EntiteCityClub, BinarySensorEntity):
    """Capteur qui change à heure fixe, entre deux lectures du site : on se réveille pile à ces moments."""

    def __init__(self, coordinateur, cle: str) -> None:
        super().__init__(coordinateur, cle)
        self._attr_translation_key = cle
        self._minuteur = None

    @property
    def _seances(self) -> list[Seance]:
        return self.coordinator.data or []

    def _instants(self) -> list[datetime]:
        """Moments où l'état peut changer."""
        raise NotImplementedError

    @callback
    def _arreter(self) -> None:
        if self._minuteur:
            self._minuteur()
            self._minuteur = None

    @callback
    def _programmer(self) -> None:
        self._arreter()
        maintenant = dt_util.now()
        if futurs := [t for t in self._instants() if t > maintenant]:
            self._minuteur = async_track_point_in_time(self.hass, self._reveil, min(futurs) + timedelta(seconds=1))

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
        self.async_on_remove(self._arreter)


class ModeSeance(CapteurSeances):
    """Allumé de « début − avant » à « fin + après », avec la séance et ses spectateurs en attributs."""

    _attr_icon = "mdi:movie-play"

    def __init__(self, coordinateur, cle: str) -> None:
        super().__init__(coordinateur, cle)
        self.entity_id = "binary_sensor.mode_seance"   # identifiant utilisé par les automatisations de la salle

    def _bornes(self, s: Seance) -> tuple[datetime, datetime]:
        return s.debut - self.coordinator.avance * MIN, s.fin + self.coordinator.apres * MIN

    def _instants(self) -> list[datetime]:
        return [t for s in self._seances for t in self._bornes(s)]

    def _seance(self) -> Seance | None:
        """Séance concernée ; si deux se suivent de près, la plus tardive (comme Node-RED)."""
        t = dt_util.now()
        l = [s for s in self._seances if (b := self._bornes(s))[0] <= t < b[1]]
        return l[-1] if l else None

    @property
    def is_on(self) -> bool:
        return self._seance() is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._seance()
        return {
            "titre": s.get("titre") if s else None, "debut": s.debut.isoformat() if s else None, "fin": s.fin.isoformat() if s else None,
            "spectateurs": spectateurs(s) if s else 0, "hors_ligne": self.coordinator.hors_ligne,
        }


class ProjecteurHall(CapteurSeances):
    """Le projecteur du hall doit être allumé."""

    _attr_icon = "mdi:projector"

    def __init__(self, coordinateur, cle: str) -> None:
        super().__init__(coordinateur, cle)
        self.entity_id = "binary_sensor.projecteur_hall"

    def _instants(self) -> list[datetime]:
        return [t for s in self._seances for t in (
            s.debut - (HALL_AVANT_CONCERT if est_concert(s) else HALL_AVANT), s.debut, s.debut + HALL_DEBUT,
            s.fin, s.fin + (HALL_APRES_CONCERT if est_concert(s) else HALL_APRES),
        )]

    @property
    def is_on(self) -> bool:
        return hall_allume(self._seances, dt_util.now())


class ChauffageDemande(CapteurSeances):
    """Comme « Mode séance », mais s'arrête à la fin de la séance."""

    _attr_device_class = BinarySensorDeviceClass.HEAT

    def _instants(self) -> list[datetime]:
        return [t for b in blocs_chauffage(self._seances, self.coordinator.avance) for t in b]

    @property
    def is_on(self) -> bool:
        maintenant = dt_util.now()
        return any(a <= maintenant < b for a, b in blocs_chauffage(self._seances, self.coordinator.avance))
