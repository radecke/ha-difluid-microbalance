"""1.0.0b9: safety fixes (review 2026-11-28, A1-A4) and decision 0057
(target sources simplified, B1-B5).

Driven like ``test_audit_070b2`` (frames at 10 Hz on a controlled clock,
fake plug and pump). Start sequences (``unknown`` -> value) and more than
one configuration (no stop switch, no pump, a second scale) are covered
where the change depends on them.

A1  a failed ``turn_off`` of any kind (TimeoutError, a client error) or a
    hanging one counts as a failed attempt: retry, repair issue, events and
    the pump hold work as for a service error.
A2  a failed pump restore is retried on a timer in every mode (also after
    switching to ``off``) until it succeeds or the pump is unavailable.
A3  unload waits at least as long as one pump call may take.
A4  a reload during the cut retries hands them over: the pump is not set
    back while the machine may run, the new instance retries (or gives up
    at once when the window has passed).
B1  the target yield is gone: store 1.5 -> 1.6 (also from 0.7.0's 1.4),
    idempotent; its entity leaves the registry (every setup).
B2  ``no_target`` once per brew with a stop switch but no target (not for
    a profile stopped by hand, not without a stop switch); ``cut_skipped``
    once when the weight is far above the target without having been
    below it.
B3  the ratio with a recipe chosen: live, recipe modified, the bean memory
    untouched; "save" takes it, choosing again discards it.
B4  the set dose only for a prepared brew (covered in test_fallback_dose).
B5  the target shot time number shows the value in effect; set without a
    recipe it goes into the active bean (bean store, not the options),
    with a recipe it is live and the recipe modified.
"""

from __future__ import annotations

import asyncio
import copy
from datetime import timedelta
import logging
from typing import Any

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant, ServiceCall  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    MockConfigEntry,
    async_fire_time_changed,
)

from conftest import ADDR  # noqa: E402
from test_audit_070b2 import _autostop_events, _cut_issue, _later, _turns, tclock  # noqa: E402,F401
from test_integration import (  # noqa: E402
    LEGACY_TARGET,
    OPTIONS,
    PLUG_ATTRS,
    Scale,
    _auto_shot,
    _setup,
    _setup_autostop,
    _state,
)
from test_recipes import (  # noqa: E402
    B_CAICEDONIA,
    R_ALLONGE,
    R_ESPRESSO,
    _attrs,
    _eid,
    _flush,
    _number,
    _restart,
    _select,
    _setup_live,
)
from test_throttle_ha import PLUG, PUMP, Pump, _setup_throttle, _shot  # noqa: E402

from custom_components.difluid_scale.autostop import (  # noqa: E402
    CUT_CALL_TIMEOUT,
    StopStore,
    drop_target_yield,
)
from custom_components.difluid_scale.const import (  # noqa: E402
    BEANS_STORAGE_KEY,
    DOMAIN,
    STOP_STORAGE_KEY,
)
from custom_components.difluid_scale.issues import (  # noqa: E402
    ISSUE_STAGE_GAVE_UP_PUMP,
    ISSUE_STAGE_RETRYING,
)
from custom_components.difluid_scale.protocol import DeviceState  # noqa: E402
from custom_components.difluid_scale.throttle import (  # noqa: E402
    PUMP_CALL_TIMEOUT,
    RESTORE_FAILED_RETRY,
    RESTORE_TIMEOUT,
)
from custom_components.difluid_scale.throttle_model import MODE_OFF  # noqa: E402


def _pour(scale: Scale, seconds: float = 25.0, flow: float = 2.0) -> None:
    """Dose weighed, timer on, the cup fills at ``flow`` g/s (no awaits:
    safe while a ``turn_off`` call hangs)."""
    scale.weigh_dose(18.0)
    scale.status(DeviceState.TIMING)
    scale.timer_start = scale.clock.t
    scale.run(seconds, lambda r: max(0.0, round((r - 2.0) * flow, 1)), flow)


# ------------------------------------------------------------------ A1


@pytest.mark.parametrize(
    "error",
    [TimeoutError(), ConnectionResetError("client error"), RuntimeError("bug")],
    ids=["timeout", "client", "other"],
)
async def test_a1_any_exception_is_a_failed_attempt(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock, error
) -> None:
    """The first ``turn_off`` raises something other than a
    HomeAssistantError: ``switch_failed``, the repair issue, the retry (it
    succeeds: ``cut`` attempt 2, the issue goes), and the pump hold is
    released by the relay's off report."""
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    calls: list[ServiceCall] = []

    async def _turn_off(call: ServiceCall) -> None:
        calls.append(call)
        if len(calls) == 1:
            raise error
        hass.states.async_set(PLUG, "off", PLUG_ATTRS)

    hass.services.async_register("switch", "turn_off", _turn_off)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    await _shot(hass, Scale(coord, tclock), tclock, pump=pump, seconds=32.0)
    assert len(calls) == 1
    assert [k for k, _ in events][:1] == ["switch_failed"]
    assert coord.autostop.cut_retry_pending
    assert coord.autostop.throttle.restore_held
    issue = _cut_issue(hass, entry)
    assert issue is not None
    assert issue.translation_key == ISSUE_STAGE_RETRYING
    await _later(hass, 1.1)
    assert len(calls) == 2
    assert [d["attempt"] for k, d in events if k == "cut"] == [2]
    assert _cut_issue(hass, entry) is None
    assert not coord.autostop.cut_retry_pending
    assert not coord.autostop.throttle.restore_held and pump.percent == 100.0


