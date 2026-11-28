"""Bean profiles: a name, target ratios and an optional note per bean.

The profiles live in the config entry options (edited in the options flow);
which one is active is integration state (``AutoStop.bean_id``, stored with
the targets). The stop learning stays one shared model: the bean only
labels the brews.

0.7.0b6: a bean remembers its pump profile (``profile``: choosing a profile
while the bean is active makes it the bean's) and keeps one target ratio
per pump profile (``ratios``: {profile label: ratio}, e.g. Standard 1:2.7,
Allongé 1:5). Selecting a bean selects its profile, then its ratio for that
profile; choosing another profile loads the bean's ratio for it (missing:
the bean's ratio, then remembered; up to 1.0.0b3 first the profile's own
top-level ratio target). Since 1.0.0b4 only built-ins use these ratios:
own profiles end the shot by their last phase or are stopped by hand;
changing the target ratio writes it back for the active profile. ``ratio``
stays the ratio for the bean's own profile (Standard without one): older
versions read only that, and a bean without ``ratios`` (written by them)
is read as ``{its profile or Standard: ratio}``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import BEAN_NONE, CONF_BEANS
from .profiles import (
    PROFILE_STANDARD,
    builtin_id,
    label_key,
)

BEAN_ID = "id"
BEAN_NAME = "name"
BEAN_RATIO = "ratio"
BEAN_NOTE = "note"
# Optional target shot time (s) of the pump throttle for this bean (0.6.0);
# missing = the global target shot time.
BEAN_SHOT_TIME = "shot_time"
SHOT_TIME_MIN = 10.0
SHOT_TIME_MAX = 90.0
# Optional default pump profile (label) of this bean (0.7.0): selecting the
# bean selects it (when it exists); missing = the active profile stays.
BEAN_PROFILE = "profile"
PROFILE_LABEL_MAX = 60
# Target ratio per pump profile (0.7.0b6): {profile label: ratio}.
BEAN_RATIOS = "ratios"
# The ``ratio`` as 0.7.0b6+ last wrote it. An older version (after a
# downgrade) changes ``ratio`` only: a ``ratio`` that differs from this
# marker was set there and wins for the bean's own profile.
BEAN_RATIO_WRITTEN = "ratio_written"

# Not allowed as a bean name: the select's "none" option and its labels,
# and the states a dashboard template yields for a missing helper.
RESERVED_NAMES = frozenset({BEAN_NONE, "none", "keine", "unknown", "unavailable"})
# Longer names do not fit a select state (255) and break the layout.
NAME_MAX = 60  # also hard-coded in options.error.bean_name_too_long (strings/translations)

# Name errors (translation keys, options flow and services).
ERR_NAME_EMPTY = "bean_name_empty"
ERR_NAME_TOO_LONG = "bean_name_too_long"
ERR_NAME_RESERVED = "bean_name_reserved"
ERR_NAME_TAKEN = "bean_name_taken"

RATIO_MIN = 0.5
RATIO_MAX = 5.0


def beans_from_options(options: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Valid bean profiles from the options (invalid entries skipped)."""
    beans: list[dict[str, Any]] = []
    for raw in options.get(CONF_BEANS) or []:
        if not isinstance(raw, Mapping):
            continue
        try:
            bean = {
                BEAN_ID: str(raw[BEAN_ID]),
                BEAN_NAME: str(raw[BEAN_NAME]).strip(),
                BEAN_RATIO: float(raw[BEAN_RATIO]),
                BEAN_NOTE: raw.get(BEAN_NOTE) or None,
            }
        except (KeyError, TypeError, ValueError):
            continue
        shot_time = raw.get(BEAN_SHOT_TIME)
        if isinstance(shot_time, (int, float)) and not isinstance(shot_time, bool):
            if SHOT_TIME_MIN <= shot_time <= SHOT_TIME_MAX:
                bean[BEAN_SHOT_TIME] = float(shot_time)
        profile = raw.get(BEAN_PROFILE)
        if isinstance(profile, str) and 0 < len(profile.strip()) <= PROFILE_LABEL_MAX:
            bean[BEAN_PROFILE] = profile.strip()
        bean[BEAN_RATIOS] = _ratios(raw, bean.get(BEAN_PROFILE))
        _mirror(bean)
        if bean[BEAN_NAME]:
            beans.append(bean)
    return beans


