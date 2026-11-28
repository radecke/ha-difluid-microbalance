"""Websocket API for the brew card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .brews import BrewHistory, brew_summary
from .const import DOMAIN, SIGNAL_BREWS_UPDATED, SIGNAL_LIVE
from .coordinator import DifluidConfigEntry
from .recipes import dose_config, grind_config
from .profiles import (
    PARAMS,
    PROFILE_STANDARD,
    Profile,
    display_name,
    label_key,
    phase_display_name,
    manual_stop,
    stop_exits,
    stop_param_keys,
)

_TARGET = {
    vol.Optional("entry_id"): str,
    vol.Optional("device_id"): str,
}


def param_info(profile: Profile, language: str | None) -> dict[str, dict[str, Any]]:
    """An own profile's parameters for people (1.0.0): key -> the phase's
    name, the field ("power", "flow", "duration", "target") and, for an
    exit, its type."""
    out: dict[str, dict[str, Any]] = {}
    for param in profile.own_params:
        if param.phase >= len(profile.phases):
            continue
        phase = profile.phases[param.phase]
        info: dict[str, Any] = {"phase": phase.name, "field": param.field}
        if param.field.startswith("targets["):
            n = int(param.field[len("targets[")])
            info["field"] = "target"
            if n < len(phase.targets):
                info["target_type"] = phase.targets[n].type
        out[param.key] = info
    return out


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the commands (once, from async_setup)."""
    websocket_api.async_register_command(hass, ws_brews)
    websocket_api.async_register_command(hass, ws_brew)
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_subscribe_live)
    websocket_api.async_register_command(hass, ws_profile)
    websocket_api.async_register_command(hass, ws_recipes)


@callback
def resolve_entry(
    hass: HomeAssistant, msg: dict[str, Any]
) -> DifluidConfigEntry | None:
    """Find the loaded entry for an entry_id / device_id (or the only one)."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    entry_id = msg.get("entry_id")
    if device_id := msg.get("device_id"):
        device = dr.async_get(hass).async_get(device_id)
        if device is None:
            return None
        ids = device.config_entries
        entries = [e for e in entries if e.entry_id in ids]
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    elif not msg.get("device_id") and len(entries) != 1:
        return None
    return entries[0] if entries else None


@callback
def _resolve(hass: HomeAssistant, msg: dict[str, Any]) -> BrewHistory | None:
    """Find the brew history for an entry_id / device_id (or the only one)."""
    entry = resolve_entry(hass, msg)
    return entry.runtime_data.brews if entry else None


def _flag_learned(
    hass: HomeAssistant, history: BrewHistory, brew: dict[str, Any]
) -> dict[str, Any]:
    """``brew`` plus ``learned``: its sample is in the auto-stop learning
    journal (deleting it takes the sample out of the model)."""
    entry = hass.config_entries.async_get_entry(history.entry_id)
    coordinator = getattr(entry, "runtime_data", None) if entry else None
    learned = coordinator is not None and coordinator.autostop.learned(brew)
    return {**brew, "learned": learned}


def _not_found(connection: websocket_api.ActiveConnection, msg_id: int) -> None:
    connection.send_error(
        msg_id,
        websocket_api.ERR_NOT_FOUND,
        "No loaded DiFluid scale matches; pass entry_id or device_id",
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/brews", **_TARGET})
@callback
def ws_brews(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Brew summaries (no profiles), newest first; each with ``learned``."""
    if (history := _resolve(hass, msg)) is None:
        _not_found(connection, msg["id"])
        return
    connection.send_result(
        msg["id"],
        {
            "entry_id": history.entry_id,
            "brews": [_flag_learned(hass, history, b) for b in history.summaries()],
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/brew",
        vol.Optional("brew_id"): str,
        **_TARGET,
    }
)
@callback
def ws_brew(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """One brew including its profile (newest if no brew_id)."""
    if (history := _resolve(hass, msg)) is None:
        _not_found(connection, msg["id"])
        return
    brew_id = msg.get("brew_id")
    brew = history.get(brew_id) if brew_id else history.last
    if brew is None and brew_id:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown brew")
        return
    if brew is not None:
        brew = _flag_learned(
            hass, history, {k: v for k, v in brew.items() if k != "counted_dose"}
        )
    connection.send_result(msg["id"], {"entry_id": history.entry_id, "brew": brew})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/subscribe_brews", **_TARGET}
)
@callback
def ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Push a message whenever the brew history changes.

    Unlike subscribe_events this also works for non-admin users.
    """
    if (entry := resolve_entry(hass, msg)) is None:
        _not_found(connection, msg["id"])
        return
    msg_id = msg["id"]

    @callback
    def _changed() -> None:
        # Resolved at send time: a reload replaces the history object.
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is None:
            return
        last = coordinator.brews.last
        connection.send_message(
            websocket_api.event_message(
                msg_id,
                {
                    "entry_id": entry.entry_id,
                    "last": brew_summary(last) if last else None,
                },
            )
        )

    connection.subscriptions[msg_id] = async_dispatcher_connect(
        hass, SIGNAL_BREWS_UPDATED.format(entry.entry_id), _changed
    )
    connection.send_result(msg_id)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/subscribe_live", **_TARGET}
)
@callback
def ws_subscribe_live(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Push live data of the active brew (see live.py for the messages).

    The first event is ``live_start`` with all points so far when a brew is
    active, otherwise ``live_idle``; then ``live_ready``. Survives a reload of the entry (the
    signal is per entry id).
    """
    if (entry := resolve_entry(hass, msg)) is None:
        _not_found(connection, msg["id"])
        return
    msg_id = msg["id"]

    @callback
    def _forward(message: dict[str, Any]) -> None:
        connection.send_message(
            websocket_api.event_message(msg_id, {"entry_id": entry.entry_id, **message})
        )

    connection.subscriptions[msg_id] = async_dispatcher_connect(
        hass, SIGNAL_LIVE.format(entry.entry_id), _forward
    )
    connection.send_result(msg_id)
    coordinator = entry.runtime_data
    _forward(coordinator.live_snapshot())
    _forward(coordinator.ready_snapshot())