async def test_a1_hanging_call_times_out_and_is_retried(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The first ``turn_off`` never returns: after CUT_CALL_TIMEOUT it is a
    failed attempt (event, issue, retry); the retry succeeds. The hanging
    call itself is not cancelled."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    calls.clear()
    gate = asyncio.Event()
    turn_off: list[ServiceCall] = []

    async def _turn_off(call: ServiceCall) -> None:
        turn_off.append(call)
        if len(turn_off) == 1:
            await gate.wait()  # the plug's integration hangs
            return
        hass.states.async_set(PLUG, "off", PLUG_ATTRS)

    hass.services.async_register("switch", "turn_off", _turn_off)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    scale = Scale(coord, clock)
    _pour(scale)
    await _turns()
    assert len(turn_off) == 1 and coord.autostop._cut is not None  # noqa: SLF001
    assert events == []  # still waiting for the call
    assert coord.autostop.throttle.restore_held
    # (No async_block_till_done while the call hangs: it would wait for it.)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=CUT_CALL_TIMEOUT + 0.1))
    await _turns()
    assert [k for k, _ in events] == ["switch_failed"]
    assert coord.autostop.cut_retry_pending
    assert _cut_issue(hass, entry) is not None
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=CUT_CALL_TIMEOUT + 1.3))
    await _turns()
    assert len(turn_off) == 2
    assert [d.get("attempt") for k, d in events if k == "cut"] == [2]
    assert not coord.autostop.cut_retry_pending
    assert _cut_issue(hass, entry) is None
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(turn_off) == 2


# ------------------------------------------------------------------ A2


async def _pump_left_low(hass: HomeAssistant, entry, pump: Pump) -> Any:
    """A pump this integration set to 62 % and whose restore fails now."""
    throttle = entry.runtime_data.autostop.throttle
    throttle.request(PUMP, 62.0)
    await hass.async_block_till_done()
    assert pump.percent == 62.0 and PUMP in throttle.restore_pending
    pump.fail = True
    throttle.request(PUMP, 100.0)
    await hass.async_block_till_done()
    assert pump.percent == 62.0
    return throttle