def _ratio_ok(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and RATIO_MIN <= value <= RATIO_MAX
    )


def _ratios(raw: Mapping[str, Any], profile: str | None) -> dict[str, float]:
    """A stored bean's ratios per profile; the old format (``ratio``
    only) as the ratio of its profile (Standard without one)."""
    ratios: dict[str, float] = {}
    stored = raw.get(BEAN_RATIOS)
    if isinstance(stored, Mapping):
        for label, value in stored.items():
            if (
                isinstance(label, str)
                and 0 < len(label.strip()) <= PROFILE_LABEL_MAX
                and _ratio_ok(value)
            ):
                ratios[label.strip()] = round(float(value), 2)
    own = profile or PROFILE_STANDARD
    ratio = raw.get(BEAN_RATIO)
    if _ratio_ok(ratio):
        ratio = round(float(ratio), 2)
        written = raw.get(BEAN_RATIO_WRITTEN)
        if not ratios:
            ratios[own] = ratio  # the old format
        elif _ratio_ok(written) and round(float(written), 2) != ratio:
            # Changed by an older version after a downgrade (it keeps
            # ``ratios`` and the marker, changes only ``ratio``): it wins
            # for the bean's own profile.
            ratios = _set_ratio(ratios, own, ratio)
    return ratios


def _mirror(bean: dict[str, Any]) -> dict[str, Any]:
    """Set ``ratio`` to the bean's ratio for its own profile (Standard
    without one) where it has one, and the marker to it."""
    own = bean.get(BEAN_PROFILE) or PROFILE_STANDARD
    mirrored = bean_ratio_for(bean, own)
    if mirrored is not None:
        bean[BEAN_RATIO] = mirrored
    if _ratio_ok(bean.get(BEAN_RATIO)):
        bean[BEAN_RATIO_WRITTEN] = round(float(bean[BEAN_RATIO]), 2)
    return bean


def bean_ratio_for(bean: Mapping[str, Any], label: str) -> float | None:
    """The bean's own target ratio for the pump profile ``label`` (None:
    none remembered)."""
    ratios = bean.get(BEAN_RATIOS)
    if not isinstance(ratios, Mapping):
        ratios = _ratios(bean, bean.get(BEAN_PROFILE))
    key = label_key(label)
    return next(
        (float(v) for k, v in ratios.items() if label_key(k) == key and _ratio_ok(v)),
        None,
    )


def find_bean(
    beans: list[dict[str, Any]], bean_id: str | None
) -> dict[str, Any] | None:
    """The bean with ``bean_id`` (None if unknown)."""
    if bean_id is None:
        return None
    return next((b for b in beans if b[BEAN_ID] == bean_id), None)


def find_bean_by_name(
    beans: list[dict[str, Any]], name: str
) -> dict[str, Any] | None:
    """The bean called ``name`` (case-insensitive)."""
    key = name.strip().casefold()
    return next((b for b in beans if b[BEAN_NAME].casefold() == key), None)


def name_error(
    beans: list[dict[str, Any]], name: str | None, own_id: str | None = None
) -> str | None:
    """Why ``name`` cannot be a bean name (error key), or None.

    Empty (also None), longer than NAME_MAX, reserved (the select's "none"
    option, as translated "None"/"Keine", "unknown"/"unavailable"), or taken
    by another bean (case-insensitive).
    """
    name = (name or "").strip()
    if not name:
        return ERR_NAME_EMPTY
    if len(name) > NAME_MAX:
        return ERR_NAME_TOO_LONG
    if name.casefold() in RESERVED_NAMES:
        return ERR_NAME_RESERVED
    other = find_bean_by_name(beans, name)
    if other is not None and other[BEAN_ID] != own_id:
        return ERR_NAME_TAKEN
    return None


