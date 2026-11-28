"""Grind setting (1.0.0b5, decision 0055 addendum 2026-11-28 (2)).

Pure helpers first (range check, the options' range with its fallback,
recipes with and without a grind setting, "modified"), then Home
Assistant: a fresh installation (no value: ``unknown``), the startup
sequence with a stored value, restart (the recipe store, never the
options), the options flow (validation, step 0.5, a stored value outside
the new range kept and marked), recipes (choosing sets the number, a
differing number shows "modified", save / save as new take it, an old
recipe without one leaves it alone), the brew journal and its event,
the websocket list and diagnostics.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.difluid_scale.recipes import (
    ERR_GRIND_DECIMALS,
    ERR_GRIND_RANGE,
    ERR_GRIND_STEP,
    ERR_GRIND_STEP_RANGE,
    decimals_of,
    grind_config,
    grind_error,
    make_recipe,
    modified_fields,
    parse_recipe,
    parse_recipes,
)


# ------------------------------------------------------------------ pure


def test_grind_error() -> None:
    assert grind_error(0, 100, 1) is None
    assert grind_error(0, 40, 0.5) is None
    assert grind_error(1, 2, 0.1) is None
    assert grind_error(-5, 5, 0.25) is None
    assert grind_error(10, 10, 1) == ERR_GRIND_RANGE
    assert grind_error(10, 5, 1) == ERR_GRIND_RANGE
    assert grind_error(None, 5, 1) == ERR_GRIND_RANGE
    assert grind_error(0, 10, 0) == ERR_GRIND_STEP
    assert grind_error(0, 10, -1) == ERR_GRIND_STEP
    assert grind_error(0, 10, 0.0001) == ERR_GRIND_DECIMALS
    assert grind_error(0.00001, 10, 1) == ERR_GRIND_DECIMALS
    # The steps from the minimum must reach the maximum exactly.
    assert grind_error(0, 1, 0.3) == ERR_GRIND_STEP_RANGE
    assert grind_error(0, 1, 2) == ERR_GRIND_STEP_RANGE
    assert grind_error(0, 10, 3) == ERR_GRIND_STEP_RANGE


def test_grind_config_defaults_and_fallback() -> None:
    assert grind_config({}) == (0.0, 100.0, 1.0)
    assert grind_config({"grind_min": 0, "grind_max": 40, "grind_step": 0.5}) == (0.0, 40.0, 0.5)
    # An unusable stored range (written by hand): the defaults.
    assert grind_config({"grind_min": 5, "grind_max": 1, "grind_step": 1}) == (0.0, 100.0, 1.0)
    assert [decimals_of(v) for v in (1, 0.5, 0.1, 0.25, 14.0, 14.5, 2.125)] == [0, 1, 1, 2, 0, 1, 3]


OLD = {"id": "R1", "name": "Alt", "bean": None, "profile": "standard", "ratio": 2.0, "params": {}}


def test_recipe_grind_parse_and_make() -> None:
    # An old recipe (before 1.0.0b5) keeps its shape: no grind key.
    assert parse_recipe(OLD) == OLD
    assert parse_recipe({**OLD, "grind": 14})["grind"] == 14.0
    assert parse_recipe({**OLD, "grind": 2.1254})["grind"] == 2.125
    # An unusable grind setting is dropped, the recipe stays.
    for bad in ("14", True, float("nan"), None):
        assert parse_recipe({**OLD, "grind": bad}) == OLD, bad
    assert "grind" not in make_recipe("x", "X", None, "standard", 2.0, {})
    assert make_recipe("x", "X", None, "standard", 2.0, {}, 14.5)["grind"] == 14.5
    recipes, _ = parse_recipes({"recipes": [OLD, {**OLD, "id": "R2", "name": "Neu", "grind": 12}]})
    assert ["grind" in r for r in recipes] == [False, True]


def test_modified_fields_grind() -> None:
    current = {"bean": None, "profile": "standard", "ratio": 2.0, "values": {}, "grind": 14.0}
    # 1.0.0b6: no grind in the recipe means "not set": any value differs.
    assert modified_fields(OLD, current) == ["grind"]
    assert modified_fields(OLD, {**current, "grind": None}) == []
    with_grind = {**OLD, "grind": 14.0}
    assert modified_fields(with_grind, current) == []
    assert modified_fields(with_grind, {**current, "grind": 14.5}) == ["grind"]
    assert modified_fields(with_grind, {**current, "grind": None}) == ["grind"]


# ------------------------------------------------------------ Home Assistant

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402

from test_integration import mock_plug, Scale, _setup, _state  # noqa: E402
from test_recipes import (  # noqa: E402
    R_ALLONGE,
    R_ESPRESSO,
    _attrs,
    _brew,
    _call,
    _eid,
    _flush,
    _number,
    _restart,
    _select,
    _setup_live,
    _store,
)

from custom_components.difluid_scale.const import (  # noqa: E402
    DOMAIN,
    EVENT_BREW_COMPLETED,
    RECIPES_STORAGE_KEY,
)
from custom_components.difluid_scale.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)


def _grind(hass: HomeAssistant) -> str:
    return _eid(hass, "number", "grind_setting")


async def _options(hass: HomeAssistant, entry, data: dict[str, Any]) -> dict[str, Any]:
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["type"] == FlowResultType.MENU
    assert "grind" in flow["menu_options"]
    form = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "grind"})
    assert form["type"] == FlowResultType.FORM and form["step_id"] == "grind"
    result = await hass.config_entries.options.async_configure(form["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def test_fresh_installation_has_no_value(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """No grind setting yet: the number is ``unknown`` (no value), the
    range is the default 0-100 in steps of 1, and nothing is in the options."""
    assert hass.states.get("number.microbalance_grind_setting") is None
    await _setup(hass, entry)
    grind = _grind(hass)
    assert grind == "number.microbalance_grind_setting"
    state = hass.states.get(grind)
    assert state.state == "unknown"
    assert (state.attributes["min"], state.attributes["max"], state.attributes["step"]) == (0.0, 100.0, 1.0)
    assert state.attributes["in_range"] is None
    assert entry.runtime_data.autostop.recipes.grind is None


async def test_startup_sequence_and_restart(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """Stored value: before the setup no state, afterwards the value with
    the step's decimals ("14", not "14.0"). A value set by hand survives a
    restart through the recipe store; the options are never written."""
    _store(hass_storage, RECIPES_STORAGE_KEY.format(entry.entry_id), {"recipes": [], "active": None, "grind": 14.0})
    assert hass.states.get("number.microbalance_grind_setting") is None
    await _setup(hass, entry)
    grind = _grind(hass)
    assert _state(hass, grind) == "14"
    assert _attrs(hass, grind)["in_range"] is True
    options = dict(entry.options)
    await _number(hass, grind, 17)
    assert _state(hass, grind) == "17"
    assert dict(entry.options) == options  # runtime value: never in the options
    await _restart(hass, entry)
    assert _state(hass, grind) == "17"
    assert hass_storage[RECIPES_STORAGE_KEY.format(entry.entry_id)]["data"]["grind"] == 17.0
    assert dict(entry.options) == options


async def test_options_validation_step_half_and_out_of_range(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    hass.config_entries.async_update_entry(entry, options={"tail_seconds": 4.0})
    await _setup(hass, entry)
    grind = _grind(hass)
    await _number(hass, grind, 50)
    for data, field, error in (
        ({"grind_min": 10, "grind_max": 10, "grind_step": 1}, "grind_max", "grind_range"),
        ({"grind_min": 0, "grind_max": 10, "grind_step": 0}, "grind_step", "grind_step"),
        ({"grind_min": 0, "grind_max": 1, "grind_step": 0.3}, "grind_step", "grind_step_range"),
        ({"grind_min": 0, "grind_max": 1, "grind_step": 0.0001}, "grind_step", "grind_decimals"),
        # The decimals error at the field that has them.
        ({"grind_min": 0.0001, "grind_max": 10, "grind_step": 1}, "grind_min", "grind_decimals"),
        ({"grind_min": 0, "grind_max": 10.0001, "grind_step": 1}, "grind_max", "grind_decimals"),
    ):
        result = await _options(hass, entry, data)
        assert result["type"] == FlowResultType.FORM, data
        assert result["errors"] == {field: error}, data
    assert "grind_step" not in entry.options
    result = await _options(hass, entry, {"grind_min": 0, "grind_max": 40, "grind_step": 0.5})
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert (entry.options["grind_min"], entry.options["grind_max"], entry.options["grind_step"]) == (0.0, 40.0, 0.5)
    # Other options are kept.
    assert entry.options["tail_seconds"] == 4.0
    # The new range applies at once; 50 is outside: kept, not clamped, marked.
    state = hass.states.get(grind)
    assert (state.attributes["min"], state.attributes["max"], state.attributes["step"]) == (0.0, 40.0, 0.5)
    assert state.state == "50.0"
    assert state.attributes["in_range"] is False
    assert entry.runtime_data.autostop.recipes.grind == 50.0
    with pytest.raises(ServiceValidationError):
        await _number(hass, grind, 41)
    # Step 0.5: one decimal.
    await _number(hass, grind, 14.5)
    assert _state(hass, grind) == "14.5"
    assert _attrs(hass, grind)["in_range"] is True
    await _number(hass, grind, 14)
    assert _state(hass, grind) == "14.0"
    # Back to step 1: a stored 14.5 keeps its decimal (not shown as 15).
    await _number(hass, grind, 14.5)
    await _options(hass, entry, {"grind_min": 0, "grind_max": 100, "grind_step": 1})
    assert _state(hass, grind) == "14.5"
    # The form shows the current range.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    form = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "grind"})
    suggested = {str(k): k.description["suggested_value"] for k in form["data_schema"].schema}
    assert suggested == {"grind_min": 0.0, "grind_max": 100.0, "grind_step": 1.0}


async def test_recipe_round_trip(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """Save as new takes the grind setting, a differing number shows the
    recipe as modified, save takes the new value, choosing sets it."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": R_ESPRESSO["id"]})
    autostop = entry.runtime_data.autostop
    recipe, grind = _eid(hass, "select", "recipe"), _grind(hass)
    assert _state(hass, grind) == "unknown"
    assert _attrs(hass, recipe)["modified"] is False
    await _number(hass, grind, 14)
    # 1.0.0b6: the old recipe has no grind setting ("not set"): modified.
    assert _attrs(hass, recipe)["modified_fields"] == ["grind"]
    await _call(hass, "save_recipe", {"name": "Mit Mahlgrad"})
    saved = autostop.recipes.find("Mit Mahlgrad")
    assert saved["grind"] == 14.0
    assert _state(hass, recipe) == "Mit Mahlgrad"
    await _number(hass, grind, 15)
    assert _attrs(hass, recipe)["modified_fields"] == ["grind"]
    assert _attrs(hass, recipe)["modified"] is True
    # The websocket list carries it for the dialog.
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/recipes", "entity_id": recipe})
    result = (await ws.receive_json())["result"]
    assert result["current"]["grind"] == 15.0
    assert result["modified_fields"] == ["grind"]
    assert next(r for r in result["recipes"] if r["name"] == "Mit Mahlgrad")["grind"] == 14.0
    assert next(r for r in result["recipes"] if r["name"] == "Morgen-Espresso")["grind"] is None
    # Save: the recipe takes 15.
    await _call(hass, "save_recipe", {})
    assert autostop.recipes.find("Mit Mahlgrad")["grind"] == 15.0
    assert _attrs(hass, recipe)["modified"] is False
    # Elsewhere, then choose it again: the number follows.
    await _select(hass, recipe, "none")
    await _number(hass, grind, 9)
    await _select(hass, recipe, "Mit Mahlgrad")
    assert _state(hass, grind) == "15"
    assert _attrs(hass, recipe)["modified"] is False
    # Restart: recipe and number as they were.
    await _restart(hass, entry)
    assert autostop is not entry.runtime_data.autostop
    assert entry.runtime_data.autostop.recipes.find("Mit Mahlgrad")["grind"] == 15.0
    assert _state(hass, grind) == "15"


