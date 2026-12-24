"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import METHODS
from .coordinator import (
    RECENT,
    AkuvoxConfigEntry,
    LiveData,
    SettingsData,
    access_attributes,
)
from .entity import LiveEntity, SettingsEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class AkuvoxSensorDescription[D](SensorEntityDescription):
    """A sensor and how to read it."""

    value: Callable[[D], StateType | datetime]
    attributes: Callable[[D], dict[str, Any]] | None = None


def _last(data: LiveData) -> dict[str, Any]:
    return {
        **(access_attributes(data.last) if data.last else {}),
        "recent": [access_attributes(a) for a in data.log[:RECENT]],
    }


LIVE: list[AkuvoxSensorDescription[LiveData]] = [
    AkuvoxSensorDescription(
        key="last_access",
        translation_key="last_access",
        value=lambda d: (d.last.name or "?") if d.last else None,
        attributes=_last,
    ),
    AkuvoxSensorDescription(
        key="last_method",
        translation_key="last_method",
        device_class=SensorDeviceClass.ENUM,
        options=METHODS,
        value=lambda d: d.last.method if d.last else None,
    ),
    AkuvoxSensorDescription(
        key="last_time",
        translation_key="last_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda d: access_attributes(d.last)["when"] if d.last else None,
    ),
    AkuvoxSensorDescription(
        key="granted_today",
        translation_key="granted_today",
        value=lambda d: d.today(True),
    ),
    AkuvoxSensorDescription(
        key="denied_today",
        translation_key="denied_today",
        value=lambda d: d.today(False),
    ),
]

SETTINGS: list[AkuvoxSensorDescription[SettingsData]] = [
    AkuvoxSensorDescription(
        key="users",
        translation_key="users",
        value=lambda d: len(d.users),
        attributes=lambda d: {"users": [asdict(u) for u in d.users]},
    ),
    AkuvoxSensorDescription(
        key="schedules",
        translation_key="schedules",
        value=lambda d: len(d.schedules),
        attributes=lambda d: {"schedules": [asdict(s) for s in d.schedules]},
    ),
    AkuvoxSensorDescription(
        key="booted",
        translation_key="booted",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.booted,
    ),
    AkuvoxSensorDescription(
        key="location",
        translation_key="location",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.info.location or None,
    ),
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities(
        [
            *(AkuvoxLiveSensor(entry, d) for d in LIVE),
            *(AkuvoxSettingsSensor(entry, d) for d in SETTINGS),
        ]
    )


class _Reading(SensorEntity):
    """Shared value handling."""

    entity_description: AkuvoxSensorDescription[Any]
    coordinator: Any
    _unrecorded_attributes = frozenset({"recent", "users", "schedules"})

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the details."""
        read = self.entity_description.attributes
        return read(self.coordinator.data) if read else None


class AkuvoxLiveSensor(_Reading, LiveEntity):
    """Sensor on the fast data."""

    def __init__(self, entry: AkuvoxConfigEntry, description: Any) -> None:
        """Bind."""
        super().__init__(entry, description.key)
        self.entity_description = description


class AkuvoxSettingsSensor(_Reading, SettingsEntity):
    """Sensor on the slow data."""

    def __init__(self, entry: AkuvoxConfigEntry, description: Any) -> None:
        """Bind."""
        super().__init__(entry, description.key)
        self.entity_description = description
