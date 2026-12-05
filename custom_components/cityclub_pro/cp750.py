"""Processeur son Dolby CP750 : commandes texte en TCP (port 61408), comme le faisait le flux Node-RED.

- Lit le volume (cp750.sys.fader ?) et l'entrée (cp750.sys.input_mode ?) toutes les 30 secondes,
  et juste après chaque commande.
- Volume : valeur entière de 0 à 100 sur le CP750 (38 = 3,8 sur l'afficheur).
- Entrées connues : dig_1 = DCP, dig_4 = HDMI.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CP750_PORT

_LOGGER = logging.getLogger(__name__)

ENTREES = {"dig_1": "DCP", "dig_4": "HDMI"}
CODES = {v: k for k, v in ENTREES.items()}


class ErreurCP750(Exception):
    """Le CP750 ne répond pas."""


class CP750:
    """Une connexion par commande, une commande à la fois."""

    def __init__(self, hote: str, port: int = CP750_PORT) -> None:
        self.hote = hote
        self.port = port
        self._verrou = asyncio.Lock()

    async def commande(self, texte: str) -> str | None:
        """Envoie une commande et rend la valeur de la réponse (« cp750.sys.fader 38 » → « 38 »), ou None."""
        cle = texte.split(" ")[0]
        async with self._verrou:
            try:
                lecteur, ecrivain = await asyncio.wait_for(asyncio.open_connection(self.hote, self.port), 5)
            except (OSError, TimeoutError) as err:
                raise ErreurCP750(f"connexion impossible : {err}") from err
            try:
                ecrivain.write((texte + "\n").encode())
                await ecrivain.drain()
                fin = asyncio.get_running_loop().time() + 3
                while (reste := fin - asyncio.get_running_loop().time()) > 0:
                    try:
                        ligne = await asyncio.wait_for(lecteur.readline(), reste)
                    except TimeoutError:
                        break
                    if not ligne:
                        break
                    morceaux = ligne.decode(errors="replace").strip().split(" ")
                    if morceaux[0] == cle and len(morceaux) > 1:
                        return morceaux[1]
                    if morceaux[0].startswith("cp750.sys.") and cle.startswith("cp750.ctrl."):
                        return morceaux[1] if len(morceaux) > 1 else None
                return None
            except OSError as err:
                raise ErreurCP750(str(err)) from err
            finally:
                ecrivain.close()
                try:
                    await ecrivain.wait_closed()
                except OSError:
                    pass


class CoordinateurCP750(DataUpdateCoordinator[dict]):
    """Volume (0 à 100) et entrée du CP750."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, cp: CP750) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name="CP750", update_interval=timedelta(seconds=30))
        self.cp = cp
        self.mesures: dict = {}

    async def _async_update_data(self) -> dict:
        try:
            fader = await self.cp.commande("cp750.sys.fader ?")
            entree = await self.cp.commande("cp750.sys.input_mode ?")
        except ErreurCP750 as err:
            raise UpdateFailed(str(err)) from err
        return {
            "fader": int(fader) if fader is not None and fader.lstrip("-").isdigit() else None,
            "entree": entree,
        }

    async def envoyer(self, texte: str) -> None:
        """Envoie une commande puis relit l'état aussitôt (le site attend la réponse pour afficher le vrai volume)."""
        t0 = time.monotonic()
        try:
            await self.cp.commande(texte)
        except ErreurCP750 as err:
            _LOGGER.warning("CP750 : « %s » pas envoyé (%s)", texte, err)
            raise
        t1 = time.monotonic()
        await asyncio.sleep(0.2)
        await self.async_refresh()
        self.mesures = {"commande": round(t1 - t0, 2), "relecture": round(time.monotonic() - t1, 2)}

    async def volume(self, fader: int) -> None:
        await self.envoyer(f"cp750.sys.fader {max(0, min(100, int(fader)))}")

    async def pas(self, delta: int) -> None:
        await self.envoyer(f"cp750.ctrl.fader_delta {int(delta)}")

    async def entree(self, nom: str) -> None:
        if nom not in CODES:
            raise ValueError(nom)
        await self.envoyer(f"cp750.sys.input_mode {CODES[nom]}")
