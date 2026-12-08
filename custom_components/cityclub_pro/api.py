"""Échanges avec le site pro (salle/ha.php)."""

from __future__ import annotations

from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession


class ErreurCle(Exception):
    """Le site refuse la clé."""


class ErreurSite(Exception):
    """Le site ne répond pas comme prévu."""


class SitePro:
    """Client du point d'accès salle/ha.php."""

    def __init__(self, hass: HomeAssistant, url: str, cle: str) -> None:
        self._session = async_get_clientsession(hass)
        self._url = url.rstrip("/") + "/salle/ha.php"
        self._relais = url.rstrip("/") + "/copies/relais.php"
        self._entetes = {"X-HA-Cle": cle}

    async def _appel(self, methode: str, corps: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            async with self._session.request(
                methode, self._url, json=corps, headers=self._entetes, timeout=aiohttp.ClientTimeout(total=20)
            ) as r:
                if r.status == 403:
                    raise ErreurCle
                donnees = await r.json(content_type=None)
                if r.status >= 400:
                    raise ErreurSite(str(donnees.get("erreur", r.status)) if isinstance(donnees, dict) else str(r.status))
                if not isinstance(donnees, dict):
                    raise ErreurSite("réponse inattendue")
                return donnees
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise ErreurSite(str(err)) from err

    async def seances(self) -> dict[str, Any]:
        """Séances des 7 prochains jours et boutons de la page Salle."""
        return await self._appel("GET")

    async def envoyer(self, **corps: Any) -> None:
        """Envoie des états ou l'adresse du webhook au site."""
        await self._appel("POST", corps)

    async def relais(self, gz: bytes, format_: str) -> dict[str, Any]:
        """Envoie une réponse brute du TMS, compressée, au relais du site (copies/relais.php), comme le faisait le Mac mini."""
        entetes = {**self._entetes, "X-Format": format_, "Content-Encoding-Relais": "gzip", "Content-Type": "application/octet-stream"}
        return await self._poster_relais(data=gz, headers=entetes)

    async def relais_erreur(self, erreur: str) -> dict[str, Any]:
        """Signale au site que la liste des CPL n'a pas pu être lue (message affiché sur la page Copies)."""
        return await self._poster_relais(json={"version": 1, "erreur": erreur[:300]}, headers=self._entetes)

    async def _poster_relais(self, **kw: Any) -> dict[str, Any]:
        try:
            async with self._session.post(self._relais, timeout=aiohttp.ClientTimeout(total=60), **kw) as r:
                if r.status == 403:
                    raise ErreurSite("le relais du site refuse la clé (site pas encore à jour ?)")
                d = await r.json(content_type=None)
                if r.status >= 400 or not isinstance(d, dict):
                    raise ErreurSite(str(d.get("erreur", r.status)) if isinstance(d, dict) else str(r.status))
                return d
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise ErreurSite(str(err)) from err
