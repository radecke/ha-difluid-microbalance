"""Recipes (0.9.0, decision 0055) and stable ids for imported profiles.

Pure helpers first (recipe parsing, names, "modified" detection, the bean
memory's move from profile labels to ids, the library's ids, profile
parameters), then Home Assistant: the start with stores shaped like a real
installation (``fixtures/live_recipes_2026-11-27.json``, read from a live
host, ids replaced), the startup sequence (no state -> the stored recipe),
applying a recipe in order (bean, profile, ratio, parameters), "modified"
and its fields, the services, refusing to delete a bean or profile a recipe
uses (services and options flow), the migration of label-keyed imported
profiles (also after a downgrade wrote labels again), the brew record's
recipe, the websocket list, diagnostics, two scales, and an installation
without beans or recipes (nothing changes).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.difluid_scale.beans import states_with_profile_ids
from custom_components.difluid_scale.profiles import (
    PARAM_ALLONGE_FLOW,
    PARAM_STANDARD_POWER,
    PARAM_TARGET_TIME,
    BUILTINS,
    ProfileError,
    ProfileLibrary,
    builtin,
    params_revision,
    parse_profile,
    profile_id_for,
    with_params,
)
from custom_components.difluid_scale.recipes import (
    ERR_NAME_EMPTY,
    ERR_NAME_RESERVED,
    ERR_NAME_TAKEN,
    ERR_NAME_TOO_LONG,
    modified_fields,
    name_error,
    parse_recipes,
    recipes_using,
)

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "live_recipes_2026-11-27.json").read_text()
)
B_PITAL, B_CAICEDONIA, B_POTROS = (b["id"] for b in FIXTURE["options"]["beans"])

MINE = {
    "label": "Mein Profil",
    "type": "pro",
    "phases": [
        {"name": "Vor", "phase": "preinfusion", "duration": 6, "pump": 50},
        {"name": "brew", "phase": "brew", "duration": 60, "pump": 100},
    ],
}
MINE_ID = profile_id_for("Mein Profil")

R_ESPRESSO = {
    "id": "01KRECIPE00000000000000001",
    "name": "Morgen-Espresso",
    "bean": B_CAICEDONIA,
    "profile": "target_time",
    "ratio": 2.8,
    # Stored by 1.0.0b1 with the old throttle floor: ignored since 1.0.0b2.
    "params": {"target_shot_time": 30.0, "throttle_floor": 40.0},
}
# As parsed (1.0.0b2): the floor value is gone.
R_ESPRESSO_PARSED = {**R_ESPRESSO, "params": {"target_shot_time": 30.0}}
R_ALLONGE = {
    "id": "01KRECIPE00000000000000002",
    "name": "Allongé El Pital",
    "bean": B_PITAL,
    "profile": "allonge",
    "ratio": 4.8,
    "params": {"allonge_flow": 3.8},
}


# ------------------------------------------------------------------ pure


def test_parse_recipes_skips_invalid_and_duplicates() -> None:
    data = {
        "recipes": [
            R_ESPRESSO,
            {**R_ESPRESSO, "id": "dup-name", "name": "morgen-espresso"},
            {**R_ALLONGE, "params": {"allonge_flow": 3.8, "unknown": 1, "throttle_floor": "x"}},
            {"id": "x", "name": "", "profile": "standard", "ratio": 2},
            {"id": "y", "name": "No profile", "ratio": 2},
            {"id": "z", "name": "Bad ratio", "profile": "standard", "ratio": True},
            "garbage",
        ],
        "active": R_ALLONGE["id"],
    }
    recipes, active = parse_recipes(data)
    assert [r["name"] for r in recipes] == ["Morgen-Espresso", "Allongé El Pital"]
    assert recipes[1]["params"] == {"allonge_flow": 3.8}
    assert active == R_ALLONGE["id"]
    assert recipes[0]["params"] == {"target_shot_time": 30.0}  # floor ignored
    assert parse_recipes({"recipes": [R_ESPRESSO], "active": "gone"}) == (
        [R_ESPRESSO_PARSED], None
    )
    assert parse_recipes(None) == ([], None)


def test_recipe_names() -> None:
    recipes = [R_ESPRESSO]
    assert name_error(recipes, "") == ERR_NAME_EMPTY
    assert name_error(recipes, "   ") == ERR_NAME_EMPTY
    assert name_error(recipes, "x" * 61) == ERR_NAME_TOO_LONG
    for reserved in ("none", "None", "—", "unknown", "unavailable", "Keine"):
        assert name_error(recipes, reserved) == ERR_NAME_RESERVED, reserved
    assert name_error(recipes, "MORGEN-espresso") == ERR_NAME_TAKEN
    # Its own name (rename to another spelling) is fine.
    assert name_error(recipes, "MORGEN-espresso", R_ESPRESSO["id"]) is None
    assert name_error(recipes, "Abend") is None


def test_modified_fields() -> None:
    values = {"target_shot_time": 30.0, "standard_pump_power": 100.0}
    current = {"bean": B_CAICEDONIA, "profile": "target_time", "ratio": 2.8, "values": values}
    assert modified_fields(R_ESPRESSO_PARSED, current) == []
    # Rounding as stored: 2.8000001 is 2.8.
    assert modified_fields(R_ESPRESSO_PARSED, {**current, "ratio": 2.8000001}) == []
    changed = {
        "bean": B_PITAL, "profile": "standard", "ratio": 2.6,
        "values": {**values, "target_shot_time": 27.0},
    }
    assert modified_fields(R_ESPRESSO_PARSED, changed) == [
        "bean", "profile", "ratio", "target_shot_time",
    ]
    # A parameter the recipe does not store never counts.
    assert modified_fields(
        R_ESPRESSO_PARSED, {**current, "values": {**values, "standard_pump_power": 80.0}}
    ) == []
    # A recipe without a bean leaves the bean alone: no bean field ever.
    assert modified_fields({**R_ESPRESSO_PARSED, "bean": None}, {**current, "bean": None}) == []
    assert modified_fields({**R_ESPRESSO_PARSED, "bean": None}, current) == []
    assert modified_fields({**R_ESPRESSO_PARSED, "bean": None}, {**current, "bean": B_PITAL}) == []
    assert recipes_using([R_ESPRESSO, R_ALLONGE], "bean", B_PITAL) == ["Allongé El Pital"]
    assert recipes_using([R_ESPRESSO, R_ALLONGE], "profile", "TARGET_TIME") == ["Morgen-Espresso"]


def test_bean_memory_moves_to_profile_ids_idempotent() -> None:
    library = ProfileLibrary()
    library.load({"active": "standard", "user": [MINE]})
    assert library.ids_added  # stored before 0.9.0
    states = {
        B_PITAL: {"ratios": {"standard": 2.7, "Mein Profil": 3.1}, "profile": "Mein Profil", "base": 2.7},
        B_POTROS: {"ratios": {"Gone": 2.0, "allonge": 4.5}, "profile": "allonge"},
    }
    new = states_with_profile_ids(states, library.ref)
    assert new[B_PITAL] == {"ratios": {"standard": 2.7, MINE_ID: 3.1}, "profile": MINE_ID, "base": 2.7}
    # A deleted profile's ratio stays under its old key; built-ins unchanged.
    assert new[B_POTROS] == states[B_POTROS]
    assert states_with_profile_ids(new, library.ref) is None  # idempotent
    # An older version wrote the label again after a downgrade: it wins.
    again = copy.deepcopy(new)
    again[B_PITAL]["ratios"]["Mein Profil"] = 3.3
    again[B_PITAL]["profile"] = "Mein Profil"
    fixed = states_with_profile_ids(again, library.ref)
    assert fixed[B_PITAL]["ratios"] == {"standard": 2.7, MINE_ID: 3.3}
    assert fixed[B_PITAL]["profile"] == MINE_ID


def test_library_ids() -> None:
    library = ProfileLibrary()
    library.load({"active": "Mein Profil", "user": [MINE]})
    mine = library.get("Mein Profil")
    assert mine.id == MINE_ID and library.get(MINE_ID) is mine
    assert library.get(MINE_ID.upper()) is mine  # case-insensitive like labels
    assert library.active is mine
    # Built-ins: the id is the key; their parameters.
    assert [(p.id, p.x_params) for p in BUILTINS if p.x_params] == [
        ("standard", (PARAM_STANDARD_POWER,)),
        ("allonge", (PARAM_ALLONGE_FLOW,)),
        ("target_time", (PARAM_TARGET_TIME,)),  # 1.0.0b2: no floor
    ]
    assert builtin("lever").x_params == ()  # the lever profile stays as it is
    # The store carries the id (inside the definition, for older versions).
    stored = library.to_store()
    assert stored["user"][0]["x_id"] == MINE_ID
    assert stored["active"] == "Mein Profil"
    again = ProfileLibrary()
    again.load(stored)
    assert not again.ids_added and again.get("Mein Profil").id == MINE_ID
    # The definition itself never carries it (export, revision).
    assert "x_id" not in again.get(MINE_ID).to_json()
    assert again.get(MINE_ID).revision == mine.revision
    # Imported over: same id. 1.0.0: an imported ``x_params`` counts for
    # own profiles (validated); the pre-1.0 form (global keys) is refused
    # on import and dropped from a stored profile on load.
    with pytest.raises(ProfileError) as err:
        parse_profile({**MINE, "x_params": ["allonge_flow"]})
    assert err.value.path == "x_params[0]"
    newer = parse_profile({
        **MINE, "description": "v2",
        "x_params": [{"key": "p_vor_power", "phase": 0, "field": "power"}],
    })
    assert again.add(newer, overwrite=True) is True
    assert again.get("Mein Profil").id == MINE_ID
    assert again.get("Mein Profil").x_params == ("p_vor_power",)
    old = ProfileLibrary()
    old.load({"user": [{**MINE, "x_id": MINE_ID, "x_params": ["allonge_flow"]}]})
    assert old.params_dropped and old.get(MINE_ID).x_params == ()
    assert "x_params" not in old.get(MINE_ID).to_json()
    # A stored id that clashes (damaged store) gets a new one; a new label
    # whose derived id is taken is numbered.
    assert profile_id_for("Mein Profil", {MINE_ID}) == f"{MINE_ID}-2"
    other = ProfileLibrary()
    other.load({"user": [{**MINE, "x_id": "abc"}, {**MINE, "label": "Zwei", "x_id": "abc"}]})
    assert [p.id for p in other.user][0] == "abc" and other.user[1].id != "abc"
    # Removing by id.
    assert again.remove(MINE_ID).label == "Mein Profil" and again.user == []


def test_profile_parameters_shape_the_run() -> None:
    values = {
        PARAM_STANDARD_POWER: 80.0, PARAM_ALLONGE_FLOW: 3.6,
        PARAM_TARGET_TIME: 28.0,
    }
    std = with_params(builtin("standard"), values)
    assert [p.power for p in std.phases] == [80.0]
    assert with_params(builtin("standard"), {**values, PARAM_STANDARD_POWER: 100.0}) == builtin("standard")
    allonge = with_params(builtin("allonge"), values)
    assert [p.flow for p in allonge.phases] == [None, 3.6]
    assert [p.power for p in allonge.phases] == [100, None]
    # Other profiles are not touched by parameters they do not declare.
    assert with_params(builtin("blooming"), values) == builtin("blooming")
    assert with_params(builtin("blooming"), values).phases[2].flow == 2.2
    # The revision follows the profile's own parameters only.
    rev = params_revision(builtin("allonge"), values)
    assert rev != params_revision(builtin("allonge"), {**values, PARAM_ALLONGE_FLOW: 4.0})
    assert rev == params_revision(builtin("allonge"), {**values, PARAM_TARGET_TIME: 55.0})
    assert params_revision(builtin("lever"), values) == builtin("lever").revision


# ------------------------------------------------------------ Home Assistant

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from conftest import ADDR  # noqa: E402
from test_integration import OPTIONS, PLUG, PLUG_ATTRS, _setup, _state  # noqa: E402

from custom_components.difluid_scale.const import (  # noqa: E402
    BEANS_STORAGE_KEY,
    DOMAIN,
    RECIPES_STORAGE_KEY,
    STOP_STORAGE_KEY,
    STOP_STORAGE_MINOR_VERSION,
)
from custom_components.difluid_scale.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)


def _eid(hass: HomeAssistant, domain: str, key: str, address: str = ADDR) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{address}_{key}")
    assert entity_id is not None, key
    return entity_id


def _store(hass_storage: dict[str, Any], key: str, data: Any, minor: int = 1) -> None:
    hass_storage[key] = {"version": 1, "minor_version": minor, "key": key, "data": data}


def _live_storage(
    hass_storage: dict[str, Any],
    entry,
    *,
    recipes: dict[str, Any] | None = None,
    profiles: dict[str, Any] | None = None,
    bean_states: dict[str, Any] | None = None,
) -> None:
    """The stores as the live installation has them (0.8.0b3), plus
    recipes."""
    throttle = {
        "settings": dict(FIXTURE["throttle_settings"]),
        "profiles": profiles or dict(FIXTURE["throttle_profiles"]),
    }
    _store(
        hass_storage, STOP_STORAGE_KEY.format(entry.entry_id),
        {"settings": dict(FIXTURE["stop_settings"]), "throttle": throttle},
        STOP_STORAGE_MINOR_VERSION,
    )
    _store(
        hass_storage, BEANS_STORAGE_KEY.format(entry.entry_id),
        {"beans": bean_states or copy.deepcopy(FIXTURE["beans_store"]["data"]["beans"])},
    )
    if recipes is not None:
        _store(hass_storage, RECIPES_STORAGE_KEY.format(entry.entry_id), recipes)


async def _setup_live(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, **kw: Any
) -> None:
    _live_storage(hass_storage, entry, **kw)
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    options = dict(FIXTURE["options"], stop_switch=PLUG)
    hass.config_entries.async_update_entry(entry, options=options, minor_version=5)
    await _setup(hass, entry)


async def _select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True
    )
    await hass.async_block_till_done()


async def _number(hass: HomeAssistant, entity_id: str, value: float) -> None:
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


async def _call(hass: HomeAssistant, service: str, data: dict[str, Any]) -> Any:
    response = await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=True
    )
    await hass.async_block_till_done()
    return response


async def _flush(hass: HomeAssistant, entry) -> None:
    await entry.runtime_data.autostop.async_flush()
    await hass.async_block_till_done()


async def _restart(hass: HomeAssistant, entry) -> None:
    await _flush(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _brew(hass: HomeAssistant, scale: Any) -> None:
    """Dose weighed, a shot (no auto-stop cut: the target is above it)."""
    scale.weigh_dose(16.0)
    scale.shot()
    await hass.async_block_till_done()


def _attrs(hass: HomeAssistant, entity_id: str) -> dict[str, Any]:
    return dict(hass.states.get(entity_id).attributes)


async def test_startup_sequence_with_live_stores(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """Before the setup the recipe select has no state; afterwards the
    stored recipe, not modified (the live values equal it), and the global
    numbers and bean memory are as they were."""
    recipes = {"recipes": [R_ESPRESSO, R_ALLONGE], "active": R_ESPRESSO["id"]}
    assert hass.states.get("select.microbalance_recipe") is None
    await _setup_live(hass, hass_storage, entry, recipes=recipes)
    recipe = _eid(hass, "select", "recipe")
    state = hass.states.get(recipe)
    assert state.state == "Morgen-Espresso"
    assert state.attributes["options"] == ["none", "Morgen-Espresso", "Allongé El Pital"]
    assert state.attributes["modified"] is False
    assert state.attributes["modified_fields"] == []
    assert state.attributes["recipe_id"] == R_ESPRESSO["id"]
    assert _state(hass, _eid(hass, "select", "bean")) == "Pacandé Caicedonia"
    assert _state(hass, _eid(hass, "select", "pump_profile")) == "target_time"
    assert _state(hass, _eid(hass, "number", "target_ratio")) == "2.8"
    # Nothing was written by the start (no recipe applied, no bean memory).
    autostop = entry.runtime_data.autostop
    assert autostop.bean_states == FIXTURE["beans_store"]["data"]["beans"]
    # The new number: Allongé's flow target at the definition's value.
    assert _state(hass, _eid(hass, "number", "allonge_flow")) == "4.5"
    # Restart: the chosen recipe stays (its own store).
    await _restart(hass, entry)
    assert _state(hass, recipe) == "Morgen-Espresso"


async def test_choosing_a_recipe_applies_in_order(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(
        hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO, R_ALLONGE], "active": None}
    )
    recipe = _eid(hass, "select", "recipe")
    assert _state(hass, recipe) == "none"
    autostop = entry.runtime_data.autostop
    throttle = autostop.throttle
    order: list[str] = []
    for obj, name, tag in (
        (autostop, "select_bean", "bean"),
        (throttle, "select_profile", "profile"),
        (autostop, "apply_recipe_ratio", "ratio"),
        (throttle, "set_param", "param"),
    ):
        orig = getattr(obj, name)

        def _wrap(*args, _orig=orig, _tag=tag, **kwargs):
            order.append(_tag)
            return _orig(*args, **kwargs)

        setattr(obj, name, _wrap)
    memory = copy.deepcopy(autostop.bean_states)
    await _select(hass, recipe, "Allongé El Pital")
    # Bean (it selects its own profile), then the recipe's profile, then
    # ratio and parameters.
    assert order == ["bean", "profile", "profile", "ratio", "param"]
    assert _state(hass, _eid(hass, "select", "bean")) == "Pacandé El Pital"
    assert _state(hass, _eid(hass, "select", "pump_profile")) == "allonge"
    assert _state(hass, _eid(hass, "number", "target_ratio")) == "4.8"
    assert _state(hass, _eid(hass, "number", "allonge_flow")) == "3.8"
    assert _attrs(hass, recipe)["modified"] is False
    # The recipe lies on top: the bean memory keeps its profile and ratios.
    assert autostop.bean_states[B_PITAL] == memory[B_PITAL]
    # The bean's own target shot time does not override a recipe's.
    assert throttle.effective_target_time() == throttle.target_time
    # Allongé runs (and is previewed) at the recipe's flow.
    assert [p.flow for p in throttle.profiles.effective(throttle.profiles.active).phases] == [None, 3.8]


async def test_modified_save_discard_rename_delete(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": R_ESPRESSO["id"]})
    recipe = _eid(hass, "select", "recipe")
    target_time = _eid(hass, "number", "target_shot_time")
    await _number(hass, target_time, 32)
    await _number(hass, _eid(hass, "number", "target_ratio"), 2.6)
    attrs = _attrs(hass, recipe)
    assert attrs["modified"] is True
    assert attrs["modified_fields"] == ["ratio", "target_shot_time"]
    # A parameter of another profile does not count.
    await _number(hass, _eid(hass, "number", "standard_pump_power"), 80)
    assert _attrs(hass, recipe)["modified_fields"] == ["ratio", "target_shot_time"]
    # Never saved by itself.
    recipes = entry.runtime_data.autostop.recipes
    assert recipes.active["params"]["target_shot_time"] == 30.0
    # Discard: choosing it again applies it again.
    await _select(hass, recipe, "Morgen-Espresso")
    assert _state(hass, target_time) == "30.0"
    assert _attrs(hass, recipe)["modified"] is False
    # Save (overwrite the chosen one).
    await _number(hass, target_time, 27)
    resp = await _call(hass, "save_recipe", {})
    assert resp == {"recipe_id": R_ESPRESSO["id"], "name": "Morgen-Espresso", "created": False}
    assert recipes.active["params"] == {"target_shot_time": 27.0}
    assert _attrs(hass, recipe)["modified"] is False
    # Save as new: chosen afterwards; only the profile's parameters.
    await _select(hass, _eid(hass, "select", "pump_profile"), "standard")
    resp = await _call(hass, "save_recipe", {"name": "Standard Caicedonia"})
    assert resp["created"] is True
    assert _state(hass, recipe) == "Standard Caicedonia"
    new = recipes.find("Standard Caicedonia")
    assert new["profile"] == "standard" and new["bean"] == B_CAICEDONIA
    assert new["params"] == {"standard_pump_power": 80.0}
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "save_recipe", {"name": "morgen-ESPRESSO"})
    assert err.value.translation_key == "recipe_name_taken"
    # An empty name counts as none given (F9): the chosen one is saved.
    resp = await _call(hass, "save_recipe", {"name": "  "})
    assert resp["created"] is False and resp["name"] == "Standard Caicedonia"
    # Rename.
    await _call(hass, "rename_recipe", {"recipe": "Standard Caicedonia", "name": "Standard"})
    assert _state(hass, recipe) == "Standard"
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "rename_recipe", {"recipe": "Nope", "name": "X"})
    assert err.value.translation_key == "recipe_unknown"
    # Delete the chosen one: none chosen, settings stay.
    ratio_before = _state(hass, _eid(hass, "number", "target_ratio"))
    await _call(hass, "delete_recipe", {"recipe": "Standard"})
    assert _state(hass, recipe) == "none"
    assert _state(hass, _eid(hass, "number", "target_ratio")) == ratio_before
    # Without a chosen recipe "save" needs a name.
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "save_recipe", {})
    assert err.value.translation_key == "recipe_none_chosen"
    # Store round trip.
    await _flush(hass, entry)
    stored = hass_storage[RECIPES_STORAGE_KEY.format(entry.entry_id)]["data"]
    assert stored["active"] is None
    assert [r["name"] for r in stored["recipes"]] == ["Morgen-Espresso"]
    await _restart(hass, entry)
    assert entry.runtime_data.autostop.recipes.recipes == stored["recipes"]
    assert _attrs(hass, recipe)["options"] == ["none", "Morgen-Espresso"]
    # "none" chosen by hand: no recipe, nothing applied.
    await _select(hass, recipe, "Morgen-Espresso")
    await _select(hass, recipe, "none")
    assert _state(hass, recipe) == "none"
    assert _state(hass, target_time) == "27.0"


async def test_deleting_a_used_bean_or_profile_is_refused(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    mine = {**MINE, "x_id": MINE_ID}
    recipes = {
        "recipes": [R_ESPRESSO, {**R_ALLONGE, "name": "Mein Rezept", "profile": MINE_ID, "params": {}}],
        "active": None,
    }
    await _setup_live(
        hass, hass_storage, entry, recipes=recipes,
        profiles={"active": "target_time", "user": [mine]},
    )
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "delete_bean", {"name": "Pacandé Caicedonia"})
    assert err.value.translation_key == "bean_in_recipe"
    assert err.value.translation_placeholders == {
        "bean": "Pacandé Caicedonia", "recipes": "Morgen-Espresso",
    }
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "delete_profile", {"label": "Mein Profil"})
    assert err.value.translation_key == "profile_in_recipe"
    assert err.value.translation_placeholders["recipes"] == "Mein Rezept"
    autostop = entry.runtime_data.autostop
    assert len(autostop.beans) == 3
    assert autostop.throttle.profiles.library.get(MINE_ID) is not None
    # Options flow: the form names the recipes, nothing is deleted.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"next_step_id": "delete_bean"}
    )
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"id": B_PITAL}
    )
    assert flow["type"] == "form" and flow["errors"] == {"id": "bean_in_recipe"}
    assert flow["description_placeholders"]["recipes"] == "Mein Rezept"
    assert len(entry.options["beans"]) == 3
    # A bean no recipe uses goes.
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"id": B_POTROS})
    assert flow["type"] == "create_entry"
    assert [b["name"] for b in entry.options["beans"]] == ["Pacandé El Pital", "Pacandé Caicedonia"]
    # Once the recipes are gone, the bean and the profile can go.
    await _call(hass, "delete_recipe", {"recipe": "Morgen-Espresso"})
    await _call(hass, "delete_recipe", {"recipe": "Mein Rezept"})
    await _call(hass, "delete_bean", {"name": "Pacandé Caicedonia"})
    await _call(hass, "delete_profile", {"label": "Mein Profil"})


async def test_label_keyed_profiles_migrate_to_ids(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """A 0.8.0 installation with an imported profile: its label in the
    bean memory becomes its id, the id is stored with the profile and is the
    same on every start; selecting the bean still selects it with its
    ratio; import_profile over it keeps the id."""
    states = copy.deepcopy(FIXTURE["beans_store"]["data"]["beans"])
    states[B_PITAL]["profile"] = "Mein Profil"
    states[B_PITAL]["ratios"]["Mein Profil"] = 3.1
    await _setup_live(
        hass, hass_storage, entry,
        profiles={"active": "Mein Profil", "user": [MINE]}, bean_states=states,
    )
    autostop = entry.runtime_data.autostop
    assert autostop.bean_states[B_PITAL]["profile"] == MINE_ID
    assert autostop.bean_states[B_PITAL]["ratios"][MINE_ID] == 3.1
    assert "Mein Profil" not in autostop.bean_states[B_PITAL]["ratios"]
    # The select still shows labels.
    profile = _eid(hass, "select", "pump_profile")
    assert _state(hass, profile) == "Mein Profil"
    await _flush(hass, entry)
    stop = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]
    assert stop["throttle"]["profiles"]["user"][0]["x_id"] == MINE_ID
    beans = hass_storage[BEANS_STORAGE_KEY.format(entry.entry_id)]["data"]["beans"]
    assert beans[B_PITAL]["profile"] == MINE_ID
    # The bean selects its profile and its ratio for it.
    await _select(hass, _eid(hass, "select", "bean"), "Pacandé Caicedonia")
    ratio_before = _state(hass, _eid(hass, "number", "target_ratio"))
    await _select(hass, _eid(hass, "select", "bean"), "Pacandé El Pital")
    assert _state(hass, profile) == "Mein Profil"
    # 1.0.0b4: "Mein Profil" has no stop exit, it is stopped by hand: the
    # bean's remembered ratio for it (3.1, kept under its id) does not apply.
    assert _state(hass, _eid(hass, "number", "target_ratio")) == ratio_before
    # Imported over (same label): same id, the references hold.
    await _call(hass, "import_profile", {"profile": {**MINE, "description": "v2"}, "overwrite": True})
    assert autostop.throttle.profiles.library.get("Mein Profil").id == MINE_ID
    # A downgrade wrote the label again: migrated at the next start.
    await _flush(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    beans = hass_storage[BEANS_STORAGE_KEY.format(entry.entry_id)]["data"]["beans"]
    beans[B_PITAL]["ratios"]["Mein Profil"] = 3.3
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    autostop = entry.runtime_data.autostop
    assert autostop.bean_states[B_PITAL]["ratios"][MINE_ID] == 3.3
    assert autostop.throttle.profiles.library.get("Mein Profil").id == MINE_ID
    # A recipe names it by id.
    await _call(hass, "save_recipe", {"name": "Mit eigenem Profil"})
    assert autostop.recipes.find("Mit eigenem Profil")["profile"] == MINE_ID


async def test_brew_record_carries_the_recipe(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """The recipe chosen at the brew's start (name; modified marked) is
    stored with the brew, taken with the bean."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": R_ESPRESSO["id"]})
    autostop = entry.runtime_data.autostop
    assert autostop.brew_recipe(100.0) == {"name": "Morgen-Espresso", "modified": False}
    # Changed after the brew started: the brew keeps what it started with.
    await _number(hass, _eid(hass, "number", "target_ratio"), 2.5)
    assert autostop.brew_recipe(100.0) == {"name": "Morgen-Espresso", "modified": False}
    assert autostop.brew_recipe(200.0) == {"name": "Morgen-Espresso", "modified": True}
    await _select(hass, _eid(hass, "select", "recipe"), "none")
    assert autostop.brew_recipe(300.0) is None