def make_bean(
    bean_id: str,
    name: str,
    ratio: float,
    note: str | None = None,
    shot_time: float | None = None,
    profile: str | None = None,
    ratios: Mapping[str, float] | None = None,
    write_ratio: bool = True,
) -> dict[str, Any]:
    """A bean profile as stored in the options (options flow, service).
    ``shot_time``: the throttle's target shot time for this bean,
    ``profile``: its pump profile label (both left out when None).
    ``ratios``: its ratios per profile so far (edit); ``ratio`` is set as
    the one for ``profile`` (Standard without one). ``write_ratio`` False:
    ``ratios`` stay as they are (the form's ratio was not touched while its
    profile changed); ``ratio`` is then the one the bean has for
    ``profile``, if any."""
    note = str(note or "").strip()
    bean: dict[str, Any] = {
        BEAN_ID: bean_id,
        BEAN_NAME: str(name).strip(),
        BEAN_RATIO: round(float(ratio), 2),
        BEAN_NOTE: note or None,
    }
    if shot_time is not None:
        bean[BEAN_SHOT_TIME] = round(float(shot_time), 1)
    if profile is not None and str(profile).strip():
        bean[BEAN_PROFILE] = str(profile).strip()
    own = bean.get(BEAN_PROFILE) or PROFILE_STANDARD
    if write_ratio:
        bean[BEAN_RATIOS] = _set_ratio(dict(ratios or {}), own, bean[BEAN_RATIO])
    else:
        bean[BEAN_RATIOS] = dict(ratios or {})
    return _mirror(bean)


def _set_ratio(ratios: dict[str, float], label: str, ratio: float) -> dict[str, float]:
    """``ratios`` with the one for ``label`` set (an existing spelling of
    the same label replaced)."""
    key = label_key(label)
    out = {k: v for k, v in ratios.items() if label_key(k) != key}
    out[label] = round(float(ratio), 2)
    return out


def with_bean_update(
    options: Mapping[str, Any],
    bean_id: str,
    *,
    profile: str | None = None,
    ratio: float | None = None,
    ratio_profile: str | None = None,
) -> dict[str, Any]:
    """New options with one bean changed: its pump profile (``profile``)
    and/or its ratio for ``ratio_profile`` (default: its own profile, or
    Standard). ``ratio`` mirrors the ratio for its own profile (older
    versions read only that)."""
    beans = []
    for raw in options.get(CONF_BEANS) or []:
        if not isinstance(raw, Mapping):
            continue
        bean = dict(raw)
        if bean.get(BEAN_ID) == bean_id:
            own = bean.get(BEAN_PROFILE)
            ratios = _ratios(bean, own if isinstance(own, str) else None)
            if profile is not None:
                bean[BEAN_PROFILE] = own = profile
            if ratio is not None:
                ratios = _set_ratio(
                    ratios, ratio_profile or own or PROFILE_STANDARD, ratio
                )
            bean[BEAN_RATIOS] = ratios
            _mirror(bean)
        beans.append(bean)
    return {**options, CONF_BEANS: beans}


def without_profile(options: Mapping[str, Any], label: str) -> dict[str, Any] | None:
    """New options with the pump profile ``label`` (deleted) removed from
    the beans that had it as their profile; their ``ratio`` then mirrors
    their Standard ratio. Their ratio for it is kept (should a profile of
    that label come back). None when no bean had it."""
    key = label_key(label)
    changed = False
    beans = []
    for raw in options.get(CONF_BEANS) or []:
        if (
            isinstance(raw, Mapping)
            and isinstance(raw.get(BEAN_PROFILE), str)
            and label_key(raw[BEAN_PROFILE]) == key
        ):
            bean = dict(raw)
            bean[BEAN_RATIOS] = _ratios(bean, bean[BEAN_PROFILE])
            del bean[BEAN_PROFILE]
            raw = _mirror(bean)
            changed = True
        beans.append(raw)
    return {**options, CONF_BEANS: beans} if changed else None


def with_bean_ratio(
    options: Mapping[str, Any],
    bean_id: str,
    ratio: float,
    profile: str | None = None,
) -> dict[str, Any]:
    """New options with one bean's ratio for ``profile`` (default: its own
    profile, or Standard) replaced."""
    return with_bean_update(options, bean_id, ratio=ratio, ratio_profile=profile)


