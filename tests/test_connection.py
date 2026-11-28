"""BLE connection handling and frame input of the coordinator (ported from
the 1.0.0b9 suites: unload races, setup pauses, consumer isolation, retries,
device info, timer buttons, reconfigure)."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from conftest import ADDR  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from test_integration import (  # noqa: E402
    FakeClient,
    Scale,
    _setup,
    _state,
    sensor_frame,
    status_frame,
)

from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale.const import DOMAIN  # noqa: E402
from custom_components.difluid_scale.protocol import (  # noqa: E402
    CMD_DEVICE_SINGLE_CLICK,
    CMD_TIMER_START,
    FUNC_DEVICE,
    DeviceState,
    build_frame,
)


class ConnectClient(FakeClient):
    """A freshly connected client; ``hook`` runs inside start_notify."""

    def __init__(self) -> None:
        super().__init__()
        self.hook: Any = None
        self.notify: Any = None

    async def start_notify(self, _char: str, callback) -> None:
        self.notify = callback
        if self.hook is not None:
            await self.hook()


def _device() -> Any:
    return type("Dev", (), {"name": "Microbalance", "address": ADDR})()


# ------------------------------------------------------------ unload race


@pytest.mark.parametrize("stage", ["establish", "start_notify"])
async def test_unload_while_connecting_drops_the_new_client(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, stage
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    client = ConnectClient()

    async def _establish(*_args, **_kwargs):
        if stage == "establish":
            await coord.async_shutdown()
        return client

    if stage == "start_notify":
        client.hook = coord.async_shutdown
    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()
        ),
        patch.object(coord_mod, "establish_connection", _establish),
        patch.object(coord, "_async_after_connect") as after,
    ):
        assert await coord._async_connect() is True
    assert not client.is_connected, "fresh client disconnected"
    assert coord._client is None and not coord.connected
    assert coord._cancel_poll is None, "no polling after unload"
    after.assert_not_called()
    assert client.written == []  # nothing sent after the unload


async def test_connect_still_works_without_unload(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    client = ConnectClient()
    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()
        ),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
        patch.object(coord, "_async_after_connect", AsyncMock()),
    ):
        assert await coord._async_connect() is True
    assert coord.connected and coord._cancel_poll is not None
    assert len(client.written) == 2  # status request, auto-send on
    coord._stop_poll()


async def test_connect_pauses_before_subscribe_and_between_writes(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Wait SETUP_DELAY after the link is up, then space the writes."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    client = ConnectClient()
    events: list[Any] = []

    async def _sleep(seconds: float) -> None:
        events.append(("sleep", seconds))

    async def _hook() -> None:
        events.append("subscribe")

    client.hook = _hook
    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()
        ),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
        patch.object(coord, "_async_after_connect", AsyncMock()),
        patch.object(coord_mod.asyncio, "sleep", _sleep),
    ):
        assert await coord._async_connect() is True
    assert events[:2] == [("sleep", coord_mod.SETUP_DELAY), "subscribe"]
    assert events[2:] == [
        ("sleep", coord_mod.SETUP_COMMAND_GAP),
        ("sleep", coord_mod.SETUP_COMMAND_GAP),
    ]
    assert len(client.written) == 2
    coord._stop_poll()


async def test_unload_during_setup_pause_drops_the_client(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    client = ConnectClient()

    async def _sleep(_seconds: float) -> None:
        await coord.async_shutdown()

    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=_device()
        ),
        patch.object(coord_mod, "establish_connection", AsyncMock(return_value=client)),
        patch.object(coord, "_async_after_connect") as after,
        patch.object(coord_mod.asyncio, "sleep", _sleep),
    ):
        assert await coord._async_connect() is True
    assert client.notify is None, "not subscribed after the unload"
    assert not client.is_connected and coord._client is None
    after.assert_not_called()
    assert client.written == []


async def test_a2_retries_use_the_best_path(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    device = _device()
    better = _device()
    establish = AsyncMock(return_value=ConnectClient())
    with (
        patch.object(
            coord_mod.bluetooth, "async_ble_device_from_address", return_value=device
        ),
        patch.object(coord_mod, "establish_connection", establish),
        patch.object(coord, "_async_after_connect", AsyncMock()),
    ):
        assert await coord._async_connect() is True  # noqa: SLF001
        callback = establish.call_args.kwargs["ble_device_callback"]
        assert callback() is device
    with patch.object(
        coord_mod.bluetooth, "async_ble_device_from_address", return_value=better
    ):
        assert callback() is better
    with patch.object(
        coord_mod.bluetooth, "async_ble_device_from_address", return_value=None
    ):
        assert callback() is device  # none known now: the one we had
    coord._stop_poll()  # noqa: SLF001


async def test_a3_firmware_read_on_every_connect(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord.device_info = {"serial": "S1", "model": "M1", "firmware": "V320"}
    seen: list[dict] = []

    async def _fetch() -> None:
        seen.append(dict(coord.device_info))

    with (
        patch.object(coord, "_async_write", AsyncMock()),
        patch.object(coord, "_async_fetch_device_info", _fetch),
    ):
        await coord._async_after_connect()  # noqa: SLF001
    assert seen == [{"serial": "S1", "model": "M1"}]  # firmware asked again


# ------------------------------------------------- notification isolation


async def test_one_failing_consumer_does_not_drop_the_packet(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    seen: list[str] = []

    def _bad_listener(_event: str) -> None:
        raise RuntimeError("listener boom")

    class BadProviderListener:
        def on_sample(self, *_args) -> None:
            raise RuntimeError("provider listener boom")

    coord.async_add_key_listener(_bad_listener)
    coord.async_add_key_listener(seen.append)
    coord.provider.add_listener(BadProviderListener())
    packet = (
        status_frame(DeviceState.IDLE)
        + build_frame(FUNC_DEVICE, CMD_DEVICE_SINGLE_CLICK, bytes((2,)))
        + sensor_frame(12.3, 0.0, 0)
    )
    parse_status = coord_mod.parse_status

    def _status_boom(frame):
        if parse_status(frame) is not None:
            raise RuntimeError("frame boom")

    with (
        caplog.at_level(logging.ERROR),
        patch.object(coord_mod, "parse_status", _status_boom),
    ):
        coord._on_notification(None, bytearray(packet))
    # The frames after the failing status frame were still handled; the
    # sensor frame was used although a provider listener raised on it; the
    # second key listener ran although the first raised.
    assert coord.data.status is None
    assert coord.data.sensor is not None and coord.data.sensor.weight_grams == 12.3
    assert _state(hass, "sensor.microbalance_weight") == "12.3"
    assert len(seen) == 1
    assert "provider listener boom" in caplog.text and "listener boom" in caplog.text
    assert "frame boom" in caplog.text


async def test_guarded_logs_stack_trace_throttled(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    now = [1000.0]

    def _boom(*_args):
        raise RuntimeError("boom")

    with (
        caplog.at_level(logging.DEBUG, logger=coord_mod.__name__),
        patch.object(coord_mod, "monotonic_time_coarse", lambda: now[0]),
        patch.object(coord, "_weight_unconvertible", _boom),
    ):
        for _ in range(5):  # a unit without gram conversion: the handler fails
            coord._on_notification(  # noqa: SLF001
                None, bytearray(sensor_frame(1.0, 0.0, 0, unit=2))
            )
        errors = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert len(errors) == 1 and errors[0].exc_info
        assert sum("again (4 since" in r.getMessage() for r in caplog.records) == 1
        now[0] += 61
        coord._on_notification(  # noqa: SLF001
            None, bytearray(sensor_frame(1.0, 0.0, 0, unit=2))
        )
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 2 and "4 more since the last report" in errors[1].getMessage()


async def test_a1_weight_jump_is_no_warning(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    """A cup placed and lifted (0 -> 350 -> 0 g): no WARNING (and never the
    BLE address at warning level)."""
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    with caplog.at_level(logging.DEBUG):
        scale.run(1.0, 0.0)
        scale.run(1.0, 350.0)
        scale.run(1.0, 0.0)
    assert not [
        r for r in caplog.records
        if r.levelno >= logging.WARNING and r.name.startswith("custom_components")
    ]
    assert "weight jump" in caplog.text  # still there for debugging


# ----------------------------------------------------------------- buttons


@pytest.mark.parametrize("button", ["timer_start", "timer_reset"])
async def test_a5_timer_buttons_never_click_blind(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, button
) -> None:
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)  # no status answer (on_status unset)
    from custom_components.difluid_scale import button as button_mod

    press = {"timer_start": button_mod._timer_start, "timer_reset": button_mod._timer_reset}
    with (
        patch.object(coord, "async_request_status", AsyncMock(return_value=None)),
        pytest.raises(HomeAssistantError) as err,
    ):
        await press[button](coord)
    assert err.value.translation_key == "timer_state"
    assert CMD_TIMER_START not in scale.client.written


# --------------------------------------------------------------- reconfigure


async def test_a6_reconfigure_moves_to_another_scale_and_keeps_entity_ids(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    old_entry_id = entry.entry_id
    ent_reg = er.async_get(hass)
    weight_entity = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{ADDR}_weight")
    assert weight_entity == "sensor.microbalance_weight"
    new = "11:22:33:44:55:66"
    info = type(
        "Info", (), {"address": new, "name": "Microbalance 2", "service_uuids": []}
    )()
    with patch(
        "custom_components.difluid_scale.config_flow.async_discovered_service_info",
        return_value=[info],
    ):
        result = await entry.start_reconfigure_flow(hass)
        assert result["type"] == "form" and result["step_id"] == "reconfigure"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"address": new}
        )
    await hass.async_block_till_done()
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful"
    assert entry.unique_id == new and entry.data["address"] == new
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{new}_weight") == weight_entity
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{ADDR}_weight") is None
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [d.identifiers for d in devices] == [{(DOMAIN, new)}]
    coord = entry.runtime_data
    assert coord.address == new and entry.entry_id == old_entry_id
