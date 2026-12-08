"""Lecture directe du TMS CinemaNext (réseau local de la cabine), à la place des relais du Mac mini.

- Toutes les 30 secondes (réglable) : l'état de lecture du serveur de la salle (rest/monitoring/get_information).
  Les capteurs Lecture, Début du film, Générique et Fin sont calculés ici, sans passer par le site.
  L'état brut part au site quand il change, sinon toutes les 2 minutes en séance et toutes les 4 minutes au repos.
- Toutes les 15 minutes (réglable), et sur demande depuis la page Copies : la liste des CPL
  (rest/content-management/list_cpls), envoyée telle quelle au site, seulement si elle est complète.

Une seule session TMS à la fois (verrou) : connexion, lecture, déconnexion, avec le compte de consultation.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import gzip
import json
import logging
import re
import time
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.util import dt as dt_util

from .api import ErreurSite, SitePro

_LOGGER = logging.getLogger(__name__)

LECTURE = "monitoring/get_information"
LISTE = "content-management/list_cpls"
MUET = 300                      # sans nouvelles du TMS depuis 5 minutes : lecture « inconnu »
ENVOI_SEANCE = 120              # envoi de l'état au site pendant une séance, même sans changement
ENVOI_REPOS = 240               # et le reste du temps (le site affiche « pas de nouvelles » après 5 minutes)
DELAI_LISTE = 180               # la liste peut être longue : jusqu'à 3 minutes

CUE_DEBUT = re.compile(r"salle\s*(off|relax)|light\s*(off|relax)", re.I)
CUE_GENERIQUE = re.compile(r"salle\s*(dia|on)|light\s*(dia|on)", re.I)


class ErreurTMS(Exception):
    """Le TMS ne répond pas comme prévu."""


class TMS:
    """Client du TMS : une session (connexion, lectures, déconnexion) à la fois."""

    def __init__(self, hass: HomeAssistant, adresse: str, compte: str, mdp: str) -> None:
        a = adresse.strip().rstrip("/")
        self._url = a if a.startswith(("http://", "https://")) else "http://" + a
        self._compte, self._mdp = compte, mdp
        # le TMS a une adresse IP : sans « unsafe », aiohttp refuserait son cookie de session
        self._session = async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar(unsafe=True))
        self._verrou = asyncio.Lock()

    async def lire(self, chemin: str, delai: float) -> bytes:
        """Réponse brute d'une adresse rest/… du TMS."""
        async with self._verrou:
            self._session.cookie_jar.clear()
            try:
                async with self._session.get(
                    f"{self._url}/tms/proxy/login/", timeout=aiohttp.ClientTimeout(total=20),
                    headers={"action": "login", "login": self._compte, "password": self._mdp, "originalUrl": "/tmsdaemon-ymagis/login/"},
                ) as r:
                    if (await r.text()).strip() != "logged":
                        raise ErreurTMS("Connexion au TMS refusée")
                async with self._session.get(
                    f"{self._url}/tms/proxy/rest/{chemin}", timeout=aiohttp.ClientTimeout(total=delai),
                    headers={"Accept": "application/json, text/plain, */*", "If-Modified-Since": "0", "originalUrl": f"/tmsdaemon-ymagis/rest/{chemin}"},
                ) as r:
                    if r.status != 200:
                        raise ErreurTMS(f"Le TMS a répondu {r.status}")
                    return await r.read()
            except TimeoutError as err:
                raise ErreurTMS(f"Le TMS n'a pas répondu à temps ({chemin})") from err
            except aiohttp.ClientError as err:
                raise ErreurTMS(f"TMS injoignable : {err}") from err
            finally:
                try:
                    async with self._session.get(
                        f"{self._url}/tms/proxy/logout/", timeout=aiohttp.ClientTimeout(total=10),
                        headers={"action": "logout", "originalUrl": "/tmsdaemon-ymagis/logout/"},
                    ):
                        pass
                except (aiohttp.ClientError, TimeoutError):
                    pass


def _txt(v: Any, n: int = 200) -> str:
    return str(v if v is not None else "").strip()[:n]