async def test_full_brew_stores_recipe(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    from test_integration import Scale, mock_plug

    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": R_ESPRESSO["id"]})
    mock_plug(hass)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    await _brew(hass, scale)
    brew = coord.brews.last
    assert brew["recipe"] == "Morgen-Espresso"
    assert "recipe_modified" not in brew
    assert brew["bean"] == "Pacandé Caicedonia"
    await _select(hass, _eid(hass, "select", "recipe"), "none")
    await _brew(hass, scale)
    assert coord.brews.last["recipe"] is None


async def test_websocket_list_and_diagnostics(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock,
    hass_ws_client,
) -> None:
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO, R_ALLONGE], "active": R_ESPRESSO["id"]})
    await _number(hass, _eid(hass, "number", "target_shot_time"), 33)
    # 1.0.0b2: the pump minimum is no recipe parameter: no modification.
    await _number(hass, _eid(hass, "number", "throttle_floor"), 45)
    ws = await hass_ws_client(hass)
    await ws.send_json({
        "id": 1, "type": f"{DOMAIN}/recipes",
        "entity_id": _eid(hass, "select", "recipe"), "language": "de",
    })
    msg = await ws.receive_json()
    assert msg["success"], msg
    result = msg["result"]
    assert result["entry_id"] == entry.entry_id
    assert result["active"] == R_ESPRESSO["id"]
    assert result["modified_fields"] == ["target_shot_time"]
    assert [r["name"] for r in result["recipes"]] == ["Morgen-Espresso", "Allongé El Pital"]
    assert result["recipes"][0]["bean_name"] == "Pacandé Caicedonia"
    assert result["recipes"][0]["profile_name"] == "Zielzeit"
    assert result["current"] == {
        "bean": B_CAICEDONIA, "bean_name": "Pacandé Caicedonia",
        "profile": "target_time", "profile_label": "target_time", "profile_name": "Zielzeit",
        "ratio": 2.8, "params": {"target_shot_time": 33.0}, "grind": None,
        "dose": None,
    }
    assert result["grind_config"] == {"min": 0.0, "max": 100.0, "step": 1.0}
    assert result["dose_config"] == {"min": 12.0, "max": 25.0, "step": 0.5}
    assert "throttle_floor" not in result["param_entities"]
    assert result["param_entities"]["target_shot_time"] == _eid(hass, "number", "target_shot_time")
    assert result["param_entities"]["allonge_flow"] == _eid(hass, "number", "allonge_flow")
    # The profile preview's definition names the parameters.
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/profile", "entity_id": _eid(hass, "select", "pump_profile")})
    msg = await ws.receive_json()
    assert msg["result"]["params"] == ["target_shot_time"]
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["recipes"]["active"] == R_ESPRESSO["id"]
    assert diag["recipes"]["modified_fields"] == ["target_shot_time"]
    assert [r["name"] for r in diag["recipes"]["recipes"]] == ["Morgen-Espresso", "Allongé El Pital"]