async def test_recipe_without_grind_clears_it(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """1.0.0b6 (user decision 2026-11-28): a recipe without a grind setting
    (here one from before 1.0.0b5) means "not set": choosing it clears the
    number (``unknown``, also after a restart); a grind setting set then
    shows it as modified, save takes it over, choosing it again is not
    modified. "—" (no recipe) leaves the number alone; a brew while it is
    not set stores none."""
    await _setup_live(
        hass, hass_storage, entry,
        recipes={"recipes": [R_ESPRESSO, R_ALLONGE], "active": None, "grind": 12.0},
    )
    autostop = entry.runtime_data.autostop
    recipe, grind = _eid(hass, "select", "recipe"), _grind(hass)
    assert _state(hass, grind) == "12"
    assert _attrs(hass, recipe)["modified"] is False  # no recipe chosen
    await _select(hass, recipe, "Allongé El Pital")
    assert _state(hass, grind) == "unknown"
    assert _attrs(hass, grind)["in_range"] is None
    assert _attrs(hass, recipe)["modified"] is False
    assert autostop.brew_grind(700.0) is None  # a brew now stores none
    await _restart(hass, entry)
    autostop = entry.runtime_data.autostop
    assert _state(hass, grind) == "unknown"
    await _number(hass, grind, 20)
    assert _attrs(hass, recipe)["modified"] is True
    assert _attrs(hass, recipe)["modified_fields"] == ["grind"]
    await _call(hass, "save_recipe", {})
    assert autostop.recipes.find("Allongé El Pital")["grind"] == 20.0
    assert _attrs(hass, recipe)["modified"] is False
    # Save as new while not set: no grind stored.
    await _select(hass, recipe, "Morgen-Espresso")
    assert _state(hass, grind) == "unknown"
    await _call(hass, "save_recipe", {"name": "Ohne Mahlgrad"})
    assert "grind" not in autostop.recipes.find("Ohne Mahlgrad")
    # Choosing the saved one again: its value, not modified.
    await _select(hass, recipe, "Allongé El Pital")
    assert _state(hass, grind) == "20"
    assert _attrs(hass, recipe)["modified"] is False
    # The same recipe without a grind setting chosen twice (no new state),
    # and after a value was set: choosing it again ("discard") clears it.
    await _select(hass, recipe, "Morgen-Espresso")
    assert _state(hass, grind) == "unknown"
    await _select(hass, recipe, "Morgen-Espresso")
    assert _state(hass, grind) == "unknown"
    assert _attrs(hass, recipe)["modified"] is False
    await _number(hass, grind, 31)
    assert _attrs(hass, recipe)["modified_fields"] == ["grind"]
    await _select(hass, recipe, "Morgen-Espresso")
    assert _state(hass, grind) == "unknown"
    assert _attrs(hass, recipe)["modified"] is False
    assert _attrs(hass, recipe)["modified_fields"] == []
    # "—" leaves the number alone (also while not set).
    await _select(hass, recipe, "none")
    assert _state(hass, grind) == "unknown"
    await _number(hass, grind, 21)
    await _select(hass, recipe, "none")
    assert _state(hass, grind) == "21"
    await _number(hass, grind, 22)
    assert _state(hass, grind) == "22"


async def test_recipe_value_outside_the_range_is_kept(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """A recipe saved with 60 while the range was 0-100; the range becomes
    0-40: the recipe keeps 60, choosing it sets 60 (marked out of range)."""
    with_grind = {**copy.deepcopy(R_ESPRESSO), "grind": 60}
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [with_grind], "active": None})
    await _options(hass, entry, {"grind_min": 0, "grind_max": 40, "grind_step": 1})
    recipe, grind = _eid(hass, "select", "recipe"), _grind(hass)
    await _select(hass, recipe, "Morgen-Espresso")
    assert _state(hass, grind) == "60"
    assert _attrs(hass, grind)["in_range"] is False
    assert _attrs(hass, recipe)["modified"] is False
    assert entry.runtime_data.autostop.recipes.find("Morgen-Espresso")["grind"] == 60.0


