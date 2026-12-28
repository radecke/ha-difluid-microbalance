"""Preferred Bluetooth proxy: waiting for it, connecting through it, the
fallbacks, the options flow and the report.

The connection tests run against Home Assistant's real Bluetooth manager
(habluetooth) with two fake remote scanners; only the radio link and the clock
are fakes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import importlib.util
import logging
import sys
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from bleak.exc import BleakError  # noqa: E402
import bleak_retry_connector  # noqa: E402
from bluetooth_data_tools import monotonic_time_coarse  # noqa: E402
from conftest import ADDR  # noqa: E402
import habluetooth  # noqa: E402
from habluetooth import (  # noqa: E402
    Allocations,
    BaseHaRemoteScanner,
    HaBleakClientWrapper,
    HaBluetoothConnector,
)
from homeassistant.components import bluetooth  # noqa: E402
from homeassistant.const import EVENT_HOMEASSISTANT_STOP  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402
from test_integration import _setup  # noqa: E402

from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale import proxy  # noqa: E402
from custom_components.difluid_scale.const import (  # noqa: E402
    DOMAIN,
    SERVICE_UUID,
)
from custom_components.difluid_scale.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)

_REAL_START = coord_mod.DifluidCoordinator.async_start
_REAL_CLEAR = coord_mod.DifluidCoordinator._clear_advertisement_history  # noqa: SLF001

# Not in the habluetooth of the minimum Home Assistant version.
_HAS_REPORT_HOOK = hasattr(
    habluetooth.BluetoothManager, "async_register_advertisement_callback"
)
needs_report_hook = pytest.mark.skipif(
    not _HAS_REPORT_HOOK,
    reason="this habluetooth has no per-scanner advertisement callback",
)

NEAR = "00:00:00:00:00:0A"
FAR = "00:00:00:00:00:0B"


class Clock:
    """The advertisement clock. It stands still unless a test moves it: waiting
    advances it instead of sleeping."""

    def __init__(self) -> None:
        self.offset = 0.0
        # A whole number: sums of ticks stay exact.
        self.start = float(int(monotonic_time_coarse()))
        # Called after each tick with the seconds waited so far.
        self.hook: Callable[[float], Any] | None = None
        self.ticks = 0

    def now(self) -> float:
        return self.start + self.offset

    async def tick(self, wake: asyncio.Event, seconds: float) -> None:
        self.ticks += 1
        assert self.ticks < 200, "the wait does not end"
        if not wake.is_set():
            self.offset += seconds
        if self.hook is not None:
            await self.hook(self.offset)
        await asyncio.sleep(0)


class Backend:
    """The GATT client of one scanner."""

    attempts: list[str] = []
    # source -> number of attempts that fail first
    failures: dict[str, int] = {}
    on_attempt: Callable[[], None] | None = None

    def __init__(self, device: Any, **_kwargs: Any) -> None:
        self.source: str = device.details["source"]
        self.is_connected = False
        self.mtu_size = 23

    async def connect(self, *_args: Any, **_kwargs: Any) -> None:
        Backend.attempts.append(self.source)
        if Backend.on_attempt is not None:
            Backend.on_attempt()
        if Backend.failures.get(self.source, 0) > 0:
            Backend.failures[self.source] -= 1
            raise BleakError("fake failure")
        self.is_connected = True

    async def disconnect(self) -> None:
        self.is_connected = False

    def set_disconnected_callback(self, *_args: Any, **_kwargs: Any) -> None:
        pass


class Scanner(BaseHaRemoteScanner):
    """A remote proxy."""

    def __init__(self, source: str, name: str, rssi: int, clock: Clock) -> None:
        self.can = True
        self.free = 3
        connector = HaBluetoothConnector(
            client=Backend, source=source, can_connect=lambda: self.can
        )
        super().__init__(source, name, connector, True)
        self.rssi = rssi
        self.clock = clock

    def get_allocations(self) -> Allocations:
        return Allocations(self.source, 3, self.free, [])

    def hear(self, age: float = 0.0) -> None:
        self._async_on_advertisement(
            ADDR, self.rssi, "Microbalance", [SERVICE_UUID], {}, {}, -127, {},
            self.clock.now() - age,
        )


class Rig:
    """Real Bluetooth manager, two proxies, one config entry."""

    def __init__(self, hass: HomeAssistant, clock: Clock) -> None:
        self.hass = hass
        self.clock = clock
        self.cancel: list[Callable[[], None]] = []
        self.entry: MockConfigEntry
        self.near = self.add(NEAR, "Near proxy", -85)
        self.far = self.add(FAR, "Far proxy", -60)

    def add(self, source: str, name: str, rssi: int) -> Scanner:
        scanner = Scanner(source, name, rssi, self.clock)
        unsetup = scanner.async_setup()
        unregister = bluetooth.async_register_scanner(
            self.hass, scanner, connection_slots=3
        )
        self.cancel += [unregister, unsetup]
        return scanner

    async def setup(self, preferred: str | None = NEAR, **options: Any) -> Any:
        if preferred is not None:
            options["preferred_proxy"] = preferred
        self.entry = MockConfigEntry(
            domain=DOMAIN, data={"address": ADDR}, title="Microbalance",
            unique_id=ADDR, minor_version=6, options=options,
        )
        self.entry.add_to_hass(self.hass)
        await _setup(self.hass, self.entry)
        return self.entry.runtime_data

    async def connect(self, coord: Any) -> Any:
        coord._connecting = True  # noqa: SLF001
        await coord._async_connect_with_retry()  # noqa: SLF001
        return coord.last_connection

    def source(self, coord: Any) -> str | None:
        client = coord._client  # noqa: SLF001
        return None if client is None else client._backend.source  # noqa: SLF001


@pytest.fixture
async def rig(hass: HomeAssistant, mock_bluetooth, lovelace, no_ble):
    # The adapter history comes from D-Bus, which only Linux has.
    # No local adapter: the two proxies are the only scanners.
    with (
        patch("bluetooth_adapters.systems.linux.LinuxAdapters.history", {}),
        patch("bluetooth_adapters.systems.linux.LinuxAdapters.adapters", {}),
    ):
        assert await async_setup_component(hass, "bluetooth_adapters", {})
        await hass.async_block_till_done()
    clock = Clock()
    Backend.attempts = []
    Backend.failures = {}
    Backend.on_attempt = None
    with (
        patch.object(proxy, "now", clock.now),
        patch.object(proxy, "async_tick", clock.tick),
        patch.object(proxy, "_warned", False),
        patch.object(proxy, "_warned_listen", False),
        patch.object(coord_mod, "monotonic_time_coarse", clock.now),
        patch.object(coord_mod, "SETUP_DELAY", 0),
        patch.object(coord_mod, "SETUP_COMMAND_GAP", 0),
        patch.object(coord_mod, "CONNECT_RETRY_DELAY", 0),
        patch.object(bleak_retry_connector, "calculate_backoff_time", lambda _e: 0),
        patch.object(bleak_retry_connector, "IS_LINUX", False),
        patch.object(bleak_retry_connector, "wait_for_disconnect", AsyncMock()),
        patch.object(HaBleakClientWrapper, "start_notify", AsyncMock()),
        patch.object(HaBleakClientWrapper, "write_gatt_char", AsyncMock()),
        patch.object(coord_mod.DifluidCoordinator, "_async_after_connect", AsyncMock()),
    ):
        rig = Rig(hass, clock)
        try:
            yield rig
        finally:
            for entry in hass.config_entries.async_entries(DOMAIN):
                await hass.config_entries.async_unload(entry.entry_id)
            for cancel in rig.cancel:
                cancel()


def _patch_client_class():
    """The coordinator bound the class before the test installed Home
    Assistant's replacement (in production it is imported afterwards)."""
    return patch.object(
        coord_mod,
        "BleakClientWithServiceCache",
        bleak_retry_connector.BleakClientWithServiceCache,
    )


