"""The scale-provider (contract 1.0): registration, events per frame, timer
state, connection, commands, unregistration. DiFluid imports nothing from
Coffee Assistant: the consumer here is a plain duck-typed listener."""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant, callback  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers.dispatcher import async_dispatcher_connect  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402
from test_connection import ConnectClient, _device  # noqa: E402
from test_integration import Scale, _setup, sensor_frame  # noqa: E402

from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale.const import DOMAIN  # noqa: E402
from custom_components.difluid_scale.protocol import (  # noqa: E402
    CMD_GET_STATUS,
    CMD_SETTINGS_AUTO_STOP_TIMING,
    CMD_TARE,
    CMD_TIMER_STOP,
    FUNC_SETTINGS,
    DeviceState,
    WeightUnit,
    build_frame,
)
from custom_components.difluid_scale.provider import DifluidScaleProvider  # noqa: E402
from custom_components.difluid_scale.scale_provider import (  # noqa: E402
    CONTRACT_VERSION,
    DATA_PROVIDERS,
    SIGNAL_ANY_REGISTERED,
    SIGNAL_ANY_UNREGISTERED,
    SIGNAL_PROVIDER_REGISTERED,
    SIGNAL_PROVIDER_UNREGISTERED,
    ProviderEventHub,
)


class Recorder:
    """A consumer: records every callback."""

    def __init__(self) -> None:
        self.samples: list[tuple] = []
        self.timer_states: list[tuple[bool, bool]] = []
        self.connections: list[bool] = []

    def on_sample(self, weight_g, flow_g_s, timer_count, mono, wall) -> None:
        self.samples.append((weight_g, flow_g_s, timer_count, mono, wall))

    def on_timer_state(self, running: bool, reset: bool) -> None:
        self.timer_states.append((running, reset))

    def on_connection(self, connected: bool) -> None:
        self.connections.append(connected)


def _device_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    device_id = entry.runtime_data.device_id()
    assert device_id is not None
    return device_id


def _provider(hass: HomeAssistant, entry: MockConfigEntry) -> DifluidScaleProvider:
    return hass.data[DATA_PROVIDERS][_device_id(hass, entry)]


async def _listening(hass, entry) -> tuple[DifluidScaleProvider, Recorder]:
    provider = _provider(hass, entry)
    rec = Recorder()
    provider.add_listener(rec)
    return provider, rec


# ------------------------------------------------------------ registration