def _entry_of(hass: HomeAssistant, msg: dict[str, Any]) -> DifluidConfigEntry | None:
    """The loaded entry of ``entity_id`` (an entity of this integration),
    else of entry_id / device_id (or the only one)."""
    if entity_id := msg.get("entity_id"):
        reg = er.async_get(hass).async_get(entity_id)
        if reg is None or reg.platform != DOMAIN or not reg.config_entry_id:
            return None
        return next(
            (
                e
                for e in hass.config_entries.async_loaded_entries(DOMAIN)
                if e.entry_id == reg.config_entry_id
            ),
            None,
        )
    return resolve_entry(hass, msg)


def _param_entities(registry: er.EntityRegistry, address: str) -> dict[str, str | None]:
    """The number entity of each profile parameter (same key)."""
    return {
        key: registry.async_get_entity_id("number", DOMAIN, f"{address}_{key}")
        for key in PARAMS
    }


def profile_definition(profile: Profile, language: str | None = None) -> dict[str, Any]:
    """A validated profile as the profile preview feature draws it: the
    parsed phases (defaults filled in, imported and built-in alike).
    ``label`` is the identity (a built-in's id); ``name`` and the phases'
    ``name`` are for people: built-ins in ``language`` (en/de, 0.7.0b5),
    imported ones as they are; ``key`` is a phase's stored name."""
    return {
        "label": profile.label,
        "name": display_name(profile.label, language),
        "revision": profile.revision,
        "builtin": profile.builtin,
        # 0.7.0b4: the built-in Standard (its power is a setting).
        "standard": profile.builtin and profile.key == label_key(PROFILE_STANDARD),
        # "target_time": the adaptive throttle (Zielzeit), no fixed course.
        "throttle": profile.throttle,
        "phases": [
            {
                "name": phase_display_name(profile, p.name, language),
                "key": p.name,
                "duration": p.duration,
                # Profile % (1.0.0b2); a pause has power 0 and ``pause``.
                "power": p.power,
                "pause": p.pause,
                "flow": p.flow,
                "transition": p.transition,
                "transition_duration": p.transition_duration,
                "targets": [
                    {"type": t.type, "operator": t.operator, "value": t.value}
                    for t in p.targets
                ],
            }
            for p in profile.phases
        ],
        # 1.0.0b3: the last phase's exits that end the shot (the auto-stop's
        # target instead of the Brew Ratio): [{"type", "value"}], [] = none.
        "stop_exits": [{"type": t.type, "value": t.value} for t in stop_exits(profile)],
        # 1.0.0b4: an own profile without stop exits is stopped by hand (no
        # target, no Brew Ratio; the tile shows "Manual" instead).
        "manual_stop": manual_stop(profile),
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/profile",
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("label"): str,
        # The frontend's language for the names (0.7.0b5); default: the
        # server's.
        vol.Optional("language"): str,
        **_TARGET,
    }
)
@callback
def ws_profile(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """A pump profile's definition for the profile preview tile feature
    (0.7.0b3): the active one, or ``label``. The scale is found by
    ``entity_id`` (an entity of this integration, e.g. the profile select)
    or entry_id / device_id. With the pump minimum (1.0.0b2: phase powers
    are profile % scaled onto [pump_min, 100]; the preview's y axis is
    profile %) and the target shot time number of the same entry."""
    registry = er.async_get(hass)
    entry = _entry_of(hass, msg)
    if entry is None:
        _not_found(connection, msg["id"])
        return
    coordinator = entry.runtime_data
    throttle = coordinator.autostop.throttle
    profiles = throttle.profiles
    label = msg.get("label")
    profile = profiles.library.get(label) if label else profiles.active
    if profile is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown profile")
        return
    # As it runs: with its parameters' settings (0.9.0, Allongé's flow).
    profile = profiles.effective(profile)
    target_entity = registry.async_get_entity_id(
        "number", DOMAIN, f"{coordinator.address}_target_shot_time"
    )
    pump_min_entity = registry.async_get_entity_id(
        "number", DOMAIN, f"{coordinator.address}_throttle_floor"
    )
    standard_entity = registry.async_get_entity_id(
        "number", DOMAIN, f"{coordinator.address}_standard_pump_power"
    )
    ratio_entity = registry.async_get_entity_id(
        "number", DOMAIN, f"{coordinator.address}_target_ratio"
    )
    connection.send_result(
        msg["id"],
        {
            "entry_id": entry.entry_id,
            "profile": profile_definition(profile, msg.get("language") or hass.config.language),
            # 1.0.0b2: the pump minimum (physical %, 0 = not measured).
            "pump_min": throttle.pump_min,
            # 1.0.0: the measured flow at 100 % (g/s, None: not measured).
            "full_flow": throttle.full_flow,
            "pump_min_entity": pump_min_entity,
            "target_time_entity": target_entity,
            "standard_power_entity": standard_entity,
            "ratio_entity": ratio_entity,
            # 0.9.0: the profile's parameters (recipe values) and their
            # numbers.
            "params": list(profile.x_params),
            # 1.0.0b3: those of them that hold a stop exit's value (the
            # read-only target row is marked when a recipe differs in one).
            "stop_param_keys": stop_param_keys(profile),
            "param_entities": _param_entities(registry, coordinator.address),
            # The pump power is really controlled (mode throttle, usable
            # pump entity): else the Standard power has no effect.
            "pump_controllable": throttle.pump_controllable,
            # For the requested profile (1.0.0b3: its own stop exits).
            "auto_stop_target": coordinator.autostop.enabled_for(profile),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/recipes",
        vol.Optional("entity_id"): cv.entity_id,
        vol.Optional("language"): str,
        **_TARGET,
    }
)
@callback
def ws_recipes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The recipes of a scale (0.9.0), the chosen one, where the current
    settings differ from it, and the current settings as "save" or "save as
    new recipe" would store them (``current``). Beans and profiles with
    their names; built-in profile names in ``language``. The scale is found
    by ``entity_id`` (an entity of this integration) or entry_id /
    device_id."""
    entry = _entry_of(hass, msg)
    if entry is None:
        _not_found(connection, msg["id"])
        return
    coordinator = entry.runtime_data
    autostop = coordinator.autostop
    recipes = autostop.recipes
    library = autostop.throttle.profiles.library
    language = msg.get("language") or hass.config.language

    def _named(values: dict[str, Any]) -> dict[str, Any]:
        bean = autostop.bean_by_id(values.get("bean"))
        profile = library.get(values.get("profile"))
        return {
            "bean": values.get("bean"),
            "bean_name": bean["name"] if bean else None,
            "profile": values.get("profile"),
            "profile_label": profile.label if profile else None,
            "profile_name": display_name(profile.label, language) if profile else None,
            "ratio": values.get("ratio"),
            "params": dict(values.get("params") or {}),
            # 1.0.0b5: None: not set (a recipe without one, or the number).
            "grind": values.get("grind"),
            # 1.0.0b8: None: not set (a recipe without one, or the number).
            "dose": values.get("dose"),
        }

    current = recipes.current()
    connection.send_result(
        msg["id"],
        {
            "entry_id": entry.entry_id,
            "recipes": [
                {"id": r["id"], "name": r["name"], **_named(r)} for r in recipes.recipes
            ],
            "active": recipes.active_id,
            "modified_fields": recipes.modified_fields(),
            "current": _named(
                {
                    **current,
                    # None: the profile ends the shot by itself (1.0.0b3;
                    # the recipe stores the ratio anyway, ignored for it).
                    "ratio": None
                    if current["ratio"] is None
                    or autostop.profile_sets_target(current["profile"])
                    else round(float(current["ratio"]), 2),
                }
            ),
            "param_entities": _param_entities(er.async_get(hass), coordinator.address),
            # 1.0.0b5: the grind setting's range and step (how to show it).
            "grind_config": dict(
                zip(("min", "max", "step"), grind_config(entry.options), strict=True)
            ),
            # 1.0.0b8: the dose's range and step.
            "dose_config": dict(
                zip(("min", "max", "step"), dose_config(entry.options), strict=True)
            ),
            # 1.0.0: own profiles' parameters for people, per profile id.
            "param_info": {
                p.id: param_info(p, language) for p in library.user if p.own_params
            },
        },
    )
