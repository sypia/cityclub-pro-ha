"""CityClub pro : séances du site pro dans Home Assistant, et boutons de la page Salle.

- Lit les séances sur le site (salle/ha.php) toutes les 5 minutes et les garde en mémoire : sans Internet, tout continue.
- Dit s'il y a une séance (chauffage, ventilation…) et si le projecteur du hall doit être allumé (remplace Node-RED).
- Crée son propre webhook. Avec Home Assistant Cloud (Nabu Casa), crée son adresse publique
  et l'envoie au site : les boutons de la page Salle arrivent ici sans rien recopier.
- Chaque appui déclenche l'événement « cityclub_pro_action » (action, par, le), à utiliser
  dans une automatisation.
- Envoie au site l'état de quelques entités choisies (température, chauffage…).
- Pilote le processeur son Dolby CP750 en direct (volume, entrée), aussi depuis les boutons du site
  (actions cp750_plus, cp750_moins, cp750_dcp, cp750_hdmi, cp750_volume_38…).
- Pilote la matrice HDMI (une entrée par sortie : hall, bar, salle, cabine ; préréglage 1),
  aussi depuis le site (actions matrice_hall_03, matrice_preset…).
- Règle le chauffage de la salle depuis le site : température des séances, séance forcée avec heure de fin (climat.py).
- Envoie au site le volume, l'entrée du son et les sorties de la matrice dès qu'ils changent.
- Lit le TMS en direct sur le réseau de la cabine, si son adresse et son compte sont réglés (tms.py) :
  état de lecture toutes les 30 s (réglable) et liste des CPL toutes les 15 min, transmis au site.
  Remplace les relais du Mac mini. Le bouton « Relire le TMS » de la page Copies envoie l'action tms_relire.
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
from .climat import Climat, ErreurClimat
from .const import CONF_CLE, CONF_CP750, CONF_ENTITES, CONF_URL, CONF_WEBHOOK_ID, CP750_DEFAUT, CP750_PORT, CONF_MATRICE, MATRICE_DEFAUT, MATRICE_PORT, DOMAIN, EVENEMENT_ACTION
from .const import CONF_TMS, CONF_TMS_COMPTE, CONF_TMS_LECTURE, CONF_TMS_LISTE, CONF_TMS_MDP, TMS_LECTURE_DEFAUT, TMS_LISTE_DEFAUT
from .coordinator import CoordinateurSeances, memoire
from .cp750 import CP750, CoordinateurCP750, ErreurCP750
from .matrice import SORTIES, CoordinateurMatrice, ErreurMatrice, Matrice
from .tms import TMS, RelaisTMS

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CALENDAR, Platform.SENSOR, Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SELECT, Platform.BUTTON]
ACTION_VALIDE = re.compile(r"^[a-z0-9_]{1,40}$")


@dataclass
class Donnees:
    """Ce que l'intégration garde pendant qu'elle tourne."""

    coordinateur: CoordinateurSeances
    site: SitePro
    cp750: CoordinateurCP750 | None = None
    matrice: CoordinateurMatrice | None = None
    relais: RelaisTMS | None = None
    climat: Climat | None = None
    fin: list[Callable[[], None]] = field(default_factory=list)


type EntreeCityClub = ConfigEntry[Donnees]


async def async_setup_entry(hass: HomeAssistant, entry: EntreeCityClub) -> bool:
    """Démarre l'intégration."""
    site = SitePro(hass, entry.data[CONF_URL], entry.data[CONF_CLE])
    coordinateur = CoordinateurSeances(hass, entry, site)
    await coordinateur.async_config_entry_first_refresh()
    entry.runtime_data = Donnees(coordinateur, site)
    hote = str(entry.options.get(CONF_CP750, CP750_DEFAUT)).strip()
    if hote:
        h, _, p = hote.partition(":")   # « hôte » ou « hôte:port »
        entry.runtime_data.cp750 = CoordinateurCP750(hass, entry, CP750(h, int(p) if p.isdigit() else CP750_PORT))
        await entry.runtime_data.cp750.async_refresh()   # sans bloquer le démarrage si le CP750 ne répond pas
    hote = str(entry.options.get(CONF_MATRICE, MATRICE_DEFAUT)).strip()
    if hote:
        h, _, p = hote.partition(":")
        entry.runtime_data.matrice = CoordinateurMatrice(hass, entry, Matrice(h, int(p) if p.isdigit() else MATRICE_PORT))
        await entry.runtime_data.matrice.async_refresh()
    entry.runtime_data.climat = Climat(hass, coordinateur)
    o = entry.options
    if str(o.get(CONF_TMS, "")).strip() and o.get(CONF_TMS_COMPTE) and o.get(CONF_TMS_MDP):
        relais = RelaisTMS(
            hass, TMS(hass, str(o[CONF_TMS]), str(o[CONF_TMS_COMPTE]), str(o[CONF_TMS_MDP])), site, coordinateur.maj_lecture,
            int(o.get(CONF_TMS_LECTURE, TMS_LECTURE_DEFAUT)), int(o.get(CONF_TMS_LISTE, TMS_LISTE_DEFAUT)),
        )
        coordinateur.lecture_locale = True
        coordinateur.lecture = None
        entry.runtime_data.relais = relais
        relais.demarrer()
        entry.runtime_data.fin.append(relais.arreter)

    # Webhook propre à l'intégration (identifiant créé à l'installation)
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id:
        webhook_id = webhook.async_generate_id()
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_WEBHOOK_ID: webhook_id})
    async def recevoir(hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        return await _recevoir_action(hass, entry, request)

    webhook.async_register(
        hass, DOMAIN, "CityClub pro", webhook_id, recevoir, local_only=False, allowed_methods=["POST"]
    )
    entry.runtime_data.fin.append(lambda: webhook.async_unregister(hass, webhook_id))
    await _publier_webhook(hass, entry, webhook_id)

    entry.async_on_unload(entry.add_update_listener(_options_changees))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _suivre_entites(hass, entry)   # après les plateformes : leurs entités existent déjà
    _pousser_appareils(hass, entry)
    entry.runtime_data.climat.demarrer()
    entry.runtime_data.fin.append(entry.runtime_data.climat.arreter)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EntreeCityClub) -> bool:
    """Arrête l'intégration."""
    for f in entry.runtime_data.fin:
        f()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Supprime la mémoire et l'adresse publique du webhook quand l'intégration est retirée."""
    await memoire(hass, entry.entry_id).async_remove()
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if webhook_id and "cloud" in hass.config.components:
        from homeassistant.components import cloud  # noqa: PLC0415

        try:
            await cloud.async_delete_cloudhook(hass, webhook_id)
        except Exception:  # noqa: BLE001 — le webhook est déjà parti ou le cloud est absent
            pass


async def _options_changees(hass: HomeAssistant, entry: EntreeCityClub) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _recevoir_action(hass: HomeAssistant, entry: EntreeCityClub, request: web.Request) -> web.Response:
    """Appui sur un bouton de la page Salle : déclenche l'événement cityclub_pro_action (et pilote le CP750 si c'est une action cp750_…)."""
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
    if action.startswith("cp750_"):
        return await _action_cp750(entry, action)
    if action.startswith("matrice_"):
        return await _action_matrice(entry, action)
    if action.startswith("climat_"):
        return await _action_climat(entry, action)
    if action == "tms_relire":
        r = entry.runtime_data.relais
        if r is None:
            return web.json_response({"erreur": "Le TMS n'est pas réglé dans l'intégration Home Assistant."}, status=503)
        # la liste prend quelques secondes : on répond tout de suite, le site la reçoit dès qu'elle est lue
        entry.async_create_background_task(hass, r.lire_liste(), "cityclub_pro_tms_liste")
        return web.json_response({"ok": True})
    return web.Response(status=200)


async def _action_cp750(entry: EntreeCityClub, action: str) -> web.Response:
    """Actions du site pour le CP750 ; la réponse donne le volume et l'entrée après la commande."""
    c = entry.runtime_data.cp750
    if c is None:
        return web.json_response({"erreur": "CP750 pas réglé dans l'intégration"}, status=503)
    try:
        if action == "cp750_plus":
            await c.pas(1)
        elif action == "cp750_moins":
            await c.pas(-1)
        elif action in ("cp750_dcp", "cp750_hdmi"):
            await c.entree(action[6:].upper())
        elif m := re.fullmatch(r"cp750_volume_(\d{1,3})", action):
            await c.volume(int(m.group(1)))
        elif action != "cp750_lire":
            return web.json_response({"erreur": "action inconnue"}, status=400)
        else:
            await c.async_refresh()
    except ErreurCP750:
        return web.json_response({"erreur": "Le CP750 ne répond pas."}, status=502)
    d = c.data or {}
    return web.json_response({"fader": d.get("fader"), "entree": d.get("entree"), "mesures": c.mesures})


