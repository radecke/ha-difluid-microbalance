"""0.8.0b2: the beans' runtime values live in the integration's bean store.

A bean's pump profile and its ratio per profile change while brewing; they
are kept in a store file of their own (``AutoStop.bean_states``), not in
the config entry options (every options write makes Home Assistant and
integrations watching config entries do work). The options keep the
definition with ``ratio`` = the Standard ratio (what 0.7.0 reads after a
downgrade). Pure helpers first, then 0.7.0's own reader on the cleaned
options, then Home Assistant: migration 1.4 -> 1.5 (also without a store
file and after a crash in between), the round trip 0.8 -> 0.7 -> 0.8, no
entry write for profile/ratio/bean choices, one entry write per options
flow save, services, diagnostics.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from custom_components.difluid_scale.beans import (
    absorb_bean_options,
    beans_from_options,
    beans_with_state,
    parse_bean_states,
    split_beans,
    states_without_profile,
    with_state_update,
)

ROOT = Path(__file__).resolve().parents[1]

# Options as 0.7.0 writes them (``migrate_bean_ratios`` / ``with_bean_update``
# / ``make_bean``): ids are ULIDs, ``ratio`` mirrors the ratio for the
# bean's own profile and ``ratio_written`` marks it.
B1 = "01KAXK3G2B3V7C8N9P0Q1R2S3T"
B2 = "01KAXK5M7D8E9F0G1H2J3K4L5M"
B3 = "01KAXK7Q9R0S1T2U3V4W5X6Y7Z"
LIVE_070 = {
    "tail_seconds": 3,
    "beans": [
        # Own profile Allongé: ``ratio`` is its Allongé ratio (5.0).
        {"id": B1, "name": "Pacandé", "ratio": 5.0, "note": None,
         "profile": "allonge", "ratios": {"standard": 2.7, "allonge": 5.0},
         "ratio_written": 5.0},
        {"id": B2, "name": "Kenia", "ratio": 2.2, "note": "fruity",
         "shot_time": 28.0, "ratios": {"standard": 2.2}, "ratio_written": 2.2},
        # No Standard ratio: its ``ratio`` stays as it was.
        {"id": B3, "name": "Lungo-Bohne", "ratio": 3.0, "note": None,
         "profile": "allonge", "ratios": {"allonge": 3.0, "blooming": 2.4},
         "ratio_written": 3.0},
    ],
}
# The cleaned options: ``ratio`` = the Standard ratio (B1: 2.7, not 5.0).
DEFINITIONS = [
    {"id": B1, "name": "Pacandé", "ratio": 2.7, "note": None},
    {"id": B2, "name": "Kenia", "ratio": 2.2, "note": "fruity", "shot_time": 28.0},
    {"id": B3, "name": "Lungo-Bohne", "ratio": 3.0, "note": None},
]
STATES = {
    B1: {"ratios": {"standard": 2.7, "allonge": 5.0}, "profile": "allonge", "base": 2.7},
    B2: {"ratios": {"standard": 2.2}, "base": 2.2},
    B3: {"ratios": {"allonge": 3.0, "blooming": 2.4}, "profile": "allonge", "base": 3.0},
}


def _beans_070():
    """``beans.py`` of 0.7.0 (commit 6994d8f) as a module of the package
    (its relative imports resolve), or skip without git/the commit."""
    if shutil.which("git") is None:
        pytest.skip("git not available")
    out = subprocess.run(
        ["git", "-C", str(ROOT), "show", "6994d8f:custom_components/difluid_scale/beans.py"],
        capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        pytest.skip("commit 6994d8f not available")
    name = "custom_components.difluid_scale._beans_070"
    spec = importlib.util.spec_from_loader(name, loader=None)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "custom_components.difluid_scale"
    exec(compile(out.stdout, "beans_070.py", "exec"), module.__dict__)  # noqa: S102
    return module


def test_absorb_moves_runtime_values_lossless_and_idempotent() -> None:
    states, options = absorb_bean_options(LIVE_070, {})
    assert options == {"tail_seconds": 3, "beans": DEFINITIONS}
    assert states == STATES
    # Nothing lost: the beans as the integration sees them are the same
    # (their ``ratio`` mirrors their own profile as before).
    assert beans_with_state(options, states) == beans_from_options(LIVE_070)
    # Idempotent: a second run changes nothing (no options write).
    assert absorb_bean_options(options, states) == (states, None)
    # A run repeated on the original options (crash before the options
    # were written): the same result.
    assert absorb_bean_options(LIVE_070, states) == (states, options)
    assert parse_bean_states(states) == states


def test_downgrade_view_of_070_reads_the_standard_ratio() -> None:
    """What 0.7.0's own reader makes of the cleaned options: each bean with
    its Standard ratio as {standard: ratio}, no profile."""
    old = _beans_070()
    beans = old.beans_from_options({"beans": DEFINITIONS})
    assert [b["ratios"] for b in beans] == [{"standard": 2.7}, {"standard": 2.2}, {"standard": 3.0}]
    assert all("profile" not in b for b in beans)
    assert old.bean_ratio_for(beans[0], "standard") == 2.7  # espresso stays espresso


def test_absorb_merges_per_profile_keeps_profile_and_drops_deleted() -> None:
    states = {**STATES, "gone": {"ratios": {"standard": 2.0}}}
    states[B1] = {**states[B1], "ratios": {**states[B1]["ratios"], "lever": 2.0}}
    # 0.7.0 after a downgrade: ratio for Standard set to 2.8 on B1; it knows
    # no profile for it (its options had none).
    old = {"beans": [
        {**DEFINITIONS[0], "ratio": 2.8, "ratios": {"standard": 2.8}, "ratio_written": 2.8},
        *DEFINITIONS[1:],
    ]}
    new, opts = absorb_bean_options(old, states)
    assert new[B1] == {
        "ratios": {"standard": 2.8, "allonge": 5.0, "lever": 2.0},
        "profile": "allonge", "base": 2.8,
    }
    assert "gone" not in new
    assert opts["beans"][0] == {**DEFINITIONS[0], "ratio": 2.8}
    # A profile named in the options replaces the stored one.
    named = {"beans": [{**DEFINITIONS[0], "profile": "lever", "ratios": {"lever": 2.1}}]}
    new, _ = absorb_bean_options(named, STATES)
    assert new[B1]["profile"] == "lever" and new[B1]["ratios"]["lever"] == 2.1


def test_ratio_changed_by_an_older_version_is_the_standard_ratio() -> None:
    """An older version (before 0.7.0b6) changes only ``ratio``: it
    differs from ``base`` and becomes the Standard ratio."""
    old = {"beans": [{**DEFINITIONS[0], "ratio": 2.5}, *DEFINITIONS[1:]]}
    new, opts = absorb_bean_options(old, STATES)
    assert opts is None
    assert new[B1]["ratios"] == {"standard": 2.5, "allonge": 5.0}
    assert new[B1]["base"] == 2.5
    assert absorb_bean_options(old, new) == (new, None)


def test_split_state_update_and_profile_deleted() -> None:
    beans = beans_with_state({"beans": DEFINITIONS}, STATES)
    # The options flow's save: states authoritative (a cleared profile
    # too), definitions with the Standard ratio.
    edited = [dict(beans[0]), *beans[1:]]
    edited[0].pop("profile")
    states, definitions = split_beans(edited, {"beans": DEFINITIONS})
    assert "profile" not in states[B1] and definitions == DEFINITIONS
    new = with_state_update(STATES, beans[0], profile="blooming", ratio=2.6, ratio_profile="blooming")
    assert new[B1] == {"ratios": {"standard": 2.7, "allonge": 5.0, "blooming": 2.6},
                       "profile": "blooming", "base": 2.7}
    assert STATES[B1]["profile"] == "allonge"  # not changed in place
    gone = states_without_profile(STATES, "Allonge")
    assert "profile" not in gone[B1] and "profile" not in gone[B3]
    assert gone[B1]["ratios"]["allonge"] == 5.0  # kept
    assert states_without_profile(STATES, "lever") is None
    assert parse_bean_states({"x": "bad", "y": {"ratios": {"standard": 99, "a": 2}}}) == {
        "y": {"ratios": {"a": 2.0}},
    }
    assert parse_bean_states(None) == {}


pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant
from test_integration import OPTIONS, PLUG, PLUG_ATTRS, _options_step, _setup, _state

from custom_components.difluid_scale.const import BEANS_STORAGE_KEY, STOP_STORAGE_KEY

PROFILE = "select.microbalance_pump_profile"
BEAN = "select.microbalance_bean"
RATIO = "number.microbalance_target_ratio"


async def _setup_live(hass: HomeAssistant, entry, minor: int = 4) -> None:
    hass.states.async_set(PLUG, "on", PLUG_ATTRS)
    hass.config_entries.async_update_entry(
        entry,
        options=dict(OPTIONS, stop_switch=PLUG, beans=LIVE_070["beans"]),
        minor_version=minor,
    )
    await _setup(hass, entry)


async def _select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True
    )
    await hass.async_block_till_done()


async def _set_ratio(hass: HomeAssistant, value: float) -> None:
    await hass.services.async_call(
        "number", "set_value", {"entity_id": RATIO, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


class _EntryWrites:
    """Every ``async_update_entry`` for the entry (options or not)."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        self.calls: list[dict[str, Any]] = []
        orig = hass.config_entries.async_update_entry

        def _count(e, **kwargs):
            if e is entry:
                self.calls.append(kwargs)
            return orig(e, **kwargs)

        hass.config_entries.async_update_entry = _count  # type: ignore[method-assign]