@pytest.fixture
def ha_client(rig):
    with _patch_client_class():
        yield


# ------------------------------------------------------------ the two modes


async def test_home_assistant_replaces_the_client_class(rig) -> None:
    base = proxy.client_class()
    assert issubclass(base, HaBleakClientWrapper) and proxy.supports_pinning(base)


async def test_automatic_takes_home_assistants_choice_without_waiting(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup(preferred=None)
    rig.near.hear()
    rig.far.hear()
    with patch.object(proxy, "pinned_client_class") as pinned:
        report = await rig.connect(coord)
    pinned.assert_not_called()
    assert rig.source(coord) == FAR and rig.clock.ticks == 0
    assert report.connected and report.proxy == f"Far proxy ({FAR})"
    assert not report.preferred_configured and not report.preferred_used
    assert report.preferred_wait is None and report.fallback_reason is None


async def test_preferred_proxy_wins_over_a_better_one(
    hass: HomeAssistant, rig, ha_client, caplog
) -> None:
    coord = await rig.setup()
    rig.far.hear()
    rig.near.hear()
    with caplog.at_level(logging.INFO, logger=coord_mod.__name__):
        report = await rig.connect(coord)
    assert Backend.attempts == [NEAR] and rig.source(coord) == NEAR
    assert report.preferred_used and report.preferred_wait == 0.0
    assert report.fallback_reason is None
    lines = [r for r in caplog.records if r.name == coord_mod.__name__]
    assert len(lines) == 1 and lines[0].levelno == logging.INFO
    assert "connected, proxy: Near proxy" in lines[0].getMessage()


async def test_waits_for_a_preferred_proxy_that_reports_later(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.far.hear()

    async def _later(waited: float) -> None:
        rig.far.hear()
        if 3.0 <= waited < 3.25:
            rig.near.hear()

    rig.clock.hook = _later
    report = await rig.connect(coord)
    assert Backend.attempts == [NEAR] and report.preferred_used
    assert report.preferred_wait == pytest.approx(3.0, abs=0.3)


async def test_timestamps_alone_are_enough_for_a_remote_proxy(
    hass: HomeAssistant, rig, ha_client, caplog
) -> None:
    """Without the report hook (the minimum version has none): the weaker
    proxy is recognised by its timestamps."""
    coord = await rig.setup()
    rig.far.hear()

    async def _later(_waited: float) -> None:
        if rig.clock.ticks == 4:
            rig.near.hear()

    rig.clock.hook = _later
    with patch.object(proxy, "_listen", lambda *_a: None):
        report = await rig.connect(coord)
    assert Backend.attempts == [NEAR] and report.preferred_used
    assert report.preferred_wait == pytest.approx(1.0)
    info = bluetooth.async_last_service_info(hass, ADDR, connectable=True)
    assert info is not None and info.source == FAR


async def test_a_habluetooth_without_the_report_hook_is_no_warning(
    hass: HomeAssistant, rig, caplog
) -> None:
    with patch("habluetooth.get_manager", return_value=object()):
        assert proxy._listen(ADDR, lambda _i: None) is None  # noqa: SLF001
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@needs_report_hook
async def test_waits_for_a_report_that_home_assistant_discards(
    hass: HomeAssistant, rig, ha_client
) -> None:
    """A scanner without timestamps of its own (local adapter): the report
    of the weaker scanner is seen although it does not reach the history."""
    coord = await rig.setup()
    rig.far.hear()

    async def _later(waited: float) -> None:
        if rig.clock.ticks == 4:
            rig.near.hear()

    rig.clock.hook = _later
    with patch.object(Scanner, "discovered_device_timestamps", {}):
        report = await rig.connect(coord)
    assert report.preferred_used and rig.source(coord) == NEAR
    info = bluetooth.async_last_service_info(hass, ADDR, connectable=True)
    assert info is not None and info.source == FAR


async def test_local_adapter_is_recognised_by_home_assistants_history(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear()  # the only report: it is in the history
    with patch.object(Scanner, "discovered_device_timestamps", {}):
        report = await rig.connect(coord)
    assert report.preferred_used and rig.clock.ticks == 0


async def test_gives_up_waiting_after_10_seconds(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()

    async def _far_only(_waited: float) -> None:
        rig.far.hear()

    rig.far.hear()
    rig.clock.hook = _far_only
    report = await rig.connect(coord)
    assert rig.source(coord) == FAR
    assert report.fallback_reason == proxy.REASON_NOT_HEARD
    assert report.preferred_wait is None and not report.preferred_used
    assert report.total == pytest.approx(10.0, abs=0.3)


async def test_an_old_entry_of_the_preferred_proxy_does_not_count(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear(age=60)
    rig.far.hear()

    async def _far_only(_waited: float) -> None:
        rig.far.hear()

    rig.clock.hook = _far_only
    assert ADDR in rig.near.discovered_device_timestamps
    report = await rig.connect(coord)
    assert report.fallback_reason == proxy.REASON_NOT_HEARD
    assert Backend.attempts == [FAR] and rig.clock.ticks >= 40


@pytest.mark.parametrize(
    ("how", "reason"),
    [
        ("unregistered", proxy.REASON_NOT_AVAILABLE),
        ("cannot_connect", proxy.REASON_CANNOT_CONNECT),
        ("cannot_connect_full", proxy.REASON_NO_SLOT),
        ("no_slot", proxy.REASON_NO_SLOT),
    ],
)
async def test_a_proxy_that_cannot_connect_is_not_waited_for(
    hass: HomeAssistant, rig, ha_client, how, reason
) -> None:
    preferred = "00:00:00:00:00:0C" if how == "unregistered" else NEAR
    coord = await rig.setup(preferred=preferred)
    rig.near.hear()
    rig.far.hear()
    if how == "cannot_connect":
        rig.near.can = False
    elif how == "cannot_connect_full":
        rig.near.can, rig.near.free = False, 0
    elif how == "no_slot":
        rig.near.free = 0
    report = await rig.connect(coord)
    assert rig.clock.ticks == 0 and report.connected
    assert report.fallback_reason == reason and not report.preferred_used
    assert rig.source(coord) == FAR


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("slot", proxy.REASON_NO_SLOT),
        ("cannot_connect", proxy.REASON_CANNOT_CONNECT),
        ("gone", proxy.REASON_NOT_AVAILABLE),
    ],
)
async def test_proxy_lost_between_the_wait_and_the_connect(
    hass: HomeAssistant, rig, ha_client, change, reason
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    wait = proxy.async_wait_for_proxy

    async def _wait_then_change(*args: Any) -> str | None:
        result = await wait(*args)
        if change == "slot":
            rig.near.free = 0
        elif change == "cannot_connect":
            rig.near.can = False
        else:
            rig.near._previous_service_info.clear()  # noqa: SLF001
        return result

    with patch.object(proxy, "async_wait_for_proxy", _wait_then_change):
        report = await rig.connect(coord)
    assert Backend.attempts == [FAR] and report.fallback_reason == reason


async def test_a_failed_attempt_is_repeated_through_the_preferred_proxy(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    Backend.failures = {NEAR: 1}
    report = await rig.connect(coord)
    assert Backend.attempts == [NEAR, NEAR]
    assert report.preferred_used and report.fallback_reason is None


async def test_after_10_seconds_of_failures_any_proxy_is_taken(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    Backend.failures = {NEAR: 99}

    def _slow() -> None:
        rig.clock.offset += 6
        rig.far.hear()

    Backend.on_attempt = _slow
    report = await rig.connect(coord)
    assert Backend.attempts == [NEAR, NEAR, FAR]
    assert report.connected and report.fallback_reason == proxy.REASON_FAILED


async def test_no_connection_is_reported_too(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    Backend.failures = {NEAR: 999}
    report = await rig.connect(coord)
    assert not report.connected and report.proxy is None
    assert not report.preferred_used


async def test_retries_go_on_while_only_a_weaker_scanner_is_newer(
    hass: HomeAssistant, rig, ha_client
) -> None:
    """Home Assistant's history keeps the stronger scanner's old report."""
    coord = await rig.setup()
    rig.near.hear()
    assert coord._scale_in_range(  # noqa: SLF001
        coord_mod.ConnectionSetup(0.0, preferred=NEAR)
    )
    with patch.object(coord, "_advertisement_fresh", return_value=False):
        assert coord._scale_in_range(  # noqa: SLF001
            coord_mod.ConnectionSetup(0.0, preferred=NEAR)
        )
        assert not coord._scale_in_range(coord_mod.ConnectionSetup(0.0))  # noqa: SLF001


async def test_scale_switched_off_while_waiting_is_not_connected(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.far.hear()  # once, then silence
    with patch.object(coord, "_clear_advertisement_history") as clear:
        report = await rig.connect(coord)
    assert Backend.attempts == [] and not coord.connected
    assert not report.connected and report.fallback_reason == proxy.REASON_NOT_HEARD
    assert coord._connecting is False  # noqa: SLF001
    clear.assert_called_once()


@pytest.mark.parametrize(("heard_at", "connects"), [(0.0, False), (0.25, True)])
async def test_only_a_report_during_the_full_wait_shows_the_scale(
    hass: HomeAssistant, rig, ha_client, heard_at, connects
) -> None:
    """The clock is coarse: a report from the start of the wait can be exactly
    10 seconds old at its end."""
    coord = await rig.setup()
    rig.far.hear()

    async def _later(waited: float) -> None:
        if waited == heard_at:
            rig.far.hear()

    if heard_at:
        rig.clock.hook = _later
    report = await rig.connect(coord)
    assert report.total == 10.0
    assert report.connected is connects
    assert Backend.attempts == ([FAR] if connects else [])


@pytest.mark.parametrize("how", ["unload", "ha_stop"])
async def test_unload_or_stop_ends_the_wait(
    hass: HomeAssistant, rig, ha_client, how
) -> None:
    coord = await rig.setup()
    rig.far.hear()
    waiting = asyncio.Event()

    async def _block(wake: asyncio.Event, _seconds: float) -> None:
        waiting.set()
        await wake.wait()  # only the shutdown can end this

    with patch.object(proxy, "async_tick", _block):
        coord._schedule_connect()  # noqa: SLF001
        await waiting.wait()
        if how == "unload":
            assert await hass.config_entries.async_unload(rig.entry.entry_id)
        else:
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert Backend.attempts == [] and not coord._connecting  # noqa: SLF001
    assert coord.last_connection is None


# ------------------------------------------------- the end of the wait


@pytest.mark.parametrize(("heard_after", "delay"), [(9.75, 0.3), (9.99, 0.0)])
async def test_the_first_attempt_after_a_late_report_is_pinned(
    hass: HomeAssistant, rig, ha_client, heard_after, delay
) -> None:
    """Heard just before, or exactly at, the end of the 10 seconds."""
    coord = await rig.setup()
    rig.far.hear()
    start = rig.clock.now()

    async def _late(_waited: float) -> None:
        rig.far.hear()
        if rig.clock.now() - start >= heard_after:
            rig.near.hear()

    rig.clock.hook = _late
    establish = coord_mod.establish_connection

    async def _slow_start(*args: Any, **kwargs: Any) -> Any:
        rig.clock.offset += delay
        return await establish(*args, **kwargs)

    with patch.object(coord_mod, "establish_connection", _slow_start):
        report = await rig.connect(coord)
    assert Backend.attempts == [NEAR] and report.preferred_used
    assert report.fallback_reason is None


async def test_no_failure_is_blamed_on_a_proxy_that_was_not_tried(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    with patch.object(
        bluetooth, "async_ble_device_from_address", return_value=None
    ):
        report = await rig.connect(coord)
    assert Backend.attempts == [] and not report.connected
    assert report.fallback_reason is None


async def test_no_reason_if_home_assistant_itself_takes_the_preferred_proxy(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.rssi = -40
    rig.near.hear(age=60)

    async def _far_only(_waited: float) -> None:
        rig.far.hear()

    rig.far.hear()
    rig.clock.hook = _far_only
    report = await rig.connect(coord)
    assert Backend.attempts == [NEAR] and report.preferred_used
    assert report.fallback_reason is None
    assert report.preferred_wait == pytest.approx(10.0, abs=0.3)


# ---------------------------------------------- the wait and the bookkeeping


@needs_report_hook
async def test_the_advertisement_listener_ends_with_the_wait(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    reports: list[str] = []
    listen = proxy._listen  # noqa: SLF001

    def _listen(address: str, on_report: Callable[[Any], None]) -> Any:
        def _count(info: Any) -> None:
            reports.append(info.source)
            on_report(info)

        return listen(address, _count)

    rig.far.hear()

    async def _later(_waited: float) -> None:
        rig.near.hear()

    rig.clock.hook = _later
    with patch.object(proxy, "_listen", _listen):
        await rig.connect(coord)
    assert NEAR in reports
    seen = len(reports)
    rig.near.hear()
    rig.far.hear()
    assert len(reports) == seen


async def test_an_earlier_wake_does_not_shorten_the_wait(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()

    async def _far_only(_waited: float) -> None:
        rig.far.hear()

    rig.far.hear()
    rig.clock.hook = _far_only
    coord._wake.set()  # noqa: SLF001
    report = await rig.connect(coord)
    assert report.fallback_reason == proxy.REASON_NOT_HEARD
    assert 40 <= rig.clock.ticks <= 42


async def test_connecting_state_and_failure_counter_stay_correct(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    Backend.failures = {NEAR: 1}
    seen: list[tuple[int, int, int]] = []
    Backend.on_attempt = lambda: seen.append(
        (
            # The public names are newer than the minimum version.
            rig.near._connections_in_progress(),  # noqa: SLF001
            rig.near._connection_failures(ADDR),  # noqa: SLF001
            rig.far._connections_in_progress(),  # noqa: SLF001
        )
    )
    await rig.connect(coord)
    assert seen == [(1, 0, 0), (1, 1, 0)]
    assert rig.near._connections_in_progress() == 0  # noqa: SLF001
    assert rig.near._connection_failures(ADDR) == 0  # noqa: SLF001


async def test_from_the_advertisement_callback_to_the_connection(
    hass: HomeAssistant, rig, ha_client
) -> None:
    """The real start: the distant proxy reports first, the near one later;
    then the same again after a power cycle of the scale."""
    with (
        patch.object(coord_mod.DifluidCoordinator, "async_start", _REAL_START),
        patch.object(
            coord_mod.DifluidCoordinator,
            "_clear_advertisement_history",
            _REAL_CLEAR,
        ),
    ):
        coord = await rig.setup()
        start = 0.0

        async def _near_later(waited: float) -> None:
            rig.far.hear()
            if waited - start >= 3:
                rig.near.hear()

        rig.clock.hook = _near_later
        rig.far.hear()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert Backend.attempts == [NEAR]
        assert coord.last_connection.preferred_used

        client = coord._client  # noqa: SLF001
        client._backend.is_connected = False  # noqa: SLF001
        coord._async_handle_disconnect(client)  # noqa: SLF001
        rig.clock.offset += 60
        start = rig.clock.offset
        rig.clock.ticks = 0
        rig.far.hear()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert Backend.attempts == [NEAR, NEAR]
    assert coord.last_connection.preferred_wait == pytest.approx(3.0, abs=0.3)
    coord._stop_poll()  # noqa: SLF001


# ------------------------------------------------------- missing internals


async def test_the_integration_imports_without_the_advertisement_callback(
    monkeypatch, caplog
) -> None:
    monkeypatch.delattr(habluetooth, "get_manager")
    name = f"{proxy.__package__}._proxy_import_probe"
    spec = importlib.util.spec_from_file_location(name, proxy.__file__)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    assert module._listen(ADDR, lambda _i: None) is None  # noqa: SLF001
    assert module._listen(ADDR, lambda _i: None) is None  # noqa: SLF001
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "get_manager" not in warnings[0].msg


async def test_missing_internals_warn_once_and_leave_the_choice_to_ha(
    hass: HomeAssistant, rig, ha_client, caplog
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    with patch.object(proxy, "_BACKEND", "_removed_in_a_future_version"):
        report = await rig.connect(coord)
        assert report.fallback_reason == proxy.REASON_UNSUPPORTED
        assert rig.source(coord) == FAR and rig.clock.ticks == 0
        await coord._client.disconnect()  # noqa: SLF001
        coord._client = None  # noqa: SLF001
        await rig.connect(coord)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING
                and r.name == proxy.__name__]
    assert len(warnings) == 1
    coord._stop_poll()  # noqa: SLF001


@pytest.mark.parametrize("broken", ["_recently_heard", "_pinned_backend"])
async def test_an_internal_that_raises_never_crashes(
    hass: HomeAssistant, rig, ha_client, broken, caplog
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    with patch.object(proxy, broken, side_effect=AttributeError("gone")):
        report = await rig.connect(coord)
    assert report.connected and report.fallback_reason == proxy.REASON_UNSUPPORTED
    assert rig.source(coord) == FAR
    assert "does not support the preferred Bluetooth proxy" in caplog.text


async def test_a_selection_step_that_is_no_longer_called_warns(
    hass: HomeAssistant, rig, ha_client, caplog
) -> None:
    coord = await rig.setup()
    rig.near.hear()
    rig.far.hear()
    with patch.object(proxy, "pinned_client_class", lambda base, *_a: base):
        report = await rig.connect(coord)
    assert report.connected and report.fallback_reason == proxy.REASON_UNSUPPORTED
    assert "path selection was not used" in caplog.text


async def test_scanner_helpers_without_internals(
    hass: HomeAssistant, rig
) -> None:
    with patch.object(
        bluetooth, "async_scanner_devices_by_address", side_effect=AttributeError
    ):
        assert proxy.any_recently_heard(hass, ADDR) is False
    with patch("habluetooth.get_manager", side_effect=AttributeError):
        assert proxy._listen(ADDR, lambda _i: None) is None  # noqa: SLF001
    assert proxy.used_scanner(object()) is None


async def test_the_tick_ends_on_wake_or_after_its_time() -> None:
    wake = asyncio.Event()
    await proxy.async_tick(wake, 0)
    wake.set()
    await proxy.async_tick(wake, 60)


# ------------------------------------------------- options and diagnostics


async def test_options_flow_keeps_the_connection_and_other_options(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup(preferred=None, pump_power="number.pump")
    rig.near.hear()
    await rig.connect(coord)
    assert rig.entry.supports_options

    result = await hass.config_entries.options.async_init(rig.entry.entry_id)
    assert result["type"] == "form" and result["step_id"] == "init"
    (key, selector), = result["data_schema"].schema.items()
    assert key.default() == "automatic"
    assert selector.config["options"] == [
        {"value": "automatic", "label": "Automatic"},
        {"value": FAR, "label": "Far proxy (00:00:00:00:00:0B)"},
        {"value": NEAR, "label": "Near proxy (00:00:00:00:00:0A)"},
    ]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"preferred_proxy": NEAR}
    )
    await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert rig.entry.options == {"pump_power": "number.pump", "preferred_proxy": NEAR}
    assert rig.entry.runtime_data is coord and coord.connected  # no reload

    # The stored proxy is offline: still selectable, saving keeps it.
    rig.cancel[0]()  # unregister the near proxy
    rig.cancel[0] = lambda: None
    result = await hass.config_entries.options.async_init(rig.entry.entry_id)
    (key, selector), = result["data_schema"].schema.items()
    assert key.default() == NEAR
    assert selector.config["options"][-1] == {
        "value": NEAR, "label": f"{NEAR} (not available)"
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"preferred_proxy": NEAR}
    )
    assert rig.entry.options["preferred_proxy"] == NEAR

    result = await hass.config_entries.options.async_init(rig.entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"preferred_proxy": "automatic"}
    )
    assert rig.entry.options == {"pump_power": "number.pump"}
    coord._stop_poll()  # noqa: SLF001


async def test_the_option_survives_migration_and_the_import_cleanup(
    hass: HomeAssistant, hass_storage, entry, no_ble, lovelace, clock
) -> None:
    hass_storage[f"{DOMAIN}.coffee_assistant_import.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.coffee_assistant_import.{entry.entry_id}",
        "data": {"imported": True},
    }
    hass.config_entries.async_update_entry(
        entry, minor_version=5, options={"preferred_proxy": NEAR, "tail_seconds": 3}
    )
    await _setup(hass, entry)
    assert entry.minor_version == 6
    assert entry.options == {"preferred_proxy": NEAR}


async def test_diagnostics_report_the_last_connection_without_addresses(
    hass: HomeAssistant, rig, ha_client
) -> None:
    coord = await rig.setup()
    data = await async_get_config_entry_diagnostics(hass, rig.entry)
    assert data["last_connection"] is None
    rig.near.hear()
    await rig.connect(coord)
    data = await async_get_config_entry_diagnostics(hass, rig.entry)
    last = data["last_connection"]
    assert last["connected"] and last["preferred_used"]
    assert last["proxy"] == "Near proxy (**REDACTED**)"
    assert set(last) == {
        "connected", "proxy", "preferred_configured", "preferred_used",
        "preferred_wait", "total", "fallback_reason",
    }
    assert NEAR not in str(data)
    coord._stop_poll()  # noqa: SLF001
