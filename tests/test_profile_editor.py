"""Profile editor (1.0.0, decision 0055 plan 3): field validation, own
profile parameters (``x_params``) and the editor's websocket commands.

Pure first (every error with its field path, the first one as
``parse_profile`` raised it before; own parameters: parsing, values,
applying, keys, the migration of a pre-1.0 ``x_params``), then Home
Assistant with stores shaped like the live installation
(``fixtures/live_recipes_2026-11-27.json`` and the live recipe store
``fixtures/live_recipe_store_2026-11-27.json``, ids replaced): list, get,
validate, preview, save (revision check, built-ins read-only, rename),
duplicate, delete (refused while a recipe uses the profile), and recipes
over own parameters (stored values, override for the run and the preview,
"modified" after an edit, discard, reorder, orphans, restart, export and
import round trip).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.difluid_scale.profiles import (
    BUILTINS,
    OwnParam,
    ProfileError,
    ProfileLibrary,
    assign_param_keys,
    own_param_values,
    param_field_fits,
    parse_profile,
    to_current_format,
    validate_profile,
    with_params,
)

OWN = {
    "label": "Low Contact",
    "type": "pro",
    "temperature": 93,
    "phases": [
        {"name": "Füllen", "phase": "preinfusion", "duration": 8, "pump": 100,
         "targets": [{"type": "volumetric", "operator": "gte", "value": 1.5}]},
        {"name": "Pause", "phase": "preinfusion", "duration": 3, "pump": 0},
        {"name": "Bezug", "phase": "brew", "duration": 40,
         "pump": {"target": "flow", "flow": 2.0},
         "transition": {"type": "linear", "duration": 2},
         "targets": [{"type": "ratio", "operator": "gte", "value": 3.0}]},
    ],
    "x_params": [
        {"key": "p_fullen_power", "phase": 0, "field": "power"},
        {"key": "p_bezug_flow", "phase": 2, "field": "flow"},
    ],
}
OWN_ID = "u0000000000ab"

STORE = json.loads(
    (Path(__file__).parent / "fixtures" / "live_recipe_store_2026-11-27.json").read_text()
)


# ------------------------------------------------------------------ pure


def test_validate_collects_every_error_with_its_path() -> None:
    draft = {
        "label": "",
        "phases": [
            {"name": "a", "duration": 0, "pump": 120,
             "targets": [{"type": "pressure", "value": 3}, {"type": "volumetric", "operator": "eq", "value": 2}]},
            {"duration": 5, "pump": {"target": "flow", "flow": 20},
             "transition": {"type": "wobble", "duration": -1}},
            {"duration": "x", "pump": {"target": "pressure"}},
        ],
    }
    profile, errors = validate_profile(draft)
    assert profile is None
    assert [(e.path, e.code) for e in errors] == [
        ("label", "required"),
        ("phases[0].duration", "range"),
        ("phases[0].pump", "range"),
        ("phases[0].targets[0].type", "stage2"),
        ("phases[0].targets[1].operator", "choice"),
        ("phases[1].pump.flow", "range"),
        ("phases[1].transition.type", "choice"),
        ("phases[1].transition.duration", "range"),
        ("phases[2].duration", "number"),
        ("phases[2].pump", "stage2"),
    ]
    assert errors[1].params == {"min": 0.0, "max": 600.0, "min_open": True}
    assert errors[1].as_dict()["message"] == "phase 1 (a): duration must be > 0 and <= 600 s"
    # parse_profile raises the first, as before (same message), with its path.
    with pytest.raises(ProfileError) as err:
        parse_profile(draft)
    assert str(err.value) == "label is required" and err.value.path == "label"
    with pytest.raises(ProfileError) as err:
        parse_profile({**draft, "label": "x"})
    assert str(err.value) == "phase 1 (a): duration must be > 0 and <= 600 s"
    # Phases: empty and too many.
    assert [e.path for e in validate_profile({"label": "x", "phases": []})[1]] == ["phases"]
    many = {"label": "x", "phases": [{"duration": 1, "pump": 50}] * 21}
    assert validate_profile(many)[1][0].as_dict()["code"] == "too_many"
    # Valid: the profile, no errors; the same as parse_profile.
    profile, errors = validate_profile(OWN)
    assert errors == [] and profile == parse_profile(OWN)
    # Built-ins stay valid as built-ins.
    for p in BUILTINS:
        assert validate_profile(p.to_json(), builtin=True)[1] == []


def test_own_parameters() -> None:
    profile = parse_profile(OWN)
    assert profile.x_params == ("p_fullen_power", "p_bezug_flow")
    assert profile.own_params == (
        OwnParam("p_fullen_power", 0, "power"), OwnParam("p_bezug_flow", 2, "flow"),
    )
    assert own_param_values(profile) == {"p_fullen_power": 100.0, "p_bezug_flow": 2.0}
    # Applied for a run / preview, clamped to the field's range.
    run = with_params(profile, {"p_fullen_power": 70, "p_bezug_flow": 99, "standard_pump_power": 50})
    assert [p.power for p in run.phases] == [70.0, 0.0, None]
    assert run.phases[2].flow == 10.0
    assert with_params(profile, {}) == profile
    # Export keeps them (round trip).
    assert parse_profile(profile.to_json()).own_params == profile.own_params
    # Fields: power of a power phase (not a pause), flow of a flow phase,
    # duration, an exit's value.
    fill, pause, brew = profile.phases
    assert param_field_fits(fill, "power") and not param_field_fits(fill, "flow")
    assert not param_field_fits(pause, "power")
    assert param_field_fits(brew, "flow") and param_field_fits(brew, "targets[0].value")
    assert not param_field_fits(brew, "targets[1].value")
    exits = parse_profile({**OWN, "x_params": [
        {"key": "p_a", "phase": 0, "field": "targets[0].value"},
        {"key": "p_b", "phase": 1, "field": "duration"},
    ]})
    assert own_param_values(exits) == {"p_a": 1.5, "p_b": 3.0}
    assert with_params(exits, {"p_a": 2.5}).phases[0].targets[0].value == 2.5
    # Errors at their entry.
    # (Current format: a legacy definition's pause loses its power entry
    # on conversion, D2; here the entry must be reported.)
    bad = {**to_current_format(OWN), "x_params": [
        {"key": "p_x", "phase": 1, "field": "power"},  # a pause
        {"key": "p_y", "phase": 9, "field": "duration"},
        {"key": "Bad Key", "phase": 0, "field": "duration"},
        {"key": "p_z", "phase": 0, "field": "duration"},
        {"key": "p_z", "phase": 2, "field": "duration"},
        {"key": "p_w", "phase": 0, "field": "duration"},
        {"phase": 0, "field": "power"},
    ]}
    assert [(e.path, e.code) for e in validate_profile(bad)[1]] == [
        ("x_params[0].field", "param"),
        ("x_params[1].phase", "invalid"),
        ("x_params[2].key", "invalid"),
        ("x_params[4].key", "taken"),
        ("x_params[5].field", "taken"),
        ("x_params[6].key", "required"),
    ]
    # Built-ins: their parameters are the global settings; an x_params in
    # a built-in definition counts for nothing.
    assert parse_profile({**OWN, "label": "b"}, builtin=True).x_params == ()


def test_param_keys() -> None:
    draft = {**OWN, "x_params": [
        {"key": "p_fullen_power", "phase": 0, "field": "power"},
        {"phase": 2, "field": "targets[0].value"},
        {"phase": 2, "field": "duration"},
        {"phase": 0, "field": "power"},
    ]}
    keys = [p["key"] for p in assign_param_keys(draft)["x_params"]]
    assert keys == ["p_fullen_power", "p_bezug_exit1", "p_bezug_duration", "p_fullen_power_2"]
    assert assign_param_keys({"label": "x"}) == {"label": "x"}


def test_library_keeps_own_params_and_migrates_old_ones() -> None:
    library = ProfileLibrary()
    library.load({"user": [{**OWN, "x_id": OWN_ID}]})
    mine = library.get(OWN_ID)
    assert mine.x_params == ("p_fullen_power", "p_bezug_flow")
    assert library.to_store()["user"][0]["x_params"] == OWN["x_params"]
    # Before 1.0.0 an imported x_params was ignored: one that is not valid
    # now is dropped on load, the profile stays.
    old = ProfileLibrary()
    skipped = old.load({"user": [{**OWN, "x_id": OWN_ID, "x_params": ["allonge_flow"]}]})
    assert skipped == 0 and old.params_dropped
    assert old.get(OWN_ID).x_params == () and "x_params" not in old.get(OWN_ID).to_json()
    # A profile invalid for another reason is still skipped.
    assert ProfileLibrary().load({"user": [{**OWN, "phases": []}]}) == 1
    # replace(): keeps the id, renames, refuses a taken or built-in label.
    library.load({"user": [{**OWN, "x_id": OWN_ID}, {**OWN, "label": "Zwei", "x_id": "u2"}]})
    library.active_label = "Low Contact"
    new = library.replace(OWN_ID, parse_profile({**OWN, "label": "Low Contact 2"}))
    assert new.id == OWN_ID and library.active_label == "Low Contact 2"
    from custom_components.difluid_scale.profiles import LibraryError

    with pytest.raises(LibraryError):
        library.replace(OWN_ID, parse_profile({**OWN, "label": "zwei"}))
    with pytest.raises(LibraryError):
        library.replace(OWN_ID, parse_profile({**OWN, "label": "Zielzeit"}))
    with pytest.raises(LibraryError):
        library.replace("standard", parse_profile(OWN))


# ------------------------------------------------------------ Home Assistant

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402

from test_integration import _state  # noqa: E402
from test_recipes import (  # noqa: E402
    _attrs,
    _call,
    _eid,
    _flush,
    _restart,
    _select,
    _setup_live,
)

from custom_components.difluid_scale.const import DOMAIN, STOP_STORAGE_KEY  # noqa: E402
from custom_components.difluid_scale.websocket import profile_definition  # noqa: E402


class _WS:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.n = 0

    async def __call__(self, kind: str, **kw: Any) -> dict[str, Any]:
        self.n += 1
        await self.client.send_json({"id": self.n, "type": f"{DOMAIN}/profile/{kind}", **kw})
        return await self.client.receive_json()


async def _editor(hass, hass_storage, entry, hass_ws_client, recipes=None, user=None) -> _WS:
    profiles = {"active": "standard", "user": user if user is not None else [{**OWN, "x_id": OWN_ID}]}
    await _setup_live(
        hass, hass_storage, entry,
        recipes=recipes if recipes is not None else {
            "recipes": STORE["recipes"],
            # The live store's chosen recipe is for another bean than the
            # fixture's active one: the first recipe, whose bean, profile,
            # ratio and power the fixture has (not modified).
            "active": STORE["recipes"][0]["id"],
        },
        profiles=profiles,
    )
    return _WS(await hass_ws_client(hass))


async def test_startup_with_live_stores(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """The live recipe store (built-in Standard, global parameter) and an own
    profile stored before 1.0.0 with an ignored ``x_params``: the profile
    loads without it (store rewritten), the recipes are untouched."""
    old = {**OWN, "x_id": OWN_ID, "x_params": ["standard_pump_power"]}
    ws = await _editor(hass, hass_storage, entry, hass_ws_client, user=[old])
    recipe = _eid(hass, "select", "recipe")
    assert _state(hass, recipe) == "Pacandé Caicedonia 2.8"
    assert _attrs(hass, recipe)["modified"] is False
    autostop = entry.runtime_data.autostop
    assert autostop.recipes.recipes == STORE["recipes"]
    assert autostop.throttle.profiles.library.get(OWN_ID).x_params == ()
    await _flush(hass, entry)
    stored = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]["throttle"]["profiles"]
    assert "x_params" not in stored["user"][0]
    res = await ws("list", language="de")
    assert res["success"], res
    assert [p["id"] for p in res["result"]["profiles"]][-1] == OWN_ID
    assert res["result"]["profiles"][0] == {
        "id": "standard", "label": "standard", "name": "Standard", "builtin": True,
        "revision": BUILTINS[0].revision,
    }
    assert res["result"]["active"] == "standard"  # the chosen recipe's


async def test_get_validate_preview(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    ws = await _editor(hass, hass_storage, entry, hass_ws_client, user=[
        {**OWN, "x_id": OWN_ID}, {**OWN, "label": "Zwei", "x_id": "u2", "x_params": []},
    ])
    res = await ws("get", profile=OWN_ID)
    assert res["success"], res
    got = res["result"]
    assert got["id"] == OWN_ID and got["builtin"] is False
    # As stored, unknown fields kept, no x_id; 1.0.0b2: converted to the
    # current format on load (legacy 0 -> pause, the marker).
    assert got["draft"] == to_current_format(OWN)
    assert got["draft"]["phases"][1]["pump"] == {"target": "pause"}
    assert got["revision"] == parse_profile(OWN).revision
    assert got["recipes"] == []
    assert got["preview"] == profile_definition(parse_profile(OWN), "en")
    assert got["limits"]["phases_max"] == 20 and got["limits"]["targets_max"] == 8
    # 1.0.0b2: the live store's old floor (40) is reset: not measured.
    assert got["pump_min"] == 0.0
    # A built-in: translated, read-only.
    res = await ws("get", profile="blooming", language="de")
    assert res["result"]["builtin"] is True
    assert [p["name"] for p in res["result"]["draft"]["phases"]] == ["Füllen", "Blooming", "Fluss"]
    res = await ws("get", profile="nope")
    assert not res["success"] and res["error"]["code"] == "profile_unknown"

    # Validate: errors per field, the label against the other profiles.
    draft = copy.deepcopy(OWN)
    draft["label"] = "zwei"
    draft["phases"][2]["duration"] = 640
    draft["x_params"].append({"phase": 2, "field": "targets[0].value"})  # new: no key yet
    res = await ws("validate", profile=draft, profile_id=OWN_ID)
    assert res["result"]["valid"] is False
    assert [(e["path"], e["code"]) for e in res["result"]["errors"]] == [
        ("label", "taken"), ("phases[2].duration", "range"),
    ]
    draft["label"] = "Zielzeit"
    res = await ws("validate", profile=draft, profile_id=OWN_ID)
    assert res["result"]["errors"][0] == {
        "path": "label", "code": "reserved", "message": "label 'Zielzeit' is a built-in profile's", "params": {},
    }
    draft["label"] = "Low Contact"  # its own label is fine
    draft["phases"][2]["duration"] = 40
    res = await ws("validate", profile=draft, profile_id=OWN_ID)
    assert res["result"] == {"valid": True, "errors": []}

    # Preview of an unsaved draft: the shape of difluid_scale/profile.
    draft["phases"][0]["pump"] = 60
    res = await ws("preview", profile=draft)
    result = res["result"]
    assert result["valid"] is True and result["errors"] == []
    # The editor writes the current format (1.0.0b2): a numeric 0 is 0 %
    # (the pump minimum), not a pause.
    assert result["profile"]["phases"] == profile_definition(
        parse_profile({**draft, "x_params": [], "x_format": 2}), "en"
    )["phases"]
    assert result["profile"]["phases"][0]["power"] == 60
    assert [p["pause"] for p in result["profile"]["phases"]] == [False, False, False]
    res = await ws("preview", profile={
        **draft, "phases": [draft["phases"][0], {**draft["phases"][1], "pump": {"target": "pause"}},
                            draft["phases"][2]],
    })
    assert [p["pause"] for p in res["result"]["profile"]["phases"]] == [False, True, False]
    assert result["pump_min"] == 0.0
    # The name and the parameters do not shape the curve.
    res = await ws("preview", profile={**draft, "label": "", "x_params": [{"phase": 9}]})
    assert res["result"]["valid"] is True
    # Phase errors: no curve, the errors.
    draft["phases"][1]["duration"] = 0
    res = await ws("preview", profile=draft)
    assert res["result"]["profile"] is None
    assert [e["path"] for e in res["result"]["errors"]] == ["phases[1].duration"]


async def test_save_revision_builtin_rename(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    ws = await _editor(hass, hass_storage, entry, hass_ws_client, user=[
        {**OWN, "x_id": OWN_ID}, {**OWN, "label": "Zwei", "x_id": "u2", "x_params": []},
    ])
    select = _eid(hass, "select", "pump_profile")
    await _select(hass, select, "Low Contact")
    rev = parse_profile(OWN).revision
    # Reordered (Bezug first), renamed, one more parameter (no key yet).
    draft = copy.deepcopy(OWN)
    draft["label"] = "Low Contact 2"
    draft["phases"] = [draft["phases"][2], draft["phases"][0], draft["phases"][1]]
    draft["x_params"] = [
        {"key": "p_fullen_power", "phase": 1, "field": "power"},
        {"key": "p_bezug_flow", "phase": 0, "field": "flow"},
        {"phase": 0, "field": "duration"},
    ]
    res = await ws("save", profile_id=OWN_ID, revision=rev, profile=draft)
    assert res["success"], res
    saved = res["result"]
    assert saved["saved"] is True and saved["id"] == OWN_ID
    assert saved["revision"] != rev
    assert saved["draft"]["x_params"][2] == {"key": "p_bezug_duration", "phase": 0, "field": "duration"}
    library = entry.runtime_data.autostop.throttle.profiles.library
    assert library.get(OWN_ID).label == "Low Contact 2"
    # The select follows: renamed option, still the active one.
    assert _state(hass, select) == "Low Contact 2"
    assert "Low Contact 2" in _attrs(hass, select)["options"]
    await _flush(hass, entry)
    stored = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]["throttle"]["profiles"]
    assert stored["user"][0]["x_params"] == saved["draft"]["x_params"]
    assert stored["user"][0]["x_id"] == OWN_ID
    # Saved at the old revision again: refused, nothing changes.
    res = await ws("save", profile_id=OWN_ID, revision=rev, profile=OWN)
    assert not res["success"] and res["error"]["code"] == "revision_conflict"
    assert library.get(OWN_ID).label == "Low Contact 2"
    # Field errors: not saved.
    bad = copy.deepcopy(saved["draft"])
    bad["phases"][0]["duration"] = 0
    res = await ws("save", profile_id=OWN_ID, revision=saved["revision"], profile=bad)
    assert res["result"]["saved"] is False
    assert [e["path"] for e in res["result"]["errors"]] == ["phases[0].duration"]
    res = await ws("save", profile_id=OWN_ID, revision=saved["revision"], profile={**saved["draft"], "label": "Zwei"})
    assert [e["code"] for e in res["result"]["errors"]] == ["taken"]
    # Built-ins are read-only; unknown ids.
    res = await ws("save", profile_id="blooming", revision=BUILTINS[2].revision, profile=OWN)
    assert res["error"]["code"] == "profile_builtin"
    res = await ws("save", profile_id="nope", revision="x", profile=OWN)
    assert res["error"]["code"] == "profile_unknown"
    # Without an id: a new profile.
    res = await ws("save", profile={**OWN, "label": "Neu"})
    assert res["result"]["saved"] is True and library.get("Neu").id == res["result"]["id"]


async def test_duplicate_and_delete(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    recipes = {
        "recipes": [*STORE["recipes"], {
            "id": "01KRLIVE000000000000000009", "name": "Low", "bean": None,
            "profile": OWN_ID, "ratio": 2.5, "params": {"p_bezug_flow": 2.0},
        }],
        "active": None,
    }
    ws = await _editor(hass, hass_storage, entry, hass_ws_client, recipes=recipes)
    library = entry.runtime_data.autostop.throttle.profiles.library
    # A built-in: translated names, own and editable.
    res = await ws("duplicate", profile="soft_preinfusion", language="de")
    assert res["success"], res
    copy1 = res["result"]
    assert copy1["label"] == "Sanfte Vorbrühung (Kopie)" and copy1["builtin"] is False
    assert copy1["copyable"] is True
    assert [p["name"] for p in copy1["draft"]["phases"]] == ["Vorbrühung", "Bezug"]
    res = await ws("duplicate", profile="soft_preinfusion", language="de")
    assert res["result"]["label"] == "Sanfte Vorbrühung (Kopie 2)"
    # Target time is its adaptive throttle: not copied (U4).
    res = await ws("duplicate", profile="target_time")
    assert res["error"]["code"] == "profile_not_copyable"
    assert (await ws("get", profile="target_time"))["result"]["copyable"] is False
    assert library.get("Zielzeit (Kopie)") is None
    # An own profile: its parameters with their keys.
    res = await ws("duplicate", profile=OWN_ID)
    dup = res["result"]
    assert dup["label"] == "Low Contact (copy)" and dup["id"] not in (OWN_ID, copy1["id"])
    assert library.get(dup["id"]).x_params == ("p_fullen_power", "p_bezug_flow")
    # Delete: refused while a recipe uses it (the recipes named), refused
    # for built-ins, otherwise gone.
    res = await ws("delete", profile=OWN_ID)
    assert not res["success"]
    assert res["error"] == {"code": "profile_in_recipe", "message": "Low"}
    res = await ws("get", profile=OWN_ID)
    assert res["result"]["recipes"] == ["Low"]
    res = await ws("delete", profile="blooming")
    assert res["error"]["code"] == "profile_builtin"
    res = await ws("delete", profile=dup["id"])
    assert res["result"]["deleted"] == dup["id"]
    assert library.get(dup["id"]) is None
    # The action refuses the same way.
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "delete_profile", {"label": OWN_ID})
    assert err.value.translation_key == "profile_in_recipe"


async def test_recipes_with_own_parameters(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    ws = await _editor(hass, hass_storage, entry, hass_ws_client, recipes={"recipes": [], "active": None})
    autostop = entry.runtime_data.autostop
    profiles = autostop.throttle.profiles
    recipe = _eid(hass, "select", "recipe")
    select = _eid(hass, "select", "pump_profile")
    await _select(hass, select, "Low Contact")

    def flow() -> float:
        return profiles.effective(profiles.active).phases[2].flow

    # Saved: the definition's values for the own parameters.
    res = await _call(hass, "save_recipe", {"name": "Lo 2.0"})
    lo2 = autostop.recipes.find(res["recipe_id"])
    assert lo2["params"] == {"p_fullen_power": 100.0, "p_bezug_flow": 2.0}
    assert _attrs(hass, recipe)["modified"] is False

    async def save_flow(value: float, order: tuple[int, ...] = (0, 1, 2)) -> dict[str, Any]:
        got = await ws("get", profile=OWN_ID)
        assert got["success"], got
        cur = got["result"]
        draft = copy.deepcopy(cur["draft"])
        old_index = {i: p for i, p in enumerate(draft["phases"])}
        bezug = next(i for i, p in old_index.items() if p["name"] == "Bezug")
        draft["phases"][bezug]["pump"]["flow"] = value
        draft["phases"] = [old_index[i] for i in order]
        where = {o: n for n, o in enumerate(order)}
        for x in draft.get("x_params") or []:
            x["phase"] = where[x["phase"]]
        res = await ws("save", profile_id=OWN_ID, revision=cur["revision"], profile=draft)
        assert res["result"]["saved"], res
        await hass.async_block_till_done()
        return res["result"]

    # The definition changes: that value runs, the recipe is modified.
    await save_flow(2.5)
    assert flow() == 2.5
    assert _attrs(hass, recipe)["modified_fields"] == ["p_bezug_flow"]
    # A second recipe with the new value.
    res = await _call(hass, "save_recipe", {"name": "Lo 2.5"})
    assert autostop.recipes.find(res["recipe_id"])["params"]["p_bezug_flow"] == 2.5
    # Choosing the first: its value runs and is previewed over the
    # definition's (2.5), not modified.
    rev_before = _attrs(hass, select)["profile_revision"]
    await _select(hass, recipe, "Lo 2.0")
    assert flow() == 2.0
    assert _attrs(hass, recipe)["modified"] is False
    assert _attrs(hass, select)["profile_revision"] != rev_before
    client = ws.client
    ws.n += 1
    await client.send_json({"id": ws.n, "type": f"{DOMAIN}/profile", "entity_id": select})
    msg = await client.receive_json()
    assert msg["result"]["profile"]["phases"][2]["flow"] == 2.0
    assert msg["result"]["params"] == ["p_fullen_power", "p_bezug_flow"]
    # The recipe list words them for the dialog.
    ws.n += 1
    await client.send_json({"id": ws.n, "type": f"{DOMAIN}/recipes", "entity_id": select})
    msg = await client.receive_json()
    assert msg["result"]["current"]["params"] == {"p_fullen_power": 100.0, "p_bezug_flow": 2.0}
    assert msg["result"]["param_info"][OWN_ID]["p_bezug_flow"] == {"phase": "Bezug", "field": "flow"}
    # Reordered in the editor (Bezug first), values unchanged: the recipe
    # value stays with its phase.
    await save_flow(2.5, order=(2, 0, 1))
    assert profiles.effective(profiles.active).phases[0].flow == 2.0
    assert _attrs(hass, recipe)["modified"] is False
    # Restart: the recipe and its values over the definition stay.
    await _restart(hass, entry)
    autostop = entry.runtime_data.autostop
    profiles = autostop.throttle.profiles
    assert _state(hass, recipe) == "Lo 2.0"
    assert profiles.effective(profiles.active).phases[0].flow == 2.0
    # The field is no parameter any more: the recipe's value is an orphan,
    # ignored (not modified, not applied).
    cur = (await ws("get", profile=OWN_ID))["result"]
    draft = {**cur["draft"], "x_params": [x for x in cur["draft"]["x_params"] if x["key"] != "p_bezug_flow"]}
    res = await ws("save", profile_id=OWN_ID, revision=cur["revision"], profile=draft)
    assert res["result"]["saved"]
    await hass.async_block_till_done()
    assert profiles.effective(profiles.active).phases[0].flow == 2.5
    assert _attrs(hass, recipe)["modified"] is False
    assert autostop.recipes.find("Lo 2.0")["params"]["p_bezug_flow"] == 2.0  # kept
    await _select(hass, recipe, "Lo 2.0")
    assert profiles.effective(profiles.active).phases[0].flow == 2.5
    # Export and import keep the parameters.
    exported = await _call(hass, "export_profile", {"label": OWN_ID})
    assert exported["profile"]["x_params"] == draft["x_params"]
    await _call(hass, "import_profile", {"profile": {**exported["profile"], "label": "Import"}, "activate": False})
    assert autostop.throttle.profiles.library.get("Import").x_params == ("p_fullen_power",)
    # An invalid x_params is refused on import (with the reason).
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "import_profile", {"profile": {**OWN, "label": "Bad", "x_params": ["allonge_flow"]}})
    assert err.value.translation_key == "profile_invalid"
    # No recipe: the definition runs.
    await _select(hass, recipe, "none")
    assert autostop.recipes.overrides == {}


async def test_malformed_params_and_long_names(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """D2: an x_params entry with a non-integer phase is a field error, not
    a crash; N10: the editor's phase names are at most 40 characters."""
    ws = await _editor(hass, hass_storage, entry, hass_ws_client)
    bad = {**OWN, "x_params": [{"phase": "a", "field": "power"}, {"phase": True, "field": "power"}, {"phase": 0, "field": "pressure"}]}
    for kind in ("validate", "save"):
        kw = {"profile_id": OWN_ID} if kind == "validate" else {"profile_id": OWN_ID, "revision": parse_profile(OWN).revision}
        res = await ws(kind, profile=bad, **kw)
        assert res["success"], res
        assert [(e["path"], e["code"]) for e in res["result"]["errors"]] == [
            ("x_params[0].phase", "invalid"), ("x_params[1].phase", "invalid"), ("x_params[2].field", "param"),
        ]
    assert assign_param_keys(bad) == bad
    long = copy.deepcopy(OWN)
    long["phases"][1]["name"] = "x" * 41
    res = await ws("validate", profile=long, profile_id=OWN_ID)
    assert res["result"]["errors"] == [{
        "path": "phases[1].name", "code": "too_long",
        "message": "phase 2: name must be at most 40 characters", "params": {"max": 40},
    }]
    long["phases"][1]["name"] = "x" * 40
    assert (await ws("validate", profile=long, profile_id=OWN_ID))["result"]["valid"] is True
    # An import keeps longer names (GaggiMate profiles).
    await _call(hass, "import_profile", {"profile": {**OWN, "label": "Lang", "phases": [{"name": "y" * 50, "duration": 5, "pump": 50}], "x_params": []}})


