"""Profile editor (1.0.0): websocket commands of the card
``custom:difluid-profile-editor``.

- ``difluid_scale/profile/list``: the pump profiles (id, label, name,
  built-in) and the active one.
- ``difluid_scale/profile/get``: one profile as the editor edits it (its
  definition JSON, ``draft``), its ``revision``, the recipes that use it,
  its preview (the same shape as ``difluid_scale/profile``) and the limits.
- ``difluid_scale/profile/validate``: every problem of a draft, each at its
  field (``path`` like ``phases[2].duration``, ``code``, ``params``,
  English ``message``), including a label taken by another profile.
- ``difluid_scale/profile/preview``: the curve of an unsaved draft (the
  shape of ``difluid_scale/profile``'s ``profile``), or its errors.
- ``difluid_scale/profile/save``: store a draft as a new profile (no
  ``profile_id``) or over an own profile (``profile_id`` and the ``revision`` the draft was
  loaded at: refused with ``revision_conflict`` when the stored profile
  changed since). Built-ins are read-only (``profile_builtin``).
- ``difluid_scale/profile/duplicate``: a copy of any profile (built-ins
  too) under a new label and id.
- ``difluid_scale/profile/delete``: delete an own profile; refused while a
  recipe uses it (``profile_in_recipe``, the same rule as the
  ``delete_profile`` action).

Pressure options stay rejected (stage 2), as on import. The definitions
live in the integration's own store (the profile library), never in the
config entry options.
"""

from __future__ import annotations

import copy
import dataclasses
import re
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .profiles import (
    CODE_RESERVED,
    CODE_TAKEN,
    CODE_TOO_LONG,
    DURATION_MAX,
    ERR_BUILTIN,
    FLOW_TARGET_MAX,
    LABEL_MAX,
    PHASE_NAMES,
    PHASES_MAX,
    POWER_MAX,
    RATIO_TARGET_MAX,
    TARGETS_MAX,
    WEIGHT_TARGET_MAX,
    FORMAT_CURRENT,
    X_FORMAT,
    X_PARAMS,
    X_THROTTLE,
    LibraryError,
    Profile,
    ProfileError,
    assign_param_keys,
    display_name,
    language_of,
    own_param_values,
    parse_profile,
    validate_profile,
    with_stop_exit,
)
from .websocket import _entry_of, _not_found, profile_definition

if TYPE_CHECKING:
    from .autostop import AutoStop

ERR_REVISION = "revision_conflict"
ERR_NOT_COPYABLE = "profile_not_copyable"
PHASE_NAME_MAX = 40  # the editor's phase name field
ERR_IN_RECIPE = "profile_in_recipe"
ERR_UNKNOWN = "profile_unknown"

COPY_WORD = {"en": "copy", "de": "Kopie"}

LIMITS = {
    "label_max": LABEL_MAX,
    "phases_max": PHASES_MAX,
    "targets_max": TARGETS_MAX,
    "duration_max": DURATION_MAX,
    "power_max": POWER_MAX,
    "flow_max": FLOW_TARGET_MAX,
    "weight_max": WEIGHT_TARGET_MAX,
    "ratio_max": RATIO_TARGET_MAX,
}


class RevisionConflict(Exception):
    """The stored profile changed since the draft was loaded."""


class ProfileInUse(Exception):
    """A profile a recipe uses cannot be deleted; ``recipes``: their names."""

    def __init__(self, label: str, recipes: list[str]) -> None:
        super().__init__(f"{label} is used by the recipes {', '.join(recipes)}")
        self.label = label
        self.recipes = recipes


# ------------------------------------------------------------ operations


def delete_profile(autostop: AutoStop, ref: str) -> Profile:
    """Delete an own profile (by id or label): refused for built-ins
    (``LibraryError``) and while a recipe uses it (``ProfileInUse``). Beans
    that had it lose it; the active one falls back to Standard."""
    throttle = autostop.throttle
    found = throttle.profiles.library.get(ref)
    if found is not None and not found.builtin:
        if names := autostop.recipes.using_profile(found.id):
            raise ProfileInUse(found.label, names)
    profile = throttle.profiles.library.remove(ref)
    # Beans that named it lose their profile (else the options flow could
    # not show them); their ratio follows their Standard ratio.
    autostop.profile_deleted(profile.id)
    throttle.profiles_changed()
    return profile