async def test_a2_failed_restore_retried_in_mode_off(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    """The restore to full power fails; the mode is switched to ``off``
    afterwards: the restore is retried on a timer until it works (it did
    not before: only a return from unavailable or a setup retried)."""
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    throttle = await _pump_left_low(hass, entry, pump)
    throttle.set_mode(MODE_OFF)
    n = len(pump.calls)
    await _later(hass, RESTORE_FAILED_RETRY + 0.2)
    assert len(pump.calls) == n + 1 and pump.percent == 62.0  # failed again
    pump.fail = False
    await _later(hass, RESTORE_FAILED_RETRY + 0.2)
    assert pump.percent == 100.0
    assert PUMP not in throttle.restore_pending
    n = len(pump.calls)
    await _later(hass, 120.0)
    assert len(pump.calls) == n  # nothing more: no loop


async def test_a2_unavailable_pump_waits_for_its_return(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    """The failed restore's timer finds the pump unavailable: no call; it
    comes back through ``unknown`` (start sequence) with a number: the
    existing return path sets it back."""
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    throttle = await _pump_left_low(hass, entry, pump)
    hass.states.async_set(PUMP, "unavailable", pump.attrs)
    n = len(pump.calls)
    await _later(hass, 60.0)
    assert len(pump.calls) == n
    pump.fail = False
    hass.states.async_set(PUMP, "unknown", pump.attrs)
    await hass.async_block_till_done()
    assert len(pump.calls) == n
    hass.states.async_set(PUMP, "62", pump.attrs)
    await hass.async_block_till_done()
    assert pump.percent == 100.0 and PUMP not in throttle.restore_pending


async def test_a2_unload_cancels_the_restore_timer(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    throttle = await _pump_left_low(hass, entry, pump)
    assert throttle._retry_timers  # noqa: SLF001
    pump.fail = False
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not throttle._retry_timers  # noqa: SLF001
    n = len(pump.calls)
    await _later(hass, 60.0)
    assert len(pump.calls) == n  # the unloaded instance sends nothing


# ------------------------------------------------------------------ A3


def test_a3_unload_waits_at_least_one_pump_call() -> None:
    assert RESTORE_TIMEOUT >= PUMP_CALL_TIMEOUT


async def test_a3_slow_restore_at_unload_is_not_given_up(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock, caplog
) -> None:
    """A pump call that takes 2.5 s (longer than the old 2 s unload wait)
    at unload: waited for, no "timed out" warning, the pump at 100 %."""
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    throttle = entry.runtime_data.autostop.throttle
    throttle.request(PUMP, 62.0)
    await hass.async_block_till_done()
    original = hass.services.async_services()["number"]["set_value"].job.target

    async def _slow(call: ServiceCall) -> None:
        await asyncio.sleep(2.5)
        await original(call)

    hass.services.async_register("number", "set_value", _slow)
    # A shot that set the pump low ends with the unload (``touched``).
    throttle.request(PUMP, 100.0)
    caplog.set_level(logging.WARNING)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "restoring the pump timed out" not in caplog.text
    assert pump.percent == 100.0


# ------------------------------------------------------------------ A4


async def _failing_cut(hass: HomeAssistant, entry, tclock) -> tuple[Pump, list, list]:
    """A throttled shot whose cut keeps failing (the plug raises)."""
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    calls: list[ServiceCall] = []
    mode = {"fail": True}

    async def _turn_off(call: ServiceCall) -> None:
        calls.append(call)
        if mode["fail"]:
            raise HomeAssistantError("plug offline")
        hass.states.async_set(PLUG, "off", PLUG_ATTRS)

    hass.services.async_register("switch", "turn_off", _turn_off)
    coord = entry.runtime_data
    await _shot(hass, Scale(coord, tclock), tclock, pump=pump, seconds=32.0)
    assert coord.autostop.cut_retry_pending
    assert pump.percent < 100.0 and coord.autostop.throttle.restore_held
    return pump, calls, [mode]


async def test_a4_reload_during_retries_hands_them_over(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """Reload while the cut is retried: the pump stays low (the machine may
    run), the issue keeps saying "retrying", the new instance retries with
    the remaining window; the plug comes back after a restart through
    ``unknown`` (start sequence) and the retry then succeeds."""
    pump, calls, (mode,) = await _failing_cut(hass, entry, tclock)
    low = pump.percent
    await _later(hass, 3.3)
    n = len(calls)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert pump.percent == low  # not set back while the cut is not confirmed
    stored = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]
    assert stored["cut_retry"]["switch"] == PLUG
    assert stored["cut_retry"]["attempts"] == n
    issue = _cut_issue(hass, entry)
    assert issue is not None
    assert issue.translation_key == ISSUE_STAGE_RETRYING
    hass.states.async_set(PLUG, "unknown", PLUG_ATTRS)  # after a restart
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    assert coord.autostop.cut_retry_pending
    assert coord.autostop.throttle.restore_held and pump.percent == low
    assert len(calls) == n + 1  # retried at once
    hass.states.async_set(PLUG, "on", PLUG_ATTRS)  # back: retried at once
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == n + 2 and pump.percent == low
    mode["fail"] = False
    await _later(hass, 1.1)
    assert [k for k, _ in events] == ["cut"]
    assert events[0][1]["attempt"] > n
    assert not coord.autostop.cut_retry_pending
    assert pump.percent == 100.0 and _cut_issue(hass, entry) is None
    await _flush(hass, entry)
    assert "cut_retry" not in hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]


async def test_a4_window_over_while_unloaded_gives_up_at_setup(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    pump, calls, _ = await _failing_cut(hass, entry, tclock)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    hass_storage[key]["data"]["cut_retry"]["since"] -= 130.0  # 2 min passed
    n = len(calls)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coord = entry.runtime_data
    assert len(calls) == n  # no new attempt
    assert not coord.autostop.cut_retry_pending
    issue = _cut_issue(hass, entry)
    assert issue is not None
    assert issue.translation_key == ISSUE_STAGE_GAVE_UP_PUMP
    assert pump.percent == 100.0  # given up: the documented restore


async def test_a4_switch_off_meanwhile_or_replaced(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """The plug reports off while unloaded (the cut worked after all): no
    retry, the issue goes, the pump goes back."""
    pump, calls, _ = await _failing_cut(hass, entry, tclock)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    n = len(calls)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == n
    assert not entry.runtime_data.autostop.cut_retry_pending
    assert _cut_issue(hass, entry) is None
    assert pump.percent == 100.0


async def test_a4_a_second_scale_is_not_affected(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """Two scales: the handover belongs to the entry that cut; the other
    (scale only, no stop switch) never retries anything."""
    other = MockConfigEntry(
        domain=DOMAIN, data={"address": "11:22:33:44:55:66"},
        title="Microbalance 2", unique_id="11:22:33:44:55:66",
    )
    other.add_to_hass(hass)
    pump, calls, _ = await _failing_cut(hass, entry, tclock)
    assert other.runtime_data is not None
    assert not other.runtime_data.autostop.cut_retry_pending
    assert await hass.config_entries.async_reload(other.entry_id)
    await hass.async_block_till_done()
    assert not other.runtime_data.autostop.cut_retry_pending
    assert entry.runtime_data.autostop.cut_retry_pending  # untouched
    other_key = STOP_STORAGE_KEY.format(other.entry_id)
    assert "cut_retry" not in (hass_storage.get(other_key) or {}).get("data", {})


# ------------------------------------------------------------------ B1


STORE_1_0_0B8 = {
    "settings": {"target_ratio": 2.4, "target_yield": 40.0, "bean_id": None},
    "throttle": {"settings": {"mode": "observe", "target_time": 30.0, "pump_minimum": 0.0}},
}


async def test_b1_store_from_1_0_0b8_and_entity_removed(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    hass_storage[key] = {
        "version": 1, "minor_version": 5, "key": key, "data": copy.deepcopy(STORE_1_0_0B8),
    }
    # The number entity 1.0.0b8 registered.
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "number", DOMAIN, f"{ADDR}_target_yield",
        suggested_object_id="microbalance_target_yield", config_entry=entry,
    )
    assert registry.async_get(LEGACY_TARGET) is not None
    hass.states.async_set(PLUG, "on", PLUG_ATTRS)
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "stop_switch": PLUG})
    await _setup(hass, entry)
    autostop = entry.runtime_data.autostop
    assert autostop.ratio == 2.4
    assert registry.async_get(LEGACY_TARGET) is None
    assert hass.states.get(LEGACY_TARGET) is None
    # Without a dose: no target (the old 40 g fallback is gone).
    assert autostop.target_for_dose(None) == {"target": None, "target_source": "none"}
    assert autostop.target_for_dose(18.0) == {"target": 43.2, "target_source": "ratio"}
    await _flush(hass, entry)
    saved = hass_storage[key]
    assert saved["minor_version"] == 6
    assert saved["data"]["settings"] == {"target_ratio": 2.4, "bean_id": None}
    # A downgrade re-creates the entity: removed again at the next setup.
    assert await hass.config_entries.async_unload(entry.entry_id)
    registry.async_get_or_create(
        "number", DOMAIN, f"{ADDR}_target_yield",
        suggested_object_id="microbalance_target_yield", config_entry=entry,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert registry.async_get(LEGACY_TARGET) is None


async def test_b1_store_from_0_7_0(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """0.7.0 wrote the stop store as 1.4 (German profile labels already
    ids): through 1.5 to 1.6, the target yield dropped, the rest kept."""
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    data = {
        "settings": {"target_ratio": 2.0, "target_yield": 36.0, "bean_id": None},
        "throttle": {"settings": {"mode": "observe", "target_time": 28.0, "floor": 40.0}},
    }
    hass_storage[key] = {"version": 1, "minor_version": 4, "key": key, "data": data}
    await _setup(hass, entry)
    autostop = entry.runtime_data.autostop
    assert autostop.ratio == 2.0 and autostop.throttle.target_time == 28.0
    await _flush(hass, entry)
    saved = hass_storage[key]
    assert saved["minor_version"] == 6
    assert "target_yield" not in saved["data"]["settings"]


async def test_b1_migration_is_idempotent() -> None:
    old = copy.deepcopy(STORE_1_0_0B8)
    once = drop_target_yield(old)
    assert once["settings"] == {"target_ratio": 2.4, "bean_id": None}
    assert drop_target_yield(once) == once
    assert old == STORE_1_0_0B8  # the input is not changed
    assert drop_target_yield({}) == {}
    assert drop_target_yield({"settings": None}) == {"settings": None}
    store = StopStore.__new__(StopStore)
    migrated = await StopStore._async_migrate_func(store, 1, 5, copy.deepcopy(old))  # noqa: SLF001
    assert migrated["settings"] == once["settings"]
    again = await StopStore._async_migrate_func(store, 1, 5, migrated)  # noqa: SLF001
    assert again["settings"] == once["settings"]


# ------------------------------------------------------------------ B2


async def test_b2_no_target_once_not_for_manual_or_without_switch(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Ratio 0 and a built-in profile: the auto-stop has no target
    (``enabled`` False) but a stop switch is set: ``no_target`` once per
    brew, the next brew again once."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    coord = entry.runtime_data
    coord.autostop.set_ratio(0)
    events = _autostop_events(coord)
    scale = Scale(coord, clock)
    scale.calls = calls
    assert await _auto_shot(hass, scale, seconds=30) is None
    assert [k for k, _ in events] == ["no_target"]
    data = events[0][1]
    assert data["dose"] == 18.0 and data["dose_source"] == "auto"
    assert data["ratio"] == 0.0 and data["prepared"] is False
    from test_features_050 import _stop_by_hand

    await _stop_by_hand(hass, scale)
    assert coord.brews.last["target_source"] == "none"
    clock.t += 60
    scale2 = Scale(coord, clock)
    scale2.calls = calls
    assert await _auto_shot(hass, scale2, seconds=20) is None
    assert [k for k, _ in events] == ["no_target", "no_target"]
    assert calls == []


async def test_b2_scale_only_has_no_event(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Without a stop switch the auto-stop is off: no event at all."""
    await _setup_autostop(hass, entry, None, 36.0)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    scale = Scale(coord, clock)
    scale.calls = []
    assert await _auto_shot(hass, scale, dose=None, seconds=20) is None
    assert events == []
    assert coord.autostop.target_for_dose(None) is None


async def test_b2_cut_skipped_for_an_untared_cup(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The cup was not tared: the weight is far above the target from the
    start, never below it: no cut (as before) and ``cut_skipped`` once."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    scale = Scale(coord, clock)
    scale.calls = calls
    scale.weigh_dose(18.0)
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t
    scale.run(10.0, lambda r: round(180.0 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    assert calls == []
    assert [k for k, _ in events] == ["cut_skipped"]
    data = events[0][1]
    assert data["target"] == 36.0 and data["target_source"] == "ratio"
    assert data["weight"] > 41.0 and data["dose_source"] == "auto"


# ------------------------------------------------------------------ B3


async def test_b3_ratio_with_a_recipe_is_live_and_marks_it(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(
        hass, hass_storage, entry,
        recipes={"recipes": [copy.deepcopy(R_ESPRESSO), copy.deepcopy(R_ALLONGE)], "active": None},
    )
    autostop = entry.runtime_data.autostop
    recipe = _eid(hass, "select", "recipe")
    ratio = _eid(hass, "number", "target_ratio")
    await _select(hass, recipe, R_ESPRESSO["name"])
    assert _state(hass, ratio) == "2.8"
    bean_before = copy.deepcopy(autostop.bean_states[B_CAICEDONIA])
    # By hand: live, the recipe shows modified, the bean memory unchanged.
    await _number(hass, ratio, 2.5)
    assert autostop.ratio == 2.5
    assert _attrs(hass, recipe)["modified_fields"] == ["ratio"]
    assert autostop.bean_states[B_CAICEDONIA] == bean_before
    # Choosing the recipe again discards it.
    await _select(hass, recipe, R_ESPRESSO["name"])
    assert autostop.ratio == 2.8 and _attrs(hass, recipe)["modified"] is False
    # Save takes it over (the bean still untouched).
    await _number(hass, ratio, 2.6)
    await hass.services.async_call(
        DOMAIN, "save_recipe", {}, blocking=True, return_response=True
    )
    await hass.async_block_till_done()
    assert autostop.recipes.find(R_ESPRESSO["name"])["ratio"] == 2.6
    assert _attrs(hass, recipe)["modified"] is False
    assert autostop.bean_states[B_CAICEDONIA] == bean_before
    # Without a recipe the ratio goes into the bean as before.
    await _select(hass, recipe, "none")
    await _number(hass, ratio, 2.9)
    assert autostop.bean_states[B_CAICEDONIA]["ratios"]["target_time"] == 2.9
    await _restart(hass, entry)
    assert entry.runtime_data.autostop.recipes.find(R_ESPRESSO["name"])["ratio"] == 2.6


# ------------------------------------------------------------------ B5


async def test_b5_target_shot_time_number_shows_and_sets_where_it_applies(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup_live(
        hass, hass_storage, entry,
        recipes={"recipes": [copy.deepcopy(R_ESPRESSO), copy.deepcopy(R_ALLONGE)], "active": None},
    )
    autostop = entry.runtime_data.autostop
    throttle = autostop.throttle
    number = _eid(hass, "number", "target_shot_time")
    recipe = _eid(hass, "select", "recipe")
    assert throttle.target_time == 30.0
    # The active bean (Caicedonia) has no own target shot time: global.
    assert _state(hass, number) == "30.0"
    options_before = copy.deepcopy(dict(entry.options))
    # No recipe: into the active bean (bean store, not the options).
    await _number(hass, number, 27)
    assert _state(hass, number) == "27.0"
    assert _attrs(hass, number)["global"] == 30.0
    assert throttle.target_time == 30.0
    assert throttle.effective_target_time() == 27.0
    assert dict(entry.options) == options_before
    await _flush(hass, entry)
    beans = hass_storage[BEANS_STORAGE_KEY.format(entry.entry_id)]["data"]["beans"]
    assert beans[B_CAICEDONIA]["shot_time"] == 27.0
    assert beans[B_CAICEDONIA]["shot_time_base"] == 0.0
    # Another bean: its own value (none: the global one) is shown.
    bean_select = _eid(hass, "select", "bean")
    await _select(hass, bean_select, "Pacandé El Pital")
    assert _state(hass, number) == "30.0"
    await _select(hass, bean_select, "Pacandé Caicedonia")
    assert _state(hass, number) == "27.0"
    # A ratio change keeps it (bean state rewritten).
    await _number(hass, _eid(hass, "number", "target_ratio"), 2.7)
    assert _state(hass, number) == "27.0"
    # Restart: kept.
    await _restart(hass, entry)
    autostop = entry.runtime_data.autostop
    throttle = autostop.throttle
    assert _state(hass, number) == "27.0"
    # With a recipe that stores a target shot time: the recipe's applies;
    # a change is live and marks the recipe; choosing it again discards.
    await _select(hass, recipe, R_ESPRESSO["name"])
    assert _state(hass, number) == "30.0"
    await _number(hass, number, 33)
    assert _state(hass, number) == "33.0"
    assert _attrs(hass, recipe)["modified_fields"] == ["target_shot_time"]
    assert autostop.active_bean["shot_time"] == 27.0  # the bean untouched
    await _select(hass, recipe, R_ESPRESSO["name"])
    assert _state(hass, number) == "30.0" and _attrs(hass, recipe)["modified"] is False
    # A recipe without a target shot time (Allongé): live as well.
    await _select(hass, recipe, R_ALLONGE["name"])
    bean_value = throttle.effective_target_time()
    await _number(hass, number, 35)
    assert _state(hass, number) == "35.0"
    await _select(hass, recipe, R_ALLONGE["name"])
    assert throttle.effective_target_time() == bean_value
    assert throttle.target_time_live is None
    assert throttle.target_time == 30.0  # the global value untouched


async def test_b5_options_flow_value_wins_over_the_bean_state(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    """A target shot time set with the number stays while the options keep
    the value it was set over; one changed in the options wins."""
    await _setup_live(hass, hass_storage, entry, recipes={"recipes": [], "active": None})
    autostop = entry.runtime_data.autostop
    number = _eid(hass, "number", "target_shot_time")
    await _number(hass, number, 26)
    assert autostop.active_bean["shot_time"] == 26.0
    # The options (any other edit) keep the bean without a shot time: the
    # state's value stays.
    hass.config_entries.async_update_entry(entry, options={**entry.options, "idle_timeout": 300})
    await hass.async_block_till_done()
    assert autostop.active_bean["shot_time"] == 26.0
    # The options get their own shot time for the bean: it wins.
    beans = [
        {**b, "shot_time": 31.0} if b["id"] == B_CAICEDONIA else b
        for b in entry.options["beans"]
    ]
    hass.config_entries.async_update_entry(entry, options={**entry.options, "beans": beans})
    await hass.async_block_till_done()
    assert autostop.active_bean["shot_time"] == 31.0
    assert _state(hass, number) == "31.0"


async def test_b5_number_without_bean_sets_the_global_value(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock
) -> None:
    await _setup_throttle(hass, entry)
    throttle = entry.runtime_data.autostop.throttle
    number = "number.microbalance_target_shot_time"
    await _number(hass, number, 25)
    assert throttle.target_time == 25.0 and _state(hass, number) == "25.0"


# ================================================== fix round 1 (F1-F11)

AUTO_STOP = "event.microbalance_auto_stop"


async def test_f1_hours_old_handover_is_reported_as_given_up(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    """Home Assistant stopped during the retries and came back hours
    later: not retried any more (no switch call), but reported as given
    up: ``cut_failed`` with ``reason: handover_expired``, the issue's
    gave-up text; the pump goes back by the usual rules."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP

    pump, calls, _ = await _failing_cut(hass, entry, tclock)
    low = pump.percent
    # HA stop (not an unload): the coordinator shuts down on the event.
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert entry.runtime_data.unloading and pump.percent == low
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    assert hass_storage[key]["data"]["cut_retry"]["switch"] == PLUG
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass_storage[key]["data"]["cut_retry"]["since"] -= 6 * 3600.0
    n = len(calls)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coord = entry.runtime_data
    assert len(calls) == n  # not switched any more
    assert not coord.autostop.cut_retry_pending
    assert not coord.autostop.throttle.restore_held
    state = hass.states.get(AUTO_STOP)
    assert state.attributes["event_type"] == "cut_failed"
    assert state.attributes["reason"] == "handover_expired"
    issue = _cut_issue(hass, entry)
    assert issue is not None and issue.translation_key == ISSUE_STAGE_GAVE_UP_PUMP
    assert pump.percent == 100.0  # left low by this integration: set back
    await _flush(hass, entry)
    assert "cut_retry" not in hass_storage[key]["data"]


async def test_f1_hours_old_handover_switch_off_is_quiet(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    pump, calls, _ = await _failing_cut(hass, entry, tclock)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    hass_storage[key]["data"]["cut_retry"]["since"] -= 6 * 3600.0
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(AUTO_STOP).attributes.get("event_type") != "cut_failed"
    assert _cut_issue(hass, entry) is None
    assert pump.percent == 100.0


async def test_f2_late_error_of_a_timed_out_call_is_collected(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    """The first call hangs, times out (failed attempt, retried), and then
    raises: logged at debug level, never an unretrieved task exception."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    calls.clear()
    gate = asyncio.Event()
    turn_off: list[ServiceCall] = []

    async def _turn_off(call: ServiceCall) -> None:
        turn_off.append(call)
        if len(turn_off) == 1:
            await gate.wait()
            raise RuntimeError("late failure")
        hass.states.async_set(PLUG, "off", PLUG_ATTRS)

    hass.services.async_register("switch", "turn_off", _turn_off)
    coord = entry.runtime_data
    _pour(Scale(coord, clock))
    await _turns()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=CUT_CALL_TIMEOUT + 0.1))
    await _turns()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=CUT_CALL_TIMEOUT + 1.3))
    await _turns()
    assert len(turn_off) == 2 and not coord.autostop.cut_retry_pending
    caplog.set_level(logging.DEBUG)
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    await _turns()
    assert "late failure" in caplog.text  # the debug line
    assert "Error doing job" not in caplog.text
    assert "never retrieved" not in caplog.text


async def test_f7_unload_during_a_hanging_first_call_hands_it_over(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock, caplog
) -> None:
    """Unloaded while the cut's first call hangs: handed over like a
    failed attempt, the next instance retries at once; the hanging call
    failing later is collected (F2)."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    calls.clear()
    gate = asyncio.Event()
    turn_off: list[ServiceCall] = []

    async def _turn_off(call: ServiceCall) -> None:
        turn_off.append(call)
        if len(turn_off) == 1:
            await gate.wait()
            raise RuntimeError("late failure")
        hass.states.async_set(PLUG, "off", PLUG_ATTRS)

    hass.services.async_register("switch", "turn_off", _turn_off)
    coord = entry.runtime_data
    _pour(Scale(coord, clock))
    await _turns()
    assert len(turn_off) == 1 and not coord.autostop.cut_retry_pending
    assert await hass.config_entries.async_unload(entry.entry_id)
    key = STOP_STORAGE_KEY.format(entry.entry_id)
    handed = hass_storage[key]["data"]["cut_retry"]
    assert handed["switch"] == PLUG and handed["attempts"] == 1
    assert handed["cut"]["dose_source"] == "auto"  # F11
    caplog.set_level(logging.DEBUG)
    gate.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "Error doing job" not in caplog.text and "never retrieved" not in caplog.text
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(turn_off) == 2  # retried at once by the new instance
    assert not entry.runtime_data.autostop.cut_retry_pending
    assert _cut_issue(hass, entry) is None


async def test_f8_switch_off_between_attempts_releases_the_pump(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    pump, calls, _ = await _failing_cut(hass, entry, tclock)
    coord = entry.runtime_data
    await _later(hass, 1.1)
    assert coord.autostop._retry is not None  # noqa: SLF001
    assert not coord.autostop._retry.inflight  # noqa: SLF001
    hass.states.async_set(PLUG, "off", PLUG_ATTRS)  # the plug went off by hand
    await hass.async_block_till_done()
    assert not coord.autostop.cut_retry_pending
    assert not coord.autostop.throttle.restore_held
    assert pump.percent == 100.0


async def test_f11_resumed_cut_event_keeps_dose_source(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, tclock
) -> None:
    pump, calls, (mode,) = await _failing_cut(hass, entry, tclock)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    cut = hass_storage[STOP_STORAGE_KEY.format(entry.entry_id)]["data"]["cut_retry"]["cut"]
    assert cut["dose_source"] == "auto" and cut["lead"] > 0
    mode["fail"] = False
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(AUTO_STOP)
    assert state.attributes["event_type"] == "cut"
    assert state.attributes["dose_source"] == "auto"
    assert pump.percent == 100.0


# ------------------------------------------------------------------ F3


async def _prepared_set_dose_brew(hass: HomeAssistant, entry, clock) -> tuple[Any, list, float]:
    """A prepared brew with the set dose (18 g, nothing weighed), ratio 2
    (36 g), poured up to ~12 g."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    coord = entry.runtime_data
    coord.autostop.recipes.set_dose(18.0)
    coord.async_set_brew_ready(True)
    scale = Scale(coord, clock)
    scale.calls = calls
    scale.run(3, 0.0)
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t
    start = clock.t
    scale.run(8, lambda r: max(0.0, round((r - 2) * 2.0, 1)), 2.0)
    await hass.async_block_till_done()
    assert coord.autostop.brew_prepared(coord.brew_tracker.start)
    assert coord.autostop.target_for_dose(None, coord.brew_tracker.start)["target"] == 36.0
    return scale, calls, start


@pytest.mark.parametrize("how", ["reload", "restart"])
async def test_f3_prepared_brew_keeps_its_dose_across_reload(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, how
) -> None:
    scale, calls, start = await _prepared_set_dose_brew(hass, entry, clock)
    old = entry.runtime_data
    old_client = scale.client
    if how == "reload":
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coord = entry.runtime_data
    assert coord is not old and not coord.brew_ready
    old._async_handle_disconnect(old_client)  # noqa: SLF001 - late, inert
    events = _autostop_events(coord)
    scale2 = Scale(coord, clock)
    scale2.calls = calls
    scale2.next_tick = clock.t
    scale2.timer_start = start
    scale2.gap(1)
    scale2.run(14, lambda r: round(13.0 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    assert "no_target" not in [k for k, _ in events]
    assert len(calls) == 1  # cut at ratio x the set dose
    assert coord.autostop.last is None or coord.autostop._cut is not None  # noqa: SLF001
    assert coord.autostop._cut.target == 36.0  # noqa: SLF001
    assert coord.autostop._cut.dose_source == "set"  # noqa: SLF001


async def test_f3_ble_gap_same_brew_keeps_its_dose(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    scale, calls, _ = await _prepared_set_dose_brew(hass, entry, clock)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    first = coord.brew_tracker.start
    scale.disconnect()
    scale.gap(10.0)
    scale.connect()
    scale.status(DeviceState.TIMING)
    scale.run(14, lambda r: round(13.0 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    assert coord.brew_tracker.start == first
    assert "no_target" not in [k for k, _ in events]
    assert len(calls) == 1


async def test_f3_carried_shot_keeps_the_set_dose_and_shows_its_target(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """A gap beyond the park grace: a new tracker brew carries the shot
    ("Prepare brew" went off with the old brew). It is prepared with the
    old brew's set dose: cut at 36 g, the target shown is that one, no
    ``no_target``."""
    scale, calls, _ = await _prepared_set_dose_brew(hass, entry, clock)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    first = coord.brew_tracker.start
    scale.disconnect()
    scale.gap(35.0)
    scale.connect()
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t
    scale.run(0.6, lambda r: round(16.0 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    start = coord.brew_tracker.start
    assert start not in (None, first)
    assert not coord.brew_ready
    assert coord.autostop.brew_prepared(start)
    assert coord.autostop.target_for_dose(None, start) == {"target": 36.0, "target_source": "ratio"}
    scale.run(12, lambda r: round(17.2 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert "no_target" not in [k for k, _ in events]
    # Regular end: the carried brew shows the set dose (ratio) but its
    # 18 g were counted with the first brew already (one shot, one dose).
    total = coord.brews.coffee_total
    count = coord.brews.brew_count
    from test_features_050 import _stop_by_hand

    scale.frozen = scale.timer()
    scale.run(8, 37.0)
    await _stop_by_hand(hass, scale)
    stored = [b for b in coord.brews.brews if b["dose_source"] == "set"]
    assert [b["dose"] for b in stored][-1] == 18.0
    assert coord.brews.last["ratio"] is not None
    assert coord.brews.coffee_total == total
    assert coord.brews.brew_count == count + 1


async def test_f3_carried_shot_with_a_weighed_dose_shows_the_cut_target(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Weighed dose (it belonged to the old brew): the carried brew is cut
    at the old target at once, and the live/stored target is that one,
    never "no target"."""
    calls = await _setup_autostop(hass, entry, PLUG, 36.0)
    coord = entry.runtime_data
    events = _autostop_events(coord)
    scale = Scale(coord, clock)
    scale.calls = calls
    scale.weigh_dose(18.0)
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t
    scale.run(13.0, lambda r: max(0.0, round((r - 2.0) * 2.0, 1)), 2.0)
    first = coord.brew_tracker.start
    scale.disconnect()
    scale.gap(35.0)
    scale.connect()
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t
    scale.run(0.3, lambda r: round(23.0 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    start = coord.brew_tracker.start
    assert start not in (None, first)
    assert coord.autostop.target_for_dose(None, start)["target"] == 36.0
    scale.run(8, lambda r: round(23.6 + r * 2.0, 1), 2.0)
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert "no_target" not in [k for k, _ in events]
    assert coord.autostop.brew_target(start, None)["target"] == 36.0


# ------------------------------------------------------------------ F5


async def test_f5_removed_target_yield_is_told_once(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    from homeassistant.helpers import issue_registry as ir

    key = STOP_STORAGE_KEY.format(entry.entry_id)
    hass_storage[key] = {
        "version": 1, "minor_version": 5, "key": key, "data": copy.deepcopy(STORE_1_0_0B8),
    }
    await _setup(hass, entry)
    issue_id = f"target_yield_removed_{entry.entry_id}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None and issue.translation_key == "target_yield_removed"
    assert issue.translation_placeholders["grams"] == "40"
    assert issue.is_persistent and not issue.is_fixable
    assert "target_yield_removed" not in hass_storage[key]["data"]
    # Dismissed by the user: never again (not on the next start).
    ir.async_delete_issue(hass, DOMAIN, issue_id)
    await _restart(hass, entry)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_f5_no_issue_without_a_target_yield(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    from homeassistant.helpers import issue_registry as ir

    key = STOP_STORAGE_KEY.format(entry.entry_id)
    data = copy.deepcopy(STORE_1_0_0B8)
    data["settings"]["target_yield"] = 0.0
    hass_storage[key] = {"version": 1, "minor_version": 5, "key": key, "data": data}
    await _setup(hass, entry)
    assert ir.async_get(hass).async_get_issue(
        DOMAIN, f"target_yield_removed_{entry.entry_id}"
    ) is None


# ------------------------------------------------------------------ F6


async def test_f6_failing_restore_warns_once_then_recovers(
    hass: HomeAssistant, entry, no_ble, lovelace, tclock, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    await _setup_throttle(hass, entry)
    pump = Pump(hass)
    await _pump_left_low(hass, entry, pump)
    for _ in range(8):
        await _later(hass, 31.0)
    warnings = [
        r for r in caplog.records
        if r.levelno == logging.WARNING and "could not set" in r.getMessage()
    ]
    assert len(warnings) == 1
    pump.fail = False
    await _later(hass, 31.0)
    assert pump.percent == 100.0
    assert any(
        r.levelno == logging.INFO and "accepts commands again" in r.getMessage()
        for r in caplog.records
    )