def migrate_bean_ratios(options: Mapping[str, Any]) -> dict[str, Any]:
    """1.3 -> 1.4 (0.7.0b6): every bean's ``ratio`` becomes its ratio for
    its pump profile (Standard without one) in ``ratios``; ``ratio`` and
    everything else stay (older versions keep working)."""
    if CONF_BEANS not in options:
        return dict(options)
    beans = []
    for raw in options.get(CONF_BEANS) or []:
        if isinstance(raw, dict) and not isinstance(raw.get(BEAN_RATIOS), Mapping):
            own = raw.get(BEAN_PROFILE)
            raw = _mirror(
                {**raw, BEAN_RATIOS: _ratios(raw, own if isinstance(own, str) else None)}
            )
        beans.append(raw)
    return {**options, CONF_BEANS: beans}


def migrate_bean_profiles(options: Mapping[str, Any]) -> dict[str, Any]:
    """Options with every bean's default pump profile that names a built-in
    by its pre-0.7.0b5 German label (or another spelling) set to the id;
    other labels (imported profiles) unchanged."""
    beans = []
    for raw in options.get(CONF_BEANS) or []:
        if isinstance(raw, dict) and isinstance(raw.get(BEAN_PROFILE), str):
            pid = builtin_id(raw[BEAN_PROFILE])
            if pid is not None:
                raw = {**raw, BEAN_PROFILE: pid}
        beans.append(raw)
    if CONF_BEANS not in options:
        return dict(options)
    return {**options, CONF_BEANS: beans}


# ------------------------------------------------- runtime state (0.8.0b2)
#
# What changes while brewing - a bean's pump profile (the one chosen last
# while it was active) and its ratio per pump profile - lives in the
# integration's own bean store (``AutoStop.bean_states``, a file of its
# own), not in the config entry options: every options write makes Home
# Assistant (and integrations watching config entries) do work far beyond
# this integration. The options keep the bean's definition: id, name, note,
# target shot time and ``ratio``.
#
# ``ratio`` in the options is the bean's ratio for *Standard* (as of the
# last options write): an older version (0.7.0 and before) reads a bean
# without ``ratios`` as {Standard: ratio}, so after a downgrade espresso
# keeps its espresso ratio (not, say, the bean's Allongé ratio). A bean
# without a Standard ratio gets the ratio choosing Standard would give it
# (``options_ratio``).
#
# State per bean id: {"ratios": {profile label: ratio}, "profile": label
# (missing: none), "base": the options ``ratio`` it goes with}. An options
# ``ratio`` (or a Standard ratio written by an older version) that differs
# from ``base`` was changed there: it becomes the bean's Standard ratio;
# one equal to ``base`` is unchanged and the stored one stays.

BEAN_RUNTIME_KEYS = (BEAN_PROFILE, BEAN_RATIOS, BEAN_RATIO_WRITTEN)
STATE_BASE = "base"
# 1.0.0b9 (decision 0057): the target shot time set with the number while
# the bean is active (no recipe chosen) is runtime state too: ``shot_time``
# in the bean's state, with ``shot_time_base`` = the options' target shot
# time it was set over (0: none). It wins while the options still have that
# value; a target shot time changed in the options flow wins over it (the
# options flow saves the bean with the value it shows, the state's, so it
# goes into the options there). Older versions ignore both keys.
STATE_SHOT_TIME = "shot_time"
STATE_SHOT_TIME_BASE = "shot_time_base"
_SHOT_TIME_KEYS = (STATE_SHOT_TIME, STATE_SHOT_TIME_BASE)


def _shot_time_ok(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and SHOT_TIME_MIN <= value <= SHOT_TIME_MAX
    )


def options_shot_time_base(raw: Mapping[str, Any]) -> float:
    """An options bean's target shot time as a ``shot_time_base`` (0: none)."""
    value = raw.get(BEAN_SHOT_TIME)
    return round(float(value), 1) if _shot_time_ok(value) else 0.0


def _keep_shot_time(
    state: dict[str, Any], old: Mapping[str, Any] | None
) -> dict[str, Any]:
    """``state`` with the runtime target shot time of ``old`` (if any)."""
    if old is not None and STATE_SHOT_TIME in old:
        for key in _SHOT_TIME_KEYS:
            if key in old:
                state[key] = old[key]
    return state