def editable(profile: Profile, language: str | None) -> dict[str, Any]:
    """A profile's definition as the editor shows it: an own profile's JSON
    as stored (unknown fields kept for the round trip); a built-in's with
    its name and phase names in ``language`` (read-only)."""
    data = profile.to_json()
    if profile.builtin:
        data["label"] = display_name(profile.label, language)
        for phase in data.get("phases") or []:
            name = phase.get("name")
            if name in PHASE_NAMES:
                phase["name"] = PHASE_NAMES[name][language_of(language)]
    return data


def _label_error(autostop: AutoStop, draft: Any, own_id: str | None) -> ProfileError | None:
    """A label that a built-in or another own profile has."""
    if not isinstance(draft, dict) or not isinstance(draft.get("label"), str):
        return None
    label = draft["label"].strip()
    if not label:
        return None
    why = autostop.throttle.profiles.library.label_taken(label, own_id)
    if why is None:
        return None
    if why == ERR_BUILTIN:
        return ProfileError(f"label '{label}' is a built-in profile's", "label", CODE_RESERVED)
    return ProfileError(f"label '{label}' is taken", "label", CODE_TAKEN)


def check(
    autostop: AutoStop, draft: Any, own_id: str | None
) -> tuple[Profile | None, list[ProfileError], Any]:
    """A draft validated as the editor saves it: keys for new parameters,
    all field errors, a label of another profile. Returns (profile or None,
    errors, the draft with its keys). The editor always writes the current
    format (1.0.0b2: numeric 0 = the pump minimum, a pause is
    ``{"target": "pause"}``): the marker is stamped here."""
    if isinstance(draft, dict):
        draft = assign_param_keys(_current(draft))
    profile, errors = validate_profile(draft)
    if (err := _label_error(autostop, draft, own_id)) is not None:
        errors = [err, *[e for e in errors if e.path != "label"]]
        profile = None
    # The editor's phase names are short (imports keep longer ones).
    long_names = [
        ProfileError(
            f"phase {i + 1}: name must be at most {PHASE_NAME_MAX} characters",
            f"phases[{i}].name", CODE_TOO_LONG, {"max": PHASE_NAME_MAX},
        )
        for i, ph in enumerate((draft.get("phases") or []) if isinstance(draft, dict) else [])
        if isinstance(ph, dict) and isinstance(ph.get("name"), str)
        and len(ph["name"].strip()) > PHASE_NAME_MAX
    ]
    if long_names:
        errors = sorted([*errors, *long_names], key=lambda e: _path_order(e.path))
        profile = None
    return profile, errors, draft


def _current(draft: dict[str, Any]) -> dict[str, Any]:
    """An editor draft with the current format marker (1.0.0b2)."""
    return {**draft, X_FORMAT: FORMAT_CURRENT}


def _path_order(path: str) -> tuple:
    """Errors in the order of the form: profile fields, then phase by phase."""
    m = re.match(r"phases\[(\d+)\](.*)", path)
    if m:
        return (1, int(m.group(1)), 0 if m.group(2) == ".name" else 1)
    return (0 if path in ("", "label") else 2, 0, 0)


def _own(autostop: AutoStop, pid: str) -> Profile | None:
    return next((p for p in autostop.throttle.profiles.library.user if p.id == pid), None)


def copy_label(autostop: AutoStop, name: str, language: str | None) -> str:
    """A free label for a copy: "<name> (copy)", "(copy 2)", ..."""
    word = COPY_WORD[language_of(language)]
    library = autostop.throttle.profiles.library
    n = 1
    while True:
        suffix = f" ({word})" if n == 1 else f" ({word} {n})"
        label = f"{name[: LABEL_MAX - len(suffix)].rstrip()}{suffix}"
        if library.label_taken(label) is None:
            return label
        n += 1


def duplicate(autostop: AutoStop, ref: str, language: str | None) -> Profile:
    """A copy of a profile (built-in or own) under a new label: the
    definition (a built-in's phase names in ``language``; the adaptive
    throttle of Target time is no definition and is not copied), an own
    profile's adjustable values with their keys. Stored at once.

    A built-in stops at the Brew Ratio; an own profile without a stop exit
    is stopped by hand (1.0.0b4). The copy of a built-in therefore gets a
    stop exit in its last phase (``with_stop_exit``): ratio >= the
    ratio the original would stop at if chosen now
    (``AutoStop.original_ratio``: recipe, bean, bean start, target ratio),
    adjustable in the recipe, so it stops as the
    original did and the target can be removed in the editor; with the
    target ratio off the copy gets none and is stopped by hand. An own
    profile is copied as it is."""
    library = autostop.throttle.profiles.library
    source = library.get(ref)
    if source is None:
        raise LibraryError(ERR_UNKNOWN, ref)
    if source.throttle:
        # Target time is its adaptive throttle; a copy would only be a
        # fixed 100 % course.
        raise LibraryError(ERR_NOT_COPYABLE, source.label)
    data = editable(source, language)
    data.pop(X_THROTTLE, None)
    if source.builtin:
        data.pop(X_PARAMS, None)
        data = with_stop_exit(data, autostop.original_ratio(source.label))
    data["label"] = copy_label(autostop, data["label"], language)
    profile = parse_profile(data)
    library.add(profile)
    autostop.throttle.profiles_changed()
    return library.get(profile.label)