def resume_lecture(j: dict[str, Any], recu: float) -> dict[str, Any]:
    """Même calcul que le site (copies/tms.php, tms_lecture_depuis_brut, et salle_lecture_ha) pour les capteurs."""
    booth = (j.get("boothStatus") or [{}])[0] or {}
    sms = (booth.get("smsStatuses") or [{}])[0] or {}
    p = sms.get("SMSPlayingStatus") or {}
    etat = _txt(p.get("playbackState"), 20).upper() or "STOP"
    mesure = int(p["updated"]) / 1000 if isinstance(p.get("updated"), (int, float)) else recu
    position, duree = int(p.get("splPosition") or 0), int(p.get("splDuration") or 0)
    spl_id, spl_nom = _txt(p.get("splId"), 40), _txt(p.get("splName"))
    film: dict[str, Any] | None = None
    debut_film: int | None = None
    generique: int | None = None
    for d in (p.get("currentSpl") or {}).get("datas") or []:
        if not isinstance(d, dict):
            continue
        e = {"nom": _txt(d.get("name")), "type": _txt(d.get("contentKind"), 10), "debut": int(d.get("position") or 0), "duree": int(d.get("duration") or 0)}
        # début du film : première cue qui éteint la salle ou la passe en relax
        if debut_film is None:
            for ev in d.get("events") or []:
                if CUE_DEBUT.search(str(ev.get("eventName") or "")):
                    debut_film = e["debut"] + int(ev.get("offset") or 0)
                    break
        if e["type"] == "FTR" and film is None:
            film = e
            # cue de lumière dans la seconde moitié du film : le repère de générique saisi en cabine
            for ev in d.get("events") or []:
                off = int(ev.get("offset") or 0)
                if off > e["duree"] / 2 and CUE_GENERIQUE.search(str(ev.get("eventName") or "")):
                    generique = e["debut"] + off
                    break
    # marqueurs saisis dans le TMS (en ms), s'il y en a pour cette playlist
    for s in (sms.get("loadedSpls") or {}).get("spls") or []:
        if s.get("id") != spl_id:
            continue
        m = s.get("macroMarker") or {}
        if (m.get("startEnd") or -1) > 0 and generique is None:
            generique = int(m["startEnd"]) // 1000
        if (m.get("startMovie") or -1) > 0 and debut_film is None:
            debut_film = int(m["startMovie"]) // 1000
    if debut_film is None and film:
        debut_film = film["debut"]
    # pause avant le début du film : la séance est chargée et attend (pas une vraie pause)
    if etat == "PAUSE" and debut_film is not None and position < debut_film:
        etat = "PRET"
    actif = etat in ("PLAY", "PAUSE", "PRET") and duree > 0
    joue = actif and etat == "PLAY"
    base = mesure - position   # heure de départ de la playlist, si elle joue sans pause

    def heure(pos: int | None) -> str | None:
        return dt_util.utc_from_timestamp(base + pos).isoformat() if joue and pos is not None else None

    return {
        "etat": etat, "playlist": spl_nom if actif else None, "film": film["nom"] if actif and film else None,
        "position": round(position + (time.time() - mesure if joue else 0)) if actif else None,
        "duree": duree if actif else None, "debut": heure(0), "debut_film": heure(debut_film),
        "generique": heure(generique), "fin": heure(duree), "lu": dt_util.utc_from_timestamp(recu).isoformat(),
        "_signature": f"{_txt(p.get('playbackState'), 20)} {spl_id}",
    }