async def test_two_scales_have_their_own_recipes(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    other_addr = "11:22:33:44:55:66"
    other = MockConfigEntry(
        domain=DOMAIN, data={"address": other_addr}, title="Microbalance 2", unique_id=other_addr,
    )
    other.add_to_hass(hass)
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": None})
    await hass.async_block_till_done()
    assert other.runtime_data is not None
    # Ambiguous without the scale.
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "save_recipe", {"name": "B"})
    assert err.value.translation_key == "bean_entry_ambiguous"
    await _call(hass, "save_recipe", {"name": "Nur B", "config_entry_id": other.entry_id})
    mine = _eid(hass, "select", "recipe")
    theirs = _eid(hass, "select", "recipe", other_addr)
    assert _attrs(hass, mine)["options"] == ["none", "Morgen-Espresso"]
    assert _attrs(hass, theirs)["options"] == ["none", "Nur B"]
    assert _state(hass, theirs) == "Nur B"
    # The other scale has no beans: its recipe has none, and is not modified.
    assert other.runtime_data.autostop.recipes.find("Nur B")["bean"] is None
    assert _attrs(hass, theirs)["modified"] is False


async def test_without_recipes_nothing_changes(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """A scale set up without beans or recipes: the recipe select offers
    only "none", nothing is modified, brews carry no recipe."""
    from test_integration import Scale

    hass.config_entries.async_update_entry(entry, options=dict(OPTIONS))
    await _setup(hass, entry)
    recipe = _eid(hass, "select", "recipe")
    assert _state(hass, recipe) == "none"
    assert _attrs(hass, recipe)["options"] == ["none"]
    assert _attrs(hass, recipe)["modified"] is False
    coord = entry.runtime_data
    assert coord.autostop.throttle.effective_target_time() == coord.autostop.throttle.target_time
    scale = Scale(coord, clock)
    await _brew(hass, scale)
    assert coord.brews.last["recipe"] is None
    with pytest.raises(ServiceValidationError):
        await _select(hass, recipe, "Nope")


# ------------------------------------------------------- fix round 1


async def test_options_save_keeps_the_recipe_ratio(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """F1: a recipe whose ratio differs from what the bean has for that
    profile; an options save, adding and deleting another bean keep it."""
    # Tres Potros remembers target_time (its ratio 2.7) and has 2.8 for
    # standard: the recipe's profile differs from the bean's own.
    recipe = {**R_ESPRESSO, "bean": B_POTROS, "profile": "standard", "ratio": 2.5, "params": {}}
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [recipe], "active": None})
    rsel = _eid(hass, "select", "recipe")
    ratio = _eid(hass, "number", "target_ratio")
    await _select(hass, rsel, "Morgen-Espresso")
    assert _state(hass, ratio) == "2.5"
    # An options save that does not touch the beans (detection step).
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"next_step_id": "detection"}
    )
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {k: v for k, v in entry.options.items() if k in flow["data_schema"].schema}
    )
    await hass.async_block_till_done()
    assert _state(hass, ratio) == "2.5"
    await _call(hass, "add_bean", {"name": "Neu", "ratio": 2.0, "activate": False})
    assert _state(hass, ratio) == "2.5"
    await _call(hass, "delete_bean", {"name": "Neu"})
    assert _state(hass, ratio) == "2.5"
    assert _attrs(hass, rsel)["modified_fields"] == []


