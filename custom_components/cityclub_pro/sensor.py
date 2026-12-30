"""Capteurs : prochaine séance et début du prochain préchauffage."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EntreeCityClub
from .coordinator import Seance
from .entite import EntiteCityClub
from .lecture import HeureLecture, Lecture, ListeCpl


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    c = entry.runtime_data.coordinateur
    ajouter([
        ProchaineSeance(c, "prochaine_seance"), ProchainPrechauffage(c, "prochain_prechauffage"),
        Lecture(c, "lecture"), HeureLecture(c, "debut_film", "debut_film"),
        HeureLecture(c, "generique", "generique"), HeureLecture(c, "fin_lecture", "fin"),
    ])
    if entry.runtime_data.relais:   # TMS lu par l'intégration
        ajouter([ListeCpl(c, "liste_cpl", entry.runtime_data.relais)])


def blocs_chauffage(seances: list[Seance], avance: int, apres: int = 0) -> list[tuple[datetime, datetime]]:
    """Périodes de chauffage : de « début − avance » à « fin + après », les périodes qui se touchent fusionnées."""
    blocs: list[list[datetime]] = []
    for s in seances:
        debut, fin = s.debut - timedelta(minutes=avance), s.fin + timedelta(minutes=apres)
        if blocs and debut <= blocs[-1][1]:
            blocs[-1][1] = max(blocs[-1][1], fin)
        else:
            blocs.append([debut, fin])
    return [(a, b) for a, b in blocs]


class ProchaineSeance(EntiteCityClub, SensorEntity):
    """Début de la prochaine séance (ou de celle en cours), avec titre et billets en attributs."""

    _attr_translation_key = "prochaine_seance"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def _seance(self) -> Seance | None:
        maintenant = dt_util.now()
        return next((s for s in self.coordinator.data or [] if s.fin > maintenant), None)

    @property
    def native_value(self) -> datetime | None:
        s = self._seance()
        return s.debut if s else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._seance()
        if not s:
            return {}
        return {
            "titre": s.get("titre"), "fin": s.fin.isoformat(), "privee": bool(s.get("privee")),
            "rubriques": s.get("rubriques", []), "vendus": s.get("vendus"), "jauge": s.get("jauge"),
            "hors_ligne": self.coordinator.hors_ligne, "lu": self.coordinator.lu.isoformat() if self.coordinator.lu else None,
        }


class ProchainPrechauffage(EntiteCityClub, SensorEntity):
    """Début du prochain préchauffage (ou de celui en cours)."""

    _attr_translation_key = "prochain_prechauffage"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def _bloc(self) -> tuple[datetime, datetime] | None:
        maintenant = dt_util.now()
        return next((b for b in blocs_chauffage(self.coordinator.data or [], self.coordinator.avance) if b[1] > maintenant), None)

    @property
    def native_value(self) -> datetime | None:
        b = self._bloc()
        return b[0] if b else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self._bloc()
        return {"avance_minutes": self.coordinator.avance, **({"fin": b[1].isoformat()} if b else {})}
