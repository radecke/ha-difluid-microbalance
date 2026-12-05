"""Buttons, select, switches and sensor attributes: what a press or a change
writes to the scale, what the entity shows afterwards, and the failure cases."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from unittest.mock import AsyncMock, patch  # noqa: E402

from bleak.exc import BleakError  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from test_integration import FakeClient, Scale, _setup, _state, sensor_frame, status_frame  # noqa: E402

from custom_components.difluid_scale import button as button_mod  # noqa: E402
from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale.protocol import (  # noqa: E402
    CMD_DEVICE_STATUS,
    CMD_GET_STATUS,
    CMD_SETTINGS_AUTO_DETECT_TIMING,
    CMD_SETTINGS_AUTO_STOP_TIMING,
    CMD_SETTINGS_WEIGHT_UNIT,
    CMD_TARE,
    CMD_TIMER_START,
    CMD_TIMER_STOP,
    FUNC_DEVICE,
    FUNC_SETTINGS,
    DeviceState,
    build_frame,
    build_set_setting,
)

PAUSE, IDLE, READY, TIMING = (
    DeviceState.TIMER_PAUSE,
    DeviceState.IDLE,
    DeviceState.TIMER_READY,
    DeviceState.TIMING,
)
# The timer cycle as observed on the scale (see button.py): a DLink click moves
# IDLE -> TIMER_READY -> TIMING and TIMER_PAUSE -> IDLE; a DLink press pauses.
CLICK_CYCLE = {IDLE: READY, READY: TIMING, PAUSE: IDLE}


class CycleClient(FakeClient):
    """A scale with a timer: answers status requests, follows the clicks."""

    def __init__(self, coord: coord_mod.DifluidCoordinator, state: DeviceState,
                 stuck: bool = False) -> None:
        super().__init__()
        self.coord = coord
        self.state = state
        self.stuck = stuck  # ignores the key presses (e.g. a locked scale)

    async def write_gatt_char(self, _char: str, data: bytes, response: bool) -> None:
        data = bytes(data)
        self.written.append(data)
        if data == CMD_TIMER_START and not self.stuck:
            self.state = CLICK_CYCLE.get(self.state, self.state)
        elif data == CMD_TIMER_STOP and not self.stuck and self.state == TIMING:
            self.state = PAUSE
        elif data == CMD_GET_STATUS:
            self.coord._on_notification(  # noqa: SLF001
                None, bytearray(status_frame(self.state))
            )


class _AsyncioWithoutPause:
    """The ``asyncio`` module as ``button.py`` sees it, with a ``sleep`` that
    returns at once. Everything else passes through, so the patch reaches only
    the button module and not ``asyncio.sleep`` of Home Assistant or the loop."""

    def __init__(self) -> None:
        self.sleep = AsyncMock()  # one mock per instance, so per test

    def __getattr__(self, name: str):  # noqa: ANN204
        return getattr(asyncio, name)


@pytest.fixture(autouse=True)
def no_button_pauses():
    """The 0.3 s pause between key presses is real time."""
    with patch.object(button_mod, "asyncio", _AsyncioWithoutPause()) as shim:
        yield shim.sleep


async def test_the_pause_patch_leaves_the_event_loop_alone(hass: HomeAssistant) -> None:
    """``async_block_till_done`` still runs callbacks that are due."""
    assert asyncio.sleep is not button_mod.asyncio.sleep
    seen: list[int] = []
    hass.loop.call_soon(seen.append, 1)
    await hass.async_block_till_done()
    assert seen == [1]


async def _scale(hass, entry, clock, state: DeviceState, stuck: bool = False) -> CycleClient:
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    client = CycleClient(coord, state, stuck)
    coord._client = client  # noqa: SLF001
    return client


async def _press(hass: HomeAssistant, entity: str) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": f"button.microbalance_{entity}"}, blocking=True
    )


# ------------------------------------------------------------------ buttons


async def test_tare_button_sends_the_power_click(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    client = await _scale(hass, entry, clock, IDLE)
    await _press(hass, "tare")
    assert client.written == [CMD_TARE]


@pytest.mark.parametrize("entity", ["tare", "start_timer", "stop_timer", "reset_timer"])
async def test_buttons_are_unavailable_without_the_scale(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, entity
) -> None:
    await _setup(hass, entry)
    assert _state(hass, f"button.microbalance_{entity}") == "unavailable"
    scale = Scale(entry.runtime_data, clock)
    scale.status(IDLE)  # the scale connects: first frame makes them available
    assert _state(hass, f"button.microbalance_{entity}") == "unknown"


@pytest.mark.parametrize(
    ("start", "clicks"),
    [(TIMING, 0), (READY, 1), (IDLE, 2), (PAUSE, 3)],  # PAUSE -> IDLE -> READY -> TIMING
)
async def test_start_timer_clicks_until_the_scale_reports_timing(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, start, clicks
) -> None:
    client = await _scale(hass, entry, clock, start)
    await _press(hass, "start_timer")
    assert client.state == TIMING
    assert client.written.count(CMD_TIMER_START) == clicks
    assert CMD_TIMER_STOP not in client.written
    assert _state(hass, "sensor.microbalance_device_state") == "timing"
    # every click is checked against the reported state before the next one
    assert client.written == [CMD_GET_STATUS] + [CMD_TIMER_START, CMD_GET_STATUS] * clicks


async def test_timer_clicks_are_paused_by_0_3_seconds_each(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, no_button_pauses
) -> None:
    """Click, pause of 0.3 s, then the status request; the next click only
    after the pause."""
    client = await _scale(hass, entry, clock, IDLE)
    pause = ("pause", 0.3)
    no_button_pauses.side_effect = lambda seconds: client.written.append(("pause", seconds))
    await _press(hass, "start_timer")
    assert client.written == [
        CMD_GET_STATUS,
        CMD_TIMER_START, pause, CMD_GET_STATUS,
        CMD_TIMER_START, pause, CMD_GET_STATUS,
    ]  # fmt: skip


async def test_reset_pauses_0_3_seconds_after_stopping_a_running_timer(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, no_button_pauses
) -> None:
    client = await _scale(hass, entry, clock, TIMING)
    pause = ("pause", 0.3)
    no_button_pauses.side_effect = lambda seconds: client.written.append(("pause", seconds))
    await _press(hass, "reset_timer")
    writes = [w for w in client.written if w != CMD_GET_STATUS]
    assert writes == [CMD_TIMER_STOP, pause, CMD_TIMER_START, pause]


@pytest.mark.parametrize("button", ["start_timer", "reset_timer"])
async def test_timer_buttons_give_up_after_four_clicks_with_the_last_state(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, button
) -> None:
    """A scale that ignores the key: report the state it is in, never click on
    forever."""
    client = await _scale(hass, entry, clock, PAUSE, stuck=True)
    with pytest.raises(HomeAssistantError) as err:
        await _press(hass, button)
    assert err.value.translation_key == "timer_state"
    assert err.value.translation_placeholders == {"state": str(int(PAUSE))}
    assert client.written.count(CMD_TIMER_START) == button_mod._MAX_CLICKS  # noqa: SLF001


@pytest.mark.parametrize(
    ("start", "stops", "clicks"),
    [(IDLE, 0, 0), (TIMING, 1, 1), (PAUSE, 0, 1)],
)
async def test_reset_timer_brings_the_scale_back_to_idle(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, start, stops, clicks
) -> None:
    client = await _scale(hass, entry, clock, start)
    await _press(hass, "reset_timer")
    assert client.state == IDLE
    assert client.written.count(CMD_TIMER_STOP) == stops  # a running timer is paused first
    assert client.written.count(CMD_TIMER_START) == clicks
    assert _state(hass, "sensor.microbalance_device_state") == "idle"


async def test_reset_timer_stops_a_running_timer_before_the_first_click(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    client = await _scale(hass, entry, clock, TIMING)
    await _press(hass, "reset_timer")
    writes = [w for w in client.written if w != CMD_GET_STATUS]
    assert writes == [CMD_TIMER_STOP, CMD_TIMER_START]


async def test_timer_button_aborts_when_a_status_request_fails_midway(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The write of the click works, the status request after it fails: the
    error reaches the user and no further click is sent blind."""
    client = await _scale(hass, entry, clock, IDLE)
    real_write = client.write_gatt_char
    calls = 0

    async def _write(char: str, data: bytes, response: bool) -> None:
        nonlocal calls
        calls += 1
        if calls == 3:  # status, click, status (fails)
            raise BleakError("busy")
        await real_write(char, data, response)

    client.write_gatt_char = _write
    with pytest.raises(HomeAssistantError) as err:
        await _press(hass, "start_timer")
    assert err.value.translation_key == "write_failed"
    assert client.written.count(CMD_TIMER_START) == 1