def save(
    autostop: AutoStop, pid: str | None, revision: str | None, draft: Any
) -> tuple[Profile | None, list[ProfileError]]:
    """Store a draft (new, or over own profile ``pid`` if it is still at
    ``revision``). Returns (the stored profile, []) or (None, field
    errors). Raises ``LibraryError`` (built-in, unknown) or
    ``RevisionConflict``."""
    library = autostop.throttle.profiles.library
    old = None
    if pid is not None:
        old = _own(autostop, pid)
        if old is None:
            found = library.get(pid)
            raise LibraryError(ERR_BUILTIN if found is not None and found.builtin else ERR_UNKNOWN, pid)
        if revision != old.revision:
            raise RevisionConflict
    profile, errors, _ = check(autostop, draft, pid)
    if profile is None:
        return None, errors
    if old is not None:
        new = library.replace(old.id, profile)
        autostop.recipes.profile_saved(old, new)
    else:
        library.add(profile)
        new = next(p for p in library.user if p.key == profile.key)
    autostop.throttle.profiles_changed()
    return new, []


# ------------------------------------------------------------- websocket

_TARGET = {
    vol.Optional("entity_id"): cv.entity_id,
    vol.Optional("entry_id"): str,
    vol.Optional("device_id"): str,
    vol.Optional("language"): str,
}


@callback
def async_register_editor(hass: HomeAssistant) -> None:
    """Register the editor's commands (once, from async_setup)."""
    for command in (ws_list, ws_get, ws_validate, ws_preview, ws_save, ws_duplicate, ws_delete):
        websocket_api.async_register_command(hass, command)


