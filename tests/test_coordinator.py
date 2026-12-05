"""Coordinator error paths: advertisements, connect retries, Bleak errors and
timeouts during setup, stale disconnect callbacks, unload, status poll,
device-info requests and malformed notifications."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from bleak.exc import BleakError  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    async_fire_time_changed,
)
from test_connection import ConnectClient, _device  # noqa: E402
from test_integration import (  # noqa: E402
    FakeClient,
    Scale,
    _let_time_pass,
    _setup,
    _state,
    sensor_frame,
)

from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale.const import (  # noqa: E402
    ADVERTISEMENT_MAX_AGE,
    CHAR_UUID,
    CONNECT_RETRIES,
    CONNECT_RETRY_DELAY,
    DOMAIN,
    STATUS_POLL_INTERVAL,
)
from custom_components.difluid_scale.protocol import (  # noqa: E402
    CMD_GET_FIRMWARE,
    CMD_GET_MODEL,
    CMD_GET_SERIAL,
    CMD_GET_STATUS,
    CMD_INFO_FIRMWARE,
    CMD_INFO_MODEL,
    CMD_TIMER_STOP,
    FUNC_INFO,
    build_frame,
)

# Captured before the ``no_ble`` fixture replaces them on the class.
_REAL_ASYNC_START = coord_mod.DifluidCoordinator.async_start
_REAL_CLEAR_HISTORY = coord_mod.DifluidCoordinator._clear_advertisement_history


@pytest.fixture(autouse=True)
def no_setup_pauses():
    """The pauses between the setup steps are real time; the order of the steps
    is asserted in test_connection.py."""
    with (
        patch.object(coord_mod, "SETUP_DELAY", 0),
        patch.object(coord_mod, "SETUP_COMMAND_GAP", 0),
    ):
        yield


SERIAL_FRAMES = (
    build_frame(FUNC_INFO, 0, b"\x00" + b"68B6B")
    + build_frame(FUNC_INFO, 0, b"\x01" + b"32417")
    + build_frame(FUNC_INFO, 0, b"\x02" + b"B0000")
)
SERIAL = "68B6B32417B0000"


class _Recorder:
    """A provider listener that records every call it gets."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def on_connection(self, connected: bool) -> None:
        self.calls.append(("on_connection", connected))

# ------------------------------------------------------------ advertisements


def _service_info(age: float, now: float = 1000.0) -> Any:
    return type("Info", (), {"time": now - age, "rssi": -60})()


