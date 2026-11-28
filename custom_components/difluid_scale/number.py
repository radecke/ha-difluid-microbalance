"""Numbers: dose correction, auto-stop target ratio, pump settings, grind
setting (1.0.0b5), dose (1.0.0b8). The target yield is gone (1.0.0b9)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    Platform,
    UnitOfMass,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, TARGET_RATIO_MAX
from .coordinator import DifluidConfigEntry
from .entity import DifluidBrewEntity, DifluidStopEntity, DifluidThrottleEntity
from .throttle import (
    FULL_FLOW_MAX,
    FULL_FLOW_MIN,
    TARGET_TIME_MAX,
    PUMP_MIN_MAX,
    PUMP_MIN_MIN,
    TARGET_TIME_MIN,
)
from .profiles import ALLONGE_FLOW_MAX, ALLONGE_FLOW_MIN
from .recipes import decimals_of, dose_config, grind_config
from .throttle_model import POWER_MAX

PARALLEL_UPDATES = 0

DOSE_CORRECTION = NumberEntityDescription(
    key="dose_correction",
    translation_key="dose_correction",
    device_class=NumberDeviceClass.WEIGHT,
    native_unit_of_measurement=UnitOfMass.GRAMS,
    native_min_value=1.0,
    native_max_value=60.0,
    native_step=0.1,
    mode=NumberMode.BOX,
)

TARGET_RATIO = NumberEntityDescription(
    key="target_ratio",
    translation_key="target_ratio",
    native_min_value=0.0,
    native_max_value=TARGET_RATIO_MAX,
    native_step=0.1,
    mode=NumberMode.BOX,
)

TARGET_SHOT_TIME = NumberEntityDescription(
    key="target_shot_time",
    translation_key="target_shot_time",
    device_class=NumberDeviceClass.DURATION,
    native_unit_of_measurement=UnitOfTime.SECONDS,
    native_min_value=TARGET_TIME_MIN,
    native_max_value=TARGET_TIME_MAX,
    native_step=1.0,
    mode=NumberMode.BOX,
)

# Pump minimum (1.0.0b2, decision 0056): replaces the throttle floor; the
# key (unique id ``<address>_throttle_floor``) and the translation key stay,
# so the entity and its entity id survive the upgrade. Physical % of the
# pump entity's maximum, measured; 0 = not measured.
PUMP_MINIMUM = NumberEntityDescription(
    key="throttle_floor",
    translation_key="throttle_floor",
    native_unit_of_measurement=PERCENTAGE,
    native_min_value=PUMP_MIN_MIN,
    native_max_value=PUMP_MIN_MAX,
    native_step=1.0,
    mode=NumberMode.BOX,
    entity_category=EntityCategory.CONFIG,
)

STANDARD_PUMP_POWER = NumberEntityDescription(
    key="standard_pump_power",
    translation_key="standard_pump_power",
    native_unit_of_measurement=PERCENTAGE,
    native_max_value=POWER_MAX,
    native_step=1.0,
    mode=NumberMode.BOX,
    entity_category=EntityCategory.CONFIG,
)

# Allongé's flow target (0.9.0): a parameter of that profile, like the
# Standard's power; global, a recipe with Allongé sets it.
ALLONGE_FLOW = NumberEntityDescription(
    key="allonge_flow",
    translation_key="allonge_flow",
    native_unit_of_measurement="g/s",
    native_min_value=ALLONGE_FLOW_MIN,
    native_max_value=ALLONGE_FLOW_MAX,
    native_step=0.1,
    mode=NumberMode.BOX,
    entity_category=EntityCategory.CONFIG,
)

# Flow at 100 % (1.0.0): measured by the user, for the profile previews
# only (a flow phase drawn at flow / this on the power axis). 0 = not
# measured.
FULL_FLOW = NumberEntityDescription(
    key="full_flow",
    translation_key="full_flow",
    native_unit_of_measurement="g/s",
    native_min_value=FULL_FLOW_MIN,
    native_max_value=FULL_FLOW_MAX,
    native_step=0.1,
    mode=NumberMode.BOX,
    entity_category=EntityCategory.CONFIG,
)


# Grind setting (1.0.0b5): the grinder's current setting, unitless; range
# and step from the options (``grind_config``).
GRIND_SETTING = NumberEntityDescription(
    key="grind_setting",
    translation_key="grind_setting",
    mode=NumberMode.BOX,
)


# Dose (1.0.0b8): the dose a brew gets when none was weighed; range from
# the brew detection's dose limits, step DOSE_STEP (``dose_config``).
FALLBACK_DOSE = NumberEntityDescription(
    key="fallback_dose",
    translation_key="fallback_dose",
    device_class=NumberDeviceClass.WEIGHT,
    native_unit_of_measurement=UnitOfMass.GRAMS,
    mode=NumberMode.BOX,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DifluidConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the number entities."""
    coordinator = entry.runtime_data
    _remove_target_yield(hass, coordinator.address)
    async_add_entities(
        [
            DifluidDoseNumber(coordinator, DOSE_CORRECTION),
            DifluidTargetRatioNumber(coordinator, TARGET_RATIO),
            DifluidTargetShotTimeNumber(coordinator, TARGET_SHOT_TIME),
            DifluidPumpMinimumNumber(coordinator, PUMP_MINIMUM),
            DifluidStandardPowerNumber(coordinator, STANDARD_PUMP_POWER),
            DifluidAllongeFlowNumber(coordinator, ALLONGE_FLOW),
            DifluidFullFlowNumber(coordinator, FULL_FLOW),
            DifluidGrindNumber(coordinator, GRIND_SETTING),
            DifluidFallbackDoseNumber(coordinator, FALLBACK_DOSE),
        ]
    )


