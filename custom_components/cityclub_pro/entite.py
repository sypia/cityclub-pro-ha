"""Base commune des entités."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CoordinateurSeances


class EntiteCityClub(CoordinatorEntity[CoordinateurSeances]):
    """Entité liée au coordinateur, regroupée sous un appareil « CityClub »."""

    _attr_has_entity_name = True

    def __init__(self, coordinateur: CoordinateurSeances, cle: str) -> None:
        super().__init__(coordinateur)
        entry_id = coordinateur.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{cle}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="CityClub",
            manufacturer="Cinéma CityClub",
            model="Site pro",
            entry_type=DeviceEntryType.SERVICE,
        )