@pytest.mark.parametrize(
    ("info_age", "fresh"),
    [
        (None, False),  # nothing known
        (0.0, True),
        (ADVERTISEMENT_MAX_AGE, True),  # exactly at the limit still counts
        (ADVERTISEMENT_MAX_AGE + 1, False),
    ],
)
async def test_advertisement_freshness(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, info_age, fresh
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    info = None if info_age is None else _service_info(info_age)
    with (
        patch.object(coord_mod.bluetooth, "async_last_service_info", return_value=info),
        patch.object(coord_mod, "monotonic_time_coarse", return_value=1000.0),
    ):
        assert coord._advertisement_fresh() is fresh  # noqa: SLF001


@pytest.mark.parametrize("fresh", [True, False])
async def test_async_start_listens_and_connects_only_for_a_fresh_advertisement(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, fresh
) -> None:
    """HA starts while the scale is on: connect at once. A remembered stale
    advertisement is cleared instead, so the next one reaches the callback."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    cancel = MagicMock()
    connect = AsyncMock(return_value=True)
    with (
        patch.object(coord_mod.bluetooth, "async_register_callback", return_value=cancel) as register,
        patch.object(coord_mod.bluetooth, "async_clear_advertisement_history") as clear,
        patch.object(coord, "_advertisement_fresh", return_value=fresh),
        patch.object(coord, "_async_connect", connect),
        patch.object(
            coord_mod.DifluidCoordinator,
            "_clear_advertisement_history",
            _REAL_CLEAR_HISTORY,
        ),
    ):
        assert _REAL_ASYNC_START(coord) is cancel
        await hass.async_block_till_done()
    matcher = register.call_args.args[2]
    assert matcher["address"] == coord.address and matcher["connectable"] is True
    if fresh:
        connect.assert_awaited_once()
        clear.assert_not_called()
    else:
        connect.assert_not_awaited()
        clear.assert_called_once_with(hass, coord.address)


async def test_clear_advertisement_history_targets_this_scale(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    with patch.object(coord_mod.bluetooth, "async_clear_advertisement_history") as clear:
        _REAL_CLEAR_HISTORY(coord)
    clear.assert_called_once_with(hass, coord.address)


async def test_advertisement_connects_once_and_not_when_connected_or_connecting(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    release = asyncio.Event()
    started = asyncio.Event()
    attempts = 0

    async def _connect() -> bool:
        nonlocal attempts
        attempts += 1
        started.set()
        await release.wait()
        return True

    info = _service_info(0)
    with patch.object(coord, "_async_connect", _connect):
        coord._async_on_advertisement(info, None)  # noqa: SLF001
        coord._async_on_advertisement(info, None)  # second one while connecting
        await started.wait()
        assert attempts == 1 and coord._connecting  # noqa: SLF001
        release.set()
        # The connect runs as a config entry background task.
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not coord._connecting  # noqa: SLF001
        # Connected: the next advertisement does nothing.
        Scale(coord, clock)
        coord._async_on_advertisement(info, None)  # noqa: SLF001
        await hass.async_block_till_done()
    assert attempts == 1


async def test_advertisement_while_unloading_starts_no_connect(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    await coord.async_shutdown()
    assert coord.unloading
    with (
        patch.object(coord, "_async_connect", AsyncMock()) as connect,
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        coord._async_on_advertisement(_service_info(0), None)  # noqa: SLF001
        await hass.async_block_till_done()
    connect.assert_not_awaited()
    assert not coord._connecting  # noqa: SLF001
    assert "connect skipped (unloading=True" in caplog.text


# ------------------------------------------------------------ connect retry


async def test_failed_connect_retries_then_waits_for_the_next_advertisement(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    sleeps: list[float] = []

    async def _sleep(seconds: float) -> None:
        sleeps.append(seconds)

    connect = AsyncMock(return_value=False)
    with (
        patch.object(coord, "_async_connect", connect),
        patch.object(coord, "_advertisement_fresh", return_value=True),
        patch.object(coord, "_clear_advertisement_history") as clear,
        patch.object(coord_mod.asyncio, "sleep", _sleep),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        coord._connecting = True  # noqa: SLF001
        await coord._async_connect_with_retry()  # noqa: SLF001
    assert connect.await_count == 1 + CONNECT_RETRIES
    assert sleeps == [CONNECT_RETRY_DELAY] * CONNECT_RETRIES
    clear.assert_called_once_with()
    assert not coord._connecting  # noqa: SLF001
    assert "not connected, waiting for advertisement" in caplog.text


async def test_connect_retry_stops_when_the_advertisement_is_stale(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    connect = AsyncMock(return_value=False)
    with (
        patch.object(coord, "_async_connect", connect),
        patch.object(coord, "_advertisement_fresh", return_value=False),
        patch.object(coord, "_clear_advertisement_history") as clear,
        patch.object(coord_mod.asyncio, "sleep", AsyncMock()) as sleep,
    ):
        await coord._async_connect_with_retry()  # noqa: SLF001
    assert connect.await_count == 1
    sleep.assert_not_awaited()
    clear.assert_called_once_with()


async def test_connect_retry_stops_when_unloaded_meanwhile(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data

    async def _connect_then_unload() -> bool:
        await coord.async_shutdown()
        return False

    with (
        patch.object(coord, "_async_connect", _connect_then_unload),
        patch.object(coord, "_advertisement_fresh", return_value=True),
        patch.object(coord, "_clear_advertisement_history") as clear,
    ):
        coord._connecting = True  # noqa: SLF001
        await coord._async_connect_with_retry()  # noqa: SLF001
    clear.assert_not_called()  # an unloaded instance does not touch HA's history
    assert not coord._connecting  # noqa: SLF001


async def test_connect_retry_returns_after_success_and_keeps_history(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    connect = AsyncMock(side_effect=[False, True])
    with (
        patch.object(coord, "_async_connect", connect),
        patch.object(coord, "_advertisement_fresh", return_value=True),
        patch.object(coord, "_clear_advertisement_history") as clear,
        patch.object(coord_mod.asyncio, "sleep", AsyncMock()),
    ):
        coord._connecting = True  # noqa: SLF001
        await coord._async_connect_with_retry()  # noqa: SLF001
    assert connect.await_count == 2
    clear.assert_not_called()
    assert not coord._connecting  # noqa: SLF001


# ------------------------------------------------------------ connect itself


async def test_connect_skips_when_already_connected_or_unloading(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    establish = AsyncMock()
    with patch.object(coord_mod, "establish_connection", establish):
        scale = Scale(coord, clock)
        assert await coord._async_connect() is True  # noqa: SLF001
        assert coord._client is scale.client  # noqa: SLF001
        await coord.async_shutdown()
        coord._client = None  # noqa: SLF001
        assert await coord._async_connect() is True  # noqa: SLF001
    establish.assert_not_awaited()


async def test_connect_without_connectable_device_fails_quietly(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    establish = AsyncMock()
    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=None),
        patch.object(coord_mod, "establish_connection", establish),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        assert await coord._async_connect() is False  # noqa: SLF001
    establish.assert_not_awaited()
    assert not coord.connected
    assert "no connectable BLE device" in caplog.text


@pytest.mark.parametrize("error", [BleakError("no gatt"), TimeoutError("slow")])
async def test_establish_connection_errors_fail_without_connection(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog, error
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()),
        patch.object(coord_mod, "establish_connection", AsyncMock(side_effect=error)),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        assert await coord._async_connect() is False  # noqa: SLF001
    assert coord._client is None and not coord.connected  # noqa: SLF001
    assert coord._cancel_poll is None  # noqa: SLF001
    assert f"connect failed: {error}" in caplog.text
    assert _state(hass, "binary_sensor.microbalance_connected") == "off"


@pytest.mark.parametrize("failing_step", ["start_notify", "write"])
@pytest.mark.parametrize("error", [BleakError("gatt 133"), TimeoutError("slow")])
@pytest.mark.parametrize("disconnect_fails", [False, True])
async def test_disconnect_during_setup_leaves_no_connection(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog,
    failing_step, error, disconnect_fails,
) -> None:
    """The link drops while subscribing or writing: no client is kept, no poll
    starts, the entities say unavailable and a failing disconnect is ignored."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    client = ConnectClient()
    after = AsyncMock()
    listener = _Recorder()
    coord.provider.add_listener(listener)
    listeners_called: list[int] = []
    coord.async_add_listener(lambda: listeners_called.append(1))

    async def _boom(*_args, **_kwargs) -> None:
        raise error

    if failing_step == "start_notify":
        client.hook = _boom
    else:
        client.write_gatt_char = _boom
    if disconnect_fails:
        client.disconnect = AsyncMock(side_effect=BleakError("already gone"))
    else:
        client.disconnect = AsyncMock()
    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
        patch.object(coord, "_async_after_connect", after),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        assert await coord._async_connect() is False  # noqa: SLF001
    assert coord._client is None and not coord.connected  # noqa: SLF001
    assert coord._cancel_poll is None  # noqa: SLF001
    client.disconnect.assert_awaited_once()
    after.assert_not_called()
    assert f"setup after connect failed: {error}" in caplog.text
    assert _state(hass, "binary_sensor.microbalance_connected") == "off"
    assert listener.calls == []  # nobody was told about a connection
    assert listeners_called  # the entities were told about the failure


class _ShutdownOnWrite(ConnectClient):
    """Unloads the coordinator while its ``index``-th write is under way."""

    def __init__(self, coord: coord_mod.DifluidCoordinator, index: int) -> None:
        super().__init__()
        self.coord = coord
        self.index = index

    async def write_gatt_char(self, char: str, data: bytes, response: bool) -> None:
        await super().write_gatt_char(char, data, response)
        if len(self.written) == self.index:
            await self.coord.async_shutdown()


@pytest.mark.parametrize("when", ["before_subscribe", "first_write", "last_write"])
async def test_unload_during_the_setup_steps_releases_the_client_and_starts_nothing(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, when
) -> None:
    """Unload in the pause before a step or while the last write is under way:
    the client is released, no poll starts, nobody hears of a connection and
    the settings are not read."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    listener = _Recorder()
    coord.provider.add_listener(listener)
    client = _ShutdownOnWrite(coord, {"first_write": 1, "last_write": 2}.get(when, 99))

    async def _sleep(_seconds: float) -> None:
        if when == "before_subscribe" and not coord.unloading:
            await coord.async_shutdown()

    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
        patch.object(coord, "_async_after_connect") as after,
        patch.object(coord_mod.asyncio, "sleep", _sleep),
    ):
        assert await coord._async_connect() is True  # noqa: SLF001
    assert coord.unloading
    assert not client.is_connected
    assert coord._client is None and coord._cancel_poll is None  # noqa: SLF001
    after.assert_not_called()
    assert listener.calls == []
    assert len(client.written) == {"before_subscribe": 0, "first_write": 1, "last_write": 2}[when]


@pytest.mark.parametrize("disconnect_fails", [False, True])
async def test_unload_while_connecting_survives_a_failing_disconnect(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog, disconnect_fails
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    client = ConnectClient()
    client.disconnect = AsyncMock(
        side_effect=BleakError("link lost") if disconnect_fails else None
    )

    async def _establish(*_args, **_kwargs):
        await coord.async_shutdown()
        return client

    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()),
        patch.object(coord_mod, "establish_connection", _establish),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        assert await coord._async_connect() is True  # noqa: SLF001
    client.disconnect.assert_awaited_once()
    assert coord._client is None  # noqa: SLF001
    assert ("error during disconnect: link lost" in caplog.text) is disconnect_fails


# ---------------------------------------------------------- shutdown, update


async def test_shutdown_ignores_a_bleak_error_on_disconnect_and_runs_once(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.client.disconnect = AsyncMock(side_effect=BleakError("link lost"))
    assert not coord.unloading
    with caplog.at_level(logging.DEBUG, logger=coord_mod.__name__):
        await coord.async_shutdown()
        await coord.async_shutdown()  # registered twice: the second is a no-op
    assert coord.unloading and coord._client is None  # noqa: SLF001
    scale.client.disconnect.assert_awaited_once()
    assert "error during disconnect: link lost" in caplog.text


async def test_refresh_keeps_the_pushed_data(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Push-only: a refresh neither fetches nor changes anything."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock).run(0.1, 12.3)
    before = coord.data
    await coord.async_refresh()
    assert coord.last_update_success and coord.data is before
    assert _state(hass, "sensor.microbalance_weight") == "12.3"


async def test_device_id_is_none_without_a_registered_device(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    registry = dr.async_get(hass)
    (device,) = dr.async_entries_for_config_entry(registry, entry.entry_id)
    assert coord.device_id() == device.id
    registry.async_remove_device(device.id)
    assert coord.device_id() is None


# --------------------------------------------------------------- disconnects


async def test_disconnect_callback_from_another_thread_is_handled_in_the_loop(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Bleak calls the callback off the event loop; the scale goes unavailable."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.run(0.1, 5.0)
    assert _state(hass, "binary_sensor.microbalance_connected") == "on"
    await hass.async_add_executor_job(coord._on_disconnected, scale.client)  # noqa: SLF001
    await hass.async_block_till_done()
    assert not coord.connected
    assert _state(hass, "binary_sensor.microbalance_connected") == "off"
    assert _state(hass, "sensor.microbalance_weight") == "unavailable"


async def test_stale_disconnect_callback_does_not_drop_the_new_connection(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    old = scale.client
    scale.connect()  # the scale came back: a new client is in place
    new = scale.client
    coord._async_handle_disconnect(old)  # noqa: SLF001
    assert coord._client is new and coord.connected  # noqa: SLF001
    assert new.is_connected and old.is_connected  # nobody was disconnected


async def test_disconnect_clears_the_advertisement_history(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """After a quick power cycle the scale advertises the same data again; HA
    must not drop it as a duplicate, or the scale never reconnects."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    with (
        patch.object(coord_mod.bluetooth, "async_clear_advertisement_history") as clear,
        patch.object(
            coord_mod.DifluidCoordinator,
            "_clear_advertisement_history",
            _REAL_CLEAR_HISTORY,
        ),
    ):
        scale.disconnect()
    clear.assert_called_once_with(hass, coord.address)


