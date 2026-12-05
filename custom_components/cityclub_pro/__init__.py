"""CityClub pro : séances du site pro dans Home Assistant, et boutons de la page Salle.

- Lit les séances sur le site (salle/ha.php) toutes les 5 minutes.
- Crée son propre webhook. Avec Home Assistant Cloud (Nabu Casa), crée son adresse publique
  et l'envoie au site : les boutons de la page Salle arrivent ici sans rien recopier.
- Chaque appui déclenche l'événement « cityclub_pro_action » (action, par, le), à utiliser
  dans une automatisation.
- Envoie au site l'état de quelques entités choisies (température, chauffage…).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import re
from typing import Any

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .api import ErreurSite, SitePro
from .const import CONF_CLE, CONF_ENTITES, CONF_URL, CONF_WEBHOOK_ID, DOMAIN, EVENEMENT_ACTION
from .coordinator import CoordinateurSeances

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CALENDAR, Platform.SENSOR, Platform.BINARY_SENSOR]
ACTION_VALIDE = re.compile(r"^[a-z0-9_]{1,40}$")


@dataclass
class Donnees:
    """Ce que l'intégration garde pendant qu'elle tourne."""

    coordinateur: CoordinateurSeances
    site: SitePro
    fin: list[Callable[[], None]] = field(default_factory=list)


type EntreeCityClub = ConfigEntry[Donnees]


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub) -> bool:
    """Démarre l'intégration."""
    site = SitePro(hass, entry.data[CONF_URL], entry.data[CONF_CLE])
    coordinateur = CoordinateurSeances(hass, entry, site)
    await coordinateur.async_config_entry_first_refresh()
    entry.runtime_data = Donnees(coordinateur, site)

    # Webhook propre à l'intégration (identifiant créé à l'installation)
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id:
        webhook_id = webhook.async_generate_id()
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_WEBHOOK_ID: webhook_id})
    webhook.async_register(
        hass, DOMAIN, "CityClub pro", webhook_id, _recevoir_action, local_only=False, allowed_methods=["POST"]
    )
    entry.runtime_data.fin.append(lambda: webhook.async_unregister(hass, webhook_id))
    await _publier_webhook(hass, entry, webhook_id)

    entry.async_on_unload(entry.add_update_listener(_options_changees))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _suivre_entites(hass, entry)   # après les plateformes : leurs entités existent déjà
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EntreeCityClub) -> bool:
    """Arrête l'intégration."""
    for f in entry.runtime_data.fin:
        f()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Supprime l'adresse publique du webhook quand l'intégration est retirée."""
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if webhook_id and "cloud" in hass.config.components:
        from homeassistant.components import cloud  # noqa: PLC0415

        try:
            await cloud.async_delete_cloudhook(hass, webhook_id)
        except Exception:  # noqa: BLE001 — le webhook est déjà parti ou le cloud est absent
            pass


async def _options_changees(hass: HomeAssistant, entry: EntreeCityClub) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _recevoir_action(hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
    """Appui sur un bouton de la page Salle : déclenche l'événement cityclub_pro_action."""
    try:
        d = await request.json()
    except ValueError:
        return web.Response(status=400)
    action = str(d.get("action", "")) if isinstance(d, dict) else ""
    if not ACTION_VALIDE.match(action):
        return web.Response(status=400)
    hass.bus.async_fire(
        EVENEMENT_ACTION, {"action": action, "par": str(d.get("par", ""))[:60], "le": d.get("le")}
    )
    return web.Response(status=200)


async def _publier_webhook(hass: HomeAssistant, entry: EntreeCityClub, webhook_id: str) -> None:
    """Avec Home Assistant Cloud : crée l'adresse publique du webhook et l'envoie au site."""
    if "cloud" not in hass.config.components:
        _LOGGER.warning("Home Assistant Cloud absent : les boutons de la page Salle ne pourront pas arriver ici")
        return
    from homeassistant.components import cloud  # noqa: PLC0415

    async def essayer(*_: Any) -> None:
        if not (cloud.async_active_subscription(hass) and cloud.async_is_connected(hass)):
            return
        try:
            url = await cloud.async_get_or_create_cloudhook(hass, webhook_id)
            await entry.runtime_data.site.envoyer(webhook=url)
        except (ErreurSite, Exception) as err:  # noqa: BLE001
            _LOGGER.warning("Adresse du webhook pas envoyée au site : %s", err)

    await essayer()
    # Le cloud peut se connecter après le démarrage : on réessaie à la connexion
    entry.runtime_data.fin.append(cloud.async_listen_connection_change(hass, essayer))


def _suivre_entites(hass: HomeAssistant, entry: EntreeCityClub) -> None:
    """Envoie au site l'état des entités choisies, 10 s après un changement."""
    entites: list[str] = list(entry.options.get(CONF_ENTITES, []))
    attente: list[Callable[[], None]] = []

    async def envoyer(*_: Any) -> None:
        attente.clear()
        etats: dict[str, Any] = {}
        for eid in entites:
            e = hass.states.get(eid)
            if e is None:
                continue
            nom = str(e.attributes.get("friendly_name", eid))
            unite = e.attributes.get("unit_of_measurement")
            etats[nom] = f"{e.state} {unite}" if unite else e.state
        try:
            await entry.runtime_data.site.envoyer(etats=etats)
        except ErreurSite as err:
            _LOGGER.debug("États pas envoyés : %s", err)

    @callback
    def changement(_: Event) -> None:
        if not attente:
            attente.append(async_call_later(hass, 10, envoyer))

    entry.runtime_data.fin.append(lambda: [f() for f in attente])
    if entites:
        entry.runtime_data.fin.append(async_track_state_change_event(hass, entites, changement))
    entry.async_create_background_task(hass, envoyer(), "cityclub_pro_etats")
