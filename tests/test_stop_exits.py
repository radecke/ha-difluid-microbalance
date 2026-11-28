"""Stop exits (1.0.0b3, decision 0055 addendum 2026-11-28): a ``gte``
weight or ratio exit of a profile's LAST phase is the auto-stop's target.

Pure first (``stop_exits``/``stop_target``, the built-ins, ``ProfileRun``
not ending the last phase on them, a recipe's value for the exit, recipe
parsing and "modified" without a ratio), then Home Assistant with the two
own profiles of a live installation (``fixtures/live_profiles_2026-11-28
.json``): the cut target and its source in the brew record (with and
without a dose), a weight exit, both, ``lte``/flow exits unchanged, a
profile shot keeping the last phase's power to the cut, recipes and the
bean memory not applying or comparing a ratio, a recipe's exit value, and
the websocket data the card draws from.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.difluid_scale.profiles import (
    BUILTINS,
    ProfileRun,
    parse_profile,
    stop_exits,
    stop_target,
    with_params,
)
from custom_components.difluid_scale.recipes import modified_fields, parse_recipe

LIVE = json.loads(
    (Path(__file__).parent / "fixtures" / "live_profiles_2026-11-28.json").read_text()
)
BLOOMING_RATIO = next(p for p in LIVE["user"] if p["label"] == "Blooming Ratio")
LOW_CONTACT = next(p for p in LIVE["user"] if p["label"] == "Low Contact")


def _with_last_targets(targets: list[dict[str, Any]], label: str = "X") -> dict[str, Any]:
    return {
        "label": label,
        "x_format": 2,
        "phases": [
            {"name": "pre", "duration": 5, "pump": 50,
             "targets": [{"type": "volumetric", "value": 2}]},
            {"name": "main", "duration": 60, "pump": 80, "targets": targets},
        ],
    }


# ------------------------------------------------------------------ pure


def test_stop_exits_and_target() -> None:
    blooming = parse_profile(BLOOMING_RATIO)
    assert [(t.type, t.value) for t in stop_exits(blooming)] == [("ratio", 2.7)]
    # With a dose: ratio x dose; without: None (the auto-stop falls back).
    assert stop_target(blooming, 18.0) == pytest.approx((48.6, "ratio"))
    assert stop_target(blooming, None) is None
    assert stop_target(blooming, 0.0) is None
    # A weight exit needs no dose.
    weight = parse_profile(_with_last_targets([{"type": "volumetric", "value": 40}]))
    assert stop_target(weight, None) == (40.0, "volumetric")
    # Both: the first reached (the smallest weight for the dose) wins.
    both = parse_profile(_with_last_targets([
        {"type": "volumetric", "value": 45},
        {"type": "ratio", "operator": "gte", "value": 2.7},
    ]))
    assert stop_target(both, 18.0) == pytest.approx((45.0, "volumetric"))
    assert stop_target(both, 15.0) == pytest.approx((40.5, "ratio"))
    assert stop_target(both, None) == (45.0, "volumetric")
    # lte and flow exits end only the phase; exits of earlier phases too.
    other = parse_profile(_with_last_targets([
        {"type": "volumetric", "operator": "lte", "value": 30},
        {"type": "flow", "operator": "gte", "value": 3},
        {"type": "ratio", "operator": "lte", "value": 2},
    ]))
    assert stop_exits(other) == ()
    assert stop_target(other, 18.0) is None
    assert stop_exits(None) == ()


def test_no_builtin_ends_the_shot() -> None:
    """Built-ins keep the global Brew Ratio: none has a weight/ratio exit
    in its last phase (their exits are first-drop fills)."""
    assert [p.label for p in BUILTINS if stop_exits(p)] == []
    # Low Contact (own, live) does: ratio 1:3.
    assert stop_target(parse_profile(LOW_CONTACT), 18.0) == pytest.approx((54.0, "ratio"))


def test_recipe_value_of_the_exit_is_the_target() -> None:
    blooming = parse_profile(BLOOMING_RATIO)
    assert blooming.x_params == ("p_flow_exit1",)
    run = with_params(blooming, {"p_flow_exit1": 2.5})
    assert stop_target(run, 18.0) == pytest.approx((45.0, "ratio"))


def _drive(run: ProfileRun, weights: list[tuple[float, float]]) -> None:
    for t, w in weights:
        run.update(t, w, 2.0, run.command if run.command is not None else 100.0)


def test_profile_run_keeps_the_last_phase_to_the_cut() -> None:
    profile = parse_profile(_with_last_targets([{"type": "ratio", "value": 2.0}]))
    course = [(t / 10, max(0.0, (t / 10 - 2) * 2.0)) for t in range(0, 400)]
    # With a stop switch: the ratio exit (36 g at 18 g dose) is the cut's,
    # the last phase stays at its power past it.
    run = ProfileRun(profile, dose=18.0, stop_exits_end_shot=True)
    _drive(run, course)
    assert run.index == 1 and not run.done
    assert run.command == 80.0
    # Without one (nothing stops the shot): it ends the phase as up to
    # 1.0.0b2, then 100 %.
    old = ProfileRun(profile, dose=18.0)
    _drive(old, course)
    assert old.done and old.command == 100.0
    assert old.phases[-1][3] == "ratio"
    # lte / flow exits of the last phase still end it (with a switch).
    lte = parse_profile(_with_last_targets([{"type": "flow", "operator": "gte", "value": 1.0}]))
    run = ProfileRun(lte, dose=18.0, stop_exits_end_shot=True)
    _drive(run, course)
    assert run.done and run.phases[-1][3] == "flow"
    # An exit of an earlier phase is a phase exit as always.
    assert run.phases[1][3] == "volumetric"


def test_recipe_without_ratio_parses_and_is_not_compared() -> None:
    raw = {"id": "r1", "name": "Bloom", "bean": None, "profile": "u1", "ratio": None, "params": {}}
    recipe = parse_recipe(raw)
    assert recipe is not None and recipe["ratio"] is None
    assert parse_recipe({k: v for k, v in raw.items() if k != "ratio"})["ratio"] is None
    # A ratio that is there but unusable still drops the recipe.
    assert parse_recipe({**raw, "ratio": "x"}) is None
    assert parse_recipe({**raw, "ratio": -1}) is None
    current = {"bean": None, "profile": "u1", "ratio": 2.6, "values": {}}
    assert modified_fields(recipe, current) == []
    # Fix round 1: such recipes store a number; for a profile that ends the
    # shot by itself it is not compared (``ratio=False``).
    assert modified_fields({**recipe, "ratio": 2.8}, current, ratio=False) == []
    # Normal profiles still compare it.
    assert modified_fields({**recipe, "ratio": 2.8}, current) == ["ratio"]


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

from test_profiles_ha import tclock  # noqa: E402,F401 - fixture

from custom_components.difluid_scale.const import DOMAIN  # noqa: E402

PROFILE_SELECT = "select.microbalance_pump_profile"


async def _call(hass: HomeAssistant, service: str, data: dict[str, Any]) -> Any:
    response = await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=True
    )
    await hass.async_block_till_done()
    return response


async def _import(hass: HomeAssistant, profile: dict[str, Any], activate: bool = True) -> None:
    await _call(hass, "import_profile", {"profile": copy.deepcopy(profile), "activate": activate})


async def _ratio(hass: HomeAssistant, value: float) -> None:
    await hass.services.async_call(
        "number", "set_value", {"entity_id": RATIO, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


async def test_profile_exit_is_the_cut_target_with_dose(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """Blooming Ratio (live): the cut aims at 2.7 x 18 g = 48.6 g, not at
    the Brew Ratio 2.8 (50.4 g); the brew record says where it came from."""
    calls = await _setup_autostop(hass, entry, PLUG, 30.0)
    await _ratio(hass, 2.8)
    await _import(hass, BLOOMING_RATIO)
    coord = entry.runtime_data
    autostop = coord.autostop
    assert autostop.enabled
    assert autostop.target_for_dose(18.0) == {"target": 48.6, "target_source": "profile"}
    scale = Scale(coord, clock)
    scale.calls = calls
    assert await _auto_shot(hass, scale, dose=18.0, seconds=40) is not None
    assert autostop.last["target"] == 48.6
    assert autostop.last["target_source"] == "profile"
    assert autostop.last["cut_weight"] < 48.6  # predictive, before the target
    brew = coord.brews.last
    assert (brew["target"], brew["target_source"]) == (48.6, "profile")
    # The card's list carries it (the target note).
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/brews"})
    brews = (await ws.receive_json())["result"]["brews"]
    assert brews[0]["target_source"] == "profile"
    # Back to Standard: the Brew Ratio again.
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": "standard"},
        blocking=True,
    )
    assert autostop.target_for_dose(18.0) == {"target": 50.4, "target_source": "ratio"}


async def test_profile_ratio_exit_without_dose_has_no_target(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """No dose: the ratio exit cannot give a weight; as any brew without a
    dose there is no target (1.0.0b9: no fixed target yield): no cut, one
    ``no_target`` event."""
    calls = await _setup_autostop(hass, entry, PLUG, 30.0)
    await _ratio(hass, 2.8)
    await _import(hass, BLOOMING_RATIO)
    coord = entry.runtime_data
    events: list[tuple[str, dict]] = []
    coord.autostop.async_add_event_listener(lambda k, d: events.append((k, d)))
    assert coord.autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    assert coord.autostop.effective_target()[0] == 0.0
    scale = Scale(coord, clock)
    scale.calls = calls
    assert await _auto_shot(hass, scale, dose=None, seconds=30) is None
    assert calls == []
    assert [k for k, _ in events] == ["no_target"]
    assert events[0][1]["profile"] == "Blooming Ratio"


async def test_weight_exit_both_and_lte_flow_exits(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup_autostop(hass, entry, PLUG, 30.0)
    await _ratio(hass, 2.8)
    autostop = entry.runtime_data.autostop
    await _import(hass, _with_last_targets([{"type": "volumetric", "value": 40}], "Weight"))
    assert autostop.target_for_dose(18.0) == {"target": 40.0, "target_source": "profile"}
    assert autostop.target_for_dose(None) == {"target": 40.0, "target_source": "profile"}
    await _import(hass, _with_last_targets([
        {"type": "ratio", "value": 2.7}, {"type": "volumetric", "value": 45},
    ], "Both"))
    assert autostop.target_for_dose(18.0) == {"target": 45.0, "target_source": "profile"}
    assert autostop.target_for_dose(15.0) == {"target": 40.5, "target_source": "profile"}
    await _import(hass, _with_last_targets([
        {"type": "volumetric", "operator": "lte", "value": 40},
        {"type": "flow", "value": 3},
    ], "Phase only"))
    # 1.0.0b4: no stop exit (lte and flow exits end only the phase): an own
    # profile stopped by hand, no target at all.
    assert autostop.target_for_dose(18.0) is None
    assert autostop.effective_target() == (0.0, "manual", None)
    # Weight exit, Brew Ratio off: still a target.
    await _ratio(hass, 0)
    assert not autostop.enabled
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": "Weight"},
        blocking=True,
    )
    assert autostop.enabled
    assert autostop.target_for_dose(None) == {"target": 40.0, "target_source": "profile"}


async def test_without_stop_switch_nothing_changes(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup_autostop(hass, entry, None, 30.0)
    await _import(hass, BLOOMING_RATIO)
    autostop = entry.runtime_data.autostop
    assert not autostop.enabled
    assert autostop.target_for_dose(18.0) is None


async def test_recipes_and_bean_memory_take_no_ratio_for_it(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    await _setup_autostop(hass, entry, PLUG, 30.0)
    coord = entry.runtime_data
    autostop = coord.autostop
    recipes = autostop.recipes
    await _call(hass, "add_bean", {"name": "Bohne A", "ratio": 2.6})
    bean_id = autostop.active_bean["id"]
    await _ratio(hass, 2.8)
    await _import(hass, BLOOMING_RATIO)
    pid = autostop.throttle.profiles.active.id
    # The bean memory: no ratio applied or remembered for this profile.
    assert _state(hass, RATIO) == "2.8"
    assert pid not in autostop.bean_states[bean_id].get("ratios", {})
    await _ratio(hass, 3.1)  # by hand: not written to the bean for it
    assert pid not in autostop.bean_states[bean_id].get("ratios", {})
    # Save as new: the current ratio as a number (older versions read it),
    # ignored for this profile; the exit is a parameter.
    recipe, created = recipes.save("Bloom 2.7")
    assert created and recipe["ratio"] == 3.1
    assert recipe["params"] == {"p_flow_exit1": 2.7}
    assert recipes.modified_fields() == []
    await _ratio(hass, 2.5)  # the Brew Ratio does not make it modified
    assert recipes.modified_fields() == []
    recipe, created = recipes.save()
    assert not created and recipe["ratio"] == 2.5
    # Its stored ratio is not applied.
    recipes.recipes = [{**recipe, "ratio": 2.2, "params": {"p_flow_exit1": 2.5}}]
    recipes.select(recipe["id"])
    await hass.async_block_till_done()
    assert _state(hass, RATIO) == "2.5"
    assert recipes.modified_fields() == []
    # Its exit value runs: 2.5 x 18 g.
    assert autostop.target_for_dose(18.0) == {"target": 45.0, "target_source": "profile"}
    # The websocket: no ratio in the current settings (the dialog leaves it
    # out), the profile's stop exit at the recipe's value.
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/recipes", "entity_id": PROFILE_SELECT})
    res = (await ws.receive_json())["result"]
    assert res["current"]["ratio"] is None
    assert res["recipes"][0]["ratio"] == 2.2
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/profile", "entity_id": PROFILE_SELECT})
    res = (await ws.receive_json())["result"]
    assert res["profile"]["stop_exits"] == [{"type": "ratio", "value": 2.5}]
    await ws.send_json({"id": 3, "type": f"{DOMAIN}/profile", "entity_id": PROFILE_SELECT, "label": "standard"})
    assert (await ws.receive_json())["result"]["profile"]["stop_exits"] == []
    # Standard again: the bean's ratio applies as before, and the recipe
    # (for Blooming Ratio) is modified in the profile only, not the ratio.
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": "standard"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert recipes.current()["ratio"] == 2.8  # set by hand under Standard
    assert "ratio" not in recipes.modified_fields()
    await ws.send_json({"id": 4, "type": f"{DOMAIN}/recipes", "entity_id": PROFILE_SELECT})
    assert (await ws.receive_json())["result"]["current"]["ratio"] == 2.8
    # Edge case: the profile loses its stop exit (saved without it). Up to
    # 1.0.0b3 the recipe's stored ratio applied again; since 1.0.0b4 an own
    # profile without a stop exit is stopped by hand: no ratio, no target.
    plain = copy.deepcopy(BLOOMING_RATIO)
    plain["phases"][2]["targets"] = []
    plain["x_params"] = []
    await _call(hass, "import_profile", {"profile": plain, "overwrite": True})
    recipes.select(recipe["id"])
    await hass.async_block_till_done()
    assert _state(hass, RATIO) == "2.8"
    assert recipes.recipes[0]["ratio"] is not None  # still stored as a number
    assert "ratio" not in recipes.modified_fields()
    assert autostop.target_for_dose(18.0) is None
    assert not autostop.enabled


async def test_editor_knows_the_stop_switch(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    await _setup_autostop(hass, entry, PLUG, 30.0)
    await _import(hass, BLOOMING_RATIO)
    pid = entry.runtime_data.autostop.throttle.profiles.active.id
    ws = await hass_ws_client(hass)
    await ws.send_json({
        "id": 1, "type": f"{DOMAIN}/profile/get", "entity_id": PROFILE_SELECT, "profile": pid,
    })
    res = (await ws.receive_json())["result"]
    assert res["stop_switch"] is True
    assert res["preview"]["stop_exits"] == [{"type": "ratio", "value": 2.7}]


async def test_profile_shot_holds_the_last_phase_until_the_cut(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    """A profile shot in throttle mode: the last phase (60 %, weight exit
    20 g) keeps its power until the auto-stop cuts at 20 g (not the target
    yield 36 g); before 1.0.0b3 the exit ended the phase and the pump ran
    at 100 % to 36 g."""
    from test_integration import mock_plug
    from test_profiles_ha import _setup_profiles, _tare
    from test_throttle_ha import Pump, _shot

    await _setup_profiles(hass, entry)
    await _import(hass, {
        "label": "Hold", "x_format": 2,
        "phases": [
            {"name": "fill", "duration": 12, "pump": 100,
             "targets": [{"type": "volumetric", "value": 1.5}]},
            {"name": "hold", "duration": 120, "pump": 60,
             "targets": [{"type": "volumetric", "value": 20}]},
        ],
    })
    mock_plug(hass)
    pump = Pump(hass, step=2.0)
    coord = entry.runtime_data
    scale = Scale(coord, tclock)
    _tare(scale)
    info = await _shot(hass, scale, tclock, pump=pump, seconds=60)
    assert "cut" in info
    cut = coord.autostop.last
    assert cut["target"] == 20.0 and cut["target_source"] == "profile"
    assert cut["cut_weight"] < 20.0
    # 100 % (fill), 60 % (hold) until the cut, then the restore to 100 %.
    assert pump.calls == [60.0, 100.0], pump.calls
    assert info["powers"][round(info["cut"] * 10) - 1] == 60.0  # at the cut
    record = coord.brews.last["throttle"]
    assert [p[2] for p in record["phases"]] == ["fill", "hold", None]
    assert record["phases"][-1][3] == "end"  # ended by the cut, not the exit
    assert coord.brews.last["target_source"] == "profile"


# ------------------------------------------------------------ fix round 1


def test_first_drop_deadline_ignores_stop_exits() -> None:
    """U1: a last phase's stop exit is no first-drop wait: Low Contact (only
    its last phase has a weight/ratio exit) has none; Blooming Ratio keeps
    the deadline of its fill phase."""
    assert parse_profile(LOW_CONTACT).first_drop_deadline is None
    assert parse_profile(BLOOMING_RATIO).first_drop_deadline == 50.5


def test_ratio_stop_exit_without_dose_is_reported_ignored() -> None:
    """N5: skipped as a phase end, but still listed as ignored (no dose)."""
    profile = parse_profile(_with_last_targets([{"type": "ratio", "value": 2.0}]))
    run = ProfileRun(profile, dose=None, stop_exits_end_shot=True)
    _drive(run, [(t / 10, max(0.0, (t / 10 - 2) * 2.0)) for t in range(0, 200)])
    assert run.ignored == [(1, 2.0)]


def test_stop_param_keys() -> None:
    from custom_components.difluid_scale.profiles import stop_param_keys

    assert stop_param_keys(parse_profile(BLOOMING_RATIO)) == ["p_flow_exit1"]
    assert stop_param_keys(parse_profile(LOW_CONTACT)) == []
    assert stop_param_keys(BUILTINS[0]) == []


@pytest.mark.parametrize(
    ("start", "switch_to", "expected"),
    [
        ("standard", "Blooming Ratio", (50.4, "ratio")),
        ("Blooming Ratio", "standard", (48.6, "profile")),
    ],
)
async def test_record_keeps_the_profile_the_brew_ran_with(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, start, switch_to, expected
) -> None:
    """D1 (reviewer repro): a profile chosen during a brew without a cut
    does not change the stored target; both directions."""
    from test_integration import _finish_brew, _start_brew

    calls = await _setup_autostop(hass, entry, PLUG, 30.0)
    await _ratio(hass, 2.8)
    await _import(hass, BLOOMING_RATIO, activate=start != "standard")
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.calls = calls
    _start_brew(scale, clock)
    await hass.async_block_till_done()
    autostop = coord.autostop
    assert autostop.effective_target()[:2] == expected
    option = switch_to  # imported profiles by label, built-ins by id
    await hass.services.async_call(
        "select", "select_option", {"entity_id": PROFILE_SELECT, "option": option},
        blocking=True,
    )
    await hass.async_block_till_done()
    # The running brew keeps its profile's target (cut and live view).
    assert autostop.effective_target()[:2] == expected
    assert autostop.target_for_dose(18.0) == {"target": expected[0], "target_source": expected[1]}
    _finish_brew(scale)
    await hass.async_block_till_done()
    assert autostop.last is None  # no cut
    brew = coord.brews.last
    assert (brew["target"], brew["target_source"]) == expected
    # After the brew: the next shot gets the newly chosen profile's target.
    following = (48.6, "profile") if switch_to != "standard" else (50.4, "ratio")
    assert autostop.target_for_dose(18.0) == {"target": following[0], "target_source": following[1]}


async def test_profile_websocket_target_for_the_requested_profile(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """N7: ``difluid_scale/profile`` with ``label`` reports the auto-stop
    target of that profile, not of the active one."""
    await _setup_autostop(hass, entry, PLUG, 0.0)
    await _ratio(hass, 0)
    await _import(hass, _with_last_targets([{"type": "volumetric", "value": 40}], "Weight"), activate=False)
    assert not entry.runtime_data.autostop.enabled
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/profile", "entity_id": PROFILE_SELECT, "label": "Weight"})
    assert (await ws.receive_json())["result"]["auto_stop_target"] is True
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/profile", "entity_id": PROFILE_SELECT})
    assert (await ws.receive_json())["result"]["auto_stop_target"] is False


async def test_editor_target_follows_the_edited_profile(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """N2: with ratio and yield at 0, Standard active, a profile with a
    weight exit still has an auto-stop target in the editor."""
    await _setup_autostop(hass, entry, PLUG, 0.0)
    await _ratio(hass, 0)
    await _import(hass, _with_last_targets([{"type": "volumetric", "value": 40}], "Weight"), activate=False)
    autostop = entry.runtime_data.autostop
    assert not autostop.enabled
    pid = autostop.throttle.profiles.library.get("Weight").id
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/profile/get", "entity_id": PROFILE_SELECT, "profile": pid})
    assert (await ws.receive_json())["result"]["auto_stop_target"] is True
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/profile/get", "entity_id": PROFILE_SELECT, "profile": "standard"})
    assert (await ws.receive_json())["result"]["auto_stop_target"] is False


def _stored(profiles_active: str) -> dict[str, Any]:
    return {"active": profiles_active, "user": [copy.deepcopy(BLOOMING_RATIO)]}


async def test_null_recipe_ratio_is_migrated_on_load(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """U3: ``ratio: null`` (written by the first 1.0.0b3 build) becomes the
    target ratio on load and is saved, so older versions read the recipe."""
    from test_recipes import _flush, _setup_live

    from custom_components.difluid_scale.const import RECIPES_STORAGE_KEY

    recipe = {
        "id": "01KRECIPE0000000000000000B", "name": "Bloom", "bean": None,
        "profile": BLOOMING_RATIO["x_id"], "ratio": None, "params": {"p_flow_exit1": 2.6},
    }
    await _setup_live(
        hass, hass_storage, entry, recipes={"recipes": [recipe], "active": recipe["id"]},
        profiles=_stored("Blooming Ratio"),
    )
    autostop = entry.runtime_data.autostop
    assert autostop.recipes.find(recipe["id"])["ratio"] == 2.8
    assert "ratio" not in autostop.recipes.modified_fields()
    await _flush(hass, entry)
    stored = hass_storage[RECIPES_STORAGE_KEY.format(entry.entry_id)]["data"]["recipes"]
    assert stored[0]["ratio"] == 2.8


async def test_restart_while_waiting_ignores_the_recipe_ratio(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """N3: stopped while a ratio waited for a brew end, stored by a version
    without the waiting value: the chosen recipe's ratio is not applied
    when its profile ends the shot by itself."""
    from test_integration import PLUG_ATTRS, _setup
    from test_recipes import FIXTURE, _live_storage

    from custom_components.difluid_scale.const import STOP_STORAGE_KEY

    recipe = {
        "id": "01KRECIPE0000000000000000C", "name": "Bloom", "bean": None,
        "profile": BLOOMING_RATIO["x_id"], "ratio": 2.2, "params": {},
    }
    _live_storage(
        hass_storage, entry, recipes={"recipes": [recipe], "active": recipe["id"]},
        profiles=_stored("Blooming Ratio"),
    )
    stop = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]
    stop["settings"] = {**stop["settings"], "target_ratio": 2.8, "ratio_deferred": True}
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    hass.config_entries.async_update_entry(
        entry, options=dict(FIXTURE["options"], stop_switch=PLUG), minor_version=5
    )
    await _setup(hass, entry)
    assert _state(hass, RATIO) == "2.8"