class RelaisTMS:
    """Lit le TMS à intervalles réguliers, met à jour les capteurs de lecture et alimente le site."""

    def __init__(self, hass: HomeAssistant, tms: TMS, site: SitePro, maj_lecture: Callable[[dict[str, Any] | None], None],
                 intervalle_lecture: int, intervalle_liste: int) -> None:
        self.hass, self.tms, self.site = hass, tms, site
        self._maj_lecture = maj_lecture
        self._il, self._iliste = intervalle_lecture, intervalle_liste
        self._envoi: tuple[float, str] = (0.0, "")
        self._dernier_ok = 0.0
        self._liste_en_cours = False
        self.liste: dict[str, Any] = {}       # dernier passage de la liste : le, cpls, erreur
        self.ecouteurs_liste: list[Callable[[], None]] = []
        self.fin: list[Callable[[], None]] = []

    def demarrer(self) -> None:
        self.fin.append(async_track_time_interval(self.hass, self._lecture, timedelta(seconds=self._il), name="cityclub_pro_tms_lecture"))
        self.fin.append(async_track_time_interval(self.hass, self._liste_planifiee, timedelta(minutes=self._iliste), name="cityclub_pro_tms_liste"))
        self.fin.append(async_call_later(self.hass, 5, self._lecture))
        self.fin.append(async_call_later(self.hass, 60, self._liste_planifiee))   # premier passage peu après le démarrage

    def arreter(self) -> None:
        for f in self.fin:
            f()
        self.fin.clear()

    # ---------- Lecture en cours ----------
    async def _lecture(self, *_: Any) -> None:
        maintenant = time.time()
        try:
            brut = await self.tms.lire(LECTURE, 20)
            j = json.loads(brut)
            if not isinstance(j, dict):
                raise ErreurTMS("réponse inattendue")
        except (ErreurTMS, ValueError) as err:
            _LOGGER.debug("Lecture du TMS impossible : %s", err)
            if self._dernier_ok and maintenant - self._dernier_ok > MUET:
                self._maj_lecture({"etat": "INCONNU", "lu": dt_util.utc_from_timestamp(self._dernier_ok).isoformat()})
            return
        self._dernier_ok = maintenant
        r = resume_lecture(j, maintenant)
        sig = r.pop("_signature")
        self._maj_lecture(r)
        # vers le site : au changement, sinon toutes les 2 min en séance et 4 min au repos
        limite = ENVOI_SEANCE if r["etat"] in ("PLAY", "PAUSE", "PRET") else ENVOI_REPOS
        if sig != self._envoi[1] or maintenant - self._envoi[0] >= limite:
            try:
                await self.site.relais(gzip.compress(brut), "tms-lecture")
                self._envoi = (maintenant, sig)
            except ErreurSite as err:
                _LOGGER.debug("Lecture pas envoyée au site : %s", err)

    # ---------- Liste des CPL ----------
    async def _liste_planifiee(self, *_: Any) -> None:
        await self.lire_liste()

    async def lire_liste(self) -> None:
        """Lit la liste des CPL et l'envoie au site ; un seul passage à la fois."""
        if self._liste_en_cours:
            return
        self._liste_en_cours = True
        debut = time.time()
        try:
            try:
                brut = await self.tms.lire(LISTE, DELAI_LISTE)
                l = json.loads(brut)   # échoue si la liste est arrivée coupée
                if not isinstance(l, list):
                    raise ErreurTMS("Liste des CPL illisible")
            except ValueError:
                erreur = "Liste des CPL incomplète ou illisible"
            except ErreurTMS as err:
                erreur = str(err)
            else:
                erreur = None
            try:
                if erreur:
                    await self.site.relais_erreur(erreur)
                    self.liste = {"le": None, "essai": dt_util.utcnow().isoformat(), "erreur": erreur, "duree": round(time.time() - debut, 1)}
                else:
                    rep = await self.site.relais(gzip.compress(brut), "tms-brut")
                    self.liste = {"le": dt_util.utcnow().isoformat(), "cpls": rep.get("cpls"), "cases": rep.get("cases"),
                                  "erreur": rep.get("erreur"), "duree": round(time.time() - debut, 1)}
            except ErreurSite as err:
                self.liste = {"le": None, "essai": dt_util.utcnow().isoformat(), "erreur": f"Site : {err}"}
            if self.liste.get("erreur"):
                _LOGGER.warning("Liste des CPL : %s", self.liste["erreur"])
        finally:
            self._liste_en_cours = False
            for f in self.ecouteurs_liste:
                f()


def dernier_passage(relais: RelaisTMS) -> datetime | None:
    v = relais.liste.get("le")
    return dt_util.parse_datetime(v) if isinstance(v, str) else None