async def test_save_takes_the_effective_target_time(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock,
    hass_ws_client,
) -> None:
    """F2/F7: a bean with its own target shot time; "save as new" stores
    the target the next shot gets (the bean's), lists it, and saving does
    not change it. A chosen recipe without a target shot time keeps the
    bean's; one with it uses the global value."""
    options = copy.deepcopy(FIXTURE["options"])
    options["beans"][1]["shot_time"] = 27.0  # Caicedonia, the active bean
    _live_storage(hass_storage, entry, recipes={"recipes": [R_ALLONGE], "active": None})
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    hass.config_entries.async_update_entry(
        entry, options=dict(options, stop_switch=PLUG), minor_version=5
    )
    await _setup(hass, entry)
    throttle = entry.runtime_data.autostop.throttle
    assert throttle.target_time == 30.0 and throttle.effective_target_time() == 27.0
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/recipes", "entity_id": _eid(hass, "select", "recipe")})
    msg = await ws.receive_json()
    assert msg["result"]["current"]["params"]["target_shot_time"] == 27.0
    await _call(hass, "save_recipe", {"name": "Mit Bohnenzeit"})
    recipes = entry.runtime_data.autostop.recipes
    assert recipes.find("Mit Bohnenzeit")["params"]["target_shot_time"] == 27.0
    assert throttle.effective_target_time() == 27.0  # unchanged by saving
    assert _attrs(hass, _eid(hass, "select", "recipe"))["modified_fields"] == []
    # F7: a chosen recipe without a target shot time: the bean's own again.
    await _number(hass, _eid(hass, "number", "target_shot_time"), 33)
    await _select(hass, _eid(hass, "select", "recipe"), "Allongé El Pital")
    await _select(hass, _eid(hass, "select", "bean"), "Pacandé Caicedonia")
    assert throttle.effective_target_time() == 27.0
    # One with it: the global value it set.
    await _select(hass, _eid(hass, "select", "recipe"), "Mit Bohnenzeit")
    await _number(hass, _eid(hass, "number", "target_shot_time"), 31)
    assert throttle.effective_target_time() == 31.0