async def _action_climat(entry: EntreeCityClub, action: str) -> web.Response:
    """Actions du site pour le chauffage ; la réponse donne l'état après la commande."""
    c = entry.runtime_data.climat
    if c is None or c.data is None:
        return web.json_response({"erreur": "Le thermostat ne répond pas."}, status=503)
    try:
        if not await c.executer(action):
            return web.json_response({"erreur": "action inconnue"}, status=400)
    except ErreurClimat as err:
        _LOGGER.warning("Chauffage : %s", err)
        return web.json_response({"erreur": "Le chauffage n'a pas accepté la commande."}, status=502)
    return web.json_response({"climat": c.data})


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
            if eid.startswith("light.") and e.state in ("on", "off"):
                # variateur (ex. Shelly 0-10 V d'une vanne) : son pourcentage plutôt que on/off
                b = e.attributes.get("brightness") if e.state == "on" else 0
                etats[nom] = f"{round((b or 0) * 100 / 255)} %" if b is not None else e.state
            else:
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


async def _action_matrice(entry: EntreeCityClub, action: str) -> web.Response:
    """Actions du site pour la matrice (matrice_hall_03, matrice_preset, matrice_lire) ; la réponse donne les sorties après la commande."""
    c = entry.runtime_data.matrice
    if c is None:
        return web.json_response({"erreur": "Matrice pas réglée dans l'intégration"}, status=503)
    try:
        if action == "matrice_preset":
            await c.preset()
        elif action == "matrice_lire":
            await c.async_refresh()
        elif (m := re.fullmatch(r"matrice_([a-z]+)_(\d{2})", action)) and m.group(1) in SORTIES:
            await c.choisir(m.group(1), m.group(2))
        else:
            return web.json_response({"erreur": "action inconnue"}, status=400)
    except ValueError:
        return web.json_response({"erreur": "Entrée pas permise sur cette sortie."}, status=400)
    except ErreurMatrice:
        return web.json_response({"erreur": "La matrice ne répond pas."}, status=502)
    return web.json_response({"sorties": c.data or {}, "mesures": c.mesures})


