"""Capteurs de la lecture en cours sur le serveur de la salle (TMS, lu par le relais cabine et transmis par le site)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.util import dt as dt_util

from .entite import EntiteCityClub

ETATS = {"PLAY": "lecture", "PRET": "prete", "PAUSE": "pause", "STOP": "arret"}


class Lecture(EntiteCityClub, SensorEntity):
    """En lecture, prête (chargée, en pause avant le film), en pause, arrêté, ou inconnu si le relais ne donne plus de nouvelles."""

    _attr_translation_key = "lecture"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["lecture", "prete", "pause", "arret", "inconnu"]

    @property
    def native_value(self) -> str:
        l = self.coordinator.lecture
        return ETATS.get((l or {}).get("etat", ""), "inconnu") if l else "inconnu"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        l = self.coordinator.lecture or {}
        return {k: l.get(k) for k in ("playlist", "film", "position", "duree", "lu")}


class HeureLecture(EntiteCityClub, SensorEntity):
    """Heure d'un moment de la séance en cours : début du film, générique ou fin (vide si rien ne joue)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinateur, cle: str, champ: str) -> None:
        super().__init__(coordinateur, cle)
        self._champ = champ
        self._attr_translation_key = cle

    @property
    def native_value(self) -> datetime | None:
        v = (self.coordinator.lecture or {}).get(self._champ)
        return dt_util.parse_datetime(v) if isinstance(v, str) else None