def _remove_target_yield(hass: HomeAssistant, address: str) -> None:
    """The fixed target yield is gone (1.0.0b9, decision 0057): its number
    entity leaves the entity registry. Every setup (idempotent): also after
    a downgrade to an older version re-created it."""
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        Platform.NUMBER, DOMAIN, f"{address}_target_yield"
    )
    if entity_id is not None:
        registry.async_remove(entity_id)


class DifluidDoseNumber(DifluidBrewEntity, NumberEntity):
    """Shows and corrects the dose of the newest brew."""

    @property
    def native_value(self) -> float | None:
        """Dose of the newest brew (None if unknown or no brew yet)."""
        brew = self.coordinator.brews.last
        return brew.get("dose") if brew else None

    async def async_set_native_value(self, value: float) -> None:
        """Correct the newest brew's dose; the ratio follows."""
        try:
            self.coordinator.brews.async_set_last_dose(value)
        except LookupError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_brew"
            ) from err


class DifluidTargetRatioNumber(DifluidStopEntity, NumberEntity):
    """Target brew ratio (yield / dose, 0 = off); integration state.

    With a dose for the running brew the auto-stop aims at ratio x dose;
    without one there is no target (1.0.0b9). With a bean active, a new
    ratio is written back to the bean's profile."""

    @property
    def native_value(self) -> float:
        """Current target ratio."""
        return self.coordinator.autostop.ratio

    async def async_set_native_value(self, value: float) -> None:
        """Set a new ratio (takes effect on the next sample)."""
        self.coordinator.autostop.set_ratio(value)