async def test_brew_journal_stores_the_grind_setting(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """Each brew stores the grind setting of its start (only when set),
    also in its bus event; changed during the brew: the start's value."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": R_ESPRESSO["id"]})
    mock_plug(hass)
    coord = entry.runtime_data
    events: list[dict[str, Any]] = []
    hass.bus.async_listen(EVENT_BREW_COMPLETED, lambda e: events.append(dict(e.data)))
    scale = Scale(coord, clock)
    # Not set: nothing stored.
    await _brew(hass, scale)
    assert "grind" not in coord.brews.last
    assert "grind_step" not in coord.brews.last
    assert events[-1]["grind"] is None
    await _number(hass, _grind(hass), 14.0)
    await _brew(hass, scale)
    assert coord.brews.last["grind"] == 14.0
    assert coord.brews.last["grind_step"] == 1.0  # the step at the brew
    assert coord.brews.last["recipe"] == "Morgen-Espresso"
    assert events[-1]["grind"] == 14.0
    assert events[-1]["grind_step"] == 1.0
    assert coord.brews.summaries()[0]["grind"] == 14.0
    # Taken at the start, like the bean.
    autostop = coord.autostop
    assert autostop.brew_grind(500.0) == 14.0
    autostop.recipes.set_grind(16.0)
    assert autostop.brew_grind(500.0) == 14.0
    assert autostop.brew_grind(600.0) == 16.0
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["recipes"]["grind"] == 16.0
    assert diag["recipes"]["grind_config"] == [0.0, 100.0, 1.0]
    assert diag["brews"]["last"][0]["grind"] == 14.0
