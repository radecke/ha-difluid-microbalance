"""Selects: weight unit of the scale, active bean profile, pump throttle
mode, active pump profile (0.7.0), recipe (0.9.0)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .beans import BEAN_ID, BEAN_NAME, find_bean_by_name
from .const import BEAN_NONE, DOMAIN
from .coordinator import DifluidConfigEntry
from .entity import DifluidEntity, DifluidStopEntity, DifluidThrottleEntity
from .profiles import LibraryError
from .recipes import RECIPE_NONE, RecipeError
from .protocol import CMD_SETTINGS_WEIGHT_UNIT, WeightUnit
from .throttle_model import MODES

PARALLEL_UPDATES = 1

UNIT_OPTIONS = [unit.name.lower() for unit in WeightUnit]  # gram, ounce, gering

WEIGHT_UNIT = SelectEntityDescription(
    key="weight_unit",
    translation_key="weight_unit",
    entity_category=EntityCategory.CONFIG,
    options=UNIT_OPTIONS,
)

BEAN = SelectEntityDescription(key="bean", translation_key="bean")

THROTTLE_MODE = SelectEntityDescription(
    key="throttle_mode",
    translation_key="throttle_mode",
    options=list(MODES),
    entity_category=EntityCategory.CONFIG,
)

PUMP_PROFILE = SelectEntityDescription(key="pump_profile", translation_key="pump_profile")

RECIPE = SelectEntityDescription(key="recipe", translation_key="recipe")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DifluidConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the weight unit and bean selects."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            DifluidUnitSelect(coordinator, WEIGHT_UNIT),
            DifluidBeanSelect(coordinator, BEAN),
            DifluidThrottleModeSelect(coordinator, THROTTLE_MODE),
            DifluidPumpProfileSelect(coordinator, PUMP_PROFILE),
            DifluidRecipeSelect(coordinator, RECIPE),
        ]
    )


class DifluidUnitSelect(DifluidEntity, SelectEntity):
    """Display unit (Func 1 Cmd 4); also follows the unit in sensor frames."""

    @property
    def current_option(self) -> str | None:
        """Return the unit last reported by the scale."""
        value = self.coordinator.data.settings.get(CMD_SETTINGS_WEIGHT_UNIT)
        if value is None:
            return None
        try:
            return WeightUnit(value).name.lower()
        except ValueError:
            return None

    async def async_select_option(self, option: str) -> None:
        """Set the unit; the echo updates the state."""
        await self.coordinator.async_set_setting(
            CMD_SETTINGS_WEIGHT_UNIT, WeightUnit[option.upper()].value
        )


class DifluidBeanSelect(DifluidStopEntity, SelectEntity):
    """Active bean profile; integration state.

    Options are the bean names; "none" only while there are no profiles
    (with profiles one is always active). Selecting a bean sets the target
    ratio to the bean's ratio.
    """

    @property
    def options(self) -> list[str]:
        """The bean names, or only "none" without profiles."""
        names = [b[BEAN_NAME] for b in self.coordinator.autostop.beans]
        return names or [BEAN_NONE]

    @property
    def current_option(self) -> str:
        """Name of the active bean, or "none"."""
        return self.coordinator.autostop.active_bean_name or BEAN_NONE

    async def async_select_option(self, option: str) -> None:
        """Activate a bean ("none" only without profiles: nothing to do)."""
        autostop = self.coordinator.autostop
        if option == BEAN_NONE:
            if autostop.beans:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="bean_required"
                )
            return
        bean = find_bean_by_name(autostop.beans, option)
        if bean is not None:
            autostop.select_bean(bean[BEAN_ID])


class DifluidThrottleModeSelect(DifluidThrottleEntity, SelectEntity):
    """Pump throttle mode: off / observe / throttle (integration state)."""

    @property
    def current_option(self) -> str:
        """The mode."""
        return self.coordinator.autostop.throttle.mode

    async def async_select_option(self, option: str) -> None:
        """Set the mode (takes effect with the next brew)."""
        self.coordinator.autostop.throttle.set_mode(option)


class DifluidPumpProfileSelect(DifluidThrottleEntity, SelectEntity):
    """Active pump profile (0.7.0): built-ins and imported profiles by
    label; integration state (stop store), takes effect at the next relay
    start."""

    async def async_added_to_hass(self) -> None:
        """Also follow the auto-stop (``auto_stop_target``: stop switch,
        target ratio or yield)."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.autostop.async_add_listener(self.async_write_ha_state)
        )

    @property
    def options(self) -> list[str]:
        """All profile labels (built-ins first)."""
        return self.coordinator.autostop.throttle.profiles.library.labels

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """``first_drop_deadline`` (s after relay on, for "no coffee ->
        abort" automations), the running shot's phase and deadline, the
        last relay start's outcome (applied / observed / not_prepared)."""
        return self.coordinator.autostop.throttle.profiles.attributes()

    @property
    def current_option(self) -> str:
        """The active profile's label."""
        return self.coordinator.autostop.throttle.profiles.active.label

    async def async_select_option(self, option: str) -> None:
        """Make a profile active."""
        try:
            self.coordinator.autostop.throttle.select_profile(option)
        except LibraryError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=err.key,
                translation_placeholders={"label": err.label},
            ) from err


