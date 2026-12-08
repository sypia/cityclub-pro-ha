"""Installation (adresse du site + clé) et options (entités affichées sur le site, avance du chauffage, CP750, matrice, TMS)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .api import ErreurCle, ErreurSite, SitePro
from .const import AVANCE_DEFAUT, CONF_AVANCE, CONF_CLE, CONF_CP750, CONF_ENTITES, CONF_MATRICE, CONF_URL, CP750_DEFAUT, MATRICE_DEFAUT, DOMAIN, URL_DEFAUT
from .const import CONF_TMS, CONF_TMS_COMPTE, CONF_TMS_LECTURE, CONF_TMS_LISTE, CONF_TMS_MDP, TMS_DEFAUT, TMS_LECTURE_DEFAUT, TMS_LISTE_DEFAUT


async def _verifier(hass, url: str, cle: str) -> str | None:
    """None si le site accepte la clé, sinon le code d'erreur à afficher."""
    try:
        await SitePro(hass, url, cle).seances()
    except ErreurCle:
        return "cle_refusee"
    except ErreurSite:
        return "injoignable"
    return None


class FluxCityClub(ConfigFlow, domain=DOMAIN):
    """Ajout de l'intégration."""

    VERSION = 1

    async def async_step_user(self, saisie: dict[str, Any] | None = None) -> ConfigFlowResult:
        erreurs: dict[str, str] = {}
        if saisie is not None:
            url = saisie[CONF_URL].strip().rstrip("/")
            await self.async_set_unique_id(url)
            self._abort_if_unique_id_configured()
            if not url.startswith("https://"):
                erreurs[CONF_URL] = "https_requis"
            elif err := await _verifier(self.hass, url, saisie[CONF_CLE].strip()):
                erreurs["base"] = err
            else:
                return self.async_create_entry(title="CityClub", data={CONF_URL: url, CONF_CLE: saisie[CONF_CLE].strip()})
        schema = vol.Schema({
            vol.Required(CONF_URL, default=URL_DEFAUT): str,
            vol.Required(CONF_CLE): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=erreurs)

    async def async_step_reauth(self, _: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, saisie: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Nouvelle clé (l'ancienne a été remplacée sur le site)."""
        erreurs: dict[str, str] = {}
        entree = self._get_reauth_entry()
        if saisie is not None:
            cle = saisie[CONF_CLE].strip()
            if err := await _verifier(self.hass, entree.data[CONF_URL], cle):
                erreurs["base"] = err
            else:
                return self.async_update_reload_and_abort(entree, data_updates={CONF_CLE: cle})
        schema = vol.Schema({
            vol.Required(CONF_CLE): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=erreurs)

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return OptionsCityClub()


class OptionsCityClub(OptionsFlow):
    """Options : entités montrées sur la page Salle, avance du chauffage."""

    async def async_step_init(self, saisie: dict[str, Any] | None = None) -> ConfigFlowResult:
        if saisie is not None:
            saisie.setdefault(CONF_CP750, "")   # champ vidé : plus de pilotage du CP750
            saisie.setdefault(CONF_MATRICE, "")
            saisie.setdefault(CONF_TMS, "")
            saisie.setdefault(CONF_TMS_COMPTE, "")
            # mot de passe laissé vide : on garde celui déjà enregistré (il n'est jamais réaffiché)
            if not saisie.get(CONF_TMS_MDP):
                saisie[CONF_TMS_MDP] = self.config_entry.options.get(CONF_TMS_MDP, "")
            return self.async_create_entry(data=saisie)
        o = self.config_entry.options
        schema = vol.Schema({
            vol.Optional(CONF_ENTITES, default=o.get(CONF_ENTITES, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True)
            ),
            vol.Required(CONF_AVANCE, default=o.get(CONF_AVANCE, AVANCE_DEFAUT)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=360, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_CP750, description={"suggested_value": o.get(CONF_CP750, CP750_DEFAUT)}): str,
            vol.Optional(CONF_MATRICE, description={"suggested_value": o.get(CONF_MATRICE, MATRICE_DEFAUT)}): str,
            vol.Optional(CONF_TMS, description={"suggested_value": o.get(CONF_TMS, TMS_DEFAUT)}): str,
            vol.Optional(CONF_TMS_COMPTE, description={"suggested_value": o.get(CONF_TMS_COMPTE, "")}): str,
            vol.Optional(CONF_TMS_MDP): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Required(CONF_TMS_LECTURE, default=o.get(CONF_TMS_LECTURE, TMS_LECTURE_DEFAUT)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=10, max=600, step=5, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(CONF_TMS_LISTE, default=o.get(CONF_TMS_LISTE, TMS_LISTE_DEFAUT)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=5, max=240, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX)
            ),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