async def test_restart_during_brew_applies_the_recipe_ratio(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """F3: stopped while a recipe's ratio waited for the brew's end: on the
    next start the recipe's ratio applies, not the bean's."""
    recipe = {**R_ESPRESSO, "ratio": 2.5}
    _live_storage(hass_storage, entry, recipes={"recipes": [recipe], "active": recipe["id"]})
    stop = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]
    stop["settings"] = {**stop["settings"], "target_ratio": 2.8, "ratio_deferred": True}
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    hass.config_entries.async_update_entry(
        entry, options=dict(FIXTURE["options"], stop_switch=PLUG), minor_version=5
    )
    await _setup(hass, entry)
    assert _state(hass, _eid(hass, "number", "target_ratio")) == "2.5"
    assert _attrs(hass, _eid(hass, "select", "recipe"))["modified_fields"] == []


async def test_recipe_without_bean_is_not_modified_by_the_bean(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """F10: a recipe saved without a bean, then a bean active: not
    modified; choosing it keeps the bean."""
    recipe = {**R_ESPRESSO, "bean": None}
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [recipe], "active": None})
    await _select(hass, _eid(hass, "select", "bean"), "Pacandé El Pital")
    await _select(hass, _eid(hass, "select", "recipe"), "Morgen-Espresso")
    assert _state(hass, _eid(hass, "select", "bean")) == "Pacandé El Pital"
    assert _attrs(hass, _eid(hass, "select", "recipe"))["modified_fields"] == []


