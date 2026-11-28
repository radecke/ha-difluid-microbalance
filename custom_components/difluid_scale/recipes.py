"""Recipes (0.9.0, decision 0055): a named set of bean, pump profile, brew
ratio and the values of the profile's parameters.

A recipe lies on top of the bean memory: choosing one sets, in one go, the
bean (which selects the bean's profile and its ratio, as choosing the bean
does), then the recipe's pump profile, then its ratio and the values of
that profile's parameters (``Profile.x_params``: the global settings of the
same key, e.g. the target shot time). Without a recipe ("none") nothing
changes: the global settings and the bean memory are what a brew uses.

Own profiles (1.0.0) declare their adjustable values in the profile
editor (``x_params``: a phase's pump power or flow, its maximum duration,
an exit's value, each under a stable key). They have no global setting:
choosing a recipe puts its values over the definition's for the runs and
the preview (``overrides``, kept in this store while the recipe stays
chosen). Saving the profile with another value for such a field drops
that override: the new definition value is what runs, and the recipe
shows as modified until it is saved (which takes the value) or chosen
again (which discards it). Values for keys the profile no longer has are
kept in the recipe and ignored.

A recipe is never updated by itself: a change by hand (another bean,
profile, ratio or parameter value) shows the chosen recipe as modified,
with the fields that differ; "save" overwrites it, "save as new" makes
another one, choosing it again discards the changes.

The recipes and the chosen one are runtime data in the integration's own
store (``difluid_scale.recipes.<entry_id>``), never in the config entry
options (every options write makes Home Assistant and integrations
watching config entries do work far beyond this integration).

A profile that ends the shot by itself (1.0.0b3: a ``gte`` weight or ratio
exit in its last phase, ``profiles.stop_exits``) has no ratio: the global
Brew Ratio does not apply to it. A recipe for it still stores the current
target ratio as a number (so older versions read it), but that ratio is
ignored while the profile ends the shot: choosing the recipe leaves the
target ratio alone, it never shows as "modified" and the dialog does not
list it. The same holds for an own profile stopped by hand (1.0.0b4: no
stop exit in its last phase, ``profiles.manual_stop``): an own profile
that loses its stop exit becomes one, the stored ratio stays ignored; only
a built-in profile uses the recipe's ratio. ``ratio: null`` (written by 1.0.0b3 before this
rule) is replaced by the target ratio on load. An exit marked "adjustable
in recipe" is a parameter like any other.

Grind setting (1.0.0b5, decision 0055 addendum 2026-11-28 (2)): the
current grind setting is runtime state in this store (``grind``; None:
not set, e.g. a fresh installation), shown by the number "Grind setting"
and settable without a recipe. A recipe stores it like its other values
(``grind``, only when set): choosing the recipe sets the number, a number
that differs shows the recipe as modified (field ``grind``), saving takes
the current value. A recipe without a grind setting (older recipes, or
saved while none was set) means "not set" (1.0.0b6, user decision
2026-11-28): choosing it clears the number (``unknown``), and any grind
setting set afterwards shows the recipe as modified; saving takes it.
No recipe ("none") leaves the number alone. Range and step are options
(``grind_config``); a stored value outside them (number or recipe) is kept as it is, never clamped:
the number shows it with ``in_range: false``. Versions before 1.0.0b5 read
recipes with ``grind`` (the key is ignored) but drop it when they rewrite
the store.

Dose (1.0.0b8, decision 0055 addendum 2026-11-28 (3)): the dose a brew
gets when no dose was weighed, kept like the grind setting: runtime state
in this store (``dose``; None: not set), shown by the number "Dose" and
settable without a recipe; a recipe stores it (``dose``, only when set),
choosing the recipe sets it, a recipe without one clears it, a number that
differs shows the recipe as modified (field ``dose``). Range: the dose
limits of the brew detection options (``dose_config``), step fixed
(``DOSE_STEP``); a stored value outside the range is kept as it is.

References are stable ids: the bean's id, the pump profile's id (built-in
ids, imported profiles' library ids). A bean or profile a recipe names
cannot be deleted (the services and the options flow refuse it and name
the recipes).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util.ulid import ulid_now

from .const import (
    CONF_DOSE_MAX,
    CONF_DOSE_MIN,
    CONF_GRIND_MAX,
    CONF_GRIND_MIN,
    CONF_GRIND_STEP,
    DEFAULT_GRIND_MAX,
    DEFAULT_GRIND_MIN,
    DEFAULT_GRIND_STEP,
    DEFAULT_OPTIONS,
    DOSE_STEP,
    GRIND_DECIMALS,
    RECIPES_STORAGE_KEY,
    RECIPES_STORAGE_VERSION,
)
from .profiles import (
    OWN_PARAM_RE,
    PARAM_TARGET_TIME,
    PARAMS,
    Profile,
    own_param_values,
)

if TYPE_CHECKING:
    from .autostop import AutoStop

_LOGGER = logging.getLogger(__name__)

RECIPE_NONE = "none"  # select option: no recipe (shown as "—")

RECIPE_ID = "id"
RECIPE_NAME = "name"
RECIPE_BEAN = "bean"
RECIPE_PROFILE = "profile"
RECIPE_RATIO = "ratio"
RECIPE_PARAMS = "params"
RECIPE_GRIND = "grind"  # 1.0.0b5, only when set
RECIPE_DOSE = "dose"  # 1.0.0b8, only when set

# Fields a recipe can differ in from the current settings (the select's
# ``modified_fields``): these plus the parameter keys.
FIELD_BEAN = "bean"
FIELD_PROFILE = "profile"
FIELD_RATIO = "ratio"
FIELD_GRIND = "grind"
FIELD_DOSE = "dose"

NAME_MAX = 60  # also in the error texts (strings/translations)
RATIO_MAX = 20.0  # what the target ratio number allows
RESERVED_NAMES = frozenset(
    {RECIPE_NONE, "—", "-", "keine", "kein", "unknown", "unavailable"}
)

ERR_NAME_EMPTY = "recipe_name_empty"
ERR_NAME_TOO_LONG = "recipe_name_too_long"
ERR_NAME_RESERVED = "recipe_name_reserved"
ERR_NAME_TAKEN = "recipe_name_taken"
ERR_UNKNOWN = "recipe_unknown"
ERR_NONE_CHOSEN = "recipe_none_chosen"
ERR_NO_PROFILE = "recipe_no_profile"

# Options flow errors for the grind range (1.0.0b5).
ERR_GRIND_RANGE = "grind_range"  # min >= max
ERR_GRIND_STEP = "grind_step"  # step <= 0
ERR_GRIND_STEP_RANGE = "grind_step_range"  # step does not divide max - min
ERR_GRIND_DECIMALS = "grind_decimals"  # more than GRIND_DECIMALS decimals


class RecipeError(ValueError):
    """A recipe operation failed; ``key`` is the translation key."""

    def __init__(self, key: str, **placeholders: str) -> None:
        super().__init__(key)
        self.key = key
        self.placeholders = placeholders


# ------------------------------------------------------------ pure helpers


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _round(value: float) -> float:
    return round(float(value), 2)


def round_grind(value: float) -> float:
    """A grind setting as stored (GRIND_DECIMALS decimals)."""
    return round(float(value), GRIND_DECIMALS)


def decimals_of(value: float) -> int:
    """How many decimals ``value`` has (at most GRIND_DECIMALS)."""
    text = f"{round_grind(value):.{GRIND_DECIMALS}f}".rstrip("0")
    return len(text.split(".")[1]) if "." in text else 0


def grind_error(minimum: Any, maximum: Any, step: Any) -> str | None:
    """Why min/max/step cannot be the grind range (error key), or None:
    min < max, step > 0, at most GRIND_DECIMALS decimals, and the step
    fits the range a whole number of times (the steps from min reach max)."""
    lo, hi, st = _number(minimum), _number(maximum), _number(step)
    if lo is None or hi is None or lo >= hi:
        return ERR_GRIND_RANGE
    if st is None or st <= 0:
        return ERR_GRIND_STEP
    if any(round_grind(v) != v for v in (lo, hi, st)) or round_grind(st) <= 0:
        return ERR_GRIND_DECIMALS
    count = (hi - lo) / st
    if st > hi - lo or abs(count - round(count)) > 1e-6:
        return ERR_GRIND_STEP_RANGE
    return None


def grind_config(options: Mapping[str, Any]) -> tuple[float, float, float]:
    """The grind range (min, max, step) from the options; the defaults
    (0-100, step 1) when none is set or the stored one is unusable."""
    values = (
        options.get(CONF_GRIND_MIN, DEFAULT_GRIND_MIN),
        options.get(CONF_GRIND_MAX, DEFAULT_GRIND_MAX),
        options.get(CONF_GRIND_STEP, DEFAULT_GRIND_STEP),
    )
    if grind_error(*values) is not None:
        return DEFAULT_GRIND_MIN, DEFAULT_GRIND_MAX, DEFAULT_GRIND_STEP
    return float(values[0]), float(values[1]), float(values[2])


def round_dose(value: float) -> float:
    """A dose as stored (two decimals)."""
    return round(float(value), 2)


def dose_config(options: Mapping[str, Any]) -> tuple[float, float, float]:
    """The dose range (min, max, step) of the "Dose" number (1.0.0b8):
    the brew detection's dose limits (their defaults when unset or
    unusable), step DOSE_STEP."""
    lo = _number(options.get(CONF_DOSE_MIN, DEFAULT_OPTIONS[CONF_DOSE_MIN]))
    hi = _number(options.get(CONF_DOSE_MAX, DEFAULT_OPTIONS[CONF_DOSE_MAX]))
    if lo is None or hi is None or lo >= hi:
        lo, hi = DEFAULT_OPTIONS[CONF_DOSE_MIN], DEFAULT_OPTIONS[CONF_DOSE_MAX]
    return float(lo), float(hi), DOSE_STEP


def parse_recipe(raw: Any) -> dict[str, Any] | None:
    """A stored recipe, validated (None: unusable, skipped). Unknown
    parameter keys are dropped."""
    if not isinstance(raw, Mapping):
        return None
    rid = raw.get(RECIPE_ID)
    name = raw.get(RECIPE_NAME)
    profile = raw.get(RECIPE_PROFILE)
    ratio = _number(raw.get(RECIPE_RATIO))
    if not (isinstance(rid, str) and rid and isinstance(name, str) and name.strip()):
        return None
    if not (isinstance(profile, str) and profile.strip()):
        return None
    if raw.get(RECIPE_RATIO) is not None and (ratio is None or not 0 <= ratio <= RATIO_MAX):
        return None  # a ratio, but not a usable one (null: none, 1.0.0b3)
    bean = raw.get(RECIPE_BEAN)
    params: dict[str, float] = {}
    stored = raw.get(RECIPE_PARAMS)
    if isinstance(stored, Mapping):
        for key, value in stored.items():
            value = _number(value)
            if is_param_key(key) and value is not None:
                params[key] = _round(value)
    recipe = {
        RECIPE_ID: rid,
        RECIPE_NAME: name.strip()[:NAME_MAX],
        RECIPE_BEAN: bean if isinstance(bean, str) and bean else None,
        RECIPE_PROFILE: profile.strip(),
        RECIPE_RATIO: _round(ratio) if ratio is not None else None,
        RECIPE_PARAMS: params,
    }
    # 1.0.0b5: an unusable grind setting is dropped, the recipe stays.
    grind = _number(raw.get(RECIPE_GRIND))
    if grind is not None:
        recipe[RECIPE_GRIND] = round_grind(grind)
    # 1.0.0b8: likewise the dose (only a positive one).
    dose = _number(raw.get(RECIPE_DOSE))
    if dose is not None and dose > 0:
        recipe[RECIPE_DOSE] = round_dose(dose)
    return recipe


def parse_recipes(data: Any) -> tuple[list[dict[str, Any]], str | None]:
    """The stored recipes (invalid and duplicate ones skipped) and the
    chosen one's id (None: none, or it is gone)."""
    if not isinstance(data, Mapping):
        return [], None
    recipes: list[dict[str, Any]] = []
    ids: set[str] = set()
    names: set[str] = set()
    for raw in data.get("recipes") or []:
        recipe = parse_recipe(raw)
        if recipe is None:
            continue
        key = recipe[RECIPE_NAME].casefold()
        if recipe[RECIPE_ID] in ids or key in names:
            continue
        ids.add(recipe[RECIPE_ID])
        names.add(key)
        recipes.append(recipe)
    active = data.get("active")
    if not isinstance(active, str) or active not in ids:
        active = None
    return recipes, active