def _autostop(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> AutoStop | None:
    entry = _entry_of(hass, msg)
    if entry is None:
        _not_found(connection, msg["id"])
        return None
    return entry.runtime_data.autostop


def _language(hass: HomeAssistant, msg: dict[str, Any]) -> str:
    return msg.get("language") or hass.config.language


def _summary(profile: Profile, language: str) -> dict[str, Any]:
    return {
        "id": profile.id,
        "label": profile.label,
        "name": display_name(profile.label, language),
        "builtin": profile.builtin,
        "revision": profile.revision,
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/profile/list", **_TARGET})
@callback
def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The pump profiles: built-ins first, then own ones."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    library = autostop.throttle.profiles.library
    language = _language(hass, msg)
    connection.send_result(
        msg["id"],
        {
            "profiles": [_summary(p, language) for p in library.profiles],
            "active": library.active.id,
        },
    )


def _get_result(autostop: AutoStop, profile: Profile, language: str) -> dict[str, Any]:
    throttle = autostop.throttle
    return {
        **_summary(profile, language),
        "draft": editable(profile, language),
        "recipes": [] if profile.builtin else autostop.recipes.using_profile(profile.id),
        "preview": profile_definition(profile, language),
        "pump_min": throttle.pump_min,
        "full_flow": throttle.full_flow,
        # For this profile (1.0.0b3: its own stop exits count), not the
        # active one.
        "auto_stop_target": autostop.enabled_for(profile),
        # 1.0.0b3: a stop switch is configured: the last phase's weight and
        # ratio exits end the shot (the editor notes it at them).
        "stop_switch": autostop.switch_entity is not None,
        "limits": LIMITS,
        # Not for built-ins (their values are global settings).
        "copyable": not profile.throttle,
        "recipe_overrides": recipe_overrides(autostop, profile),
    }


def recipe_overrides(autostop: AutoStop, profile: Profile) -> dict[str, Any] | None:
    """The chosen recipe's values that run instead of this own profile's
    stored ones (1.0.0): the recipe's name and per value its phase index,
    field and value. None without such values."""
    recipes = autostop.recipes
    recipe = recipes.active
    if recipe is None or not profile.own_params:
        return None
    stored = own_param_values(profile)
    running = recipes.own_values(profile)
    values = [
        {"key": p.key, "phase": p.phase, "field": p.field, "value": running[p.key]}
        for p in profile.own_params
        if p.key in running and p.key in stored and running[p.key] != stored[p.key]
    ]
    return {"recipe": recipe["name"], "values": values} if values else None


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/profile/get", vol.Required("profile"): str, **_TARGET}
)
@callback
def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One profile as the editor loads it."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    profile = autostop.throttle.profiles.library.get(msg["profile"])
    if profile is None:
        connection.send_error(msg["id"], ERR_UNKNOWN, "Unknown profile")
        return
    connection.send_result(msg["id"], _get_result(autostop, profile, _language(hass, msg)))


_DRAFT = {
    vol.Required("profile"): dict,
    # The own profile the draft was loaded from (None: a new one).
    vol.Optional("profile_id"): vol.Any(None, str),
}


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/profile/validate", **_DRAFT, **_TARGET}
)
@callback
def ws_validate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Every problem of a draft, each at its field."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    profile, errors, _ = check(autostop, msg["profile"], msg.get("profile_id"))
    connection.send_result(
        msg["id"], {"valid": profile is not None, "errors": [e.as_dict() for e in errors]}
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/profile/preview", **_DRAFT, **_TARGET}
)
@callback
def ws_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The curve of an unsaved draft: ``profile`` in the shape of
    ``difluid_scale/profile`` (None while the phases have errors), the
    pump minimum, and the phases' errors. The name and the adjustable values do
    not shape the curve: their errors do not block it."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    draft = copy.deepcopy(msg["profile"])
    if isinstance(draft, dict):
        draft = _current(draft)
    draft["label"] = "preview"
    draft.pop(X_PARAMS, None)
    profile, errors = validate_profile(draft)
    # 1.0.0b4: a built-in's draft (``profile_id`` names the built-in) keeps
    # a built-in's stop (Brew Ratio), not an own profile's (by hand).
    source = autostop.throttle.profiles.library.get(msg.get("profile_id"))
    if profile is not None and source is not None and source.builtin:
        profile = dataclasses.replace(profile, builtin=True)
    connection.send_result(
        msg["id"],
        {
            "valid": profile is not None,
            "errors": [e.as_dict() for e in errors],
            "profile": profile_definition(profile, _language(hass, msg)) if profile else None,
            "pump_min": autostop.throttle.pump_min,
            "full_flow": autostop.throttle.full_flow,
            "auto_stop_target": autostop.enabled_for(profile),
            "stop_switch": autostop.switch_entity is not None,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/profile/save",
        **_DRAFT,
        vol.Optional("revision"): vol.Any(None, str),
        **_TARGET,
    }
)
@callback
def ws_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Store a draft: ``saved`` with the stored profile (as ``get``
    returns it), or ``saved: false`` with the field errors."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    try:
        profile, errors = save(autostop, msg.get("profile_id"), msg.get("revision"), msg["profile"])
    except LibraryError as err:
        connection.send_error(msg["id"], err.key, str(err))
        return
    except RevisionConflict:
        connection.send_error(
            msg["id"], ERR_REVISION, "The profile was changed elsewhere since it was loaded"
        )
        return
    if profile is None:
        connection.send_result(
            msg["id"], {"saved": False, "errors": [e.as_dict() for e in errors]}
        )
        return
    connection.send_result(
        msg["id"], {"saved": True, **_get_result(autostop, profile, _language(hass, msg))}
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/profile/duplicate", vol.Required("profile"): str, **_TARGET}
)
@callback
def ws_duplicate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A copy of a profile, stored at once (as ``get`` returns it)."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    language = _language(hass, msg)
    try:
        profile = duplicate(autostop, msg["profile"], language)
    except (LibraryError, ProfileError) as err:
        connection.send_error(msg["id"], getattr(err, "key", "profile_invalid"), str(err))
        return
    connection.send_result(msg["id"], _get_result(autostop, profile, language))


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/profile/delete", vol.Required("profile"): str, **_TARGET}
)
@callback
def ws_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete an own profile (refused for built-ins and while a recipe
    uses it: the error message names the recipes)."""
    if (autostop := _autostop(hass, connection, msg)) is None:
        return
    try:
        profile = delete_profile(autostop, msg["profile"])
    except ProfileInUse as err:
        connection.send_error(msg["id"], ERR_IN_RECIPE, ", ".join(err.recipes))
        return
    except LibraryError as err:
        connection.send_error(msg["id"], err.key, str(err))
        return
    library = autostop.throttle.profiles.library
    connection.send_result(msg["id"], {"deleted": profile.id, "active": library.active.id})

