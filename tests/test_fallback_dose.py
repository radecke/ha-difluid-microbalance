"""Dose in the recipe as a fallback (1.0.0b8, decision 0055 addendum
2026-11-28 (3)).

Pure helpers first (the range from the dose limits, recipes with and
without a dose, "modified", the live view's dose, the profile run's
dose), then Home Assistant: a fresh installation (``unknown``), the
startup sequence with a stored value, restart (the recipe store, never
the options), the range following the dose limits (a value outside kept
and marked), recipes (choosing sets the number, one without a dose clears
it, a differing number shows "modified", save / save as new take it), the
order weighed dose -> set dose (prepared brews only, 1.0.0b9) -> no
target for the auto-stop target (also a profile's ratio exit), the stored brew (dose, ratio, not
marked), the value frozen at the brew's start, a weighed dose found
later winning, a manual correction staying, diagnostics.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.difluid_scale.live import LiveBrew
from custom_components.difluid_scale.profile_control import ProfileControl
from custom_components.difluid_scale.recipes import (
    dose_config,
    make_recipe,
    modified_fields,
    parse_recipe,
    parse_recipes,
)


# ------------------------------------------------------------------ pure


def test_dose_config_from_the_dose_limits() -> None:
    assert dose_config({}) == (12.0, 25.0, 0.5)
    assert dose_config({"dose_min": 7, "dose_max": 22}) == (7.0, 22.0, 0.5)
    # An unusable stored range (written by hand): the defaults.
    assert dose_config({"dose_min": 20, "dose_max": 10}) == (12.0, 25.0, 0.5)
    assert dose_config({"dose_min": "x", "dose_max": 10}) == (12.0, 25.0, 0.5)


OLD = {"id": "R1", "name": "Alt", "bean": None, "profile": "standard", "ratio": 2.0, "params": {}}


def test_recipe_dose_parse_and_make() -> None:
    # A recipe without a dose (before 1.0.0b8) keeps its shape.
    assert parse_recipe(OLD) == OLD
    assert parse_recipe({**OLD, "dose": 18})["dose"] == 18.0
    assert parse_recipe({**OLD, "dose": 18.5, "grind": 14})["dose"] == 18.5
    # An unusable dose is dropped, the recipe stays.
    for bad in ("18", True, float("nan"), None, 0, -3):
        assert parse_recipe({**OLD, "dose": bad}) == OLD, bad
    assert "dose" not in make_recipe("x", "X", None, "standard", 2.0, {})
    assert make_recipe("x", "X", None, "standard", 2.0, {}, None, 18.5)["dose"] == 18.5
    assert "grind" not in make_recipe("x", "X", None, "standard", 2.0, {}, None, 18.5)
    recipes, _ = parse_recipes({"recipes": [OLD, {**OLD, "id": "R2", "name": "Neu", "dose": 17}]})
    assert ["dose" in r for r in recipes] == [False, True]


def test_modified_fields_dose() -> None:
    current = {"bean": None, "profile": "standard", "ratio": 2.0, "values": {}, "dose": 18.0}
    # No dose in the recipe means "not set": any value differs.
    assert modified_fields(OLD, current) == ["dose"]
    assert modified_fields(OLD, {**current, "dose": None}) == []
    with_dose = {**OLD, "dose": 18.0}
    assert modified_fields(with_dose, current) == []
    assert modified_fields(with_dose, {**current, "dose": 18.5}) == ["dose"]
    assert modified_fields(with_dose, {**current, "dose": None}) == ["dose"]
    # Next to the grind setting.
    both = {**OLD, "dose": 18.0, "grind": 14.0}
    assert modified_fields(both, {**current, "dose": 19.0, "grind": 15.0}) == ["grind", "dose"]


class _Tracker:
    def __init__(self, start: float | None, weighed: float | None, active: bool = True) -> None:
        self.start = start
        self.dose_candidate = weighed
        self.active = active
        self.next = weighed

    def next_dose(self, _t: float) -> float | None:
        return self.next


def test_live_view_dose_order() -> None:
    """The live view's dose: weighed, else the set one (``dose_fn``),
    without ``dose_fn`` the weighed one only (as before)."""
    fallback = {100.0: 18.0}

    def dose_fn(weighed: float | None, start: float | None) -> float | None:
        return weighed if weighed else fallback.get(start)

    assert LiveBrew(_Tracker(100.0, None), dose_fn=dose_fn).dose == 18.0
    assert LiveBrew(_Tracker(100.0, 16.5), dose_fn=dose_fn).dose == 16.5
    assert LiveBrew(_Tracker(200.0, None), dose_fn=dose_fn).dose is None
    assert LiveBrew(_Tracker(100.0, None)).dose is None


class _AutoStop:
    def __init__(self, doses: dict[float | None, float | None]) -> None:
        self.doses = doses
        self.calls: list[float | None] = []

    def brew_fallback_dose(self, start: float | None) -> float | None:
        self.calls.append(start)
        return self.doses.get(start)


class _Throttle:
    def __init__(self, tracker: _Tracker, autostop: Any) -> None:
        self.coordinator = type("C", (), {"brew_tracker": tracker})()
        self.autostop = autostop

    def wall(self) -> float:
        return 50.0


def _profile_dose(tracker: _Tracker, autostop: Any) -> float | None:
    control = ProfileControl.__new__(ProfileControl)
    control.throttle = _Throttle(tracker, autostop)
    return control._dose()  # noqa: SLF001


def test_profile_run_dose_order() -> None:
    """A profile's ratio exits get the weighed dose, else the dose set for
    the running brew (before the brew starts: the current setting)."""
    autostop = _AutoStop({100.0: 18.0, None: 17.5})
    assert _profile_dose(_Tracker(100.0, 16.0), autostop) == 16.0
    assert autostop.calls == []  # weighed: the setting is not asked
    assert _profile_dose(_Tracker(100.0, None), autostop) == 18.0
    assert _profile_dose(_Tracker(None, None, active=False), autostop) == 17.5
    assert autostop.calls == [100.0, None]
    # Nothing set, no autostop, or something unusable: no dose.
    assert _profile_dose(_Tracker(100.0, None), _AutoStop({})) is None
    assert _profile_dose(_Tracker(100.0, None), None) is None
    assert _profile_dose(_Tracker(100.0, None), _AutoStop({100.0: True})) is None


def _control(tracker: _Tracker, autostop: Any) -> ProfileControl:
    control = ProfileControl.__new__(ProfileControl)
    control.throttle = _Throttle(tracker, autostop)
    return control


def _run() -> Any:
    from types import SimpleNamespace

    from custom_components.difluid_scale.profile_control import _Run

    run = _Run(0.0, None, "observe")  # type: ignore[arg-type]
    run.run = SimpleNamespace(dose=None)
    return run


def test_profile_run_dose_follows_the_number_until_the_brew_starts() -> None:
    """Review fix round 1: the number changes between the pump start and
    the brew tracker's start: the run follows it, then takes the dose
    frozen at the brew's start (the auto-stop's) and keeps it."""
    tracker = _Tracker(None, None, active=False)
    autostop = _AutoStop({None: 18.0})
    control, run = _control(tracker, autostop), _run()
    control._refresh_dose(run)  # noqa: SLF001
    assert (run.run.dose, run.dose_fixed) == (18.0, False)
    autostop.doses[None] = 19.0  # changed before the brew started
    control._refresh_dose(run)  # noqa: SLF001
    assert (run.run.dose, run.dose_fixed) == (19.0, False)
    # The brew starts: the dose frozen for it; fixed once the brew is
    # matched to this run's relay start.
    tracker.active, tracker.start = True, 100.0
    autostop.doses[100.0] = 19.0
    control._refresh_dose(run)  # noqa: SLF001
    assert (run.run.dose, run.dose_fixed) == (19.0, False)
    run.brew_start = 100.0
    control._refresh_dose(run)  # noqa: SLF001
    assert (run.run.dose, run.dose_fixed) == (19.0, True)
    # Changed during the brew: the run keeps the brew's dose.
    autostop.doses[None] = 20.0
    autostop.doses[100.0] = 20.0  # (would not happen: frozen; ignored anyway)
    control._refresh_dose(run)  # noqa: SLF001
    assert run.run.dose == 19.0
    # Cleared before the brew: no dose.
    tracker2 = _Tracker(None, None, active=False)
    autostop2 = _AutoStop({None: 18.0})
    control2, run2 = _control(tracker2, autostop2), _run()
    control2._refresh_dose(run2)  # noqa: SLF001
    autostop2.doses[None] = None
    control2._refresh_dose(run2)  # noqa: SLF001
    assert run2.run.dose is None


def test_profile_run_takes_a_dose_weighed_after_the_pump_start() -> None:
    """A weighed dose recognised after the pump start wins over the set
    one, and stays the brew's once it runs."""
    tracker = _Tracker(None, None, active=False)
    autostop = _AutoStop({None: 18.0, 100.0: 18.0})
    control, run = _control(tracker, autostop), _run()
    control._refresh_dose(run)  # noqa: SLF001
    assert run.run.dose == 18.0
    tracker.next = 16.0  # a plateau is recognised now
    control._refresh_dose(run)  # noqa: SLF001
    assert (run.run.dose, run.dose_fixed) == (16.0, False)
    tracker.active, tracker.start, tracker.dose_candidate = True, 100.0, 16.0
    run.brew_start = 100.0
    control._refresh_dose(run)  # noqa: SLF001
    assert (run.run.dose, run.dose_fixed) == (16.0, True)
    # The previous brew still in its tail when the pump starts again: its
    # dose is not fixed for the new run; the new brew's is.
    tail = _Tracker(50.0, 17.0, active=True)
    autostop3 = _AutoStop({None: 18.0, 120.0: 18.0})
    control3, run3 = _control(tail, autostop3), _run()
    control3._refresh_dose(run3)  # noqa: SLF001
    assert (run3.run.dose, run3.dose_fixed) == (17.0, False)
    tail.start, tail.dose_candidate = 120.0, None  # the new brew
    run3.brew_start = 120.0
    control3._refresh_dose(run3)  # noqa: SLF001
    assert (run3.run.dose, run3.dose_fixed) == (18.0, True)
    # Without a run (not started) nothing happens.
    empty = _run()
    empty.run = None
    control._refresh_dose(empty)  # noqa: SLF001
    assert empty.dose_fixed is False