def find_recipe(
    recipes: list[dict[str, Any]], ref: str | None
) -> dict[str, Any] | None:
    """The recipe with id ``ref``, else the one called ``ref``
    (case-insensitive)."""
    if not ref:
        return None
    found = next((r for r in recipes if r[RECIPE_ID] == ref), None)
    if found is not None:
        return found
    key = ref.strip().casefold()
    return next((r for r in recipes if r[RECIPE_NAME].casefold() == key), None)


def name_error(
    recipes: list[dict[str, Any]], name: str | None, own_id: str | None = None
) -> str | None:
    """Why ``name`` cannot be a recipe name (error key), or None: empty,
    longer than NAME_MAX, reserved (the select's "none" option and how it
    shows, "unknown"/"unavailable"), or taken (case-insensitive)."""
    name = (name or "").strip()
    if not name:
        return ERR_NAME_EMPTY
    if len(name) > NAME_MAX:
        return ERR_NAME_TOO_LONG
    if name.casefold() in RESERVED_NAMES:
        return ERR_NAME_RESERVED
    taken = any(
        r[RECIPE_NAME].casefold() == name.casefold() and r[RECIPE_ID] != own_id
        for r in recipes
    )
    return ERR_NAME_TAKEN if taken else None


def make_recipe(
    recipe_id: str,
    name: str,
    bean: str | None,
    profile: str,
    ratio: float | None,
    params: Mapping[str, float],
    grind: float | None = None,
    dose: float | None = None,
) -> dict[str, Any]:
    """A recipe as stored (``ratio`` None: a profile that ends the shot by
    itself, 1.0.0b3; ``grind`` None: no grind setting, 1.0.0b5; ``dose``
    None: no dose, 1.0.0b8)."""
    recipe = {
        RECIPE_ID: recipe_id,
        RECIPE_NAME: name.strip(),
        RECIPE_BEAN: bean or None,
        RECIPE_PROFILE: profile,
        RECIPE_RATIO: _round(ratio) if ratio is not None else None,
        RECIPE_PARAMS: {k: _round(v) for k, v in params.items() if is_param_key(k)},
    }
    if grind is not None:
        recipe[RECIPE_GRIND] = round_grind(grind)
    if dose is not None:
        recipe[RECIPE_DOSE] = round_dose(dose)
    return recipe