def _pousser_appareils(hass: HomeAssistant, entry: EntreeCityClub) -> None:
    """Envoie au site le son, la matrice et le chauffage dès qu'ils changent (réglés en cabine, dans l'appli ou depuis le site)."""
    deja: dict[str, Any] = {}

    def suivre(nom: str, coord: Any) -> None:
        @callback
        def maj() -> None:
            if not coord.last_update_success or not coord.data or deja.get(nom) == coord.data:
                return
            deja[nom] = dict(coord.data)

            async def envoyer() -> None:
                try:
                    await entry.runtime_data.site.envoyer(**{nom: deja[nom]})
                except ErreurSite as err:
                    _LOGGER.debug("%s pas envoyé au site : %s", nom, err)

            entry.async_create_background_task(hass, envoyer(), f"cityclub_pro_{nom}")

        entry.runtime_data.fin.append(coord.async_add_listener(maj))
        maj()

    def climat() -> None:
        d = entry.runtime_data.climat.data
        if d is None or deja.get("climat") == d:
            return

        async def envoyer() -> None:
            try:
                await entry.runtime_data.site.envoyer(climat=d)
                deja["climat"] = d   # noté seulement si le site l'a reçu : sinon renvoyé au prochain changement
            except ErreurSite as err:
                _LOGGER.debug("Chauffage pas envoyé au site : %s", err)

        entry.async_create_background_task(hass, envoyer(), "cityclub_pro_climat")

    entry.runtime_data.climat.ecouteurs.append(climat)
    if entry.runtime_data.cp750:
        suivre("son", entry.runtime_data.cp750)
    if entry.runtime_data.matrice:
        suivre("matrice", entry.runtime_data.matrice)