class DifluidTargetShotTimeNumber(DifluidThrottleEntity, NumberEntity):
    """Pump throttle: target shot time (relay on -> pump off).

    Shows the target shot time the next shot gets (1.0.0b9, decision 0057:
    the active bean's own, else the global one; with a recipe as the recipe
    or a change by hand set it). Setting it works like the target ratio:
    with a recipe chosen a live value (the recipe shows modified), else the
    active bean's own target shot time, without a bean the global one.
    Attributes: ``effective`` (the same value, kept for automations) and
    ``global`` (the global setting)."""

    async def async_added_to_hass(self) -> None:
        """Also follow bean and recipe changes (they change the value)."""
        await super().async_added_to_hass()
        autostop = self.coordinator.autostop
        self.async_on_remove(autostop.async_add_listener(self.async_write_ha_state))
        self.async_on_remove(
            autostop.recipes.async_add_listener(self.async_write_ha_state)
        )

    @property
    def native_value(self) -> float:
        """The target shot time in effect for the next shot (s)."""
        return self.coordinator.autostop.throttle.effective_target_time()

    @property
    def extra_state_attributes(self) -> dict[str, float]:
        """The same value, and the global setting."""
        throttle = self.coordinator.autostop.throttle
        return {
            "effective": throttle.effective_target_time(),
            "global": throttle.target_time,
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set it where it applies (recipe live, bean, or global)."""
        self.coordinator.autostop.throttle.set_effective_target_time(value)

class DifluidPumpMinimumNumber(DifluidThrottleEntity, NumberEntity):
    """Pump minimum F (1.0.0b2): the lowest power at which the pump still
    delivers (% of the pump entity's maximum, measured; 0 = not measured).
    Profile powers 0-100 % are scaled onto [F, 100]."""

    @property
    def native_value(self) -> float:
        """F in %."""
        return self.coordinator.autostop.throttle.pump_min

    async def async_set_native_value(self, value: float) -> None:
        """Set a new pump minimum."""
        self.coordinator.autostop.throttle.set_pump_min(value)


class DifluidStandardPowerNumber(DifluidThrottleEntity, NumberEntity):
    """Power of the pump profile Standard (0.7.0b4): profile % 0-100
    (1.0.0b2: scaled onto the usable range above the pump minimum, 0 % =
    the pump minimum; 100 = full power, as before). Global, not per bean;
    takes effect at the next relay start. Without a pump power entity
    nothing is set (observe: only recorded)."""

    @property
    def native_value(self) -> float:
        """The power Standard runs at (profile %)."""
        return self.coordinator.autostop.throttle.standard_power

    async def async_set_native_value(self, value: float) -> None:
        """Set the power."""
        self.coordinator.autostop.throttle.set_standard_power(value)


class DifluidAllongeFlowNumber(DifluidThrottleEntity, NumberEntity):
    """Flow target of the pump profile Allongé (0.9.0, g/s on the scale):
    global, takes effect at the next relay start."""

    @property
    def native_value(self) -> float:
        """The flow target."""
        return self.coordinator.autostop.throttle.allonge_flow

    async def async_set_native_value(self, value: float) -> None:
        """Set the flow target."""
        self.coordinator.autostop.throttle.set_allonge_flow(value)


class DifluidFullFlowNumber(DifluidThrottleEntity, NumberEntity):
    """The pump's flow at 100 % (g/s on the scale, 1.0.0), as measured by
    the user; 0 = not measured. Only the profile previews use it."""

    @property
    def native_value(self) -> float:
        """The measured flow, 0 if not measured."""
        return self.coordinator.autostop.throttle.full_flow or 0.0

    async def async_set_native_value(self, value: float) -> None:
        """Set the measured flow."""
        self.coordinator.autostop.throttle.set_full_flow(value)


class DifluidGrindNumber(DifluidThrottleEntity, NumberEntity):
    """The grind setting (1.0.0b5): integration state (the recipe store),
    set by hand or by choosing a recipe; a recipe without one clears it
    (1.0.0b6, no service needed: the recipe sets it internally); each brew
    stores it when set.

    Not set (a fresh installation): no value, state ``unknown`` - HA's own
    way for a number without a value; nothing is stored with a brew then.
    Range and step come from the options; a value outside them (stored
    before the options changed, or from a recipe) is kept as it is and
    shown with ``in_range: false``. The state has as many decimals as the
    step (or the value itself, if it has more): step 1 -> "14"."""

    def __init__(self, coordinator: Any, description: NumberEntityDescription) -> None:
        """Initialize; the state is written only when it changes."""
        super().__init__(coordinator, description)
        self._written: tuple | None = None

    async def async_added_to_hass(self) -> None:
        """Follow the recipes (value) and the auto-stop (options saved)."""
        # Not DifluidThrottleEntity's listener: nothing of the throttle.
        await super(DifluidThrottleEntity, self).async_added_to_hass()
        autostop = self.coordinator.autostop
        self.async_on_remove(autostop.recipes.async_add_listener(self._maybe_write))
        self.async_on_remove(autostop.async_add_listener(self._maybe_write))

    def _config(self) -> tuple[float, float, float]:
        return grind_config(self.coordinator.config_entry.options)

    def _snapshot(self) -> tuple:
        return (self.coordinator.autostop.recipes.grind, self._config())

    @callback
    def async_write_ha_state(self) -> None:
        """Write, remembering what was written."""
        self._written = self._snapshot()
        super().async_write_ha_state()

    @callback
    def _maybe_write(self) -> None:
        if self.hass is None or self._snapshot() == self._written:
            return
        self.async_write_ha_state()

    @property
    def native_min_value(self) -> float:
        """The options' minimum."""
        return self._config()[0]

    @property
    def native_max_value(self) -> float:
        """The options' maximum."""
        return self._config()[1]

    @property
    def native_step(self) -> float:
        """The options' step."""
        return self._config()[2]

    @property
    def native_value(self) -> float | int | None:
        """The grind setting (None: not set), with the step's decimals."""
        value = self.coordinator.autostop.recipes.grind
        if value is None:
            return None
        digits = max(decimals_of(self._config()[2]), decimals_of(value))
        return int(round(value)) if digits == 0 else round(value, digits)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """``in_range``: the value lies within the options' range (None
        while not set)."""
        value = self.coordinator.autostop.recipes.grind
        lo, hi, _ = self._config()
        return {"in_range": None if value is None else lo <= value <= hi}

    async def async_set_native_value(self, value: float) -> None:
        """Set the grind setting (HA has checked the range)."""
        self.coordinator.autostop.recipes.set_grind(value)

    async def async_clear_value(self) -> None:
        """No grind setting (entity service ``clear_value``, 1.0.0b8)."""
        self.coordinator.autostop.recipes.set_grind(None)


class DifluidFallbackDoseNumber(DifluidGrindNumber):
    """The dose (1.0.0b8): the dose a brew gets when no dose was weighed
    (the weighed dose always wins). Kept like the grind setting: in the
    recipe store, set by hand or by a recipe (one without a dose clears
    it), ``unknown`` while not set, a value outside the range (the brew
    detection's dose limits) kept with ``in_range: false``. Step fixed
    (0.5 g)."""

    async def async_added_to_hass(self) -> None:
        """Also follow the brew history (``first_step``: the last brew's dose)."""
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.brews.async_add_listener(self._maybe_write))

    def _config(self) -> tuple[float, float, float]:
        return dose_config(self.coordinator.config_entry.options)

    def _start(self) -> float:
        """Where the card's first + starts while not set
        (1.0.0b8): the dose of the newest stored brew that has one, on the
        0.5 g grid and within the range; without one the minimum."""
        lo, hi, step = self._config()
        dose = next(
            (
                b.get("dose")
                for b in reversed(self.coordinator.brews.brews)
                if isinstance(b.get("dose"), (int, float)) and b.get("dose") > 0
            ),
            None,
        )
        if dose is None:
            return lo
        return round(min(hi, max(lo, round(float(dose) / step) * step)), 2)

    def _snapshot(self) -> tuple:
        return (self.coordinator.autostop.recipes.dose, self._config(), self._start())

    @property
    def native_value(self) -> float | None:
        """The dose in g (None: not set)."""
        value = self.coordinator.autostop.recipes.dose
        return None if value is None else round(value, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """``in_range``: the value lies within the range (None while not
        set)."""
        value = self.coordinator.autostop.recipes.dose
        lo, hi, _ = self._config()
        return {
            "in_range": None if value is None else lo <= value <= hi,
            # 1.0.0b8: the card's first + while not set.
            "first_step": self._start(),
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the dose (HA has checked the range)."""
        self.coordinator.autostop.recipes.set_dose(value)

    async def async_clear_value(self) -> None:
        """No dose (entity service ``clear_value``, 1.0.0b8)."""
        self.coordinator.autostop.recipes.set_dose(None)