def is_param_key(key: Any) -> bool:
    """A key a recipe can store a value under: a global setting
    (``PARAMS``) or an own profile's parameter (1.0.0)."""
    return isinstance(key, str) and (key in PARAMS or bool(OWN_PARAM_RE.match(key)))


def modified_fields(
    recipe: Mapping[str, Any],
    current: Mapping[str, Any],
    keys: tuple[str, ...] | None = None,
    ratio: bool = True,
) -> list[str]:
    """The fields in which the current settings (``current``: bean,
    profile, ratio, params as ``RecipeManager.current`` gives them) differ
    from ``recipe``: "bean", "profile", "ratio" and the keys of the
    recipe's parameters whose setting has another value now. Values are
    compared at two decimals (as stored). ``keys``: the parameters the
    recipe's profile has (others are orphans, ignored); None: all.
    ``ratio`` False: the ratio is not compared (1.0.0b3: a profile that
    ends the shot by itself); it is never compared when either has none."""
    fields: list[str] = []
    # A recipe without a bean leaves the bean alone: any bean is fine.
    if recipe.get(RECIPE_BEAN) and recipe.get(RECIPE_BEAN) != current.get(RECIPE_BEAN):
        fields.append(FIELD_BEAN)
    if recipe.get(RECIPE_PROFILE) != current.get(RECIPE_PROFILE):
        fields.append(FIELD_PROFILE)
    have = _number(current.get(RECIPE_RATIO))
    if (
        ratio
        and have is not None
        and recipe.get(RECIPE_RATIO) is not None
        and _round(have) != recipe.get(RECIPE_RATIO)
    ):
        fields.append(FIELD_RATIO)
    # 1.0.0b6: a recipe without a grind setting means "not set": any
    # grind setting differs from it.
    want = _number(recipe.get(RECIPE_GRIND))
    have = _number(current.get(RECIPE_GRIND))
    if want is None or have is None:
        differs = (want is None) != (have is None)
    else:
        differs = round_grind(have) != round_grind(want)
    if differs:
        fields.append(FIELD_GRIND)
    # 1.0.0b8: the dose likewise (a recipe without one: "not set").
    want = _number(recipe.get(RECIPE_DOSE))
    have = _number(current.get(RECIPE_DOSE))
    if want is None or have is None:
        differs = (want is None) != (have is None)
    else:
        differs = round_dose(have) != round_dose(want)
    if differs:
        fields.append(FIELD_DOSE)
    now = current.get("values") or {}
    for key, value in (recipe.get(RECIPE_PARAMS) or {}).items():
        if keys is not None and key not in keys:
            continue
        have = _number(now.get(key))
        if have is None or _round(have) != _round(value):
            fields.append(key)
    return fields