# ------------------------------------------------------------ Home Assistant

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402

from test_integration import (  # noqa: E402
    PLUG,
    RATIO,
    Scale,
    _auto_shot,
    _setup,
    _setup_autostop,
    _state,
    mock_plug,
)
from test_recipes import (  # noqa: E402
    R_ALLONGE,
    R_ESPRESSO,
    _attrs,
    _call,
    _eid,
    _number,
    _restart,
    _select,
    _setup_live,
    _store,
)
from test_stop_exits import BLOOMING_RATIO, _import  # noqa: E402

from custom_components.difluid_scale.brew import BrewResult  # noqa: E402
from custom_components.difluid_scale.const import (  # noqa: E402
    DOMAIN,
    EVENT_BREW_COMPLETED,
    RECIPES_STORAGE_KEY,
)
from custom_components.difluid_scale.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)
from custom_components.difluid_scale.protocol import DeviceState  # noqa: E402

DOSE_CORRECTION = "number.microbalance_dose_correction"


def _dose(hass: HomeAssistant) -> str:
    return _eid(hass, "number", "fallback_dose")


async def _ratio(hass: HomeAssistant, value: float) -> None:
    await hass.services.async_call(
        "number", "set_value", {"entity_id": RATIO, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


async def test_fresh_installation_has_no_value(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """No dose yet: ``unknown``, range = the dose limits, step 0.5 g."""
    assert hass.states.get("number.microbalance_dose") is None
    await _setup(hass, entry)
    dose = _dose(hass)
    assert dose == "number.microbalance_dose"
    state = hass.states.get(dose)
    assert state.state == "unknown"
    attrs = state.attributes
    assert (attrs["min"], attrs["max"], attrs["step"]) == (12.0, 25.0, 0.5)
    assert attrs["unit_of_measurement"] == "g"
    assert attrs["in_range"] is None
    autostop = entry.runtime_data.autostop
    assert autostop.recipes.dose is None
    assert autostop.brew_fallback_dose(None) is None
    assert entry.runtime_data.ready_dose() is None


async def test_startup_sequence_restart_and_range(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """Stored value: before the setup no state, afterwards the value. A
    value set by hand survives a restart through the recipe store; the
    options are never written. The range follows the dose limits; a value
    outside is kept and marked."""
    _store(hass_storage, RECIPES_STORAGE_KEY.format(entry.entry_id), {"recipes": [], "active": None, "dose": 18.0})
    assert hass.states.get("number.microbalance_dose") is None
    await _setup(hass, entry)
    dose = _dose(hass)
    assert _state(hass, dose) == "18.0"
    assert _attrs(hass, dose)["in_range"] is True
    options = dict(entry.options)
    await _number(hass, dose, 18.5)
    assert _state(hass, dose) == "18.5"
    assert dict(entry.options) == options  # runtime value: never in the options
    await _restart(hass, entry)
    assert _state(hass, dose) == "18.5"
    assert hass_storage[RECIPES_STORAGE_KEY.format(entry.entry_id)]["data"]["dose"] == 18.5
    assert dict(entry.options) == options
    with pytest.raises(ServiceValidationError):
        await _number(hass, dose, 30)
    # Narrower dose limits: the range follows, 18.5 is kept, marked.
    hass.config_entries.async_update_entry(entry, options={**entry.options, "dose_min": 10, "dose_max": 16})
    await hass.async_block_till_done()
    state = hass.states.get(dose)
    assert (state.attributes["min"], state.attributes["max"]) == (10.0, 16.0)
    assert state.state == "18.5"
    assert state.attributes["in_range"] is False
    assert entry.runtime_data.autostop.recipes.dose == 18.5


async def test_recipe_round_trip_and_without_dose(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """Save as new takes the dose, a differing number shows "modified",
    save takes the new value, choosing sets it; a recipe without a dose
    clears it ("—"), "none" leaves it alone."""
    await _setup_live(
        hass, hass_storage, entry,
        recipes={"recipes": [R_ESPRESSO, R_ALLONGE], "active": R_ESPRESSO["id"]},
    )
    autostop = entry.runtime_data.autostop
    recipe, dose = _eid(hass, "select", "recipe"), _dose(hass)
    assert _state(hass, dose) == "unknown"
    assert _attrs(hass, recipe)["modified"] is False
    await _number(hass, dose, 18)
    assert _attrs(hass, recipe)["modified_fields"] == ["dose"]
    await _call(hass, "save_recipe", {"name": "Mit Dosis"})
    assert autostop.recipes.find("Mit Dosis")["dose"] == 18.0
    assert _attrs(hass, recipe)["modified"] is False
    await _number(hass, dose, 18.5)
    assert _attrs(hass, recipe)["modified_fields"] == ["dose"]
    # The websocket list carries it for the dialog.
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/recipes", "entity_id": recipe})
    result = (await ws.receive_json())["result"]
    assert result["current"]["dose"] == 18.5
    assert result["dose_config"] == {"min": 12.0, "max": 25.0, "step": 0.5}
    assert next(r for r in result["recipes"] if r["name"] == "Mit Dosis")["dose"] == 18.0
    assert next(r for r in result["recipes"] if r["name"] == "Allongé El Pital")["dose"] is None
    await _call(hass, "save_recipe", {})
    assert autostop.recipes.find("Mit Dosis")["dose"] == 18.5
    assert _attrs(hass, recipe)["modified"] is False
    # A recipe without a dose clears it; a value then is "modified".
    await _select(hass, recipe, "Allongé El Pital")
    assert _state(hass, dose) == "unknown"
    assert _attrs(hass, recipe)["modified"] is False
    assert autostop.brew_fallback_dose(900.0) is None
    await _number(hass, dose, 17)
    assert _attrs(hass, recipe)["modified_fields"] == ["dose"]
    # Choosing the recipe with a dose sets it.
    await _select(hass, recipe, "Mit Dosis")
    assert _state(hass, dose) == "18.5"
    assert _attrs(hass, recipe)["modified"] is False
    # "none" leaves it alone; settable without a recipe.
    await _select(hass, recipe, "none")
    assert _state(hass, dose) == "18.5"
    await _number(hass, dose, 16)
    assert _state(hass, dose) == "16.0"
    # Restart: recipe and number as they were.
    await _restart(hass, entry)
    assert entry.runtime_data.autostop.recipes.find("Mit Dosis")["dose"] == 18.5
    assert _state(hass, dose) == "16.0"


async def test_target_order_weighed_set_none(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Weighed dose -> set dose (only for a prepared brew, 1.0.0b9) -> no
    target (no fixed target yield any more, 1.0.0b9), for the target the
    card shows (ready view: the next brew's) and the stored brew's."""
    await _setup_autostop(hass, entry, PLUG, 30.0)
    await _ratio(hass, 2.0)
    coord = entry.runtime_data
    autostop = coord.autostop
    events: list[tuple[str, dict]] = []
    autostop.async_add_event_listener(lambda k, d: events.append((k, d)))
    # Nothing set: no target (a stop switch is configured).
    assert autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    await _number(hass, _dose(hass), 18)
    # Not prepared: the set dose does not count.
    assert coord.ready_dose() is None
    assert autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    coord.async_set_brew_ready(True)
    assert coord.ready_dose() == 18.0
    assert autostop.target_for_dose(None) == {"target": 36.0, "target_source": "ratio"}
    # A weighed dose wins.
    assert autostop.target_for_dose(17.0) == {"target": 34.0, "target_source": "ratio"}
    # Brew Ratio off: no target, also with a set dose.
    await _ratio(hass, 0)
    assert autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    await _ratio(hass, 2.0)
    # A prepared shot without weighing: cut at ratio x the set dose, the
    # brew stores the set dose and the ratio from it.
    scale = Scale(coord, clock)
    scale.calls = mock_plug(hass)
    assert await _auto_shot(hass, scale, dose=None, seconds=40) is not None
    assert autostop.last["target"] == 36.0
    assert autostop.last["target_source"] == "ratio"
    cut = next(d for k, d in events if k == "cut")
    assert (cut["dose"], cut["dose_source"]) == (18.0, "set")
    brew = coord.brews.last
    assert (brew["target"], brew["target_source"]) == (36.0, "ratio")
    assert brew["dose"] == 18.0
    assert brew["dose_source"] == "set"
    assert brew["ratio"] == round(brew["yield"] / 18.0, 2)
    total = coord.brews.coffee_total
    # A weighed shot: the weighed dose, not the set one.
    clock.t += 120
    scale2 = Scale(coord, clock)
    scale2.calls = scale.calls
    assert await _auto_shot(hass, scale2, dose=16.0, seconds=40) is not None
    assert autostop.last["target"] == 32.0
    assert coord.brews.last["dose"] == 16.0
    assert coord.brews.last["dose_source"] == "auto"
    cut = [d for k, d in events if k == "cut"][-1]
    assert (cut["dose"], cut["dose_source"]) == (16.0, "auto")
    assert coord.brews.coffee_total == round(total + 16.0, 1)
    total = coord.brews.coffee_total
    # Not prepared and not weighed (a flush, a rinse): no dose from the
    # number, no target, no cut, one ``no_target`` event; nothing added to
    # the coffee total; the number keeps its value.
    assert not coord.brew_ready
    clock.t += 120
    scale3 = Scale(coord, clock)
    scale3.calls = scale.calls
    n = len(scale.calls)
    assert await _auto_shot(hass, scale3, dose=None, seconds=30) is None
    assert len(scale.calls) == n
    no_target = [d for k, d in events if k == "no_target"]
    assert len(no_target) == 1
    assert no_target[0]["prepared"] is False and no_target[0]["dose"] is None
    assert no_target[0]["dose_source"] is None
    from test_features_050 import _stop_by_hand

    await _stop_by_hand(hass, scale3)
    brew = coord.brews.last
    assert (brew["dose"], brew["dose_source"]) == (None, None)
    assert (brew["target"], brew["target_source"]) == (None, "none")
    assert coord.brews.coffee_total == total
    assert _state(hass, _dose(hass)) == "18.0"


async def test_profile_ratio_exit_uses_the_set_dose(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Blooming Ratio (ratio exit 2.7): without a weighed dose it aims at
    2.7 x the set dose of a prepared brew; without any dose: no target."""
    await _setup_autostop(hass, entry, PLUG, 30.0)
    await _ratio(hass, 2.8)
    await _import(hass, BLOOMING_RATIO)
    coord = entry.runtime_data
    autostop = coord.autostop
    assert autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    await _number(hass, _dose(hass), 18)
    coord.async_set_brew_ready(True)
    assert autostop.target_for_dose(None) == {"target": 48.6, "target_source": "profile"}
    assert autostop.target_for_dose(15.0) == {"target": 40.5, "target_source": "profile"}
    scale = Scale(coord, clock)
    scale.calls = mock_plug(hass)
    assert await _auto_shot(hass, scale, dose=None, seconds=40) is not None
    assert autostop.last["target"] == 48.6
    assert autostop.last["target_source"] == "profile"
    brew = coord.brews.last
    assert (brew["target"], brew["target_source"], brew["dose"]) == (48.6, "profile", 18.0)


async def test_frozen_at_the_brew_start_and_live_view(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """The set dose is taken at the brew's start: changed during the brew,
    the brew (live view, stored brew, event) keeps the start's value."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [], "active": None})
    mock_plug(hass)
    coord = entry.runtime_data
    sent: list[dict[str, Any]] = []
    original = coord._send_live  # noqa: SLF001

    def _record(message: dict[str, Any]) -> None:
        sent.append(message)
        original(message)

    coord._send_live = _record  # noqa: SLF001
    events: list[dict[str, Any]] = []
    hass.bus.async_listen(EVENT_BREW_COMPLETED, lambda e: events.append(dict(e.data)))
    await _number(hass, _dose(hass), 18)
    coord.async_set_brew_ready(True)  # 1.0.0b9: the set dose needs it
    scale = Scale(coord, clock)
    scale.run(3, 0.0)
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t
    scale.run(10, lambda r: max(0.0, round((r - 5) * 1.8, 1)), 1.8)
    await hass.async_block_till_done()
    start = coord.brew_tracker.start
    assert start is not None
    starts = [m for m in sent if m["type"] == "live_start"]
    assert starts and starts[-1]["dose"] == 18.0
    # Changed during the brew: the brew keeps 18 g.
    coord.autostop.recipes.set_dose(20.0)
    assert coord.autostop.brew_fallback_dose(start) == 18.0
    assert coord.autostop.brew_fallback_dose(None) == 20.0
    scale.run(16, lambda r: min(36.0, round((r + 5) * 1.8, 1)), 1.8)
    scale.frozen = scale.timer()
    scale.run(5, 36.4)
    scale.status(DeviceState.TIMER_PAUSE)
    scale.timer_start = None
    scale.frozen = None
    scale.run(1, 36.4)
    await hass.async_block_till_done()
    brew = coord.brews.last
    assert brew is not None
    assert brew["dose"] == 18.0
    assert brew["dose_source"] == "set"
    assert brew["ratio"] == round(brew["yield"] / 18.0, 2)
    assert events[-1]["dose"] == 18.0
    assert events[-1]["ratio"] == brew["ratio"]
    # The next brew gets 20 g if it is prepared (1.0.0b9); "Prepare brew"
    # turned itself off at the end of this one.
    assert not coord.brew_ready
    assert coord.autostop.brew_fallback_dose(None) is None
    coord.async_set_brew_ready(True)
    assert coord.autostop.brew_fallback_dose(None) == 20.0
    assert coord.autostop.brew_fallback_dose(start + 1000) == 20.0


async def test_weighed_later_wins_manual_correction_stays(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """A continued brew that brings a weighed dose replaces the set one; a
    dose corrected by hand stays; the coffee total counts the growth only."""
    await _setup(hass, entry)
    brews = entry.runtime_data.brews
    profile = [(0.0, 0.0, 0.0), (27.0, 36.0, 0.0)]
    first = BrewResult(start=1000.0, duration=27.0, dose=None, yield_g=36.0, profile=profile)
    brew = brews.async_add_result(first, fallback_dose=18.0)
    assert (brew["dose"], brew["dose_source"], brew["ratio"]) == (18.0, "set", 2.0)
    assert brews.coffee_total == 18.0
    # Continued without a weighed dose: the set dose stays.
    again = BrewResult(start=1000.0, duration=30.0, dose=None, yield_g=40.0, profile=profile, updated=True)
    brew = brews.async_add_result(again, fallback_dose=18.0)
    assert (brew["dose"], brew["dose_source"], brew["ratio"]) == (18.0, "set", 2.22)
    # Continued with a weighed dose (plateau found): it wins.
    weighed = BrewResult(start=1000.0, duration=30.0, dose=19.0, yield_g=40.0, profile=profile, updated=True)
    brew = brews.async_add_result(weighed, fallback_dose=18.0)
    assert (brew["dose"], brew["dose_source"], brew["ratio"]) == (19.0, "auto", 2.11)
    assert brews.coffee_total == 19.0
    assert brews.brew_count == 1
    # A set-dose brew corrected by hand: manual, kept by a continuation.
    second = BrewResult(start=2000.0, duration=27.0, dose=None, yield_g=36.0, profile=profile)
    brews.async_add_result(second, fallback_dose=18.0)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": DOSE_CORRECTION, "value": 17.0}, blocking=True
    )
    assert (brews.last["dose"], brews.last["dose_source"], brews.last["ratio"]) == (17.0, "manual", 2.12)
    for dose in (None, 19.5):
        cont = BrewResult(start=2000.0, duration=28.0, dose=dose, yield_g=36.0, profile=profile, updated=True)
        brew = brews.async_add_result(cont, fallback_dose=18.0)
        assert (brew["dose"], brew["dose_source"]) == (17.0, "manual")
    # Neither weighed nor set: no dose, no ratio (as before).
    third = BrewResult(start=3000.0, duration=27.0, dose=None, yield_g=36.0, profile=profile)
    brew = brews.async_add_result(third)
    assert (brew["dose"], brew["dose_source"], brew["ratio"]) == (None, None, None)


async def test_diagnostics(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [copy.deepcopy(R_ESPRESSO)], "active": None})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["recipes"]["dose"] is None
    assert diag["recipes"]["dose_config"] == [12.0, 25.0, 0.5]
    await _number(hass, _dose(hass), 17.5)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["recipes"]["dose"] == 17.5


async def test_clear_value_service_and_modified(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """Fix round 1 (user decision 2026-11-28): "−" at the minimum leaves the
    dose / grind setting without a value, through ``clear_value`` (the
    number service knows no "no value"); "modified" follows."""
    with_values = {**copy.deepcopy(R_ESPRESSO), "dose": 18.0, "grind": 14.0}
    await _setup_live(
        hass, hass_storage, entry,
        recipes={"recipes": [with_values, R_ALLONGE], "active": None},
    )
    recipe, dose, grind = _eid(hass, "select", "recipe"), _dose(hass), _eid(hass, "number", "grind_setting")
    await _select(hass, recipe, "Morgen-Espresso")
    assert (_state(hass, dose), _state(hass, grind)) == ("18.0", "14")
    assert _attrs(hass, recipe)["modified"] is False
    await hass.services.async_call(DOMAIN, "clear_value", {"entity_id": dose}, blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, dose) == "unknown"
    assert entry.runtime_data.autostop.recipes.dose is None
    assert _attrs(hass, recipe)["modified_fields"] == ["dose"]
    await hass.services.async_call(DOMAIN, "clear_value", {"entity_id": grind}, blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, grind) == "unknown"
    assert _attrs(hass, recipe)["modified_fields"] == ["grind", "dose"]
    # Saved: the recipe has neither any more; a recipe without them stays
    # unmodified after clearing.
    await _call(hass, "save_recipe", {})
    saved = entry.runtime_data.autostop.recipes.find("Morgen-Espresso")
    assert "dose" not in saved and "grind" not in saved
    await _select(hass, recipe, "Allongé El Pital")
    await _number(hass, dose, 17)
    assert _attrs(hass, recipe)["modified_fields"] == ["dose"]
    await hass.services.async_call(DOMAIN, "clear_value", {"entity_id": dose}, blocking=True)
    await hass.async_block_till_done()
    assert _attrs(hass, recipe)["modified"] is False
    # Clearing again: no error, no change.
    await hass.services.async_call(DOMAIN, "clear_value", {"entity_id": dose}, blocking=True)
    # Another number of the integration named: refused.
    for other in (DOSE_CORRECTION, _eid(hass, "number", "target_ratio")):
        with pytest.raises(ServiceValidationError, match="clear"):
            await hass.services.async_call(DOMAIN, "clear_value", {"entity_id": other}, blocking=True)
    # Through the device (all its numbers): only these two are cleared, the
    # others are skipped without an error; a list works too.
    await _number(hass, dose, 18)
    await _number(hass, grind, 12)
    device_id = er.async_get(hass).async_get(dose).device_id
    await hass.services.async_call(
        DOMAIN, "clear_value", {}, target={"device_id": device_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert (_state(hass, dose), _state(hass, grind)) == ("unknown", "unknown")
    assert _state(hass, _eid(hass, "number", "target_ratio")) not in ("unknown", "unavailable")
    await _number(hass, dose, 18)
    await _number(hass, grind, 12)
    await hass.services.async_call(DOMAIN, "clear_value", {"entity_id": [dose, grind]}, blocking=True)
    await hass.async_block_till_done()
    assert (_state(hass, dose), _state(hass, grind)) == ("unknown", "unknown")


async def test_dose_start_attribute(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """User decision 2026-11-28: the first tap from "—" starts at the last
    stored brew's dose (on the 0.5 g grid, within the range); without a
    brew with a dose at the minimum. The grind setting has no start."""
    await _setup(hass, entry)
    dose = _dose(hass)
    assert _attrs(hass, dose)["first_step"] == 12.0
    assert "first_step" not in _attrs(hass, _eid(hass, "number", "grind_setting"))
    brews = entry.runtime_data.brews
    profile = [(0.0, 0.0, 0.0), (27.0, 36.0, 0.0)]
    brews.async_add_result(BrewResult(start=1000.0, duration=27.0, dose=17.3, yield_g=36.0, profile=profile))
    await hass.async_block_till_done()
    assert _attrs(hass, dose)["first_step"] == 17.5
    # A newer brew without a dose: the newest with one counts.
    brews.async_add_result(BrewResult(start=2000.0, duration=27.0, dose=None, yield_g=36.0, profile=profile))
    await hass.async_block_till_done()
    assert _attrs(hass, dose)["first_step"] == 17.5
    # A dose above the range (corrected by hand): clamped.
    await hass.services.async_call(
        "number", "set_value", {"entity_id": DOSE_CORRECTION, "value": 40.0}, blocking=True
    )
    await hass.async_block_till_done()
    assert _attrs(hass, dose)["first_step"] == 25.0
    assert _state(hass, dose) == "unknown"  # the value itself is untouched
