"""Base des entités du CP750, regroupées sous un appareil « CP750 »."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .cp750 import CoordinateurCP750


class EntiteCP750(CoordinatorEntity[CoordinateurCP750]):
    _attr_has_entity_name = True

    def __init__(self, coordinateur: CoordinateurCP750, cle: str) -> None:
        super().__init__(coordinateur)
        entry_id = coordinateur.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_cp750_{cle}"
        self._attr_translation_key = cle
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_cp750")},
            name="CP750",
            manufacturer="Dolby",
            model="CP750",
            via_device=(DOMAIN, entry_id),
        )