def has_runtime(raw: Mapping[str, Any]) -> bool:
    """Whether an options bean still carries runtime values (options flow
    of an unloaded entry, an older version, or before 0.8.0b2)."""
    return any(key in raw for key in BEAN_RUNTIME_KEYS)


def options_ratio(bean: Mapping[str, Any]) -> float:
    """The ``ratio`` a (parsed) bean gets in the options: the ratio it gets
    with the pump profile Standard - as ``AutoStop._bean_ratio`` picks it:
    its own Standard ratio, else the bean's ``ratio`` as the starting value
    (the ratio for its own profile, what choosing Standard would set and
    remember)."""
    standard = bean_ratio_for(bean, PROFILE_STANDARD)
    if standard is not None:
        return standard
    own = bean_ratio_for(bean, bean.get(BEAN_PROFILE) or PROFILE_STANDARD)
    return own if own is not None else round(float(bean[BEAN_RATIO]), 2)


def bean_definition(raw: Mapping[str, Any], ratio: float | None = None) -> dict[str, Any]:
    """An options bean without its runtime values (``ratio``: replaced)."""
    out = {k: v for k, v in raw.items() if k not in BEAN_RUNTIME_KEYS}
    if ratio is not None:
        out[BEAN_RATIO] = ratio
    return out


def parse_bean_states(data: Any) -> dict[str, dict[str, Any]]:
    """Stored bean states, invalid entries and values skipped."""
    states: dict[str, dict[str, Any]] = {}
    if not isinstance(data, Mapping):
        return states
    for bean_id, raw in data.items():
        if not isinstance(raw, Mapping):
            continue
        state: dict[str, Any] = {BEAN_RATIOS: {}}
        ratios = raw.get(BEAN_RATIOS)
        if isinstance(ratios, Mapping):
            for label, value in ratios.items():
                if (
                    isinstance(label, str)
                    and 0 < len(label.strip()) <= PROFILE_LABEL_MAX
                    and _ratio_ok(value)
                ):
                    state[BEAN_RATIOS][label.strip()] = round(float(value), 2)
        profile = raw.get(BEAN_PROFILE)
        if isinstance(profile, str) and 0 < len(profile.strip()) <= PROFILE_LABEL_MAX:
            state[BEAN_PROFILE] = profile.strip()
        if _ratio_ok(raw.get(STATE_BASE)):
            state[STATE_BASE] = round(float(raw[STATE_BASE]), 2)
        base = raw.get(STATE_SHOT_TIME_BASE)
        if _shot_time_ok(raw.get(STATE_SHOT_TIME)) and (
            base == 0 or _shot_time_ok(base)
        ):
            state[STATE_SHOT_TIME] = round(float(raw[STATE_SHOT_TIME]), 1)
            state[STATE_SHOT_TIME_BASE] = round(float(base), 1)
        states[str(bean_id)] = state
    return states


def bean_state_of(bean: Mapping[str, Any], base: float | None) -> dict[str, Any]:
    """The runtime state of a (parsed) bean; ``base``: the options
    ``ratio`` it goes with."""
    state: dict[str, Any] = {BEAN_RATIOS: dict(bean.get(BEAN_RATIOS) or {})}
    if bean.get(BEAN_PROFILE):
        state[BEAN_PROFILE] = bean[BEAN_PROFILE]
    if _ratio_ok(base):
        state[STATE_BASE] = round(float(base), 2)
    return state


