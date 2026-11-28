"""The phase kind (``phase``: preinfusion/brew) is gone (1.0.0b8, user
decision 2026-11-28: a label without effect).

Pure: built-ins without the field, ``Phase`` without ``kind``, the store
migration of the throttle part. Home Assistant: a stop store 1.4 whose
own profiles carry ``phase`` loads, the profiles are free of it and it is
written back as 1.5 without it; an import with ``phase`` follows the rule
for any unknown field (accepted, kept in the definition, no effect).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.difluid_scale import profiles as pf


def test_builtins_and_phase_have_no_kind() -> None:
    for profile in pf.BUILTINS:
        assert all("phase" not in p for p in profile.raw["phases"]), profile.label
    assert not hasattr(pf, "PHASE_KINDS")
    assert "kind" not in pf.Phase.__dataclass_fields__


def test_migration_removes_the_field() -> None:
    throttle = {
        "mode": "observe",
        "profiles": {
            "active": "Mein",
            "user": [
                {"label": "Mein", "x_id": "u1", "phases": [
                    {"name": "Vor", "phase": "preinfusion", "duration": 6, "pump": 50},
                    {"name": "brew", "phase": "brew", "duration": 60, "pump": 100, "x_keep": 1},
                ]},
                {"label": "Ohne", "phases": [{"name": "a", "duration": 5, "pump": 70}]},
                "broken",
            ],
        },
    }
    before = copy.deepcopy(throttle)
    out = pf.migrate_phase_kinds(throttle)
    assert throttle == before  # the input is not changed
    user = out["profiles"]["user"]
    assert user[0]["phases"] == [
        {"name": "Vor", "duration": 6, "pump": 50},
        {"name": "brew", "duration": 60, "pump": 100, "x_keep": 1},
    ]
    assert user[0]["x_id"] == "u1"
    assert user[1] == before["profiles"]["user"][1]
    assert user[2] == "broken"
    assert out["profiles"]["active"] == "Mein"
    assert out["mode"] == "observe"
    # Nothing to migrate: unchanged; a second run changes nothing
    # (idempotent).
    assert pf.migrate_phase_kinds({"mode": "off"}) == {"mode": "off"}
    assert pf.migrate_phase_kinds(out) == out
    assert pf.migrate_phase_kinds(pf.migrate_phase_kinds(before)) == out


# ------------------------------------------------------------ Home Assistant

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402

from test_profiles_ha import MINE, SELECT, _call, _setup_profiles, tclock  # noqa: E402,F401,F811
from test_integration import _state  # noqa: E402

from custom_components.difluid_scale.const import STOP_STORAGE_KEY  # noqa: E402


async def test_stored_profiles_with_phase_load_and_are_migrated(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """A stop store 1.4 (written by 1.0.0b7) with ``phase`` in its own
    profile loads without error, the profile is active and free of the
    field, and the store is written back as 1.5 without it."""
    assert any("phase" in p for p in MINE["phases"])
    await _setup_profiles(hass, entry, mode="observe")
    stop = entry.runtime_data.autostop
    data = stop._data_to_save()  # noqa: SLF001
    stored = {**copy.deepcopy(MINE), "x_format": 2, "x_id": "01KPROFILEMINE0000000000001"}
    data["throttle"]["profiles"] = {"active": "Mein Profil", "user": [stored]}
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass_storage[key] = {"version": 1, "minor_version": 4, "key": key, "data": data}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    stop = entry.runtime_data.autostop
    library = stop.throttle.profiles.library
    mine = library.get("Mein Profil")
    assert mine is not None
    assert _state(hass, SELECT) == "Mein Profil"
    assert all("phase" not in p for p in mine.raw["phases"])
    assert len(mine.phases) == len(MINE["phases"])
    stop.async_schedule_save()
    await stop.async_flush()
    saved = hass_storage[key]
    assert saved["minor_version"] == 6
    user = saved["data"]["throttle"]["profiles"]["user"]
    assert [p.get("name") for p in user[0]["phases"]] == [p["name"] for p in MINE["phases"]]
    assert all("phase" not in p for p in user[0]["phases"])
    assert user[0]["x_id"] == "01KPROFILEMINE0000000000001"
    # Export: without the field.
    exported = await _call(hass, "export_profile", {"label": "Mein Profil"})
    assert all("phase" not in p for p in exported["profile"]["phases"])


async def test_import_with_phase_is_an_unknown_field(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    """An old JSON template with ``phase`` (any value) is not refused: like
    any unknown field it is accepted, kept in the definition (round trip)
    and has no effect."""
    await _setup_profiles(hass, entry, mode="observe")
    raw = {
        "label": "Alte Vorlage",
        "phases": [
            {"name": "pre", "phase": "preinfusion", "duration": 5, "pump": 40},
            {"name": "main", "phase": "steam", "duration": 30, "pump": 100},
        ],
    }
    await _call(hass, "import_profile", {"profile": copy.deepcopy(raw), "activate": False})
    profile = entry.runtime_data.autostop.throttle.profiles.library.get("Alte Vorlage")
    assert profile is not None
    assert [p["phase"] for p in profile.raw["phases"]] == ["preinfusion", "steam"]
    assert [p.power for p in profile.phases] == [40.0, 100.0]


async def test_store_saved_back_by_1_0_0b7_loads(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """Round trip 1.0.0b8 -> 1.0.0b7 -> 1.0.0b8: 1.0.0b7 rewrites the store
    as minor version 4 (the profiles already without ``phase``); 1.0.0b8
    migrates it again (nothing to remove) and loads it without error."""
    await _setup_profiles(hass, entry, mode="observe")
    stop = entry.runtime_data.autostop
    data = stop._data_to_save()  # noqa: SLF001
    mine = {
        **copy.deepcopy(MINE), "x_format": 2, "x_id": "01KPROFILEMINE0000000000001",
        "phases": [{k: v for k, v in p.items() if k != "phase"} for p in MINE["phases"]],
    }
    data["throttle"]["profiles"] = {"active": "Mein Profil", "user": [mine]}
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass_storage[key] = {"version": 1, "minor_version": 4, "key": key, "data": data}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    stop = entry.runtime_data.autostop
    assert _state(hass, SELECT) == "Mein Profil"
    loaded = stop.throttle.profiles.library.get("Mein Profil")
    assert loaded is not None and len(loaded.phases) == len(MINE["phases"])
    stop.async_schedule_save()
    await stop.async_flush()
    saved = hass_storage[key]
    assert saved["minor_version"] == 6
    stored = saved["data"]["throttle"]["profiles"]["user"][0]
    assert stored["phases"] == mine["phases"]
