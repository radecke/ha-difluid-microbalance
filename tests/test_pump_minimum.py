"""1.0.0b2 (decision 0056): the pump minimum F, scaled profile powers, the
pause object and the format marker, against Home Assistant.

- the number "Pump minimum" keeps the throttle floor's unique id;
- an older store's floor (an unmeasured 40 %) is reset ONCE to 0 (not
  measured); a store written since keeps its value (idempotent);
- own profiles stored before 1.0.0b2 (live fixture of 2026-11-27: numeric
  0 and 40) are converted on load (0 -> pause, the marker) and written once;
- imports without the marker are legacy, with it numeric 0 is F; the
  export carries the marker (round trip);
- Target time in mode throttle with F = 0 only observes, with a repair
  issue; with F > 0 it throttles down to F;
- a profile run in throttle mode puts profile powers on [F, 100].
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers import issue_registry as ir  # noqa: E402

from test_integration import OPTIONS, PLUG_ATTRS, Scale, _setup, mock_plug  # noqa: E402
from test_profiles_ha import SELECT, _call, _setup_profiles, _tare, tclock  # noqa: E402,F401
from test_throttle_ha import PLUG, PUMP, Pump, _setup_throttle, _shot  # noqa: E402

from custom_components.difluid_scale.const import DOMAIN, STOP_STORAGE_KEY  # noqa: E402

LIVE = json.loads(
    (Path(__file__).parent / "fixtures" / "live_profiles_2026-11-27.json").read_text()
)
PUMP_MIN = "number.microbalance_pump_minimum"


def _live_store(entry_id: str) -> dict[str, Any]:
    """The live stop store's throttle part (1.4, written by 1.0.0b1) in a
    minimal stop store."""
    key = STOP_STORAGE_KEY.format(entry_id)
    return {
        "version": LIVE["version"],
        "minor_version": LIVE["minor_version"],
        "key": key,
        "data": {
            "throttle": {
                "settings": copy.deepcopy(LIVE["throttle_settings"]),
                "profiles": copy.deepcopy(LIVE["throttle_profiles"]),
            },
        },
    }


async def _setup_live(hass: HomeAssistant, hass_storage: dict[str, Any], entry) -> None:
    hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)] = _live_store(entry.entry_id)
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    hass.config_entries.async_update_entry(
        entry, options=dict(OPTIONS, stop_switch=PLUG, pump_power=PUMP)
    )
    await _setup(hass, entry)


async def test_number_keeps_unique_id_new_name(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    await _setup_profiles(hass, entry)
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id("number", DOMAIN, f"{entry.runtime_data.address}_throttle_floor")
    assert eid == PUMP_MIN  # a fresh install: named after "Pump minimum"
    entity = reg.async_get(eid)
    assert entity.translation_key == "throttle_floor" and entity.entity_category == "config"
    state = hass.states.get(eid)
    assert float(state.state) == 0.0  # not measured
    assert state.attributes["min"] == 0.0 and state.attributes["max"] == 90.0
    assert state.attributes["step"] == 1.0 and state.attributes["unit_of_measurement"] == "%"
    assert state.attributes["friendly_name"].endswith("Pump minimum")


async def test_upgrade_resets_floor_once_and_migrates_profiles(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """The live store of 2026-11-27: floor 40 -> pump minimum 0; Low Contact
    and Soup keep their pauses (legacy 0), Slayer-Stil keeps 40 (now
    profile %); written once with the marker; a second start changes
    nothing (idempotent)."""
    await _setup_live(hass, hass_storage, entry)
    stop = entry.runtime_data.autostop
    throttle = stop.throttle
    assert throttle.pump_min == 0.0 and throttle.pump_min_reset
    assert hass.states.get(PUMP_MIN).state == "0.0"
    library = throttle.profiles.library
    assert library.format_migrated
    low = library.get("Low Contact")
    assert [p.pause for p in low.phases] == [False, True, False]
    soup = library.get("Soup")
    assert [p.pause for p in soup.phases] == [False, True, False]
    slayer = library.get("Slayer-Stil")
    assert [(p.power, p.pause) for p in slayer.phases] == [(40.0, False), (100.0, False)]
    ratio = library.get("Blooming Ratio")
    assert ratio.phases[1].pause and ratio.own_params[0].key == "p_flow_exit1"
    # Ids and the active profile survive.
    assert [p.id for p in library.user] == [u["x_id"] for u in LIVE["throttle_profiles"]["user"]]
    await stop.async_flush()
    saved = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]["throttle"]
    assert saved["settings"]["pump_minimum"] == 0.0
    assert saved["settings"]["floor"] == 40.0  # kept for a downgrade, not used
    users = saved["profiles"]["user"]
    assert all(u["x_format"] == 2 for u in users)
    assert users[0]["phases"][1]["pump"] == {"target": "pause"}
    assert users[2]["phases"][0]["pump"] == 40
    # Idempotent: a measured value set afterwards survives the next start.
    await hass.services.async_call(
        "number", "set_value", {"entity_id": PUMP_MIN, "value": 35}, blocking=True
    )
    await stop.async_flush()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    throttle = entry.runtime_data.autostop.throttle
    assert throttle.pump_min == 35.0 and not throttle.pump_min_reset
    library = throttle.profiles.library
    assert not library.format_migrated
    assert [p.pause for p in library.get("Low Contact").phases] == [False, True, False]
    assert library.get("Slayer-Stil").phases[0].power == 40.0


async def test_import_legacy_and_current_export_round_trip(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    await _setup_profiles(hass, entry)
    legacy = {
        "label": "Alt", "phases": [
            {"name": "a", "duration": 3, "pump": 100},
            {"name": "b", "duration": 2, "pump": 0},
            {"name": "c", "duration": 60, "pump": 100},
        ],
    }
    await _call(hass, "import_profile", {"profile": legacy}, response=False)
    await _call(hass, "import_profile", {"profile": {**legacy, "label": "Neu", "x_format": 2}}, response=False)
    library = entry.runtime_data.autostop.throttle.profiles.library
    assert library.get("Alt").phases[1].pause
    assert not library.get("Neu").phases[1].pause and library.get("Neu").phases[1].power == 0.0
    res = await _call(hass, "export_profile", {"label": "Alt"})
    exported = res["profile"]
    assert exported["x_format"] == 2 and exported["phases"][1]["pump"] == {"target": "pause"}
    # Round trip: importing the export again gives the same definition.
    await _call(hass, "import_profile", {"profile": {**exported, "label": "Alt 2"}}, response=False)
    assert library.get("Alt 2").phases == library.get("Alt").phases
    res = await _call(hass, "export_profile", {"label": "Neu"})
    assert res["profile"]["x_format"] == 2 and res["profile"]["phases"][1]["pump"] == 0


async def test_target_time_observes_without_pump_minimum(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    """F = 0: mode throttle only observes (reason, repair issue); F > 0:
    it throttles, never below F."""
    await _setup_throttle(hass, entry, pump_min=0.0)
    reg = ir.async_get(hass)
    issue_id = f"pump_minimum_not_measured_{entry.entry_id}"
    issue = reg.async_get_issue(DOMAIN, issue_id)
    assert issue is not None and issue.translation_key == "pump_minimum_not_measured"
    assert issue.translation_placeholders["profile"] == "Target time"
    mock_plug(hass)
    pump = Pump(hass)
    coord = entry.runtime_data
    await _shot(hass, Scale(coord, tclock), tclock, pump=pump, qa=1.6, first_drop=3.5)
    assert all(v >= 100.0 for v in pump.calls), pump.calls  # never lowered
    record = coord.brews.last["throttle"]
    assert record["reason"] == "no_pump_minimum"
    assert record["applied"] is False and record["controlled"] is False
    # Another profile or mode clears the issue; F > 0 too.
    coord.autostop.throttle.select_profile("standard")
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    coord.autostop.throttle.select_profile("target_time")
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    coord.autostop.throttle.set_mode("observe")
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    coord.autostop.throttle.set_mode("throttle")
    assert reg.async_get_issue(DOMAIN, issue_id) is not None
    # (The fake pump owns number.set_value here: set directly.)
    coord.autostop.throttle.set_pump_min(45)
    assert reg.async_get_issue(DOMAIN, issue_id) is None
    pump.calls.clear()
    await _shot(hass, Scale(coord, tclock), tclock, pump=pump, qa=1.6, first_drop=3.5)
    lowered = [v for v in pump.calls if v < 100.0]
    assert lowered and min(lowered) >= 45.0, pump.calls
    assert coord.brews.last["throttle"]["controlled"] is True


async def test_profile_run_scales_onto_pump_minimum(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    """Throttle mode: a 50 % phase runs at 70 % with F 40, a pause at 0,
    0 % at F; F 0: 1:1."""
    defn = {
        "label": "Skala", "x_format": 2, "phases": [
            {"name": "half", "duration": 3, "pump": 50},
            {"name": "off", "duration": 2, "pump": {"target": "pause"}},
            {"name": "zero", "duration": 2, "pump": 0},
            {"name": "full", "duration": 60, "pump": 100},
        ],
    }
    await _setup_profiles(hass, entry, pump_min=40.0)
    await _call(hass, "import_profile", {"profile": defn}, response=False)
    coord = entry.runtime_data
    coord.autostop.throttle.select_profile("Skala")
    mock_plug(hass)
    pump = Pump(hass)
    scale = Scale(coord, tclock)
    _tare(scale)
    await _shot(hass, scale, tclock, pump=pump, seconds=12.0)
    assert pump.calls[:4] == [70.0, 0.0, 40.0, 100.0], pump.calls


async def test_pump_minimum_refits_the_learned_model(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """L1: samples are physical; entering (or re-measuring) the pump minimum
    refits the model in profile % at once, and a restart fits it the same."""
    from custom_components.difluid_scale.stop_model import LearningJournal

    await _setup_profiles(hass, entry)
    stop = entry.runtime_data.autostop
    throttle = stop.throttle
    # A pump with a 40 % dead zone, linear above it: 100 -> 70 % halves
    # the flow, 100 -> 64 % gives 0.4 of it.
    for i, (d_to, ratio) in enumerate(((70.0, 0.5), (64.0, 0.4), (76.0, 0.6))):
        sample = {"d_from": 100.0, "d_to": d_to, "ratio": ratio, "pump_min": 0.0}
        throttle.journal.add(LearningJournal.make(sample, f"b{i}", f"s{i}", "t"))
    throttle.refit()
    assert throttle.model.count == 3 and throttle.model.gamma > 1.5  # read at F = 0
    throttle.set_pump_min(40)
    assert abs(throttle.model.gamma - 1.0) < 0.05, throttle.model.gamma
    throttle.set_pump_min(35)
    g35 = throttle.model.gamma
    assert 1.0 < g35 < 1.5
    throttle.set_pump_min(40)
    g40 = throttle.model.gamma
    assert abs(g40 - 1.0) < 0.05
    await stop.async_flush()
    saved = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]["throttle"]
    assert [e["d_to"] for e in saved["journal"]["entries"]] == [70.0, 64.0, 76.0]  # physical
    # ``model`` holds the physical (F = 0) fit for a downgrade (R3-3).
    assert saved["model"]["gamma"] > 1.5 and saved["model"]["count"] == 3
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    throttle = entry.runtime_data.autostop.throttle
    assert throttle.pump_min == 40.0 and throttle.model.gamma == g40
    # Deleting a brew's sample replays with the current F.
    assert throttle.async_forget_brew("b0", None)
    assert throttle.model.count == 2 and abs(throttle.model.gamma - 1.0) < 0.05