def beans_with_state(
    options: Mapping[str, Any], states: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The bean profiles: the options' definitions with their stored state
    (an options bean still carrying runtime values: those)."""
    raws: list[Any] = []
    for raw in options.get(CONF_BEANS) or []:
        if isinstance(raw, Mapping) and not has_runtime(raw):
            state = states.get(str(raw.get(BEAN_ID)))
            if state is not None:
                base = options_shot_time_base(raw)
                raw = {**raw, BEAN_RATIOS: dict(state.get(BEAN_RATIOS) or {})}
                if state.get(BEAN_PROFILE):
                    raw[BEAN_PROFILE] = state[BEAN_PROFILE]
                if (
                    STATE_SHOT_TIME in state
                    and state.get(STATE_SHOT_TIME_BASE) == base
                ):
                    # Set with the number (1.0.0b9), the options unchanged
                    # since: the runtime value wins.
                    raw[BEAN_SHOT_TIME] = state[STATE_SHOT_TIME]
        raws.append(raw)
    return beans_from_options({CONF_BEANS: raws})


def split_beans(
    beans: list[dict[str, Any]], options: Mapping[str, Any]
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """(Parsed) beans as the options flow saves them, split into their
    states (authoritative: also a cleared profile) and their definitions
    for the options (``ratio``: see ``options_ratio``)."""
    states: dict[str, dict[str, Any]] = {}
    definitions: list[dict[str, Any]] = []
    for bean in beans:
        ratio = options_ratio(bean)
        states[bean[BEAN_ID]] = bean_state_of(bean, ratio)
        definitions.append(bean_definition(bean, ratio))
    return states, definitions


def absorb_bean_options(
    options: Mapping[str, Any], states: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    """Take runtime values out of the options into the bean states.

    Returns the new states and the new options (None: the options stay).
    An options bean with runtime values (an older version, the options
    flow of an unloaded entry, data before 0.8.0b2) updates its state: its
    ratios per profile replace the stored ones of the same profile (others
    are kept) - except a Standard ratio equal to the state's ``base``: that
    is the options' own value, unchanged there, and the stored (maybe
    newer) one stays. A profile it names replaces the stored one,
    ``"profile": null`` (options flow of an unloaded entry) clears it, no
    ``profile`` key keeps it (an older version does not know it). The
    options keep its definition with ``ratio`` = ``options_ratio``. An options
    ``ratio`` that differs from the state's ``base`` (changed by an older
    version) becomes the Standard ratio. States of beans that are gone are
    dropped. Idempotent: a second run changes nothing.
    """
    new_states = {k: dict(v) for k, v in states.items()}
    beans: list[Any] = []
    changed = False
    for raw in options.get(CONF_BEANS) or []:
        if not isinstance(raw, Mapping):
            beans.append(raw)
            continue
        bean_id = str(raw.get(BEAN_ID))
        state = new_states.get(bean_id)
        if has_runtime(raw):
            parsed = beans_from_options({CONF_BEANS: [raw]})
            if not parsed:
                beans.append(raw)  # invalid: left as it is
                continue
            bean = parsed[0]
            ratios = dict((state or {}).get(BEAN_RATIOS) or {})
            base = (state or {}).get(STATE_BASE)
            standard = label_key(PROFILE_STANDARD)
            for label, value in bean[BEAN_RATIOS].items():
                if (
                    state is not None
                    and label_key(label) == standard
                    and base is not None
                    and round(float(value), 2) == base
                ):
                    continue  # unchanged in the options: the stored one stays
                ratios = _set_ratio(ratios, label, value)
            merged = {**bean, BEAN_RATIOS: ratios}
            if raw.get(BEAN_PROFILE, "") is None:
                merged.pop(BEAN_PROFILE, None)  # cleared (options flow)
            elif not bean.get(BEAN_PROFILE) and (state or {}).get(BEAN_PROFILE):
                merged[BEAN_PROFILE] = state[BEAN_PROFILE]
            ratio = options_ratio(merged)
            new_states[bean_id] = _keep_shot_time(bean_state_of(merged, ratio), state)
            beans.append(bean_definition(raw, ratio))
            changed = True
            continue
        beans.append(raw)
        ratio = raw.get(BEAN_RATIO)
        if (
            state is not None
            and _ratio_ok(ratio)
            and state.get(STATE_BASE) is not None
            and round(float(ratio), 2) != state[STATE_BASE]
        ):
            state[BEAN_RATIOS] = _set_ratio(
                dict(state.get(BEAN_RATIOS) or {}), PROFILE_STANDARD, float(ratio)
            )
            state[STATE_BASE] = round(float(ratio), 2)
    ids = {str(b.get(BEAN_ID)) for b in beans if isinstance(b, Mapping)}
    new_states = {k: v for k, v in new_states.items() if k in ids}
    return new_states, ({**options, CONF_BEANS: beans} if changed else None)


def with_state_update(
    states: Mapping[str, Mapping[str, Any]],
    bean: Mapping[str, Any],
    *,
    profile: str | None = None,
    ratio: float | None = None,
    ratio_profile: str | None = None,
) -> dict[str, dict[str, Any]]:
    """New states with one (parsed) bean changed: its pump profile
    (``profile``) and/or its ratio for ``ratio_profile`` (default: its own
    profile, or Standard). ``base`` stays (the options are not written)."""
    bean_id = str(bean[BEAN_ID])
    old = states.get(bean_id)
    base = (old or {}).get(STATE_BASE)
    if base is None:
        base = options_ratio(bean)
    state = _keep_shot_time(bean_state_of(bean, base), old)
    if profile is not None:
        state[BEAN_PROFILE] = profile
    if ratio is not None:
        state[BEAN_RATIOS] = _set_ratio(
            state[BEAN_RATIOS],
            ratio_profile or state.get(BEAN_PROFILE) or PROFILE_STANDARD,
            ratio,
        )
    return {**{k: dict(v) for k, v in states.items()}, bean_id: state}


def with_shot_time(
    states: Mapping[str, Mapping[str, Any]],
    bean: Mapping[str, Any],
    shot_time: float,
    options_bean: Mapping[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """New states with the (parsed) bean's target shot time set at runtime
    (1.0.0b9); ``options_bean``: its definition in the options (the base)."""
    new = with_state_update(states, bean)
    state = new[str(bean[BEAN_ID])]
    state[STATE_SHOT_TIME] = round(
        min(SHOT_TIME_MAX, max(SHOT_TIME_MIN, float(shot_time))), 1
    )
    state[STATE_SHOT_TIME_BASE] = options_shot_time_base(options_bean or {})
    return new


def states_without_profile(
    states: Mapping[str, Mapping[str, Any]], label: str
) -> dict[str, dict[str, Any]] | None:
    """New states with the pump profile ``label`` (deleted) removed from
    the beans that had it; their ratio for it is kept (should a profile of
    that label come back). None when no bean had it."""
    key = label_key(label)
    changed = False
    new: dict[str, dict[str, Any]] = {}
    for bean_id, state in states.items():
        state = dict(state)
        if isinstance(state.get(BEAN_PROFILE), str) and label_key(state[BEAN_PROFILE]) == key:
            del state[BEAN_PROFILE]
            changed = True
        new[bean_id] = state
    return new if changed else None


def states_with_profile_ids(
    states: Mapping[str, Mapping[str, Any]], resolve: Any
) -> dict[str, dict[str, Any]] | None:
    """Bean states with imported pump profiles named by their stable id
    (0.9.0) instead of their label: the bean's profile and the keys of its
    ratios. ``resolve(label)`` gives the id of the profile a label (or id)
    names, None for none (a deleted profile: its ratio stays under the old
    key). Two keys for the same profile (an older version wrote the label
    again after a downgrade): the label's value wins, it is the newer.
    None when nothing changed (idempotent)."""
    changed = False
    new: dict[str, dict[str, Any]] = {}
    for bean_id, state in states.items():
        state = dict(state)
        profile = state.get(BEAN_PROFILE)
        if isinstance(profile, str):
            pid = resolve(profile)
            if pid is not None and pid != profile:
                state[BEAN_PROFILE] = pid
                changed = True
        ratios = state.get(BEAN_RATIOS)
        if isinstance(ratios, Mapping):
            out: dict[str, float] = {}
            relabelled: dict[str, float] = {}
            for key, value in ratios.items():
                pid = resolve(key)
                if pid is not None and pid != key:
                    relabelled[pid] = value
                    changed = True
                else:
                    out[key] = value
            for pid, value in relabelled.items():
                out = {k: v for k, v in out.items() if label_key(k) != label_key(pid)}
                out[pid] = value
            state[BEAN_RATIOS] = out
        new[bean_id] = state
    return new if changed else None