async def test_overrides_in_get_import_and_deadline(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """U3: ``get`` names the chosen recipe's values that run instead of the
    stored ones; N1: importing over the profile drops an override like an
    editor save; N2: the idle first-drop deadline is the one the profile
    runs with."""
    own = copy.deepcopy(OWN)
    own["x_params"].append({"key": "p_fullen_duration", "phase": 0, "field": "duration"})
    recipes = {"recipes": [{
        "id": "01KRLIVE000000000000000009", "name": "Morgen", "bean": None,
        "profile": OWN_ID, "ratio": 2.5,
        "params": {"p_fullen_power": 70.0, "p_bezug_flow": 2.0, "p_fullen_duration": 12.0},
    }], "active": None}
    ws = await _editor(hass, hass_storage, entry, hass_ws_client, recipes=recipes, user=[{**own, "x_id": OWN_ID}])
    select = _eid(hass, "select", "pump_profile")
    await _select(hass, select, "Low Contact")
    assert (await ws("get", profile=OWN_ID))["result"]["recipe_overrides"] is None
    deadline_stored = _attrs(hass, select)["first_drop_deadline"]
    await _select(hass, _eid(hass, "select", "recipe"), "Morgen")
    got = (await ws("get", profile=OWN_ID))["result"]
    assert got["recipe_overrides"] == {"recipe": "Morgen", "values": [
        {"key": "p_fullen_power", "phase": 0, "field": "power", "value": 70.0},
        {"key": "p_fullen_duration", "phase": 0, "field": "duration", "value": 12.0},
    ]}  # the flow equals the stored value: no hint
    assert got["draft"]["phases"][0]["pump"] == 100  # the stored value stays
    # The deadline as it runs: the first phase may last 12 s now.
    assert _attrs(hass, select)["first_drop_deadline"] != deadline_stored
    assert _attrs(hass, select)["first_drop_deadline"] == (
        entry.runtime_data.autostop.throttle.profiles.effective(
            entry.runtime_data.autostop.throttle.profiles.active
        ).first_drop_deadline
    )
    # Import over it with another power: that override goes, the other stays.
    newer = copy.deepcopy(own)
    newer["phases"][0]["pump"] = 90
    await _call(hass, "import_profile", {"profile": newer, "overwrite": True, "activate": False})
    await hass.async_block_till_done()
    autostop = entry.runtime_data.autostop
    assert autostop.recipes.overrides == {"p_bezug_flow": 2.0, "p_fullen_duration": 12.0}
    assert _attrs(hass, _eid(hass, "select", "recipe"))["modified_fields"] == ["p_fullen_power"]


async def test_flow_at_full_power(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, hass_ws_client
) -> None:
    """The number "Flow at 100 %": 0 (not measured) until set, kept across restarts
    in the integration's store (not the options), sent to the previews,
    and part of the profile revision (the previews redraw)."""
    ws = await _editor(hass, hass_storage, entry, hass_ws_client)
    number = _eid(hass, "number", "full_flow")
    select = _eid(hass, "select", "pump_profile")
    assert _state(hass, number) == "0.0"
    rev = _attrs(hass, select)["profile_revision"]
    assert (await ws("get", profile=OWN_ID))["result"]["full_flow"] is None
    options = dict(entry.options)
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 4.4}, blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, number) == "4.4"
    assert entry.options == options  # not in the options
    assert _attrs(hass, select)["profile_revision"] != rev
    assert (await ws("get", profile=OWN_ID))["result"]["full_flow"] == 4.4
    assert (await ws("preview", profile=OWN))["result"]["full_flow"] == 4.4
    ws.n += 1
    await ws.client.send_json({"id": ws.n, "type": f"{DOMAIN}/profile", "entity_id": select})
    assert (await ws.client.receive_json())["result"]["full_flow"] == 4.4
    await _restart(hass, entry)
    assert _state(hass, number) == "4.4"
    stored = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]["throttle"]["settings"]
    assert stored["full_flow"] == 4.4
    # 0: not measured again (uncalibrated drawing); small values are kept.
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 0}, blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, number) == "0.0"
    assert entry.runtime_data.autostop.throttle.full_flow is None
    assert (await ws("get", profile=OWN_ID))["result"]["full_flow"] is None
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 0.3}, blocking=True)
    assert entry.runtime_data.autostop.throttle.full_flow == 0.3