def _bean_file(hass_storage: dict[str, Any], entry) -> dict[str, Any]:
    return hass_storage[BEANS_STORAGE_KEY.format(entry.entry_id)]["data"]["beans"]


async def _flush(hass: HomeAssistant, entry) -> None:
    """Write the delayed saves now (as unload / HA stop do; the test loop's
    clock does not run the stores' delay)."""
    await entry.runtime_data.autostop.async_flush()
    await hass.async_block_till_done()


async def _restart(hass: HomeAssistant, entry) -> None:
    await _flush(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_migration_1_4_to_1_5_without_store_file(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """0.8.0b1/0.7.0 data (1.4, values only in the options, no bean file):
    the values go to the bean file, the options keep the definitions; the
    stop learning store carries no beans; the beans are the same."""
    assert BEANS_STORAGE_KEY.format(entry.entry_id) not in hass_storage
    before = beans_from_options(LIVE_070)
    await _setup_live(hass, entry)
    assert entry.minor_version == 5
    assert entry.options["beans"] == DEFINITIONS
    assert _bean_file(hass_storage, entry) == STATES  # written by the migration
    assert entry.runtime_data.autostop.beans == before
    await _flush(hass, entry)
    assert "beans" not in hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]
    # Behaviour unchanged: the bean brings its profile and ratio.
    await _select(hass, BEAN, "Pacandé")
    assert _state(hass, PROFILE) == "allonge" and _state(hass, RATIO) == "5.0"
    # A reload (setup again at 1.5): the same, nothing written to the entry.
    writes = _EntryWrites(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert writes.calls == []
    assert entry.runtime_data.autostop.beans == before


async def test_migration_repeated_after_a_crash(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """The bean file was written, then HA stopped before the entry was
    saved (still 1.4, full options): the migration runs again, nothing is
    lost or doubled; a later change in the file survives too."""
    states = {**STATES, B2: {"ratios": {"standard": 2.2, "blooming": 2.0},
                             "profile": "blooming", "base": 2.2}}
    hass_storage[BEANS_STORAGE_KEY.format(entry.entry_id)] = {
        "version": 1, "minor_version": 1,
        "key": BEANS_STORAGE_KEY.format(entry.entry_id), "data": {"beans": states},
    }
    await _setup_live(hass, entry)
    assert entry.minor_version == 5 and entry.options["beans"] == DEFINITIONS
    # B2's options name no profile: the stored one stays.
    assert entry.runtime_data.autostop.bean_states == states
    await _select(hass, BEAN, "Kenia")
    assert _state(hass, PROFILE) == "blooming" and _state(hass, RATIO) == "2.0"


async def test_round_trip_08_07_08(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """0.8 -> 0.7 -> 0.8: 0.7.0 rewrites the stop learning store (no
    "beans" there anyway) and writes beans in its notation to the options;
    back on 0.8 the bean file is complete, 0.7.0's changes merged in."""
    old = _beans_070()
    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Pacandé")
    await _select(hass, PROFILE, "blooming")  # 0.8: file only
    await _set_ratio(hass, 2.6)
    await _restart(hass, entry)
    kept = dict(_bean_file(hass_storage, entry))
    assert kept[B1]["profile"] == "blooming" and kept[B1]["ratios"]["blooming"] == 2.6
    # 0.7.0 runs: its stop store has no "beans" (it builds the data itself);
    # with B2 active it sets Standard 2.4 (its with_bean_update).
    stop_key = STOP_STORAGE_KEY.format(entry.entry_id)
    hass_storage[stop_key]["data"] = {
        k: v for k, v in hass_storage[stop_key]["data"].items() if k != "beans"
    }
    seen_070 = old.beans_from_options(entry.options)
    assert old.bean_ratio_for(seen_070[0], "standard") == 2.7
    options_070 = old.with_bean_update(entry.options, B2, ratio=2.4, ratio_profile="standard")
    hass.config_entries.async_update_entry(entry, options=options_070)
    # Back to 0.8.
    await _setup(hass, entry)
    states = entry.runtime_data.autostop.bean_states
    assert states[B1] == kept[B1]  # untouched by 0.7.0: kept whole
    assert states[B3] == kept[B3]
    assert states[B2]["ratios"] == {"standard": 2.4}
    assert entry.options["beans"][1] == {**DEFINITIONS[1], "ratio": 2.4}
    await _select(hass, BEAN, "Pacandé")
    assert _state(hass, PROFILE) == "blooming" and _state(hass, RATIO) == "2.6"


async def test_choices_do_not_write_the_config_entry(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """Bean, profile and ratio choices: no ``async_update_entry`` at all;
    the values are in the bean file (also after a restart)."""
    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Pacandé")
    writes = _EntryWrites(hass, entry)
    await _select(hass, PROFILE, "blooming")  # new for the bean: remembered
    assert _state(hass, RATIO) == "5.0"
    await _set_ratio(hass, 2.9)
    await _select(hass, BEAN, "Kenia")
    await _select(hass, PROFILE, "allonge")
    await _select(hass, BEAN, "Pacandé")
    assert _state(hass, PROFILE) == "blooming" and _state(hass, RATIO) == "2.9"
    assert writes.calls == []
    assert entry.options["beans"] == DEFINITIONS
    await _restart(hass, entry)
    assert _bean_file(hass_storage, entry)[B1] == {
        "ratios": {"standard": 2.7, "allonge": 5.0, "blooming": 2.9},
        "profile": "blooming", "base": 2.7,
    }
    await _setup(hass, entry)
    await _select(hass, BEAN, "Kenia")
    assert _state(hass, PROFILE) == "allonge" and _state(hass, RATIO) == "2.2"
    await _select(hass, BEAN, "Pacandé")
    assert _state(hass, PROFILE) == "blooming" and _state(hass, RATIO) == "2.9"


async def test_options_flow_one_entry_write_and_delete(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Pacandé")
    await _select(hass, PROFILE, "blooming")  # file only
    result = await _options_step(hass, entry, "edit_bean")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"id": B1})
    suggested = {
        str(k): k.description.get("suggested_value")
        for k in result["data_schema"].schema
        if k.description
    }
    # The form shows the state from the bean file.
    assert suggested["profile"] == "blooming" and suggested["ratio"] == 5.0
    writes = _EntryWrites(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Pacandé", "ratio": 2.6, "profile": "blooming"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert len(writes.calls) == 1  # the flow's own save, nothing after it
    assert entry.options["beans"] == DEFINITIONS
    assert entry.runtime_data.autostop.bean_states[B1] == {
        "ratios": {"standard": 2.7, "allonge": 5.0, "blooming": 2.6},
        "profile": "blooming", "base": 2.7,
    }
    assert _state(hass, RATIO) == "2.6"  # the active bean follows
    # Profile cleared in the form: cleared in the file.
    result = await _options_step(hass, entry, "edit_bean")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"id": B1})
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Pacandé", "ratio": 2.6, "profile": "none"}
    )
    await hass.async_block_till_done()
    assert "profile" not in entry.runtime_data.autostop.bean_states[B1]
    # Deleted in the options flow: its state is gone too, one write.
    writes.calls.clear()
    result = await _options_step(hass, entry, "delete_bean")
    await hass.config_entries.options.async_configure(result["flow_id"], {"id": B3})
    await hass.async_block_till_done()
    assert len(writes.calls) == 1
    assert B3 not in entry.runtime_data.autostop.bean_states
    await _flush(hass, entry)
    assert set(_bean_file(hass_storage, entry)) == {B1, B2}


async def test_services_add_and_delete_bean_and_profile(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(hass, entry)
    autostop = entry.runtime_data.autostop
    resp = await hass.services.async_call(
        "difluid_scale", "add_bean", {"name": "Guji", "ratio": 2.4, "profile": "allonge"},
        blocking=True, return_response=True,
    )
    await hass.async_block_till_done()
    new_id = resp["bean_id"]
    assert resp["ratios"] == {"allonge": 2.4} and resp["profile"] == "allonge"
    assert entry.options["beans"][-1] == {"id": new_id, "name": "Guji", "ratio": 2.4, "note": None}
    assert autostop.bean_states[new_id] == {"ratios": {"allonge": 2.4}, "profile": "allonge", "base": 2.4}
    # A deleted pump profile: beans lose it in the file, no entry write.
    await hass.services.async_call(
        "difluid_scale", "import_profile",
        {"profile": {"label": "Mine", "phases": [{"name": "a", "duration": 30, "pump": 80}]}},
        blocking=True, return_response=True,
    )
    await _select(hass, BEAN, "Guji")
    await _select(hass, PROFILE, "Mine")
    # 0.9.0: by the imported profile's stable id, not its label.
    mine = autostop.throttle.profiles.library.get("Mine").id
    assert autostop.bean_states[new_id]["profile"] == mine
    writes = _EntryWrites(hass, entry)
    await hass.services.async_call(
        "difluid_scale", "delete_profile", {"label": "Mine"}, blocking=True,
        return_response=True,
    )
    await hass.async_block_till_done()
    assert writes.calls == []
    assert "profile" not in autostop.bean_states[new_id]
    # 1.0.0b4: the bean memory keeps ratios only for built-ins. "Mine" has
    # no stop exit (stopped by hand), so no ratio was remembered for it;
    # deleting it keeps the other ratios (Allongé's). Ratios stored for own
    # profiles by older versions stay in the file unused (a downgrade
    # finds them), they are not deleted.
    assert mine not in autostop.bean_states[new_id]["ratios"]
    assert autostop.bean_states[new_id]["ratios"]["allonge"] == 2.4
    # Deleting a bean (service): definition and state gone.
    await hass.services.async_call(
        "difluid_scale", "delete_bean", {"name": "Kenia"}, blocking=True,
        return_response=True,
    )
    await hass.async_block_till_done()
    assert B2 not in autostop.bean_states
    assert [b["id"] for b in entry.options["beans"]] == [B1, B3, new_id]


async def test_diagnostics_show_both(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    from custom_components.difluid_scale.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    await _setup_live(hass, entry)
    autostop = entry.runtime_data.autostop
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["bean_states"] == autostop.bean_states == STATES
    assert diag["entry"]["options"]["beans"] == DEFINITIONS
    assert diag["beans"][0]["profile"] == "allonge"


# ------------------------------------------------ 0.8.0b3 review fixes


def test_round_trip_keeps_a_newer_standard_ratio() -> None:
    """Standard changed in 0.8 (2.7 -> 2.9, file only), then 0.7.0 writes
    the same bean (Allongé set): its options carry the old Standard 2.7
    (= ``base``, unchanged there) - the file's 2.9 stays, Allongé is new."""
    old = _beans_070()
    states = {**STATES, B1: {**STATES[B1], "ratios": {"standard": 2.9, "allonge": 5.0}}}
    options_070 = old.with_bean_update({"beans": DEFINITIONS}, B1, ratio=4.0, ratio_profile="allonge")
    new, opts = absorb_bean_options(options_070, states)
    assert new[B1]["ratios"] == {"standard": 2.9, "allonge": 4.0}
    assert new[B1]["profile"] == "allonge" and new[B1]["base"] == 2.9
    assert opts["beans"][0] == {**DEFINITIONS[0], "ratio": 2.9}
    # A Standard ratio 0.7.0 really changed (differs from base) wins.
    changed = old.with_bean_update({"beans": DEFINITIONS}, B1, ratio=2.5, ratio_profile="standard")
    new, _ = absorb_bean_options(changed, states)
    assert new[B1]["ratios"]["standard"] == 2.5


def test_options_ratio_without_standard_is_what_standard_would_get() -> None:
    """No Standard ratio: the ratio the bean gets when Standard is chosen
    (``AutoStop._bean_ratio``: no own one, the built-in Standard has no
    ratio target -> the bean's ratio, i.e. the one for its own profile)."""
    from custom_components.difluid_scale.beans import options_ratio

    bean = beans_with_state({"beans": [{**DEFINITIONS[2], "ratio": 2.0}]}, STATES)[0]
    assert options_ratio(bean) == 3.0  # its Allongé ratio, not the stale 2.0
    with_standard = {**bean, "ratios": {**bean["ratios"], "standard": 2.6}}
    assert options_ratio(with_standard) == 2.6


def test_null_profile_clears_missing_keeps() -> None:
    cleared = {"beans": [{**DEFINITIONS[0], "profile": None, "ratios": {"standard": 2.7}}]}
    new, opts = absorb_bean_options(cleared, STATES)
    assert "profile" not in new[B1] and opts["beans"][0] == DEFINITIONS[0]
    kept = {"beans": [{**DEFINITIONS[0], "ratios": {"standard": 2.7}}]}
    new, _ = absorb_bean_options(kept, STATES)
    assert new[B1]["profile"] == "allonge"


async def test_choosing_standard_gives_the_downgrade_ratio(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """B3 has no Standard ratio: choosing Standard sets the ratio its
    options carry for a downgrade (3.0)."""
    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Lungo-Bohne")
    await _select(hass, PROFILE, "standard")
    assert _state(hass, RATIO) == "3.0" == str(entry.options["beans"][2]["ratio"])


async def test_options_flow_unloaded_clears_profile(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Options flow of an unloaded entry, profile set to none: written as
    ``"profile": null`` and cleared at the next start; the other beans
    (no profile key in the options) keep their stored profile."""
    await _setup_live(hass, entry)
    await _restart(hass, entry)
    result = await _options_step(hass, entry, "edit_bean")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"id": B1})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Pacandé", "ratio": 2.7, "profile": "none"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.options["beans"][0]["profile"] is None
    await _setup(hass, entry)
    states = entry.runtime_data.autostop.bean_states
    assert "profile" not in states[B1]
    assert states[B3]["profile"] == "allonge"
    assert all("profile" not in b for b in entry.options["beans"])


async def test_options_flow_deleting_the_active_bean_no_intermediate_ratio(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Active bean with a non-Standard profile deleted in the options flow:
    the ratio never shows its Standard ratio in between; the newest
    remaining bean takes over."""
    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Pacandé")
    assert _state(hass, PROFILE) == "allonge" and _state(hass, RATIO) == "5.0"
    seen: list[str] = []

    def _listen(event) -> None:
        if event.data["entity_id"] == RATIO and event.data.get("new_state"):
            seen.append(event.data["new_state"].state)

    unsub = hass.bus.async_listen("state_changed", _listen)
    result = await _options_step(hass, entry, "delete_bean")
    await hass.config_entries.options.async_configure(result["flow_id"], {"id": B1})
    await hass.async_block_till_done()
    unsub()
    assert "2.7" not in seen
    assert _state(hass, BEAN) == "Lungo-Bohne"
    assert _state(hass, PROFILE) == "allonge" and _state(hass, RATIO) == "3.0"
    assert set(seen) <= {"3.0"}


async def test_options_flow_save_during_a_brew_waits(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The active bean's ratio edited in the options flow mid-brew: the
    brew keeps its target, the new ratio applies after it."""
    from test_bean_profiles import _shot_with

    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Kenia")
    await _select(hass, PROFILE, "standard")  # Kenia has no own profile
    autostop = entry.runtime_data.autostop
    assert autostop.ratio == 2.2

    async def _edit() -> None:
        result = await _options_step(hass, entry, "edit_bean")
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"id": B2})
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"name": "Kenia", "ratio": 2.4, "note": "fruity", "shot_time": 28.0}
        )
        assert result["type"] == "create_entry"

    last = await _shot_with(hass, entry, clock, _edit)
    await hass.async_block_till_done()
    assert last["target"] == 39.6  # 2.2 x 18 g: the ratio the brew started with
    assert autostop.ratio == 2.4
    assert autostop.bean_states[B2]["ratios"]["standard"] == 2.4


async def test_options_flow_untouched_ratio_keeps_a_newer_one(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The ratio changed while brewing after the form was opened: saving
    the form with its ratio as shown keeps the newer one; a ratio typed in
    the form wins."""
    await _setup_live(hass, entry)
    await _select(hass, BEAN, "Pacandé")  # Allongé 5.0
    result = await _options_step(hass, entry, "edit_bean")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"id": B1})
    await _set_ratio(hass, 4.6)  # meanwhile, by hand
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Pacandé", "ratio": 5.0, "profile": "allonge", "note": "new"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    autostop = entry.runtime_data.autostop
    assert autostop.bean_states[B1]["ratios"] == {"standard": 2.7, "allonge": 4.6}
    assert entry.options["beans"][0]["note"] == "new"
    assert _state(hass, RATIO) == "4.6"
    # Typed in the form: it wins.
    result = await _options_step(hass, entry, "edit_bean")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"id": B1})
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Pacandé", "ratio": 4.8, "profile": "allonge"}
    )
    await hass.async_block_till_done()
    assert autostop.bean_states[B1]["ratios"]["allonge"] == 4.8
    assert _state(hass, RATIO) == "4.8"