async def test_failed_setup_tells_the_entities(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The client is attached during setup. When a step fails, the listeners
    hear of it, so no entity keeps a state that assumed the link."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    updates: list[int] = []
    coord.async_add_listener(lambda: updates.append(1))
    client = ConnectClient()
    client.write_gatt_char = AsyncMock(side_effect=BleakError("gatt 133"))
    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
    ):
        assert await coord._async_connect() is False  # noqa: SLF001
    assert updates == [1]


def _half_frames() -> tuple[bytes, bytes]:
    frame = sensor_frame(5.0, 0.0, 0)
    return frame[:6], frame[6:]


async def test_a_half_frame_before_a_disconnect_does_not_join_a_later_packet(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    first, second = _half_frames()
    coord._on_notification(None, bytearray(first))  # noqa: SLF001
    scale.disconnect()
    scale.connect()
    coord._on_notification(None, bytearray(second))  # noqa: SLF001
    assert coord.data.sensor is None  # no weight came out of the two halves
    # The same two halves without a disconnect in between are one frame.
    coord._on_notification(None, bytearray(first))  # noqa: SLF001
    coord._on_notification(None, bytearray(second))  # noqa: SLF001
    assert coord.data.sensor is not None


async def test_a_half_frame_from_a_failed_setup_does_not_join_the_next_connection(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """A packet arrives, then a setup step fails (no disconnect callback). The
    next connection starts with an empty buffer."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    first, second = _half_frames()
    bad = ConnectClient()

    async def _half_then_fail() -> None:
        coord._on_notification(None, bytearray(first))  # noqa: SLF001
        raise BleakError("gatt 133")

    bad.hook = _half_then_fail
    good = ConnectClient()
    with (
        patch.object(coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()),
        patch.object(
            coord_mod, "establish_connection", AsyncMock(side_effect=[bad, good])
        ),
        patch.object(coord, "_async_after_connect", AsyncMock()),
    ):
        assert await coord._async_connect() is False  # noqa: SLF001
        assert await coord._async_connect() is True  # noqa: SLF001
    coord._on_notification(None, bytearray(second))  # noqa: SLF001
    assert coord.data.sensor is None
    coord._stop_poll()  # noqa: SLF001


async def test_a_partial_serial_is_dropped_with_the_connection(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Packets of a serial that arrived before a disconnect do not complete
    with a packet of a later connection, also while a request is waiting."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    future = coord.hass.loop.create_future()
    coord._info_waiters[coord_mod.INFO_SERIAL] = future  # noqa: SLF001
    coord._on_notification(None, bytearray(SERIAL_FRAMES[:24]))  # noqa: SLF001
    assert not future.done()
    scale.disconnect()
    scale.connect()
    coord._on_notification(None, bytearray(SERIAL_FRAMES[24:]))  # noqa: SLF001
    assert not future.done()


async def test_an_unchanged_status_writes_no_state(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The status is polled every 5 minutes; only a change reaches the
    listeners (and so the state machine)."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    updates: list[int] = []
    coord.async_add_listener(lambda: updates.append(1))
    scale.status(5)
    assert updates == [1]
    scale.status(5)
    assert updates == [1]
    scale.status(10)
    assert updates == [1, 1]


# ---------------------------------------------------------------- status poll


async def test_status_poll_asks_for_the_status_every_interval_until_disconnect(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    coord._start_poll()  # noqa: SLF001
    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + STATUS_POLL_INTERVAL + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert scale.client.written == [CMD_GET_STATUS]
    scale.disconnect()
    assert coord._cancel_poll is None  # noqa: SLF001
    async_fire_time_changed(hass, now + 2 * STATUS_POLL_INTERVAL + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert scale.client.written == [CMD_GET_STATUS]  # nothing after the disconnect


async def test_status_poll_does_nothing_when_not_connected(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    with patch.object(coord, "_async_write", AsyncMock()) as write:
        await coord._async_poll_status(dt_util.utcnow())  # noqa: SLF001
    write.assert_not_awaited()


async def test_status_poll_write_error_is_only_logged(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.client.write_gatt_char = AsyncMock(side_effect=BleakError("write busy"))
    with caplog.at_level(logging.DEBUG, logger=coord_mod.__name__):
        await coord._async_poll_status(dt_util.utcnow())  # noqa: SLF001
    assert coord.connected
    assert "status poll failed" in caplog.text and "write busy" in caplog.text


# ------------------------------------------------------------------- writes


@pytest.mark.parametrize("error", [BleakError("write busy"), TimeoutError("slow")])
async def test_write_errors_become_a_translated_home_assistant_error(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, error
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.client.write_gatt_char = AsyncMock(side_effect=error)
    with pytest.raises(HomeAssistantError) as err:
        await coord.async_send(CMD_TIMER_STOP)
    assert err.value.translation_domain == DOMAIN
    assert err.value.translation_key == "write_failed"
    assert err.value.translation_placeholders == {"error": str(error)}
    assert err.value.__cause__ is error
    scale.client.write_gatt_char.assert_awaited_once_with(
        CHAR_UUID, CMD_TIMER_STOP, response=True
    )


async def test_write_without_link_raises_not_connected(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    with pytest.raises(HomeAssistantError) as err:
        await coord.async_send(CMD_TIMER_STOP)
    assert err.value.translation_key == "not_connected"
    scale = Scale(coord, clock)
    scale.client.is_connected = False  # the link dropped, callback not yet seen
    with pytest.raises(HomeAssistantError) as err:
        await coord.async_send(CMD_TIMER_STOP)
    assert err.value.translation_key == "not_connected"
    assert scale.client.written == []


async def test_stop_timer_still_succeeds_when_the_status_request_fails(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """The stop went out; only the follow-up status request fails."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    sent: list[bytes] = []

    async def _write(_char: str, data: bytes, response: bool) -> None:
        sent.append(bytes(data))
        if bytes(data) == CMD_GET_STATUS:
            raise BleakError("busy")

    scale.client.write_gatt_char = _write
    await coord.async_stop_timer()
    assert sent == [CMD_TIMER_STOP, CMD_GET_STATUS]


async def test_stop_timer_raises_when_the_stop_itself_fails(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    with pytest.raises(HomeAssistantError) as err:
        await coord.async_stop_timer()
    assert err.value.translation_key == "not_connected"


async def test_request_status_times_out_with_none(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)

    assert await coord.async_request_status(timeout=0) is None
    assert scale.client.written == [CMD_GET_STATUS]


# --------------------------------------------------------------- device info


class InfoClient(FakeClient):
    """Answers the device-info requests like the scale does."""

    def __init__(self, coord: coord_mod.DifluidCoordinator, answers: dict[bytes, bytes]):
        super().__init__()
        self.coord = coord
        self.answers = answers

    async def write_gatt_char(self, _char: str, data: bytes, response: bool) -> None:
        await super().write_gatt_char(_char, data, response)
        if (reply := self.answers.get(bytes(data))) is not None:
            self.coord._on_notification(None, bytearray(reply))  # noqa: SLF001


def _answers(model: str | None, firmware: str | None) -> dict[bytes, bytes]:
    answers = {CMD_GET_SERIAL: SERIAL_FRAMES}
    if model is not None:
        answers[CMD_GET_MODEL] = build_frame(FUNC_INFO, CMD_INFO_MODEL, model.encode())
    if firmware is not None:
        answers[CMD_GET_FIRMWARE] = build_frame(
            FUNC_INFO, CMD_INFO_FIRMWARE, firmware.encode() + b"\x00"
        )
    return answers


def _device_entry(hass: HomeAssistant, entry) -> dr.DeviceEntry:
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return device


@pytest.mark.parametrize(
    ("model", "firmware"), [("DFT-S101", "V326"), ("OTHER-MODEL", "V320")]
)
async def test_device_info_fills_the_device_registry_and_updates_changes(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, model, firmware
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord._client = InfoClient(coord, _answers(model, firmware))  # noqa: SLF001
    await coord._async_after_connect()  # noqa: SLF001
    device = _device_entry(hass, entry)
    assert coord.device_info == {"serial": SERIAL, "model": model, "firmware": firmware}
    assert (device.serial_number, device.model_id, device.sw_version) == (
        SERIAL, model, firmware,
    )
    # A firmware update over the vendor app: read again on the next connect.
    coord._client = InfoClient(coord, _answers(model, "V999"))  # noqa: SLF001
    await coord._async_after_connect()  # noqa: SLF001
    device = _device_entry(hass, entry)
    assert device.sw_version == "V999"
    assert (device.serial_number, device.model_id) == (SERIAL, model)  # read once only


async def test_unchanged_device_info_does_not_touch_the_registry(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord._client = InfoClient(coord, _answers("DFT-S101", "V326"))  # noqa: SLF001
    await coord._async_after_connect()  # noqa: SLF001
    registry = dr.async_get(hass)
    with patch.object(registry, "async_update_device") as update:
        coord._client = InfoClient(coord, _answers("DFT-S101", "V326"))  # noqa: SLF001
        await coord._async_after_connect()  # noqa: SLF001
    update.assert_not_called()


async def test_device_info_requests_that_time_out_leave_the_registry_alone(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    """Old firmware that does not answer: every request times out, the setup
    goes on, nothing is written and no waiter is left behind."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord._client = InfoClient(coord, {})  # noqa: SLF001
    before = _device_entry(hass, entry)
    with (
        patch.object(coord_mod, "INFO_TIMEOUT", 0),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        await coord._async_after_connect()  # noqa: SLF001
    assert coord.device_info == {}
    assert coord._info_waiters == {}  # noqa: SLF001
    for key in ("serial", "model", "firmware"):
        assert f"no {key} response" in caplog.text
    after = _device_entry(hass, entry)
    assert (after.serial_number, after.model_id, after.sw_version) == (
        before.serial_number, before.model_id, before.sw_version,
    )


async def test_partial_device_info_updates_only_what_was_answered(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord._client = InfoClient(coord, _answers(None, "V326"))  # noqa: SLF001
    with patch.object(coord_mod, "INFO_TIMEOUT", 0):
        await coord._async_after_connect()  # noqa: SLF001
    device = _device_entry(hass, entry)
    assert coord.device_info == {"serial": SERIAL, "firmware": "V326"}
    assert device.model_id is None and device.sw_version == "V326"


async def test_device_info_without_a_registry_device_is_kept_but_not_written(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    registry = dr.async_get(hass)
    registry.async_remove_device(_device_entry(hass, entry).id)
    coord._client = InfoClient(coord, _answers("DFT-S101", "V326"))  # noqa: SLF001
    with patch.object(registry, "async_update_device") as update:
        await coord._async_after_connect()  # noqa: SLF001
    assert coord.device_info["firmware"] == "V326"
    update.assert_not_called()


async def test_failed_settings_read_skips_the_device_info(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    """Disconnect right after setup: reading the settings fails, the best
    effort stops there and nothing raises."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    fetch = AsyncMock()
    with (
        patch.object(coord, "_async_fetch_device_info", fetch),
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        await coord._async_after_connect()  # noqa: SLF001  (no client)
    fetch.assert_not_awaited()
    assert "reading setting" in caplog.text and "failed" in caplog.text


async def test_failed_device_info_write_stops_the_requests(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.client.write_gatt_char = AsyncMock(side_effect=BleakError("busy"))
    registry = dr.async_get(hass)
    with (
        patch.object(registry, "async_update_device") as update,
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
    ):
        await coord._async_fetch_device_info()  # noqa: SLF001
    assert scale.client.write_gatt_char.await_count == 1  # no further request
    assert coord.device_info == {} and coord._info_waiters == {}  # noqa: SLF001
    assert "serial request failed" in caplog.text
    update.assert_not_called()


async def test_info_responses_without_a_waiter_or_of_another_kind_are_ignored(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    coord._on_notification(  # noqa: SLF001
        None, bytearray(build_frame(FUNC_INFO, CMD_INFO_MODEL, b"DFT-S101"))
    )  # nobody asked
    coord._on_notification(None, bytearray(build_frame(FUNC_INFO, 9, b"zz")))  # noqa: SLF001
    coord._on_notification(None, bytearray(SERIAL_FRAMES))  # noqa: SLF001
    assert coord.device_info == {}


# ---------------------------------------------------------------- notifications


async def test_unknown_frame_is_only_logged(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    before = coord.data
    with caplog.at_level(logging.DEBUG, logger=coord_mod.__name__):
        coord._on_notification(None, bytearray(build_frame(9, 7, b"\x01\x02")))  # noqa: SLF001
    assert "unknown frame func=9 cmd=7 data=0102" in caplog.text
    assert coord.data.sensor is before.sensor and coord.data.status is before.status


async def test_notification_that_cannot_be_split_is_dropped_with_an_error_log(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog, freezer
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.run(0.1, 7.0)
    with (
        patch.object(coord._buffer, "feed", side_effect=ValueError("bad buffer")),  # noqa: SLF001
        patch.object(coord._buffer, "clear") as clear,  # noqa: SLF001
        caplog.at_level(logging.ERROR, logger=coord_mod.__name__),
    ):
        coord._on_notification(None, bytearray(sensor_frame(99.0, 0.0, 0)))  # noqa: SLF001
    clear.assert_called_once_with()
    assert "could not split notification" in caplog.text and "bad buffer" in caplog.text
    assert _state(hass, "sensor.microbalance_weight") == "7.0"  # last good value stays
    scale.run(0.1, 8.0)  # and the next notification is handled again
    await _let_time_pass(hass, freezer)  # a second weight within 0.5 s waits
    assert _state(hass, "sensor.microbalance_weight") == "8.0"
