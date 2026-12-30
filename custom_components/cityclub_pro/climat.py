"""Chauffage de la salle réglé depuis le site : température des séances, et séance forcée avec une heure de fin.

- La température des séances est le préréglage « confort » du thermostat : elle reste jusqu'au prochain changement.
- La séance forcée est l'interrupteur input_boolean.mode_seance_force ; son heure de fin est gardée sur le disque avec les séances :
  elle s'applique même sans Internet ou après un redémarrage.
- L'état (température, mode, ventilation, vanne…) est envoyé au site quand il change.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import re
from typing import Any

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_point_in_time, async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .coordinator import CoordinateurSeances

_LOGGER = logging.getLogger(__name__)

THERMOSTAT = "climate.thermostat_cinema"
FORCE = "input_boolean.mode_seance_force"
SEANCE = "binary_sensor.mode_seance"
VENTILATION = "switch.ventilation"
VANNE = "light.vanne_chauffage"
CONFORT = "comfort"
ACTION = re.compile(r"climat_(?:(lire|auto|force)|cible_(\d{3})|force_([01]\d|2[0-3])([0-5]\d))")


class ErreurClimat(Exception):
    """Le thermostat ou la séance forcée ne répond pas."""


class Climat:
    """État et réglages du chauffage de la salle."""

    def __init__(self, hass: HomeAssistant, coordinateur: CoordinateurSeances) -> None:
        self.hass, self._c = hass, coordinateur
        self._minuteur: Callable[[], None] | None = None
        self._annonce: Callable[[], None] | None = None
        self.ecouteurs: list[Callable[[], None]] = []
        self.fin: list[Callable[[], None]] = []

    def demarrer(self) -> None:
        self.fin.append(async_track_state_change_event(self.hass, [THERMOSTAT, FORCE, SEANCE, VENTILATION, VANNE], self._changement))
        self.fin.append(async_at_started(self.hass, self._au_demarrage))

    def arreter(self) -> None:
        for f in self.fin:
            f()
        self.fin.clear()
        for f in (self._minuteur, self._annonce):
            if f:
                f()
        self._minuteur = self._annonce = None

    # ---------- État ----------
    @property
    def data(self) -> dict[str, Any] | None:
        """Ce que le site affiche ; None tant que le thermostat n'est pas là."""
        t = self.hass.states.get(THERMOSTAT)
        if t is None or t.attributes.get("comfort_temp") is None:
            return None
        a = t.attributes

        def allume(eid: str) -> bool | None:
            e = self.hass.states.get(eid)
            return e.state == "on" if e and e.state in ("on", "off") else None

        v = self.hass.states.get(VANNE)
        vanne = None
        if v and v.state in ("on", "off"):
            vanne = round((v.attributes.get("brightness") or 0) * 100 / 255) if v.state == "on" else 0
        temp = a.get("current_temperature")
        fin = self._c.force_fin
        return {
            "cible": float(a["comfort_temp"]), "min": float(a.get("min_temp", 16)), "max": float(a.get("max_temp", 24)),
            "temperature": round(float(temp), 1) if temp is not None else None,
            "force": allume(FORCE), "fin": fin.isoformat() if fin else None,
            "seance": allume(SEANCE), "ventilation": allume(VENTILATION), "vanne": vanne,
        }

    @callback
    def _changement(self, e: Event) -> None:
        nouveau, ancien = e.data["new_state"], e.data["old_state"]
        # séance forcée coupée (site, HA, calendrier ou séance de la billetterie) : l'heure de fin n'a plus de sens
        if e.data["entity_id"] == FORCE and nouveau and nouveau.state == "off" and ancien and ancien.state == "on" and self._c.force_fin:
            self.hass.async_create_task(self._regler_fin(None))
        self._annoncer()

    @callback
    def _annoncer(self) -> None:
        """Prévient (le site) 2 s après un changement, pour grouper ceux qui se suivent."""
        if self._annonce:
            return

        @callback
        def dire(_: datetime) -> None:
            self._annonce = None
            for f in list(self.ecouteurs):
                f()

        self._annonce = async_call_later(self.hass, 2, dire)

    # ---------- Heure de fin de la séance forcée ----------
    async def _au_demarrage(self, _: HomeAssistant) -> None:
        f = self.hass.states.get(FORCE)
        if self._c.force_fin and f and f.state == "off":
            await self._regler_fin(None)
        self._programmer()
        self._annoncer()

    async def _regler_fin(self, fin: datetime | None) -> None:
        await self._c.regler_fin(fin)
        self._programmer()
        self._annoncer()

    @callback
    def _programmer(self) -> None:
        if self._minuteur:
            self._minuteur()
            self._minuteur = None
        if self._c.force_fin:   # une heure déjà passée (HA était arrêté) s'applique tout de suite
            self._minuteur = async_track_point_in_time(self.hass, self._terminer, max(self._c.force_fin, dt_util.utcnow() + timedelta(seconds=1)))

    async def _terminer(self, _: datetime) -> None:
        self._minuteur = None
        try:
            await self._forcer(False)
        except ErreurClimat as err:
            _LOGGER.error("Fin de la séance forcée impossible : %s", err)
            return
        await self._regler_fin(None)

    # ---------- Commandes ----------
    async def _appeler(self, domaine: str, service: str, **donnees: Any) -> None:
        try:
            await self.hass.services.async_call(domaine, service, donnees, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            raise ErreurClimat(str(err)) from err

    async def _forcer(self, oui: bool) -> None:
        if self.hass.states.get(FORCE) is None:
            raise ErreurClimat("séance forcée introuvable")
        await self._appeler("input_boolean", "turn_on" if oui else "turn_off", **{ATTR_ENTITY_ID: FORCE})

    async def cible(self, degres: float) -> None:
        """Température des séances ; appliquée tout de suite si une séance (ou le forcé) est en cours."""
        d = self.data
        if d is None:
            raise ErreurClimat("thermostat introuvable")
        degres = min(max(degres, d["min"]), d["max"])
        await self._appeler("smart_thermostat", "set_preset_temp", **{ATTR_ENTITY_ID: THERMOSTAT, "comfort_temp": degres})
        if self.hass.states.get(THERMOSTAT).attributes.get("preset_mode") == CONFORT:   # sinon la consigne garde l'ancienne valeur
            await self._appeler("climate", "set_preset_mode", **{ATTR_ENTITY_ID: THERMOSTAT, "preset_mode": CONFORT})

    async def executer(self, action: str) -> bool:
        """Actions du site : climat_cible_215 (21,5°), climat_force, climat_force_1700, climat_auto, climat_lire. Faux si inconnue."""
        m = ACTION.fullmatch(action)
        if not m:
            return False
        mot, dixiemes, h, mn = m.groups()
        if dixiemes:
            await self.cible(int(dixiemes) / 10)
        elif mot == "auto":
            await self._forcer(False)
            await self._regler_fin(None)
        elif mot == "force" or h:
            fin = None
            if h:   # prochaine fois qu'il est cette heure-là
                maintenant = dt_util.now()
                fin = maintenant.replace(hour=int(h), minute=int(mn), second=0, microsecond=0)
                if fin <= maintenant:
                    fin += timedelta(days=1)
            await self._forcer(True)
            await self._regler_fin(fin)
        return True