async def test_failed_apply_keeps_the_choice(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """F8: an error while applying leaves the chosen recipe as it was."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO, R_ALLONGE], "active": None})
    recipes = entry.runtime_data.autostop.recipes

    def _boom(*_a, **_k):
        raise RuntimeError("boom")

    recipes.autostop.apply_recipe_ratio = _boom
    with pytest.raises(RuntimeError):
        recipes.select("Allongé El Pital")
    assert recipes.active_id is None and recipes.applying is False


async def test_save_recipe_empty_name_overwrites_the_chosen(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """N1: ``name: ""`` (e.g. an empty template) counts as not given: the
    chosen recipe is saved, no new one; without a chosen one an error."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [R_ESPRESSO], "active": R_ESPRESSO["id"]})
    await _number(hass, _eid(hass, "number", "target_ratio"), 2.6)
    resp = await _call(hass, "save_recipe", {"name": ""})
    assert resp == {"recipe_id": R_ESPRESSO["id"], "name": "Morgen-Espresso", "created": False}
    recipes = entry.runtime_data.autostop.recipes
    assert len(recipes.recipes) == 1 and recipes.active["ratio"] == 2.6
    await _select(hass, _eid(hass, "select", "recipe"), "none")
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "save_recipe", {"name": ""})
    assert err.value.translation_key == "recipe_none_chosen"


