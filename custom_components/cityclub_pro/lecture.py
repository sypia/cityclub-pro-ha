"""Capteurs de la lecture en cours sur le serveur de la salle (TMS lu par l'intégration, ou par le relais cabine via le site), et liste des CPL."""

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


class ListeCpl(EntiteCityClub, SensorEntity):
    """Dernière liste des CPL lue sur le TMS et reçue par le site (vide si aucune depuis le démarrage)."""

    _attr_translation_key = "liste_cpl"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinateur, cle: str, relais) -> None:
        super().__init__(coordinateur, cle)
        self._relais = relais
        self._ok: datetime | None = None

    @property
    def native_value(self) -> datetime | None:
        v = self._relais.liste.get("le")
        if isinstance(v, str):
            self._ok = dt_util.parse_datetime(v)
        return self._ok   # un échec garde l'heure de la dernière liste réussie

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        l = self._relais.liste
        return {"cpls": l.get("cpls"), "cases": l.get("cases"), "erreur": l.get("erreur"), "duree_s": l.get("duree"), "dernier_essai": l.get("essai") or l.get("le")}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._relais.ecouteurs_liste.append(self.async_write_ha_state)
        self.async_on_remove(lambda: self._relais.ecouteurs_liste.remove(self.async_write_ha_state))
