"""Lecture régulière des séances sur le site pro, gardées en mémoire sur le disque.

Si le site ou Internet ne répond plus, les dernières séances connues continuent de servir (aussi après un redémarrage) :
seuls les billets vendus ne bougent plus.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import ErreurCle, ErreurSite, SitePro
from .const import APRES_DEFAUT, AVANCE_DEFAUT, DOMAIN, INTERVALLE_MINUTES

_LOGGER = logging.getLogger(__name__)


def memoire(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Fichier .storage/cityclub_pro.<entrée> : séances et réglages (avant, après)."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}")


def lire_seances(brut: Any) -> list[Seance]:
    """Séances du site (ou de la mémoire), triées par début ; les lignes illisibles sont ignorées."""
    l: list[Seance] = []
    for s in brut if isinstance(brut, list) else []:
        if not isinstance(s, dict):
            continue
        debut = dt_util.parse_datetime(str(s.get("debut", "")))
        fin = dt_util.parse_datetime(str(s.get("fin", "")))
        if not debut or not fin:
            continue
        l.append(Seance(s, _debut=debut, _fin=max(fin, debut + timedelta(minutes=1))))
    l.sort(key=lambda x: x.debut)
    return l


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
        self._memoire = memoire(hass, entry.entry_id)
        self._brut: list[dict[str, Any]] | None = None   # dernières séances reçues, telles quelles
        self.lu: datetime | None = None                  # quand elles ont été reçues
        self.hors_ligne = False                          # vrai quand on travaille avec la mémoire
        self.avance = AVANCE_DEFAUT
        self.apres = APRES_DEFAUT
        self.force_fin: datetime | None = None           # heure de fin de la séance forcée (climat.py)
        self.actions: list[dict[str, str]] = []
        self.lecture: dict[str, Any] | None = None   # lecture en cours sur le serveur de la salle
        self.lecture_locale = False   # vrai quand l'intégration lit le TMS elle-même : le site ne la remplace plus

    def maj_lecture(self, lecture: dict[str, Any] | None) -> None:
        """Lecture lue directement sur le TMS : les capteurs se mettent à jour sans attendre le site."""
        self.lecture = lecture
        self.async_update_listeners()

    async def _async_setup(self) -> None:
        """Au démarrage : relit la mémoire avant le premier appel au site."""
        m = await self._memoire.async_load() or {}
        if isinstance(m.get("seances"), list):
            self._brut = m["seances"]
            self.lu = dt_util.parse_datetime(str(m.get("lu", "")))
        self.avance = int(m.get("avance", AVANCE_DEFAUT))
        self.apres = int(m.get("apres", APRES_DEFAUT))
        self.force_fin = dt_util.parse_datetime(str(m.get("force_fin") or ""))

    async def _enregistrer(self) -> None:
        await self._memoire.async_save({
            "seances": self._brut, "lu": self.lu.isoformat() if self.lu else None, "avance": self.avance, "apres": self.apres,
            "force_fin": self.force_fin.isoformat() if self.force_fin else None,
        })

    async def regler(self, nom: str, minutes: int) -> None:
        """Change « avance » ou « apres » (minutes) ; les capteurs suivent tout de suite."""
        setattr(self, nom, minutes)
        await self._enregistrer()
        self.async_update_listeners()

    async def regler_fin(self, fin: datetime | None) -> None:
        """Garde l'heure de fin de la séance forcée."""
        if fin != self.force_fin:
            self.force_fin = fin
            await self._enregistrer()

    def _de_memoire(self, raison: str) -> list[Seance]:
        """Le site ne répond pas : on continue avec les dernières séances connues."""
        if not self.hors_ligne:
            _LOGGER.warning("%s : séances gardées en mémoire (lues le %s)", raison, self.lu)
        self.hors_ligne = True
        if not self.lecture_locale:
            self.lecture = None
        return lire_seances(self._brut)

    async def _async_update_data(self) -> list[Seance]:
        try:
            d = await self.site.seances()
        except ErreurCle as err:
            if self._brut is None:
                raise ConfigEntryAuthFailed("Le site refuse la clé") from err
            self.config_entry.async_start_reauth(self.hass)   # demande la nouvelle clé sans arrêter le chauffage
            return self._de_memoire("Le site refuse la clé")
        except ErreurSite as err:
            if self._brut is None:
                raise UpdateFailed(f"Site pro injoignable : {err}") from err
            return self._de_memoire(f"Site pro injoignable ({err})")
        if not isinstance(d.get("seances"), list):
            if self._brut is None:
                raise UpdateFailed("Réponse du site sans séances")
            return self._de_memoire("Réponse du site sans séances")
        if self.hors_ligne:
            _LOGGER.warning("Site pro de nouveau joignable")
        self.hors_ligne = False
        self.actions = [a for a in d.get("actions", []) if isinstance(a, dict)]
        if not self.lecture_locale:
            self.lecture = d.get("lecture") if isinstance(d.get("lecture"), dict) else None
            # pendant une lecture : relire chaque minute (pause, saut, fin) ; sinon toutes les 5 minutes
            actif = bool(self.lecture and self.lecture.get("etat") in ("PLAY", "PAUSE", "PRET"))
            self.update_interval = timedelta(minutes=1 if actif else INTERVALLE_MINUTES)
        change = d["seances"] != self._brut
        self._brut, self.lu = d["seances"], dt_util.utcnow()
        if change:   # n'écrit sur le disque que si quelque chose a changé
            await self._enregistrer()
        return lire_seances(self._brut)