async def test_registered_per_device_after_setup(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    device_id = _device_id(hass, entry)
    provider = hass.data[DATA_PROVIDERS][device_id]
    assert isinstance(provider, DifluidScaleProvider)
    assert provider.contract_version == CONTRACT_VERSION == "1.0"
    caps = provider.capabilities
    assert (caps.timer_count, caps.timer_state, caps.tare, caps.flow) == (
        True, True, True, True,
    )
    for name in ("add_listener", "async_stop_timer", "async_request_timer_state",
                 "async_tare"):
        assert callable(getattr(provider, name)), name


async def test_signals_sent_on_register_and_unregister_in_contract_order(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    seen: list[tuple] = []

    @callback
    def _any_registered(device_id: str) -> None:
        seen.append(("any_registered", device_id))

    # The device id is only known after setup: listen to the global signals.
    unsubs = [async_dispatcher_connect(hass, SIGNAL_ANY_REGISTERED, _any_registered)]
    await _setup(hass, entry)
    device_id = _device_id(hass, entry)
    assert seen == [("any_registered", device_id)]
    provider, rec = await _listening(hass, entry)

    @callback
    def _unregistered(dev: str) -> None:
        # Contract: listeners dropped first, entry removed, then the signal.
        seen.append(
            ("unregistered", dev, len(provider.hub), dev in hass.data[DATA_PROVIDERS])
        )

    @callback
    def _unregistered_any(dev: str) -> None:
        seen.append(("any_unregistered", dev))

    unsubs.append(
        async_dispatcher_connect(
            hass, SIGNAL_PROVIDER_UNREGISTERED.format(device_id), _unregistered
        )
    )
    unsubs.append(
        async_dispatcher_connect(hass, SIGNAL_ANY_UNREGISTERED, _unregistered_any)
    )
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert seen[1:] == [
        ("unregistered", device_id, 0, False),
        ("any_unregistered", device_id),
    ]
    assert device_id not in hass.data[DATA_PROVIDERS]
    # An unsubscribe obtained before the unload stays safe.
    for unsub in unsubs:
        unsub()
    provider.hub.clear()


async def test_per_device_registered_signal_and_reload(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    device_id = _device_id(hass, entry)
    got: list[str] = []
    unsub = async_dispatcher_connect(
        hass, SIGNAL_PROVIDER_REGISTERED.format(device_id), got.append
    )
    first = _provider(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert got == [device_id]  # the same device id again
    second = _provider(hass, entry)
    assert second is not first  # a new object on the new coordinator
    unsub()


async def test_two_scales_have_two_providers_and_unload_is_independent(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN,
        data={"address": "11:22:33:44:55:66"},
        title="Microbalance 2",
        unique_id="11:22:33:44:55:66",
        version=1,
        minor_version=6,
    )
    other.add_to_hass(hass)
    await _setup(hass, entry)  # sets up the integration: both entries load
    assert other.state.name == "LOADED"
    first, second = _device_id(hass, entry), _device_id(hass, other)
    assert first != second
    assert set(hass.data[DATA_PROVIDERS]) == {first, second}
    p1, p2 = _provider(hass, entry), _provider(hass, other)
    r1, r2 = Recorder(), Recorder()
    p1.add_listener(r1)
    p2.add_listener(r2)
    Scale(entry.runtime_data, clock).run(0.1, 5.0)
    assert len(r1.samples) == 1 and r2.samples == []
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert set(hass.data[DATA_PROVIDERS]) == {second}
    Scale(other.runtime_data, clock).run(0.1, 6.0)
    assert len(r2.samples) == 1 and len(r1.samples) == 1


async def test_unsubscribe_and_no_consumer_is_harmless(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.run(0.3, 12.0)  # nobody listens: nothing breaks
    provider, rec = await _listening(hass, entry)
    unsub = provider.add_listener(rec)
    unsub()
    unsub()  # idempotent
    scale.run(0.1, 12.0)
    assert len(rec.samples) == 1  # the first listener only


# ---------------------------------------------------------------- samples


async def test_on_sample_for_every_frame_including_unchanged_weight(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    _provider_obj, rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    t0 = clock.t
    scale.run(1.0, 0.0)  # ten identical frames: no state change, ten samples
    assert len(rec.samples) == 10
    scale.run(0.5, 18.4)
    scale.run(0.5, 18.4)  # unchanged again
    assert len(rec.samples) == 20
    assert [s[0] for s in rec.samples[10:]] == [18.4] * 10
    first = rec.samples[0]
    assert first[0] == 0.0 and first[1] == 0.0 and first[2] == 0
    # Arrival stamps come from the clock of the coordinator (frame arrival).
    assert first[3] == t0 and first[4] == t0
    assert [round(s[3] - t0, 3) for s in rec.samples[:3]] == [0.0, 0.1, 0.2]


async def test_on_sample_carries_flow_and_scale_timer(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    _p, rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.status(DeviceState.TIMING)
    scale.timer_start = clock.t - 14
    scale.run(0.1, 27.5, 1.8)
    ((weight, flow, timer, _mono, _wall),) = rec.samples
    assert (weight, flow, timer) == (27.5, 1.8, 14)
    assert isinstance(timer, int)


async def test_on_sample_is_in_grams_whatever_the_scale_displays(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Gram frames are raw x10 g, ounce frames raw x1000 oz (converted with
    28.3495 g/oz, protocol.py SensorData.weight_grams); 'gering' has no gram
    conversion: a sample with weight None."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    _p, rec = await _listening(hass, entry)
    # 1.270 oz = 36.0 g (round(1.27 * 28.349523125, 2))
    coord._on_notification(  # noqa: SLF001
        None,
        bytearray(sensor_frame(1.27, 0.0, 3, unit=WeightUnit.OUNCE, scale=1000)),
    )
    coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(36.0, 0.0, 3, unit=WeightUnit.GRAM))
    )
    assert [s[0] for s in rec.samples] == [36.0, 36.0]
    coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(36.0, 0.0, 3, unit=WeightUnit.GERING))
    )
    assert [s[0] for s in rec.samples] == [36.0, 36.0, None]
    # Every such frame is passed on, flow/timer as decoded.
    coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(36.0, 0.0, 4, unit=WeightUnit.GERING))
    )
    assert [s[0] for s in rec.samples] == [36.0, 36.0, None, None]
    assert rec.samples[-1][2] == 4
    # Back to grams: the stream continues.
    coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(36.5, 0.0, 4, unit=WeightUnit.GRAM))
    )
    assert [s[0] for s in rec.samples] == [36.0, 36.0, None, None, 36.5]