@pytest.mark.parametrize(
    ("waiting", "expected"),
    [
        (2.5, "2.5"),  # the recipe's ratio was waiting
        (2.7, "2.7"),  # a bean picked by hand during the brew: its ratio
        (None, "2.5"),  # stored without the value (older): the recipe's
        (7.5, "2.5"),  # out of the target ratio number's range: fallback
        (-1, "2.5"),
        (True, "2.5"),  # not a number
    ],
)
async def test_restart_restores_the_waiting_ratio(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock,
    waiting: Any, expected: str,
) -> None:
    """N2: the ratio that waited for the brew's end is restored exactly,
    whoever set it."""
    recipe = {**R_ESPRESSO, "ratio": 2.5}
    _live_storage(hass_storage, entry, recipes={"recipes": [recipe], "active": recipe["id"]})
    stop = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]
    stop["settings"] = {**stop["settings"], "target_ratio": 2.8, "ratio_deferred": True}
    if waiting is not None:
        stop["settings"]["ratio_deferred_value"] = waiting
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    hass.config_entries.async_update_entry(
        entry, options=dict(FIXTURE["options"], stop_switch=PLUG), minor_version=5
    )
    await _setup(hass, entry)
    assert _state(hass, _eid(hass, "number", "target_ratio")) == expected
    autostop = entry.runtime_data.autostop
    # What is stored while a ratio waits: the value itself.
    autostop._deferred_ratio = 2.7  # noqa: SLF001
    assert autostop.settings()["ratio_deferred_value"] == 2.7
    autostop._deferred_ratio = None  # noqa: SLF001
    assert "ratio_deferred_value" not in autostop.settings()