class DifluidRecipeSelect(DifluidThrottleEntity, SelectEntity):
    """Recipe (0.9.0): "none" or a recipe's name; integration state (the
    recipes' own store). Choosing one applies it (bean, profile, ratio,
    parameters); choosing the chosen one again discards changes by hand.

    Attributes: ``modified`` (the settings differ from the chosen recipe),
    ``modified_fields`` (which: "bean", "profile", "ratio" or a parameter
    key such as "target_shot_time"), ``recipe_id``."""

    _unrecorded_attributes = frozenset({"modified_fields", "recipe_id"})

    def __init__(self, coordinator: Any, description: SelectEntityDescription) -> None:
        """Initialize; the state is written only when it changes."""
        super().__init__(coordinator, description)
        self._written: tuple | None = None

    async def async_added_to_hass(self) -> None:
        """Follow the throttle (parameters, profile), the auto-stop (bean,
        ratio) and the recipes - writing only on a change."""
        # Not DifluidThrottleEntity's listener: it writes on every notify.
        await super(DifluidThrottleEntity, self).async_added_to_hass()
        autostop = self.coordinator.autostop
        self.async_on_remove(autostop.throttle.async_add_listener(self._maybe_write))
        self.async_on_remove(autostop.async_add_listener(self._maybe_write))
        self.async_on_remove(autostop.recipes.async_add_listener(self._maybe_write))

    def _snapshot(self) -> tuple:
        recipes = self.coordinator.autostop.recipes
        return (
            tuple(self.options),
            self.current_option,
            tuple(recipes.modified_fields()),
        )

    @callback
    def async_write_ha_state(self) -> None:
        """Write, remembering what was written."""
        self._written = self._snapshot()
        super().async_write_ha_state()

    @callback
    def _maybe_write(self) -> None:
        recipes = self.coordinator.autostop.recipes
        if self.hass is None or recipes.applying or self._snapshot() == self._written:
            return
        self.async_write_ha_state()

    @property
    def options(self) -> list[str]:
        """"none" and the recipe names."""
        return [RECIPE_NONE, *(r["name"] for r in self.coordinator.autostop.recipes.recipes)]

    @property
    def current_option(self) -> str:
        """The chosen recipe's name, or "none"."""
        recipe = self.coordinator.autostop.recipes.active
        return recipe["name"] if recipe else RECIPE_NONE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Whether (and where) the settings differ from the chosen recipe."""
        recipes = self.coordinator.autostop.recipes
        recipe = recipes.active
        fields = recipes.modified_fields()
        return {
            "modified": bool(fields),
            "modified_fields": fields,
            "recipe_id": recipe["id"] if recipe else None,
        }

    async def async_select_option(self, option: str) -> None:
        """Choose (and apply) a recipe, or none."""
        try:
            self.coordinator.autostop.recipes.select(option)
        except RecipeError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=err.key,
                translation_placeholders=err.placeholders or None,
            ) from err