async def test_gering_warns_once_only_with_a_consumer(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    frame = bytearray(sensor_frame(5.0, 0.0, 0, unit=WeightUnit.GERING))

    def ours() -> list[logging.LogRecord]:
        # Only the integration: under load asyncio logs slow callbacks, too.
        return [
            r for r in caplog.records if r.name.startswith("custom_components.difluid_scale")
        ]

    with caplog.at_level(logging.DEBUG, logger=coord_mod.__name__):
        coord._on_notification(None, frame)  # noqa: SLF001
        assert not [r for r in ours() if r.levelno >= logging.WARNING]
        coord._unit_warned = False  # noqa: SLF001
        coord.provider.add_listener(Recorder())
        for _ in range(3):
            coord._on_notification(None, frame)  # noqa: SLF001
    warnings = [r for r in ours() if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "cannot be converted to grams" in warnings[0].message


# ------------------------------------------------------------ timer state


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (DeviceState.TIMING, (True, False)),
        (DeviceState.TIMER_PAUSE, (False, False)),
        (DeviceState.IDLE, (False, True)),
        (DeviceState.TIMER_READY, (False, True)),
        (DeviceState.POWER_DOWN, (False, False)),
        (DeviceState.LOW_BATTERY_SHUTDOWN, (False, False)),
        (DeviceState.AUTO_STOP_TIMING_TRIGGER, (False, False)),
        # Say nothing about the timer: not passed on.
        (DeviceState.TARE_IN_PROGRESS, None),
        (DeviceState.CHARGING, None),
        (DeviceState.STARTUP, None),
        (DeviceState.SHOW_DEVICE_INFO, None),
        (DeviceState.OTA_IN_PROGRESS, None),
        (DeviceState.LOW_POWER_MODE_1, None),
        (DeviceState.LOW_POWER_MODE_2, None),
    ],
)
async def test_status_frame_maps_to_on_timer_state(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, state, expected
) -> None:
    """Same mapping as coordinator.py:100-107 of 1.0.0b9."""
    await _setup(hass, entry)
    _p, rec = await _listening(hass, entry)
    Scale(entry.runtime_data, clock).status(state)
    assert rec.timer_states == ([] if expected is None else [expected])


async def test_unknown_device_state_is_ignored(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    _p, rec = await _listening(hass, entry)
    Scale(entry.runtime_data, clock).status(99)
    assert rec.timer_states == []


async def test_timer_cycle_as_the_scale_reports_it(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """IDLE -> TIMER_READY -> TIMING -> TIMER_PAUSE -> IDLE (observed
    2026-11-20 on the scale)."""
    await _setup(hass, entry)
    _p, rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    for state in (DeviceState.IDLE, DeviceState.TIMER_READY, DeviceState.TIMING,
                  DeviceState.TIMER_PAUSE, DeviceState.IDLE):
        scale.status(state)
    assert rec.timer_states == [
        (False, True), (False, True), (True, False), (False, False), (False, True),
    ]


# ------------------------------------------------------------- connection


async def test_connection_events_on_connect_and_disconnect(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    provider, rec = await _listening(hass, entry)
    assert provider.connected is False
    client = ConnectClient()
    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()
        ),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
        patch.object(coord, "_async_after_connect", AsyncMock()),
    ):
        assert await coord._async_connect() is True  # noqa: SLF001
    assert rec.connections == [True] and provider.connected is True
    coord._async_handle_disconnect(client)  # noqa: SLF001
    assert rec.connections == [True, False] and provider.connected is False
    # A stale callback and a repeated disconnect send nothing more.
    coord._async_handle_disconnect(client)  # noqa: SLF001
    assert rec.connections == [True, False]
    coord._stop_poll()  # noqa: SLF001


async def test_failed_setup_after_connect_sends_no_connection_event(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    from bleak.exc import BleakError

    await _setup(hass, entry)
    coord = entry.runtime_data
    _p, rec = await _listening(hass, entry)
    client = ConnectClient()

    async def _boom() -> None:
        raise BleakError("insufficient authorization")

    client.hook = _boom
    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()
        ),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
    ):
        assert await coord._async_connect() is False  # noqa: SLF001
    assert rec.connections == []