def recipes_using(
    recipes: list[dict[str, Any]], field: str, ref: str
) -> list[str]:
    """Names of the recipes whose ``field`` (bean or profile) is ``ref``."""
    key = ref.casefold()
    return [
        r[RECIPE_NAME]
        for r in recipes
        if isinstance(r.get(field), str) and r[field].casefold() == key
    ]


def _same(a: Any, b: Any) -> bool:
    """Two profile references are the same id (case-insensitive)."""
    return isinstance(a, str) and isinstance(b, str) and a.casefold() == b.casefold()


def _own_of(recipe: Mapping[str, Any]) -> dict[str, float]:
    """A recipe's values for own profile parameters (not global settings)."""
    return {
        k: v for k, v in (recipe.get(RECIPE_PARAMS) or {}).items() if k not in PARAMS
    }


# ------------------------------------------------------------------ manager


class RecipeManager:
    """The recipes of one scale, the chosen one, and applying it."""

    def __init__(self, hass: HomeAssistant, autostop: AutoStop, entry_id: str) -> None:
        self.hass = hass
        self.autostop = autostop
        self.recipes: list[dict[str, Any]] = []
        self.active_id: str | None = None
        # The chosen recipe's values for its own profile's parameters
        # (1.0.0): over the definition's while it stays chosen.
        self.overrides: dict[str, float] = {}
        # The current grind setting (1.0.0b5; None: not set).
        self.grind: float | None = None
        # The current dose (1.0.0b8; None: not set): the dose a brew gets
        # when none was weighed.
        self.dose: float | None = None
        self._store: Store[dict[str, Any]] = Store(
            hass, RECIPES_STORAGE_VERSION, RECIPES_STORAGE_KEY.format(entry_id)
        )
        self._dirty = False
        self._listeners: list[CALLBACK_TYPE] = []
        # While a recipe is applied step by step (bean, profile, ...): the
        # recipe select waits for the end (no "modified" in between).
        self.applying = False

    # ---------------------------------------------------------- storage

    async def async_load(self) -> None:
        """Load the recipes and the chosen one."""
        data = await self._store.async_load()
        self.recipes, self.active_id = parse_recipes(data)
        self.overrides = {}
        grind = _number(data.get(RECIPE_GRIND)) if isinstance(data, Mapping) else None
        self.grind = round_grind(grind) if grind is not None else None
        dose = _number(data.get(RECIPE_DOSE)) if isinstance(data, Mapping) else None
        self.dose = round_dose(dose) if dose is not None and dose > 0 else None
        stored = data.get("overrides") if isinstance(data, Mapping) else None
        if self.active_id is not None and isinstance(stored, Mapping):
            for key, value in stored.items():
                value = _number(value)
                if isinstance(key, str) and OWN_PARAM_RE.match(key) and value is not None:
                    self.overrides[key] = _round(value)

    def _data_to_save(self) -> dict[str, Any]:
        self._dirty = False
        return {
            "recipes": self.recipes,
            "active": self.active_id,
            "overrides": dict(self.overrides),
            RECIPE_GRIND: self.grind,
            RECIPE_DOSE: self.dose,
        }

    @callback
    def _changed(self) -> None:
        self._dirty = True
        self._store.async_delay_save(self._data_to_save, 1)
        self._notify()
        # The target shot time number's ``effective`` depends on whether a
        # recipe is chosen.
        self.autostop.throttle.notify()

    async def async_flush(self) -> None:
        """Write a pending delayed save now (unload)."""
        if self._dirty:
            await self._store.async_save(self._data_to_save())

    async def async_remove(self) -> None:
        """Delete the storage file (config entry removed)."""
        await self._store.async_remove()

    # ------------------------------------------------------------ state

    @property
    def active(self) -> dict[str, Any] | None:
        """The chosen recipe (None: none)."""
        return find_recipe(self.recipes, self.active_id) if self.active_id else None

    def find(self, ref: str | None) -> dict[str, Any] | None:
        """A recipe by id or name."""
        return find_recipe(self.recipes, ref)

    def current(self) -> dict[str, Any]:
        """The current settings as a recipe would store them: bean id,
        active profile id, the target ratio (one waiting for the running
        brew's end counts; stored also for a profile that ends the shot by
        itself, 1.0.0b3, but ignored for it), ``params``: the active profile's parameters
        with their values, ``values``: all parameter values. The target
        shot time is the one the next shot gets (a bean's own, if it has
        one and no recipe with a target shot time is chosen)."""
        autostop = self.autostop
        throttle = autostop.throttle
        profile = throttle.profiles.active
        values = {
            **throttle.param_values(),
            PARAM_TARGET_TIME: throttle.effective_target_time(),
            **self.own_values(profile),
        }
        return {
            RECIPE_BEAN: autostop.bean_id,
            RECIPE_PROFILE: profile.id,
            RECIPE_RATIO: autostop.current_ratio,
            RECIPE_PARAMS: {k: values[k] for k in profile.x_params if k in values},
            RECIPE_GRIND: self.grind,
            RECIPE_DOSE: self.dose,
            "values": values,
        }

    def own_values(self, profile: Profile) -> dict[str, float]:
        """An own profile's parameter values as it runs (1.0.0): the
        definition's, with the chosen recipe's over them when the recipe
        is for this profile ({} for built-ins)."""
        values = own_param_values(profile)
        recipe = self.active
        if values and recipe is not None and _same(recipe.get(RECIPE_PROFILE), profile.id):
            for key, value in self.overrides.items():
                if key in values:
                    values[key] = value
        return values

    def _profile_of(self, recipe: Mapping[str, Any]) -> Profile | None:
        return self.autostop.throttle.profiles.library.get(recipe.get(RECIPE_PROFILE))

    def modified_fields(self) -> list[str]:
        """Where the current settings differ from the chosen recipe ([]
        without one). Values for parameters its profile no longer has are
        ignored."""
        recipe = self.active
        if recipe is None:
            return []
        profile = self._profile_of(recipe)
        keys = profile.x_params if profile is not None else ()
        current = self.current()
        # 1.0.0b3: no ratio for a profile that ends the shot by itself (the
        # recipe's or the active one).
        ratio = not (
            self.autostop.profile_sets_target(recipe.get(RECIPE_PROFILE))
            or self.autostop.profile_sets_target(current[RECIPE_PROFILE])
        )
        return modified_fields(recipe, current, keys, ratio=ratio)

    @callback
    def fill_missing_ratios(self, ratio: float) -> None:
        """Recipes without a ratio (``null``, written by 1.0.0b3 for a
        profile that ends the shot by itself) get ``ratio`` (the target
        ratio at the start), so every stored recipe has a number again and
        older versions read it; saved when any changed."""
        if not any(r[RECIPE_RATIO] is None for r in self.recipes):
            return
        value = _round(min(RATIO_MAX, max(0.0, float(ratio))))
        self.recipes = [
            {**r, RECIPE_RATIO: value} if r[RECIPE_RATIO] is None else r for r in self.recipes
        ]
        self._dirty = True
        self._store.async_delay_save(self._data_to_save, 1)

    @callback
    def set_grind(self, value: float | None) -> None:
        """Set the current grind setting (None: not set). Stored with
        GRIND_DECIMALS decimals; the range is the number's (HA checks it
        for the service), never applied here."""
        value = round_grind(value) if value is not None else None
        if value == self.grind:
            return
        self.grind = value
        self._changed()

    @callback
    def set_dose(self, value: float | None) -> None:
        """Set the current dose (1.0.0b8; None or <= 0: not set). The range
        is the number's (HA checks it for the service), never applied here."""
        value = round_dose(value) if value is not None and value > 0 else None
        if value == self.dose:
            return
        self.dose = value
        self._changed()

    def using_bean(self, bean_id: str) -> list[str]:
        """Names of the recipes with this bean."""
        return recipes_using(self.recipes, RECIPE_BEAN, bean_id)

    def using_profile(self, profile_id: str) -> list[str]:
        """Names of the recipes with this pump profile."""
        return recipes_using(self.recipes, RECIPE_PROFILE, profile_id)

    # ------------------------------------------------------------ edits

    @callback
    def select(self, ref: str | None) -> dict[str, Any] | None:
        """Choose a recipe (by id or name; None or "none": no recipe) and
        apply it: bean, then profile, then ratio and parameters. Choosing
        the chosen one again applies it again (discards changes by hand)."""
        # A target shot time set by hand with a recipe chosen (1.0.0b9,
        # ``target_time_live``) is discarded by choosing a recipe or none.
        self.autostop.throttle.target_time_live = None
        if ref is None or ref == RECIPE_NONE:
            if self.active_id is not None:
                self.active_id = None
                self.overrides = {}
                self._changed()
            return None
        recipe = self.find(ref)
        if recipe is None:
            raise RecipeError(ERR_UNKNOWN, recipe=ref)
        # Chosen once it is applied; a failure in between leaves the choice
        # as it was (what was already set stays set).
        self.applying = True
        try:
            own = self._apply(recipe)
        finally:
            self.applying = False
        self.active_id = recipe[RECIPE_ID]
        self.overrides = own
        self._changed()
        return recipe

    def _apply(self, recipe: Mapping[str, Any]) -> dict[str, float]:
        """Apply ``recipe``; returns its values for its own profile's
        parameters (the overrides, 1.0.0)."""
        autostop = self.autostop
        throttle = autostop.throttle
        bean_id = recipe.get(RECIPE_BEAN)
        if bean_id:
            if autostop.bean_by_id(bean_id) is None:
                _LOGGER.warning(
                    "%s: recipe %s: its bean is gone; the active bean stays",
                    autostop.coordinator.address, recipe[RECIPE_NAME],
                )
            else:
                autostop.select_bean(bean_id)
        profile = throttle.profiles.library.get(recipe[RECIPE_PROFILE])
        if profile is None:
            _LOGGER.warning(
                "%s: recipe %s: its pump profile is gone; the active profile "
                "stays", autostop.coordinator.address, recipe[RECIPE_NAME],
            )
        else:
            # Set by the recipe, not chosen by hand: the bean memory is not
            # written (the recipe lies on top of it).
            throttle.select_profile(profile.id, chosen=False)
        # No ratio for a profile that ends the shot by itself (1.0.0b3; one
        # stored before is ignored).
        if recipe[RECIPE_RATIO] is not None and not (
            profile is not None and autostop.profile_sets_target(profile.id)
        ):
            autostop.apply_recipe_ratio(recipe[RECIPE_RATIO])
        own: dict[str, float] = {}
        keys = profile.x_params if profile is not None else ()
        for key, value in (recipe.get(RECIPE_PARAMS) or {}).items():
            if key in PARAMS:
                throttle.set_param(key, value)
            elif key in keys:
                own[key] = value
            # else: a value for a parameter the profile no longer has
        # 1.0.0b5: the grind setting as stored (also outside the range);
        # 1.0.0b6: a recipe without one clears it (not set).
        grind = recipe.get(RECIPE_GRIND)
        self.grind = round_grind(grind) if grind is not None else None
        # 1.0.0b8: the dose likewise (a recipe without one clears it).
        dose = recipe.get(RECIPE_DOSE)
        self.dose = round_dose(dose) if dose is not None else None
        return own

    @callback
    def save(self, name: str | None = None) -> tuple[dict[str, Any], bool]:
        """Store the current settings: as the chosen recipe (``name``
        None: overwrite it) or as a new recipe called ``name``, which is
        then the chosen one. Returns (recipe, created)."""
        current = self.current()
        if not current[RECIPE_PROFILE]:
            raise RecipeError(ERR_NO_PROFILE)
        if name is None:
            recipe = self.active
            if recipe is None:
                raise RecipeError(ERR_NONE_CHOSEN)
            new = make_recipe(
                recipe[RECIPE_ID], recipe[RECIPE_NAME], current[RECIPE_BEAN],
                current[RECIPE_PROFILE], current[RECIPE_RATIO], current[RECIPE_PARAMS],
                current[RECIPE_GRIND], current[RECIPE_DOSE],
            )
            self.recipes = [new if r[RECIPE_ID] == new[RECIPE_ID] else r for r in self.recipes]
            self._keep_target_time(new)
            self.overrides = _own_of(new)
            self._changed()
            return new, False
        name = name.strip()
        if error := name_error(self.recipes, name):
            raise RecipeError(error, name=name, max=str(NAME_MAX))
        new = make_recipe(
            ulid_now(), name, current[RECIPE_BEAN], current[RECIPE_PROFILE],
            current[RECIPE_RATIO], current[RECIPE_PARAMS], current[RECIPE_GRIND],
            current[RECIPE_DOSE],
        )
        self.recipes = [*self.recipes, new]
        self.active_id = new[RECIPE_ID]
        self.overrides = _own_of(new)
        self._keep_target_time(new)
        self._changed()
        return new, True

    def _keep_target_time(self, recipe: Mapping[str, Any]) -> None:
        """A saved recipe stores the target shot time the next shot gets
        (maybe a bean's own); chosen, its value applies through the global
        setting: set that to it, so saving does not change the next shot."""
        value = (recipe.get(RECIPE_PARAMS) or {}).get(PARAM_TARGET_TIME)
        throttle = self.autostop.throttle
        if value is not None and _round(throttle.target_time) != value:
            throttle.set_param(PARAM_TARGET_TIME, value)

    @callback
    def rename(self, ref: str, name: str) -> dict[str, Any]:
        """Give a recipe another name."""
        recipe = self.find(ref)
        if recipe is None:
            raise RecipeError(ERR_UNKNOWN, recipe=ref)
        name = (name or "").strip()
        if error := name_error(self.recipes, name, recipe[RECIPE_ID]):
            raise RecipeError(error, name=name, max=str(NAME_MAX))
        new = {**recipe, RECIPE_NAME: name}
        self.recipes = [new if r[RECIPE_ID] == new[RECIPE_ID] else r for r in self.recipes]
        self._changed()
        return new

    @callback
    def delete(self, ref: str) -> dict[str, Any]:
        """Delete a recipe; if it was the chosen one, none is chosen (the
        settings stay as they are)."""
        recipe = self.find(ref)
        if recipe is None:
            raise RecipeError(ERR_UNKNOWN, recipe=ref)
        self.recipes = [r for r in self.recipes if r[RECIPE_ID] != recipe[RECIPE_ID]]
        if self.active_id == recipe[RECIPE_ID]:
            self.active_id = None
            self.overrides = {}
        self._changed()
        return recipe

    @callback
    def profile_saved(self, old: Profile, new: Profile) -> None:
        """An own profile got a new definition (the profile editor, 1.0.0):
        an override of the chosen recipe for a field whose definition value
        changed (or that is no parameter any more) is dropped: the new
        value runs, and the recipe shows as modified."""
        recipe = self.active
        if recipe is None or not self.overrides or not _same(recipe.get(RECIPE_PROFILE), new.id):
            return
        before = own_param_values(old)
        after = own_param_values(new)
        keep = {
            k: v for k, v in self.overrides.items()
            if k in after and k in before and _round(before[k]) == _round(after[k])
        }
        if keep != self.overrides:
            self.overrides = keep
            self._changed()

    # -------------------------------------------------------- listeners

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> Callable[[], None]:
        """Call ``listener`` when the recipes or the chosen one change."""
        self._listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _remove
