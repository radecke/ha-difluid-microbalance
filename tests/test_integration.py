"""Home Assistant level tests of the scale integration: helpers (fake client,
frames, a scale that sends them) and setup, entities, unload and buttons."""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    MockConfigEntry,
    async_fire_time_changed_exact,
)

from conftest import ADDR, Clock  # noqa: E402

from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale.const import DOMAIN  # noqa: E402
from custom_components.difluid_scale.protocol import (  # noqa: E402
    CMD_DEVICE_SENSOR,
    CMD_DEVICE_STATUS,
    CMD_GET_STATUS,
    CMD_TIMER_STOP,
    FUNC_DEVICE,
    DeviceState,
    build_frame,
)


class FakeClient:
    is_connected = True

    def __init__(self) -> None:
        self.written: list[bytes] = []
        # Answer to a status request (the scale's reply), if set.
        self.on_status: Callable[[], None] | None = None

    async def disconnect(self) -> None:
        self.is_connected = False

    async def write_gatt_char(self, _char: str, data: bytes, response: bool) -> None:
        self.written.append(bytes(data))
        if bytes(data) == CMD_GET_STATUS and self.on_status is not None:
            self.on_status()


def sensor_frame(
    weight: float, flow: float, timer: int, unit: int = 0, scale: int = 10
) -> bytes:
    """A Func 3 Cmd 0 frame. ``weight`` in the display unit; ``scale`` is the
    raw factor of that unit (x10 for gram, x1000 for ounce)."""
    data = (
        int(round(weight * scale)).to_bytes(4, "big", signed=True)
        + int(round(flow * 10)).to_bytes(2, "big", signed=True)
        + int(timer).to_bytes(2, "big")
        + (0).to_bytes(4, "big")
        + bytes((unit,))
    )
    return build_frame(FUNC_DEVICE, CMD_DEVICE_SENSOR, data)


def status_frame(state: int) -> bytes:
    return build_frame(FUNC_DEVICE, CMD_DEVICE_STATUS, bytes((state, 80, 0, 0, 0, 0, 0, 0)))


class Scale:
    """Drives the coordinator like the real scale (10 Hz frames)."""

    def __init__(self, coordinator: coord_mod.DifluidCoordinator, clock: Clock) -> None:
        self.coord = coordinator
        self.clock = clock
        self.timer_start: float | None = None
        self.client = FakeClient()
        self.connect()

    def connect(self) -> None:
        self.client = FakeClient()
        self.coord._client = self.client  # noqa: SLF001

    def disconnect(self) -> None:
        self.coord._async_handle_disconnect(self.client)  # noqa: SLF001

    def timer(self) -> int:
        if self.timer_start is None:
            return 0
        return int(self.clock.t - self.timer_start)

    def run(
        self,
        seconds: float,
        weight: Callable[[float], float] | float,
        flow: Callable[[float], float] | float = 0.0,
    ) -> None:
        start = self.clock.t
        for _ in range(round(seconds * 10)):
            r = self.clock.t - start
            w = weight(r) if callable(weight) else weight
            f = flow(r) if callable(flow) else flow
            self.coord._on_notification(  # noqa: SLF001
                None, bytearray(sensor_frame(w, f, self.timer()))
            )
            self.clock.t = round(self.clock.t + 0.1, 3)

    def status(self, state: int) -> None:
        self.coord._on_notification(None, bytearray(status_frame(state)))  # noqa: SLF001


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _let_time_pass(hass: HomeAssistant, freezer, seconds: float = 0.5) -> None:  # noqa: ANN001
    """Weight, flow rate and timer write at most every 0.5 s: let the interval
    pass so the backstop timer writes the value that waits."""
    freezer.tick(seconds)
    async_fire_time_changed_exact(hass)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


# The entities of the scale: (platform, unique id suffix, entity id).
SCALE_ENTITIES = (
    ("sensor", "weight", "sensor.microbalance_weight"),
    ("sensor", "flow_rate", "sensor.microbalance_flow_rate"),
    ("sensor", "timer", "sensor.microbalance_timer"),
    ("sensor", "battery", "sensor.microbalance_battery"),
    ("sensor", "device_state", "sensor.microbalance_device_state"),
    ("binary_sensor", "connected", "binary_sensor.microbalance_connected"),
    ("button", "tare", "button.microbalance_tare"),
    ("button", "timer_start", "button.microbalance_start_timer"),
    ("button", "timer_stop", "button.microbalance_stop_timer"),
    ("button", "timer_reset", "button.microbalance_reset_timer"),
    ("select", "weight_unit", "select.microbalance_weight_unit"),
    ("switch", "auto_detect_timing", "switch.microbalance_auto_timer_start"),
    ("switch", "auto_stop_timing", "switch.microbalance_auto_timer_stop"),
    ("event", "key_press", "event.microbalance_key_press"),
)


# --------------------------------------------------------------- lifecycle


