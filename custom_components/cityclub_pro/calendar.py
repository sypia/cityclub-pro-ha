"""Calendrier des séances du CityClub."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EntreeCityClub
from .coordinator import Seance
from .entite import EntiteCityClub


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub, ajouter: AddEntitiesCallback) -> None:
    ajouter([CalendrierSeances(entry.runtime_data.coordinateur, "seances")])


def _evenement(s: Seance) -> CalendarEvent:
    infos = []
    if s.get("privee"):
        infos.append("Séance privée")
    if s.get("rubriques"):
        infos.append(", ".join(str(r) for r in s["rubriques"]))
    infos.append(f"{s.get('vendus', 0)} / {s.get('jauge', 0)} billets")
    return CalendarEvent(
        start=dt_util.as_local(s.debut), end=dt_util.as_local(s.fin), summary=str(s.get("titre", "Séance")),
        description=" · ".join(infos), uid=str(s.get("id") or s.debut.isoformat()),
    )


class CalendrierSeances(EntiteCityClub, CalendarEntity):
    """Séances des 7 prochains jours (privées comprises)."""

    _attr_translation_key = "seances"

    @property
    def event(self) -> CalendarEvent | None:
        maintenant = dt_util.now()
        for s in self.coordinator.data or []:
            if s.fin > maintenant:
                return _evenement(s)
        return None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        return [_evenement(s) for s in self.coordinator.data or [] if s.fin > start_date and s.debut < end_date]
