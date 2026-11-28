"""Stop by hand (1.0.0b4, decision 0055 addendum 2026-11-28): an OWN pump
profile whose last phase has no ``gte`` weight/ratio exit is stopped by
hand: no auto-stop target at all (neither Brew Ratio nor target yield), no
ratio from the bean memory or a recipe; built-ins keep stopping at the Brew
Ratio. Duplicating a built-in gives the copy ``ratio >= <target ratio>``
(adjustable in the recipe), so it stops as the original. The editor's
"New" stores a new profile through ``profile/save`` without an id.

Pure first (``manual_stop``, ``with_stop_exit``), then Home Assistant: the
auto-stop with two own profiles (one with, one without exit) and a
built-in, a shot without a cut and without a learning sample, the
websocket definition, the preview of a built-in's draft, duplicate, and a
new profile without and with a phase.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.difluid_scale.profiles import (
    BUILTINS,
    ProfileError,
    builtin,
    manual_stop,
    parse_profile,
    stop_exits,
    stop_param_keys,
    stop_target,
    lift_top_ratio,
    with_stop_exit,
)

SOUP = {
    "label": "Soup", "x_format": 2,
    "phases": [
        {"name": "Sättigen", "duration": 4, "pump": 100},
        {"name": "Pause", "duration": 2, "pump": {"target": "pause"}},
        {"name": "Bezug", "duration": 60, "pump": 100},
    ],
}
LOW = {
    "label": "Low", "x_format": 2,
    "phases": [
        {"name": "Füllen", "duration": 3, "pump": 100},
        {"name": "Bezug", "duration": 60, "pump": 100,
         "targets": [{"type": "ratio", "operator": "gte", "value": 3}]},
    ],
}


# ------------------------------------------------------------------ pure


def test_manual_stop_only_for_own_profiles_without_stop_exit() -> None:
    assert manual_stop(parse_profile(SOUP)) is True
    assert manual_stop(parse_profile(LOW)) is False
    # lte and flow exits end only the phase: still by hand.
    lte = copy.deepcopy(SOUP)
    lte["phases"][2]["targets"] = [
        {"type": "volumetric", "operator": "lte", "value": 40},
        {"type": "flow", "operator": "gte", "value": 3},
    ]
    assert manual_stop(parse_profile(lte)) is True
    # A weight exit in an earlier phase does not count either.
    early = copy.deepcopy(SOUP)
    early["phases"][0]["targets"] = [{"type": "volumetric", "value": 2}]
    assert manual_stop(parse_profile(early)) is True
    # Built-ins never (they stop at the Brew Ratio), None neither.
    assert [p.label for p in BUILTINS if manual_stop(p)] == []
    assert manual_stop(None) is False


@pytest.mark.parametrize("pid", [p.label for p in BUILTINS if not p.throttle])
def test_with_stop_exit_gives_a_builtin_copy_the_brew_ratio(pid: str) -> None:
    source = builtin(pid)
    data = with_stop_exit(source.to_json(), 2.8)
    data.pop("x_throttle", None)
    data["label"] = "Copy"
    copy_ = parse_profile(data)
    assert not manual_stop(copy_)
    assert [(t.type, t.value) for t in stop_exits(copy_)] == [("ratio", 2.8)]
    assert stop_target(copy_, 18.0) == pytest.approx((50.4, "ratio"))
    # Adjustable in the recipe: an x_params entry for exactly that exit.
    last = len(copy_.phases) - 1
    n = len(copy_.phases[last].targets) - 1
    assert [(p.phase, p.field) for p in copy_.own_params] == [(last, f"targets[{n}].value")]
    assert stop_param_keys(copy_) == [copy_.own_params[0].key]
    # The source is untouched.
    assert source.to_json() == builtin(pid).to_json()


def test_with_stop_exit_without_ratio_adds_nothing() -> None:
    std = builtin("standard").to_json()
    # Ratio off (user decision 2026-11-28): no exit, no x_params; the copy
    # is stopped by hand (no fallback to the target yield).
    data = with_stop_exit(std, 0.0)
    assert data == std
    copy_ = parse_profile({**data, "label": "Copy"})
    assert manual_stop(copy_)
    # Already a stop exit: unchanged.
    assert with_stop_exit(LOW, 2.8) == LOW
    # Out of range: clamped to the exit's maximum.
    assert with_stop_exit(std, 99.0)["phases"][-1]["targets"][0]["value"] == 20.0


def test_lift_top_ratio() -> None:
    """A GaggiMate top-level ratio (up to 1.0.0b3 the bean ratio's starting
    value) becomes the last phase's exit, adjustable in the recipe; a stop
    exit the last phase already has wins; a value outside 0.5-5 or a full
    last phase changes nothing; other top-level entries stay."""
    top = {**SOUP, "targets": [{"type": "ratio", "value": 2.5}]}
    data, outcome = lift_top_ratio(top)
    assert outcome == "lifted"
    assert "targets" not in data
    assert data["phases"][-1]["targets"] == [{"type": "ratio", "operator": "gte", "value": 2.5}]
    assert data["x_params"] == [{"phase": 2, "field": "targets[0].value", "key": "p_bezug_exit1"}]
    assert data["phases"][:-1] == SOUP["phases"][:-1]
    assert top["targets"] == [{"type": "ratio", "value": 2.5}]  # input untouched
    # The phase wins.
    low = {**LOW, "targets": [{"type": "ratio", "operator": "gte", "value": 2.0}]}
    data, outcome = lift_top_ratio(low)
    assert outcome == "phase_wins"
    assert "targets" not in data and data["phases"] == LOW["phases"] and "x_params" not in data
    # An lte exit is no stop exit: lifted after it.
    lte = copy.deepcopy(SOUP)
    lte["phases"][-1]["targets"] = [{"type": "volumetric", "operator": "lte", "value": 9}]
    data, outcome = lift_top_ratio({**lte, "targets": [{"type": "ratio", "value": 3}]})
    assert outcome == "lifted"
    assert data["phases"][-1]["targets"][-1] == {"type": "ratio", "operator": "gte", "value": 3.0}
    assert data["x_params"][0]["field"] == "targets[1].value"
    # Outside 0.5-5 (as the bean ratio up to 1.0.0b3) or no number: unchanged.
    for bad in (0.4, 5.1, -1, "3", True, None):
        raw = {**SOUP, "targets": [{"type": "volumetric", "value": 36}, {"type": "ratio", "value": bad}]}
        data, outcome = lift_top_ratio(raw)
        assert outcome == "invalid" and data is raw, bad
    for ok in (0.5, 5):
        assert lift_top_ratio({**SOUP, "targets": [{"type": "ratio", "value": ok}]})[1] == "lifted"
    # A full last phase: unchanged.
    full = copy.deepcopy(SOUP)
    full["phases"][-1]["targets"] = [{"type": "flow", "operator": "gte", "value": 9}] * 8
    raw = {**full, "targets": [{"type": "ratio", "value": 2}]}
    assert lift_top_ratio(raw) == (raw, "full")
    # Other top-level entries stay.
    data, _ = lift_top_ratio({**SOUP, "targets": [{"type": "volumetric", "value": 36}, {"type": "ratio", "value": 2}]})
    assert data["targets"] == [{"type": "volumetric", "value": 36}]
    # Without a top-level ratio: the same object.
    assert lift_top_ratio(SOUP) == (SOUP, "none")
    # Parsing an own profile lifts it; the exit is a recipe parameter.
    parsed = parse_profile(top)
    assert not manual_stop(parsed) and stop_target(parsed, 18.0) == pytest.approx((45.0, "ratio"))
    assert parsed.x_params == ("p_bezug_exit1",) and stop_param_keys(parsed) == ["p_bezug_exit1"]
    assert "targets" not in parsed.to_json()
    # Round trip: the exported JSON imports to the same definition.
    again = parse_profile(parsed.to_json(), strict_top=True)
    assert again.to_json() == parsed.to_json() and again.revision == parsed.revision
    # The import (strict) refuses what it cannot take over, with the field;
    # otherwise (editor, stored profiles) it stays and the profile is
    # stopped by hand.
    bad = {**SOUP, "targets": [{"type": "ratio", "value": 7}]}
    with pytest.raises(ProfileError) as err:
        parse_profile(bad, strict_top=True)
    assert err.value.path == "targets" and err.value.code == "range" and "0.5 to 5" in str(err.value)
    kept = parse_profile(bad)
    assert kept.raw["targets"] == [{"type": "ratio", "value": 7}] and manual_stop(kept)
    with pytest.raises(ProfileError) as err:
        parse_profile({**full, "targets": [{"type": "ratio", "value": 2}]}, strict_top=True)
    assert err.value.path == "targets" and err.value.code == "too_many"


def test_lift_top_ratio_keeps_every_recipe_parameter(caplog) -> None:
    """A profile with OWN_PARAMS_MAX (64) recipe parameters: no room for
    the ratio's parameter. Nothing is dropped: the top-level ratio stays
    (stopped by hand, warned on load); the import refuses it by name."""
    import logging

    from custom_components.difluid_scale.profiles import ProfileLibrary

    phases = [
        {"name": f"p{i}", "duration": 5, "pump": 50,
         "targets": [{"type": "flow", "operator": "gte", "value": 9}] * 8}
        for i in range(7)
    ] + [{"name": "last", "duration": 60, "pump": 100}]
    params = []
    for i in range(7):
        for fld in ["power", "duration", *[f"targets[{n}].value" for n in range(8)]]:
            params.append({"key": f"p_k{len(params)}", "phase": i, "field": fld})
    params = params[:64]
    raw = {"label": "Many", "x_format": 2, "phases": phases, "x_params": params,
           "targets": [{"type": "ratio", "value": 2.5}]}
    data, outcome = lift_top_ratio(raw)
    assert outcome == "params_full" and data is raw
    kept = parse_profile(raw)
    assert len(kept.x_params) == 64 and kept.raw["targets"] == raw["targets"]
    assert manual_stop(kept)
    with pytest.raises(ProfileError) as err:
        parse_profile(raw, strict_top=True)
    assert err.value.path == "targets" and err.value.code == "too_many"
    assert "already has 64 adjustable values" in str(err.value)
    # Loading it (a stored profile): kept as it is, warned, not rewritten.
    library = ProfileLibrary()
    with caplog.at_level(logging.WARNING):
        assert library.load({"user": [{**raw, "x_id": "u0000000many0"}]}) == 0
    many = library.get("Many")
    assert len(many.x_params) == 64 and many.raw["targets"] == raw["targets"]
    assert library.top_ratio_lifted is False
    assert sum("Pump profile Many: its top-level ratio target" in r.message for r in caplog.records) == 1


# ------------------------------------------------------------ Home Assistant

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402

from test_integration import (  # noqa: E402
    PLUG,
    RATIO,
    Scale,
    _auto_shot,
    _setup_autostop,
    _state,
)
from test_profile_editor import _editor  # noqa: E402

from custom_components.difluid_scale.const import DOMAIN  # noqa: E402
from custom_components.difluid_scale.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)

PROFILE_SELECT = "select.microbalance_pump_profile"


async def _call(hass: HomeAssistant, service: str, data: dict[str, Any]) -> Any:
    response = await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=True
    )
    await hass.async_block_till_done()
    return response


async def _profile(hass: HomeAssistant, option: str) -> None:
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": option},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_manual_profile_has_no_target_builtins_and_exits_keep_theirs(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    calls = await _setup_autostop(hass, entry, PLUG, 40.0)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": RATIO, "value": 2.8}, blocking=True
    )
    coord = entry.runtime_data
    autostop = coord.autostop
    await _call(hass, "import_profile", {"profile": copy.deepcopy(LOW), "activate": False})
    await _call(hass, "import_profile", {"profile": copy.deepcopy(SOUP), "activate": True})
    # Soup: no target at all, the auto-stop is off for it (also without a
    # dose).
    assert not autostop.enabled
    assert autostop.target_for_dose(18.0) is None
    assert autostop.target_for_dose(None) is None
    assert autostop.effective_target() == (0.0, "manual", None)
    attrs = hass.states.get(PROFILE_SELECT).attributes
    assert attrs["auto_stop_target"] is False
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["auto_stop"]["enabled"] is False
    assert diag["auto_stop"]["stop_by_hand"] is True
    # Websocket: the definition says so, auto_stop_target False.
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/profile", "entity_id": PROFILE_SELECT})
    res = (await ws.receive_json())["result"]
    assert res["profile"]["manual_stop"] is True and res["profile"]["stop_exits"] == []
    assert res["auto_stop_target"] is False
    # Low (ratio >= 3): its own target, unchanged from 1.0.0b3.
    await _profile(hass, "Low")
    assert autostop.enabled
    assert autostop.target_for_dose(18.0) == {"target": 54.0, "target_source": "profile"}
    # Built-in: the Brew Ratio; without a dose no target (1.0.0b9).
    await _profile(hass, "standard")
    assert autostop.target_for_dose(18.0) == {"target": 50.4, "target_source": "ratio"}
    assert autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/profile", "entity_id": PROFILE_SELECT})
    assert (await ws.receive_json())["result"]["profile"]["manual_stop"] is False
    # The Brew Ratio number stays what it was through all of this.
    assert _state(hass, RATIO) == "2.8"
    await _profile(hass, "Soup")
    # A shot: never cut, nothing learned, the brew has no target; stopped
    # by hand on purpose, so no ``no_target`` event (1.0.0b9).
    events: list[str] = []
    autostop.async_add_event_listener(lambda k, d: events.append(k))
    journal_before = len(autostop.journal)
    scale = Scale(coord, clock)
    scale.calls = calls
    assert await _auto_shot(hass, scale, dose=18.0, seconds=40) is None
    assert len(autostop.journal) == journal_before
    assert events == []
    # The running brew (never stopped: nothing stops it but the user) has
    # no target for the card.
    assert autostop.brew_target(coord.brew_tracker.start, 18.0) is None


async def test_duplicate_preview_and_new_profile(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    ws = await _editor(hass, hass_storage, entry, hass_ws_client)
    autostop = entry.runtime_data.autostop
    library = autostop.throttle.profiles.library
    ratio = autostop.current_ratio
    assert ratio > 0
    # Duplicate a built-in: ratio >= the target ratio, adjustable.
    res = await ws("duplicate", profile="blooming", language="en")
    assert res["success"], res
    dup = res["result"]
    last = dup["draft"]["phases"][-1]
    assert last["targets"][-1] == {"type": "ratio", "operator": "gte", "value": round(ratio, 2)}
    assert dup["draft"]["x_params"] == [{
        "phase": len(dup["draft"]["phases"]) - 1,
        "field": f"targets[{len(last['targets']) - 1}].value",
        "key": dup["draft"]["x_params"][0]["key"],
    }]
    assert dup["preview"]["manual_stop"] is False
    assert dup["preview"]["stop_exits"] == [{"type": "ratio", "value": round(ratio, 2)}]
    assert library.get(dup["id"]).x_params == (dup["draft"]["x_params"][0]["key"],)
    # Removing the target in the editor: an own profile stopped by hand.
    draft = copy.deepcopy(dup["draft"])
    draft["phases"][-1]["targets"] = draft["phases"][-1]["targets"][:-1]
    draft["x_params"] = []
    res = await ws("save", profile_id=dup["id"], revision=dup["revision"], profile=draft)
    assert res["result"]["saved"] is True
    assert res["result"]["preview"]["manual_stop"] is True
    assert res["result"]["auto_stop_target"] is False
    # Duplicate an own profile: unchanged (no exit added).
    res = await ws("duplicate", profile=res["result"]["id"])
    assert res["result"]["draft"]["phases"][-1].get("targets", []) == draft["phases"][-1]["targets"]
    assert res["result"]["preview"]["manual_stop"] is True
    # Target time stays not copyable.
    assert (await ws("duplicate", profile="target_time"))["error"]["code"] == "profile_not_copyable"
    # Preview of a built-in's draft with its id: a built-in's stop (no
    # manual_stop); the same draft as an own one: by hand.
    blooming = (await ws("get", profile="blooming"))["result"]["draft"]
    res = await ws("preview", profile=blooming, profile_id="blooming")
    assert res["result"]["profile"]["manual_stop"] is False
    res = await ws("preview", profile=blooming)
    assert res["result"]["profile"]["manual_stop"] is True
    # New (the editor's "New"): profile/save without an id. Without a
    # phase: refused with the field error; with one: stored, by hand.
    empty = {"label": "New profile", "x_format": 2, "phases": []}
    res = await ws("validate", profile=empty, profile_id=None)
    assert [(e["path"], e["code"]) for e in res["result"]["errors"]] == [("phases", "too_few")]
    res = await ws("save", profile=empty, profile_id=None, revision=None)
    assert res["result"]["saved"] is False
    assert [(e["path"], e["code"]) for e in res["result"]["errors"]] == [("phases", "too_few")]
    assert library.get("New profile") is None
    res = await ws("save", profile={**empty, "phases": [{"name": "a", "duration": 30, "pump": 100}]},
                   profile_id=None, revision=None)
    assert res["result"]["saved"] is True
    assert library.get("New profile").id == res["result"]["id"]
    assert res["result"]["preview"]["manual_stop"] is True
    # A built-in's name is refused for a new one.
    res = await ws("save", profile={"label": "Standard", "phases": [{"name": "a", "duration": 30, "pump": 100}]},
                   profile_id=None, revision=None)
    assert res["result"]["saved"] is False
    assert res["result"]["errors"][0]["code"] == "reserved"


async def test_stored_profile_with_top_ratio_is_migrated_once(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock,
    hass_ws_client, caplog
) -> None:
    """Profiles stored by 1.0.0b3 with a top-level ratio (imported
    GaggiMate JSON): a valid one becomes the last phase's exit (adjustable
    in the recipe) and the store is written once; an invalid one (outside
    0.5-5) stays as it is, is warned about and is stopped by hand. The
    second start changes and writes nothing. Export has no top-level
    ratio and imports again unchanged."""
    from test_recipes import _flush, _restart
    from custom_components.difluid_scale.const import STOP_STORAGE_KEY

    old = {**copy.deepcopy(SOUP), "label": "Gaggi", "x_id": "u00000000gagg",
           "targets": [{"type": "ratio", "value": 2.4}]}
    bad = {**copy.deepcopy(SOUP), "label": "Bad", "x_id": "u000000000bad",
           "targets": [{"type": "ratio", "value": 8}]}
    await _editor(hass, hass_storage, entry, hass_ws_client, user=[old, bad])
    library = entry.runtime_data.autostop.throttle.profiles.library
    gaggi = library.get("Gaggi")
    assert gaggi.id == "u00000000gagg" and library.top_ratio_lifted is True
    assert not manual_stop(gaggi)
    assert stop_target(gaggi, 18.0) == pytest.approx((43.2, "ratio"))
    assert gaggi.x_params == ("p_bezug_exit1",)
    assert manual_stop(library.get("Bad"))
    assert library.get("Bad").raw["targets"] == [{"type": "ratio", "value": 8}]
    assert sum("Pump profile Bad: its top-level ratio target" in r.message for r in caplog.records) == 1
    await _flush(hass, entry)
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    stored = hass_storage[key]["data"]["throttle"]["profiles"]["user"]
    assert "targets" not in stored[0]
    assert stored[0]["phases"][-1]["targets"] == [{"type": "ratio", "operator": "gte", "value": 2.4}]
    assert stored[0]["x_params"] == [{"phase": 2, "field": "targets[0].value", "key": "p_bezug_exit1"}]
    assert stored[1]["targets"] == [{"type": "ratio", "value": 8}]  # nothing removed
    # Second start: nothing to migrate, nothing written.
    before = copy.deepcopy(hass_storage[key])
    await _restart(hass, entry)
    library = entry.runtime_data.autostop.throttle.profiles.library
    assert library.top_ratio_lifted is False
    assert entry.runtime_data.autostop._dirty is False
    await _flush(hass, entry)
    assert hass_storage[key] == before
    assert library.get("Gaggi").revision == gaggi.revision
    # Export: no top-level target; import of the exported JSON: unchanged.
    res = await _call(hass, "export_profile", {"label": "Gaggi"})
    assert "targets" not in res["profile"]
    await _call(hass, "import_profile", {"profile": res["profile"], "overwrite": True})
    assert library.get("Gaggi").revision == gaggi.revision
    assert library.get("Gaggi").id == "u00000000gagg"
    # Import with an invalid top-level ratio or a full last phase: refused
    # with the reason, nothing stored.
    with pytest.raises(Exception, match="0.5 to 5"):
        await _call(hass, "import_profile", {"profile": {**copy.deepcopy(SOUP), "label": "Neu", "targets": [{"type": "ratio", "value": 6}]}})
    full = copy.deepcopy(SOUP)
    full["label"] = "Voll"
    full["phases"][-1]["targets"] = [{"type": "flow", "operator": "gte", "value": 9}] * 8
    full["targets"] = [{"type": "ratio", "value": 2}]
    with pytest.raises(Exception, match="already has 8 exits"):
        await _call(hass, "import_profile", {"profile": full})
    assert library.get("Neu") is None and library.get("Voll") is None
    # The last phase has a target: the phase wins, the import works.
    low = {**copy.deepcopy(LOW), "label": "Low2", "targets": [{"type": "ratio", "value": 2}]}
    await _call(hass, "import_profile", {"profile": low})
    assert [(t.type, t.value) for t in stop_exits(library.get("Low2"))] == [("ratio", 3.0)]
    assert "targets" not in library.get("Low2").raw


async def test_duplicate_and_export_use_the_originals_ratio(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """Duplicate and export of a built-in: ratio >= the ratio the built-in
    would stop at if chosen now: (a) the chosen recipe's ratio when that
    recipe uses exactly this profile, (b) the active bean's remembered
    ratio for it, (c) the bean's starting value, (d) without a bean the
    target ratio; 0: no exit (stopped by hand)."""
    ws = await _editor(hass, hass_storage, entry, hass_ws_client)
    autostop = entry.runtime_data.autostop
    recipes = autostop.recipes
    library = autostop.throttle.profiles.library

    def exit_of(draft: dict[str, Any]) -> float | None:
        ratios = [t["value"] for t in draft["phases"][-1].get("targets", []) if t["type"] == "ratio"]
        return ratios[-1] if ratios else None

    # The ACTIVE built-in: the ratio in use, also with the chosen recipe
    # modified by a ratio set by hand.
    active = autostop.throttle.profiles.active.id
    assert active == "standard"
    recipes.recipes[0] = {**recipes.recipes[0], "profile": "standard", "ratio": 2.5}
    recipes.active_id = recipes.recipes[0]["id"]
    autostop.set_ratio(3.3)
    assert "ratio" in recipes.modified_fields()
    assert autostop.original_ratio("standard") == 3.3
    res = await ws("duplicate", profile="standard", language="en")
    assert exit_of(res["result"]["draft"]) == 3.3
    assert exit_of((await _call(hass, "export_profile", {"label": "standard"}))["profile"]) == 3.3
    # A built-in that is not active: the order of choosing (here the bean).
    assert autostop.original_ratio("lever") != 3.3
    assert autostop.original_ratio("lever") == autostop._bean_ratio(autostop.active_bean, "lever")[0]
    recipes.active_id = None

    # (a) A recipe for Allongé with its own ratio is chosen.
    recipe = recipes.recipes[0]
    recipes.recipes[0] = {**recipe, "profile": "allonge", "ratio": 4.4}
    recipes.active_id = recipe["id"]
    assert autostop.original_ratio("allonge") == 4.4
    res = await ws("duplicate", profile="allonge", language="en")
    assert exit_of(res["result"]["draft"]) == 4.4
    exported = (await _call(hass, "export_profile", {"label": "allonge"}))["profile"]
    assert exit_of(exported) == 4.4
    assert exported["x_params"][-1]["field"].startswith("targets[")
    # A re-import (under a label of its own) stops by itself.
    await _call(hass, "import_profile", {"profile": {**exported, "label": "Allonge import"}})
    imported = library.get("Allonge import")
    assert not manual_stop(imported)
    assert [(t.type, t.value) for t in stop_exits(imported)] == [("ratio", 4.4)]
    # The recipe is for another profile: not its ratio.
    recipes.recipes[0] = {**recipe, "profile": "lever", "ratio": 4.4}
    assert autostop.original_ratio("allonge") != 4.4
    recipes.active_id = None
    # (b) The bean's remembered ratio for that profile.
    bean = autostop.active_bean
    assert bean is not None
    autostop._write_bean(bean, ratio=4.2, ratio_profile="allonge")
    assert autostop.original_ratio("allonge") == 4.2
    res = await ws("duplicate", profile="allonge", language="en")
    assert exit_of(res["result"]["draft"]) == 4.2
    # (c) Allongé remembered with 5.0, Standard never ran with this bean,
    # Standard not active: the bean's starting value, not 5.0.
    autostop.throttle.profiles.library.select("lever")  # no bean write
    assert autostop.throttle.profiles.active.id == "lever"
    autostop._write_bean(autostop.active_bean, ratio=5.0, ratio_profile="allonge")
    autostop.bean_states[bean["id"]].setdefault("ratios", {}).pop("standard", None)
    start = autostop.active_bean["ratio"]
    assert start != 5.0
    assert autostop.original_ratio("standard") == start
    res = await ws("duplicate", profile="standard", language="en")
    assert exit_of(res["result"]["draft"]) == round(start, 2)
    # Once Allongé is chosen with the bean it becomes the bean's profile and
    # the bean's starting value follows it (5.0): choosing Standard then
    # really sets 5.0, and original_ratio says the same (same logic).
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": "allonge"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert autostop.active_bean["ratio"] == 5.0
    assert autostop.original_ratio("standard") == 5.0
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": "standard"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert autostop.ratio == 5.0
    # (d) No bean: the target ratio; at 0 no exit.
    autostop.bean_id = None
    autostop.set_ratio(2.6)
    assert autostop.original_ratio("allonge") == 2.6
    autostop.set_ratio(0.0)
    assert autostop.original_ratio("lever") == 0.0
    res = await ws("duplicate", profile="lever", language="en")
    assert exit_of(res["result"]["draft"]) is None
    assert res["result"]["preview"]["manual_stop"] is True
    res = await _call(hass, "export_profile", {"label": "lever"})
    assert "x_params" not in res["profile"]
