"""Matrice HDMI (Telnet, port 23), comme le faisait le flux Node-RED « Matrice HDMI ».

- « OUT01FR03 » : la sortie 01 prend l'entrée 03 ; « PRESET01APPLY » : préréglage 1 ;
  « STATUS » : tableau sortie → entrée, relu toutes les minutes et juste après chaque commande.
- Chaque sortie a sa propre liste d'entrées permises.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import time
import re

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import MATRICE_PORT

_LOGGER = logging.getLogger(__name__)

ENTREES = {"01": "HDMI SCENE", "02": "HDMI REGIE", "03": "DIA SPOTIFY", "04": "MEDIA PLAYER",
           "05": "MAC MINI", "06": "DIAGONAL", "07": "TMS", "08": "CAM"}
NUMEROS = {v: k for k, v in ENTREES.items()}
# sortie : (numéro sur la matrice, entrées permises)
SORTIES = {
    "hall": ("01", ["01", "02", "03", "04"]),
    "bar": ("02", ["01", "02", "03", "04", "08"]),
    "salle": ("05", ["01", "02", "03", "04"]),
    "cabine": ("06", ["01", "02", "03", "04", "05", "06", "07", "08"]),
}
LIGNE = re.compile(r"^\s*(\d{2})\s+(\d{2})\b")


class ErreurMatrice(Exception):
    """La matrice ne répond pas."""


class Matrice:
    def __init__(self, hote: str, port: int = MATRICE_PORT) -> None:
        self.hote = hote
        self.port = port
        self._verrou = asyncio.Lock()

    async def commande(self, texte: str, attente: float = 1.5, assez=None) -> str:
        """Envoie une commande et rend tout ce que la matrice répond pendant « attente » secondes (elle ne marque pas la fin)."""
        async with self._verrou:
            try:
                lecteur, ecrivain = await asyncio.wait_for(asyncio.open_connection(self.hote, self.port), 5)
            except (OSError, TimeoutError) as err:
                raise ErreurMatrice(f"connexion impossible : {err}") from err
            morceaux: list[bytes] = []
            try:
                ecrivain.write((texte + "\r").encode())
                await ecrivain.drain()
                fin = asyncio.get_running_loop().time() + attente
                while (reste := fin - asyncio.get_running_loop().time()) > 0:
                    try:
                        m = await asyncio.wait_for(lecteur.read(4096), reste)
                    except TimeoutError:
                        break
                    if not m:
                        break
                    morceaux.append(m)
                    if assez and assez(b"".join(morceaux).decode(errors="replace")):
                        break   # tout ce qu'il faut est arrivé : pas besoin d'attendre la fin du délai
            except OSError as err:
                raise ErreurMatrice(str(err)) from err
            finally:
                ecrivain.close()
                try:
                    await ecrivain.wait_closed()
                except OSError:
                    pass
            return b"".join(morceaux).decode(errors="replace")


def lire_statut(texte: str) -> dict[str, str | None]:
    """Tableau STATUS → {hall: "DIA SPOTIFY", …} (None si la sortie n'apparaît pas)."""
    vu: dict[str, str] = {}
    for ligne in texte.splitlines():
        if m := LIGNE.match(ligne):
            vu[m.group(1)] = m.group(2)   # comme le flux Node-RED : la dernière ligne lue gagne
    return {nom: ENTREES.get(vu.get(num, ""), vu.get(num)) for nom, (num, _) in SORTIES.items()}


class CoordinateurMatrice(DataUpdateCoordinator[dict]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, m: Matrice) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name="Matrice HDMI", update_interval=timedelta(seconds=60))
        self.m = m
        self.mesures: dict = {}

    async def _async_update_data(self) -> dict:
        try:
            return lire_statut(await self.m.commande("STATUS", 2, lambda t: None not in lire_statut(t).values()))
        except ErreurMatrice as err:
            raise UpdateFailed(str(err)) from err

    async def envoyer(self, texte: str) -> None:
        t0 = time.monotonic()
        try:
            await self.m.commande(texte, 0.3)
        except ErreurMatrice as err:
            _LOGGER.warning("Matrice : « %s » pas envoyé (%s)", texte, err)
            raise
        t1 = time.monotonic()
        await self.async_refresh()
        self.mesures = {"commande": round(t1 - t0, 2), "relecture": round(time.monotonic() - t1, 2)}

    async def choisir(self, sortie: str, entree: str) -> None:
        """sortie : hall, bar, salle, cabine ; entree : nom (« DIA SPOTIFY ») ou numéro (« 03 »)."""
        num, permises = SORTIES[sortie]
        e = entree if entree in ENTREES else NUMEROS.get(entree, "")
        if e not in permises:
            raise ValueError(f"{entree} pas permise sur {sortie}")
        await self.envoyer(f"OUT{num}FR{e}")

    async def preset(self) -> None:
        await self.envoyer("PRESET01APPLY")