async def test_no_events_while_unloading(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    _p, rec = await _listening(hass, entry)
    await coord.async_shutdown()
    coord._async_handle_disconnect(scale.client)  # noqa: SLF001
    coord._on_notification(None, bytearray(sensor_frame(5.0, 0.0, 0)))  # noqa: SLF001
    assert rec.connections == [] and rec.samples == []


# --------------------------------------------------------------- commands


async def test_command_stop_timer(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    provider, rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.client.on_status = lambda: scale.status(DeviceState.TIMER_PAUSE)
    await provider.async_stop_timer()
    assert scale.client.written == [CMD_TIMER_STOP, CMD_GET_STATUS]
    assert rec.timer_states == [(False, False)]  # the answer reaches the consumer


async def test_command_request_timer_state_is_answered_through_the_event(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    provider, rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.client.on_status = lambda: scale.status(DeviceState.TIMING)
    await provider.async_request_timer_state()
    assert scale.client.written == [CMD_GET_STATUS]
    assert rec.timer_states == [(True, False)]


async def test_command_tare(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    provider, _rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    await provider.async_tare()
    assert scale.client.written == [CMD_TARE]


@pytest.mark.parametrize("command", ["async_stop_timer", "async_tare"])
async def test_commands_raise_when_not_connected(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, command
) -> None:
    await _setup(hass, entry)
    provider, _rec = await _listening(hass, entry)
    with pytest.raises(HomeAssistantError) as err:
        await getattr(provider, command)()
    assert err.value.translation_key == "not_connected"


async def test_request_timer_state_without_answer_does_not_raise(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    provider, _rec = await _listening(hass, entry)
    scale = Scale(entry.runtime_data, clock)

    async def _timeout(awaitable, _timeout):
        awaitable.close()
        raise TimeoutError

    class _AsyncioTimingOut:
        """``asyncio`` as the coordinator sees it; only ``wait_for`` differs,
        so the loop and other modules keep the real one."""

        wait_for = staticmethod(_timeout)

        def __getattr__(self, name: str):  # noqa: ANN204
            return getattr(asyncio, name)

    with patch.object(coord_mod, "asyncio", _AsyncioTimingOut()):
        await provider.async_request_timer_state()
        assert asyncio.wait_for is not _timeout  # the patch stays in the coordinator module
    assert scale.client.written == [CMD_GET_STATUS]


# ------------------------------------------------------------ capabilities


async def test_auto_stop_timing_capability_follows_the_device_setting(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    provider = _provider(hass, entry)
    assert provider.capabilities.auto_stop_timing is None  # not read yet
    Scale(coord, clock)
    for value, expected in ((1, True), (0, False)):
        coord._on_notification(  # noqa: SLF001
            None,
            bytearray(
                build_frame(FUNC_SETTINGS, CMD_SETTINGS_AUTO_STOP_TIMING, bytes((value,)))
            ),
        )
        assert provider.capabilities.auto_stop_timing is expected
    assert provider.capabilities.timer_count is True


async def test_hub_is_the_vendored_copy_with_error_isolation() -> None:
    hub = ProviderEventHub()
    good, calls = Recorder(), []

    class Bad:
        def on_connection(self, _c: bool) -> None:
            calls.append("bad")
            raise RuntimeError("x")

    hub.add_listener(Bad())
    hub.add_listener(good)
    hub.emit_connection(True)
    assert calls == ["bad"] and good.connections == [True]
    assert len(hub) == 2
    hub.clear()
    assert len(hub) == 0


# ------------------------------------------------------- hub, unregistration


async def test_hub_skips_listeners_without_the_callback_and_unsubscribe_is_idempotent() -> None:
    """A consumer implements only the callbacks it needs; unsubscribing twice,
    or after the hub was cleared, is harmless."""
    hub = ProviderEventHub()

    class OnlyConnection:
        def __init__(self) -> None:
            self.seen: list[bool] = []

        def on_connection(self, connected: bool) -> None:
            self.seen.append(connected)

    partial, full = OnlyConnection(), Recorder()
    remove_partial = hub.add_listener(partial)
    remove_full = hub.add_listener(full)
    hub.emit_sample(1.0, 0.5, 3, 10.0, 20.0)  # partial has no on_sample
    hub.emit_timer_state(True, False)
    hub.emit_connection(True)
    assert full.samples == [(1.0, 0.5, 3, 10.0, 20.0)]
    assert full.timer_states == [(True, False)]
    assert partial.seen == [True] and full.connections == [True]
    remove_partial()
    remove_partial()
    assert len(hub) == 1
    hub.clear()
    remove_full()  # already gone: no error
    assert len(hub) == 0


async def test_unregistering_an_unknown_device_sends_nothing(hass: HomeAssistant) -> None:
    from custom_components.difluid_scale.provider import async_unregister_provider

    signals: list[str] = []
    unsub = async_dispatcher_connect(hass, SIGNAL_ANY_UNREGISTERED, signals.append)
    async_unregister_provider(hass, "no-such-device")
    hass.data[DATA_PROVIDERS] = {}
    async_unregister_provider(hass, "no-such-device")
    await hass.async_block_till_done()
    unsub()
    assert signals == [] and hass.data[DATA_PROVIDERS] == {}