async def test_every_test_gets_a_fresh_pause_mock(no_button_pauses: AsyncMock) -> None:
    """No call count carries over from an earlier test. This holds when the test
    runs alone: two shims never share a ``sleep`` mock."""
    first, second = _AsyncioWithoutPause(), _AsyncioWithoutPause()
    assert first.sleep is not second.sleep
    assert no_button_pauses is button_mod.asyncio.sleep
    assert no_button_pauses is not first.sleep
    no_button_pauses.assert_not_awaited()


# ------------------------------------------------------------------- select


async def test_unit_select_starts_unknown_and_follows_the_scale(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    entity = "select.microbalance_weight_unit"
    assert _state(hass, entity) == "unavailable"
    scale.status(DeviceState.IDLE)
    assert _state(hass, entity) == "unknown"  # connected, unit not reported yet
    scale.run(0.1, 20.0)  # a sensor frame reports the unit it displays (gram)
    assert _state(hass, entity) == "gram"
    scale.coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(1.270, 0.0, 0, unit=1, scale=1000))
    )
    assert _state(hass, entity) == "ounce"


async def test_unit_select_with_an_unknown_unit_value_shows_unknown(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.run(0.1, 20.0)
    scale.coord._on_notification(None, bytearray(sensor_frame(1.0, 0.0, 0, unit=7)))  # noqa: SLF001
    assert _state(hass, "select.microbalance_weight_unit") == "unknown"


@pytest.mark.parametrize(("option", "value"), [("gram", 0), ("ounce", 1), ("gering", 2)])
async def test_unit_select_writes_the_setting_and_shows_the_echo(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, option, value
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.status(DeviceState.IDLE)
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.microbalance_weight_unit", "option": option},
        blocking=True,
    )
    assert scale.client.written == [build_set_setting(CMD_SETTINGS_WEIGHT_UNIT, value)]
    # the state follows the scale's answer, not the request
    assert _state(hass, "select.microbalance_weight_unit") == "unknown"
    coord._on_notification(  # noqa: SLF001
        None, bytearray(build_frame(FUNC_SETTINGS, CMD_SETTINGS_WEIGHT_UNIT, bytes((value,))))
    )
    assert _state(hass, "select.microbalance_weight_unit") == option


async def test_unit_select_write_error_reaches_the_caller(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.client.write_gatt_char = AsyncMock(side_effect=TimeoutError("slow"))
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "select", "select_option",
            {"entity_id": "select.microbalance_weight_unit", "option": "ounce"},
            blocking=True,
        )
    assert err.value.translation_key == "write_failed"


# ----------------------------------------------------------------- switches

SWITCHES = [
    ("switch.microbalance_auto_timer_start", CMD_SETTINGS_AUTO_DETECT_TIMING),
    ("switch.microbalance_auto_timer_stop", CMD_SETTINGS_AUTO_STOP_TIMING),
]


@pytest.mark.parametrize(("entity", "cmd"), SWITCHES)
async def test_setting_switch_follows_the_scale_and_writes_on_and_off(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, entity, cmd
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    assert _state(hass, entity) == "unavailable"  # scale off
    scale = Scale(coord, clock)
    scale.run(0.1, 0.0)  # a frame makes the entities update after the connect
    assert _state(hass, entity) == "unknown"  # setting not read yet
    for service, value, shown in (("turn_on", 1, "on"), ("turn_off", 0, "off")):
        await hass.services.async_call("switch", service, {"entity_id": entity}, blocking=True)
        assert scale.client.written[-1] == build_set_setting(cmd, value)
        coord._on_notification(  # noqa: SLF001
            None, bytearray(build_frame(FUNC_SETTINGS, cmd, bytes((value,))))
        )
        assert _state(hass, entity) == shown


async def test_switches_are_independent_and_write_errors_reach_the_caller(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.run(0.1, 0.0)
    coord._on_notification(  # noqa: SLF001
        None, bytearray(build_frame(FUNC_SETTINGS, CMD_SETTINGS_AUTO_DETECT_TIMING, b"\x01"))
    )
    assert _state(hass, SWITCHES[0][0]) == "on" and _state(hass, SWITCHES[1][0]) == "unknown"
    scale.client.write_gatt_char = AsyncMock(side_effect=BleakError("busy"))
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": SWITCHES[0][0]}, blocking=True
        )
    assert err.value.translation_key == "write_failed"
    assert _state(hass, SWITCHES[0][0]) == "on"  # unchanged until the scale says so


# ------------------------------------------------------------------- sensor


@pytest.mark.parametrize(
    ("unit", "scale_factor", "weight", "scale_unit", "grams"),
    [
        (0, 10, 36.4, "gram", "36.4"),
        (1, 1000, 1.27, "ounce", "36.0"),
        (2, 10, 12.3, "gering", "unknown"),  # no documented gram conversion
        (7, 10, 5.0, "unknown_7", "unknown"),  # a unit this code does not know
    ],
)
async def test_weight_sensor_attributes_name_the_display_unit(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, unit, scale_factor, weight, scale_unit, grams
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(weight, 0.0, 0, unit=unit, scale=scale_factor))
    )
    state = hass.states.get("sensor.microbalance_weight")
    assert state is not None and state.state == grams
    assert state.attributes["scale_unit"] == scale_unit
    assert state.attributes["scale_value"] == weight


async def test_battery_sensor_attributes_show_charging_state_and_raw_status(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    data = bytes((IDLE, 55, 1, 0, 0, 0, 0, 0))
    scale.coord._on_notification(  # noqa: SLF001
        None, bytearray(build_frame(FUNC_DEVICE, CMD_DEVICE_STATUS, data))
    )
    state = hass.states.get("sensor.microbalance_battery")
    assert state is not None and state.state == "55"
    assert state.attributes["charging"] is True
    assert state.attributes["device_state"] == "idle"
    assert state.attributes["raw_status"] == data.hex(" ")


async def test_device_state_sensor_shows_unknown_for_an_undocumented_state(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """A state value that is not in the protocol is no valid enum option: the
    sensor shows unknown (no error), the battery attribute keeps the number."""
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.status(IDLE)
    assert _state(hass, "sensor.microbalance_device_state") == "idle"
    scale.status(99)
    assert _state(hass, "sensor.microbalance_device_state") == "unknown"
    battery = hass.states.get("sensor.microbalance_battery")
    assert battery is not None and battery.attributes["device_state"] == "unknown_99"
