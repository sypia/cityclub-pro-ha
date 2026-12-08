"""Lecture régulière des séances sur le site pro."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import ErreurCle, ErreurSite, SitePro
from .const import DOMAIN, INTERVALLE_MINUTES

_LOGGER = logging.getLogger(__name__)


class Seance(dict):
    """Une séance, avec début et fin en datetime."""

    @property
    def debut(self) -> datetime:
        return self["_debut"]

    @property
    def fin(self) -> datetime:
        return self["_fin"]


class CoordinateurSeances(DataUpdateCoordinator[list[Seance]]):
    """Récupère les séances toutes les 5 minutes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, site: SitePro) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=timedelta(minutes=INTERVALLE_MINUTES)
        )
        self.site = site
        self.actions: list[dict[str, str]] = []
        self.lecture: dict[str, Any] | None = None   # lecture en cours sur le serveur de la salle
        self.lecture_locale = False   # vrai quand l'intégration lit le TMS elle-même : le site ne la remplace plus

    def maj_lecture(self, lecture: dict[str, Any] | None) -> None:
        """Lecture lue directement sur le TMS : les capteurs se mettent à jour sans attendre le site."""
        self.lecture = lecture
        self.async_update_listeners()

    async def _async_update_data(self) -> list[Seance]:
        try:
            d = await self.site.seances()
        except ErreurCle as err:
            raise ConfigEntryAuthFailed("Le site refuse la clé") from err
        except ErreurSite as err:
            raise UpdateFailed(f"Site pro injoignable : {err}") from err
        self.actions = [a for a in d.get("actions", []) if isinstance(a, dict)]
        if not self.lecture_locale:
            self.lecture = d.get("lecture") if isinstance(d.get("lecture"), dict) else None
            # pendant une lecture : relire chaque minute (pause, saut, fin) ; sinon toutes les 5 minutes
            actif = bool(self.lecture and self.lecture.get("etat") in ("PLAY", "PAUSE", "PRET"))
            self.update_interval = timedelta(minutes=1 if actif else INTERVALLE_MINUTES)
        l: list[Seance] = []
        for s in d.get("seances", []):
            debut = dt_util.parse_datetime(str(s.get("debut", "")))
            fin = dt_util.parse_datetime(str(s.get("fin", "")))
            if not debut or not fin:
                continue
            l.append(Seance(s, _debut=debut, _fin=max(fin, debut + timedelta(minutes=1))))
        l.sort(key=lambda x: x.debut)
        return l