async def test_setup_creates_exactly_the_scale_entities(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """No brew entity (sensor, number, select, switch, button, event) any more;
    the entry is at 1.6 and has no services or options flow."""
    await _setup(hass, entry)
    registry = er.async_get(hass)
    ours = {
        (e.domain, e.unique_id)
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert ours == {(p, f"{ADDR}_{key}") for p, key, _ in SCALE_ENTITIES}
    for _, _, entity_id in SCALE_ENTITIES:
        assert hass.states.get(entity_id) is not None, entity_id
    assert (entry.version, entry.minor_version) == (1, 6)
    assert not hass.services.async_services_for_domain(DOMAIN)
    assert _state(hass, "sensor.microbalance_weight") == "unavailable"
    assert _state(hass, "binary_sensor.microbalance_connected") == "off"


async def test_options_flow_is_gone(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    assert not entry.supports_options


async def test_unload_and_reload(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state.name == "NOT_LOADED"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state.name == "LOADED"


async def test_unload_removes_ha_stop_listener(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP

    await _setup(hass, entry)
    coord = entry.runtime_data
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    with patch.object(coord, "async_shutdown") as shutdown:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
    shutdown.assert_not_called()
    assert "Unable to remove unknown job listener" not in caplog.text


async def test_ha_stop_disconnects_the_scale(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """HA stop does not unload entries; the link is closed all the same."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP

    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    assert entry.runtime_data.connected
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert not scale.client.is_connected and not entry.runtime_data.connected


# ----------------------------------------------------- frames -> entities


async def test_sensor_frame_updates_weight_flow_timer_entities(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, freezer
) -> None:
    await _setup(hass, entry)
    scale = Scale(entry.runtime_data, clock)
    scale.run(0.1, lambda r: 36.4, 1.8)
    scale.timer_start = clock.t - 12
    scale.run(0.1, 36.4, 1.8)
    await _let_time_pass(hass, freezer)  # the timer change waits for the backstop
    assert _state(hass, "sensor.microbalance_weight") == "36.4"
    assert _state(hass, "sensor.microbalance_flow_rate") == "1.8"
    assert _state(hass, "sensor.microbalance_timer") == "12"
    assert "state_class" not in hass.states.get("sensor.microbalance_timer").attributes
    scale.status(DeviceState.TIMING)
    assert _state(hass, "sensor.microbalance_device_state") == "timing"
    assert _state(hass, "sensor.microbalance_battery") == "80"


# ----------------------------------------------------------------- buttons


async def test_timer_stop_button_requests_status(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """A stop via HA is followed by a status request, so it is seen at once."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    scale.status(DeviceState.TIMING)
    scale.client.on_status = lambda: scale.status(DeviceState.TIMER_PAUSE)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.microbalance_stop_timer"},
        blocking=True,
    )
    assert scale.client.written[-2:] == [CMD_TIMER_STOP, CMD_GET_STATUS]
    assert _state(hass, "sensor.microbalance_device_state") == "timer_pause"


# ------------------------------------------------------ diagnostics, strings


async def test_diagnostics_of_the_scale_without_brew_data(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    import json

    from custom_components.difluid_scale.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    await _setup(hass, entry)
    coord = entry.runtime_data
    Scale(coord, clock)
    coord.device_info.update({"serial": "SN123", "model": "MB01", "firmware": "V326"})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag)  # serializable
    assert ADDR not in text and "SN123" not in text
    assert diag["entry"]["data"]["address"] == "**REDACTED**"
    assert diag["device"]["info"]["firmware"] == "V326"
    assert diag["device"]["connected"] is True
    provider = diag["scale_provider"]
    assert provider["contract_version"] == "1.0" and provider["registered_device"]
    assert provider["capabilities"] == {
        "timer_count": True, "timer_state": True, "tare": True, "flow": True,
        "auto_stop_timing": None,
    }
    assert diag["coffee_assistant_import"] == {"imported": False, "old_data_present": False}
    assert not {"auto_stop", "throttle", "beans", "recipes", "brews"} & set(diag)


def test_strings_and_translations_have_the_same_keys() -> None:
    import json
    from pathlib import Path

    base = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN

    def keys(node, prefix=""):
        for k, v in node.items():
            if isinstance(v, dict):
                yield from keys(v, f"{prefix}{k}.")
            else:
                yield f"{prefix}{k}"

    strings_json = json.loads((base / "strings.json").read_text())
    strings = set(keys(strings_json))
    files = sorted((base / "translations").glob("*.json"))
    assert {f.stem for f in files} >= {"en", "de"}
    for file in files:
        trans = set(keys(json.loads(file.read_text())))
        assert trans == strings, file.stem
    # Every data field of a config step has a description (also in strings.json,
    # which the translations mirror key by key).
    steps = strings_json["config"]["step"]
    assert {"user", "reconfigure"} <= set(steps)
    for name, step in steps.items():
        assert set(step.get("data", {})) == set(step.get("data_description", {})), name
    de = json.loads((base / "translations" / "de.json").read_text())
    issue = de["issues"]["coffee_assistant_available"]
    assert "{name}" in issue["title"] and "{name}" in issue["description"]
    # Nothing of the brew features is left in the strings.
    text = (base / "strings.json").read_text()
    assert '"services"' not in text and '"options"' not in text
    assert "exceptions" in text and "target_yield" not in text
