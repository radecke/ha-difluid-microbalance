"""Entity write rate: weight, flow rate and timer write their state at most
twice a second, the other entities write only when what they show changed, and
the scale provider still gets every frame, before any entity is written.

The time is controlled with the ``freezer``: the 0.5 s rule runs on the event
loop clock and its backstop timer fires with ``async_fire_time_changed_exact`` (the plain
helper adds 0.5 s of slack, which is the size of the interval).
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.const import EVENT_STATE_CHANGED  # noqa: E402
from homeassistant.core import Event, HomeAssistant  # noqa: E402
from homeassistant.helpers.entity import Entity  # noqa: E402
from pytest_homeassistant_custom_component.common import (  # noqa: E402
    async_fire_time_changed_exact,
)
from test_integration import (  # noqa: E402
    SCALE_ENTITIES,
    Scale,
    _setup,
    _state,
    sensor_frame,
)

from custom_components.difluid_scale import coordinator as coord_mod  # noqa: E402
from custom_components.difluid_scale import sensor as sensor_mod  # noqa: E402
from custom_components.difluid_scale.protocol import DeviceState  # noqa: E402

WEIGHT = "sensor.microbalance_weight"
FLOW = "sensor.microbalance_flow_rate"
TIMER = "sensor.microbalance_timer"
THROTTLED = {WEIGHT, FLOW, TIMER}
OTHERS = [eid for _, _, eid in SCALE_ENTITIES if eid not in THROTTLED]
FIXTURE = Path(__file__).parent / "fixtures" / "live_2026-11-21.json"


def frame(coord, weight, flow=0.0, timer=0, unit=0, scale=10) -> None:  # noqa: ANN001
    """One scale frame, as the scale pushes it."""
    coord._on_notification(  # noqa: SLF001
        None, bytearray(sensor_frame(weight, flow, timer, unit, scale))
    )


async def advance(
    hass: HomeAssistant, freezer, seconds: float, step: float | None = None  # noqa: ANN001
) -> None:
    """Let time pass; timers that are due fire.

    With ``step`` the time moves in small steps and the due timers fire after
    each one, so a timer fires at its deadline (plus at most one step) and not
    at the next frame tick.
    """
    if step is None:
        freezer.tick(seconds)
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()
        return
    for _ in range(round(seconds / step)):
        freezer.tick(step)
        async_fire_time_changed_exact(hass)
        await hass.async_block_till_done()


class Events:
    """The ``state_changed`` events of the scale entities."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.events: list[Event] = []
        hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_event)

    def _on_event(self, event: Event) -> None:
        if event.data["entity_id"].startswith(
            ("sensor.microbalance", "binary_sensor.microbalance",
             "select.microbalance", "switch.microbalance", "button.microbalance",
             "event.microbalance")
        ):
            self.events.append(event)

    def count(self, entity_id: str | None = None) -> int:
        return sum(
            1 for e in self.events
            if entity_id is None or e.data["entity_id"] == entity_id
        )


class Writes:
    """Counts ``async_write_ha_state`` calls per entity (also no-op writes)."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._orig = Entity.async_write_ha_state

    def __enter__(self) -> Writes:
        writes = self

        def spy(entity: Entity, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202
            writes.calls.append(entity.entity_id)
            return writes._orig(entity, *args, **kwargs)  # noqa: SLF001

        self._patch = patch.object(Entity, "async_write_ha_state", spy)
        self._patch.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._patch.stop()

    def count(self, entity_id: str) -> int:
        return self.calls.count(entity_id)


@pytest.fixture
async def running(hass: HomeAssistant, entry, no_ble, lovelace, clock, freezer):  # noqa: ANN001, ANN201
    """A set up entry with a connected scale that sent its first frame."""
    await _setup(hass, entry)
    coord = entry.runtime_data
    scale = Scale(coord, clock)
    coord.async_update_listeners()
    return coord, scale


# ------------------------------------------------------------------ rate


async def test_fifty_frames_in_ten_seconds_write_at_most_21_states_each(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    events = Events(hass)
    for i in range(50):
        frame(coord, 10 + i * 0.4, flow=2.0 + (i % 7) * 0.1, timer=i // 5)
        await advance(hass, freezer, 0.2, step=0.01)
    assert events.count(WEIGHT) <= 21
    assert events.count(FLOW) <= 21
    assert events.count(TIMER) <= 21
    # The weight does rise with every frame: the rate is cut, not the data.
    assert events.count(WEIGHT) >= 15
    await advance(hass, freezer, 0.5)  # the last value waits for the backstop
    assert _state(hass, WEIGHT) == "29.6"


async def test_startup_unknown_then_the_first_value_at_once(
    hass: HomeAssistant, running, freezer
) -> None:
    """Connected, no frame yet: ``unknown``. The first frame shows at once,
    although the sensor was written a moment before (availability)."""
    coord, _ = running
    assert _state(hass, WEIGHT) == "unknown"
    assert _state(hass, FLOW) == "unknown"
    assert _state(hass, TIMER) == "unknown"
    frame(coord, 36.4, flow=1.8, timer=3)
    assert _state(hass, WEIGHT) == "36.4"
    assert _state(hass, FLOW) == "1.8"
    assert _state(hass, TIMER) == "3"


async def test_the_final_value_is_written_with_the_first_unchanged_frame(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)
    assert _state(hass, WEIGHT) == "10.0"  # waits
    await advance(hass, freezer, 0.1)
    frame(coord, 12.0)
    assert _state(hass, WEIGHT) == "10.0"
    await advance(hass, freezer, 0.1)
    frame(coord, 12.0)  # the scale stands still: 0.3 s, before the 0.5 s
    assert _state(hass, WEIGHT) == "12.0"


async def test_the_final_value_is_written_after_half_a_second_without_frames(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)
    await advance(hass, freezer, 0.3)  # 0.4 s after the last write
    assert _state(hass, WEIGHT) == "10.0"
    await advance(hass, freezer, 0.1)  # 0.5 s
    assert _state(hass, WEIGHT) == "11.0"


async def test_a_frame_after_the_interval_is_written_at_once(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 10.0)
    freezer.tick(0.5)
    frame(coord, 11.0)  # no timer fired in between: leading edge again
    assert _state(hass, WEIGHT) == "11.0"


async def test_a_pending_value_that_returns_to_the_shown_one_writes_nothing(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    events = Events(hass)
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 10.0)  # back to what the entity shows: nothing to write
    await advance(hass, freezer, 1.0)
    assert events.count(WEIGHT) == 1 and _state(hass, WEIGHT) == "10.0"


async def test_a_status_update_does_not_flush_a_waiting_value(
    hass: HomeAssistant, running, freezer
) -> None:
    """Only a scale frame tells that the scale stands still."""
    coord, scale = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)
    scale.status(DeviceState.TIMING)  # coordinator update, not a frame
    assert _state(hass, WEIGHT) == "10.0"
    await advance(hass, freezer, 0.4)
    assert _state(hass, WEIGHT) == "11.0"


# -------------------------------------------------------- immediate writes


async def test_tare_is_written_at_once(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 30.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 31.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 0.0)  # after a tare, 0.2 s after the last write
    assert _state(hass, WEIGHT) == "0.0"
    await advance(hass, freezer, 1.0)


async def test_a_unit_change_is_written_at_once(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 30.0, timer=1)
    await advance(hass, freezer, 0.1)
    frame(coord, 1.0, timer=1, unit=1, scale=1000)  # 1 oz
    state = hass.states.get(WEIGHT)
    assert state is not None and state.state == "28.35"
    assert state.attributes["scale_unit"] == "ounce"
    assert _state(hass, "select.microbalance_weight_unit") == "ounce"


async def test_a_disconnect_is_written_at_once_and_cancels_the_timer(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, scale = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)  # waits for the backstop timer
    scale.disconnect()
    assert _state(hass, WEIGHT) == "unavailable"
    events = Events(hass)
    await advance(hass, freezer, 2.0)
    assert events.count(WEIGHT) == 0 and _state(hass, WEIGHT) == "unavailable"


async def test_unload_cancels_the_backstop_timer(
    hass: HomeAssistant, running, entry, freezer
) -> None:
    coord, _ = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    cancels: list[int] = []
    real = sensor_mod.async_call_later

    def spy(hass_: HomeAssistant, delay: float, action):  # noqa: ANN001, ANN202
        cancel = real(hass_, delay, action)

        def spy_cancel() -> None:
            cancels.append(1)
            cancel()

        return spy_cancel

    with patch.object(sensor_mod, "async_call_later", spy):
        frame(coord, 11.0)  # waits for the backstop timer, made with the spy
    assert cancels == []
    events = Events(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert cancels == [1]  # the unload cancelled the one timer
    after_unload = events.count(WEIGHT)
    await advance(hass, freezer, 2.0)
    assert events.count(WEIGHT) == after_unload
    assert not coord._frame_listeners  # noqa: SLF001


@pytest.mark.parametrize(
    ("immediate", "next_frame"),
    [
        (dict(weight=0.0), dict(weight=5.0)),  # tare
        (dict(weight=11.0), dict(weight=12.0)),  # standstill: unchanged frame
        (dict(weight=1.0, unit=1, scale=1000), dict(weight=2.0, unit=1, scale=1000)),
    ],
    ids=["tare", "standstill", "unit_change"],
)
async def test_an_immediate_write_cancels_the_running_backstop(
    hass: HomeAssistant, running, freezer, immediate: dict, next_frame: dict  # noqa: ANN001
) -> None:
    """The timer of the older pending value must not write a later one early."""
    coord, _ = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)  # pending, backstop due 0.5 s after the first write
    await advance(hass, freezer, 0.1)
    frame(coord, **immediate)  # 0.2 s: written at once
    shown = _state(hass, WEIGHT)
    assert shown != "10.0"
    await advance(hass, freezer, 0.1)
    frame(coord, **next_frame)  # 0.3 s: waits until 0.7 s
    assert _state(hass, WEIGHT) == shown
    await advance(hass, freezer, 0.25)  # 0.55 s: the stale timer would fire
    assert _state(hass, WEIGHT) == shown
    await advance(hass, freezer, 0.2)  # 0.75 s
    assert _state(hass, WEIGHT) != shown


async def test_the_first_frame_after_a_reconnect_is_written_at_once(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, scale = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    scale.disconnect()
    assert _state(hass, WEIGHT) == "unavailable"
    await advance(hass, freezer, 0.1)
    scale.connect()
    coord.async_update_listeners()  # available again, written a moment ago
    await advance(hass, freezer, 0.1)
    frame(coord, 50.0)  # 0.1 s after that write
    assert _state(hass, WEIGHT) == "50.0"
    await advance(hass, freezer, 0.1)
    frame(coord, 51.0)  # a later frame waits again
    assert _state(hass, WEIGHT) == "50.0"


async def test_a_pending_value_cleared_by_a_return_is_not_a_standstill(
    hass: HomeAssistant, running, freezer
) -> None:
    """10 shown, 11 pending, back to 10, 11 again: the second 11 must wait."""
    coord, _ = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)  # not two equal frames in a row: no standstill
    assert _state(hass, WEIGHT) == "10.0"
    await advance(hass, freezer, 0.2)  # 0.5 s: the backstop
    assert _state(hass, WEIGHT) == "11.0"


async def test_the_zero_rule_is_for_the_weight_only(
    hass: HomeAssistant, running, freezer
) -> None:
    """Flow rate and timer that fall to zero wait like any other change."""
    coord, _ = running
    frame(coord, 10.0, flow=2.0, timer=3)
    await advance(hass, freezer, 0.1)
    frame(coord, 10.0, flow=0.0, timer=0)
    assert _state(hass, FLOW) == "2.0"
    assert _state(hass, TIMER) == "3"
    await advance(hass, freezer, 0.4)
    assert _state(hass, FLOW) == "0.0"
    assert _state(hass, TIMER) == "0"


async def test_a_backstop_that_finds_nothing_new_writes_nothing(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    events = Events(hass)
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 11.0)
    frame(coord, 10.0)  # back before the timer; no pending value left
    await advance(hass, freezer, 1.0)
    assert events.count(WEIGHT) == 1


async def test_a_weight_without_gram_value_is_written_at_once(
    hass: HomeAssistant, running, freezer
) -> None:
    """Unit "gering": no value (None). It shows within the interval."""
    coord, _ = running
    frame(coord, 10.0)
    await advance(hass, freezer, 0.1)
    frame(coord, 5.0, unit=2)
    assert _state(hass, WEIGHT) == "unknown"
    await advance(hass, freezer, 0.1)
    frame(coord, 12.0)  # and back to grams
    assert _state(hass, WEIGHT) == "12.0"


# ------------------------------------------------------- the other entities


async def test_scale_frames_write_nothing_for_the_other_entities(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 10.0, timer=1)
    with Writes() as writes:
        for i in range(30):
            frame(coord, 10 + i * 0.4, flow=1.0 + i * 0.1, timer=2 + i // 5)
            await advance(hass, freezer, 0.2)
        for entity_id in OTHERS:
            assert writes.count(entity_id) == 0, entity_id
        assert writes.count(WEIGHT) > 0  # the control: the sensors do write


async def test_an_update_without_a_change_writes_nothing(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, scale = running
    frame(coord, 10.0, timer=1)
    scale.status(DeviceState.IDLE)
    await advance(hass, freezer, 1.0)
    with Writes() as writes:
        coord.async_update_listeners()
        assert writes.calls == []


async def test_the_other_entities_write_when_their_own_state_changes(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, scale = running
    frame(coord, 10.0, timer=1)
    with Writes() as writes:
        scale.status(DeviceState.TIMING)  # device state sensor and battery
        assert writes.count("sensor.microbalance_device_state") == 1
        assert writes.count("sensor.microbalance_battery") == 1
        assert writes.count("button.microbalance_tare") == 0
        scale.disconnect()  # availability: every entity
        for entity_id in OTHERS:
            assert writes.count(entity_id) >= 1, entity_id


# ------------------------------------------------- provider (the contract)


async def test_emit_sample_runs_for_every_frame_and_before_the_entities(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    order: list[str] = []
    real_emit = coord.provider.hub.emit_sample

    def emit(*args):  # noqa: ANN002, ANN202
        order.append("sample")
        return real_emit(*args)

    with patch.object(coord.provider.hub, "emit_sample", emit):
        orig_write = Entity.async_write_ha_state

        def mark(entity: Entity, *a, **k):  # noqa: ANN002, ANN003, ANN202
            if entity.entity_id == WEIGHT:
                order.append("write")
            return orig_write(entity, *a, **k)

        with patch.object(Entity, "async_write_ha_state", mark):
            for i in range(10):  # 0.6 s apart: each frame writes the weight
                frame(coord, 10.0 + i, timer=i)
                await advance(hass, freezer, 0.6)
            assert order == ["sample", "write"] * 10
            order.clear()
            for _ in range(20):  # unchanged frames: no write, still a sample
                frame(coord, 19.0, timer=9)
                await advance(hass, freezer, 0.05)
            assert order == ["sample"] * 20


# --------------------------------------------------------------- debug log


async def test_the_weight_jump_log_is_formatted_only_with_debug_on(
    hass: HomeAssistant, running, freezer
) -> None:
    coord, _ = running
    frame(coord, 10.0)
    with (
        patch.object(coord_mod._LOGGER, "isEnabledFor", return_value=False),  # noqa: SLF001
        patch.object(coord_mod._LOGGER, "debug") as debug,
    ):
        frame(coord, 90.0)  # a jump of 80 g
    assert not any("weight jump" in str(c.args[0]) for c in debug.call_args_list)
    with (
        patch.object(coord_mod._LOGGER, "isEnabledFor", return_value=True),  # noqa: SLF001
        patch.object(coord_mod._LOGGER, "debug") as debug,
    ):
        frame(coord, 10.0)
    assert any("weight jump" in str(c.args[0]) for c in debug.call_args_list)


# ----------------------------------------------- state_changed per second


def _fixture_brew() -> list[tuple[float, float, float]]:
    data = json.loads(FIXTURE.read_text())
    return [tuple(p) for p in data["brews_store"]["data"]["brews"][0]["profile"]]


def _interpolate(profile: list[tuple[float, float, float]], t: float) -> tuple[float, float]:
    if t <= profile[0][0]:
        return profile[0][1], profile[0][2]
    for (t0, w0, f0), (t1, w1, f1) in zip(profile, profile[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0)
            return round(w0 + k * (w1 - w0), 1), round(f0 + k * (f1 - f0), 1)
    return profile[-1][1], profile[-1][2]


async def stream_a_brew(
    hass: HomeAssistant, coord, freezer, seconds: float = 10.0, rate: float = 4.5  # noqa: ANN001
) -> tuple[Events, Writes]:
    """A real brew curve (anonymised store of the live installation) at the
    frame rate seen on the scale (4 to 5 per second)."""
    profile = _fixture_brew()
    events = Events(hass)
    with Writes() as writes:
        t = 0.0
        while t < seconds:
            weight, flow = _interpolate(profile, t + 10.0)
            frame(coord, weight, flow, timer=int(t))
            await advance(hass, freezer, 1 / rate, step=0.01)
            t += 1 / rate
    return events, writes


async def test_a_brew_writes_a_quarter_of_the_states_or_less(
    hass: HomeAssistant, running, freezer
) -> None:
    """Before this change each frame wrote all 14 entities (49 writes a second
    in this stream, measured on release 1.0.1). Now only weight, flow rate and
    timer write, each at most twice a second."""
    coord, _ = running
    events, writes = await stream_a_brew(hass, coord, freezer)
    assert len(writes.calls) / 10 <= 0.25 * 49
    assert events.count() / 10 < 6.4  # state_changed per second, base 1.0.1
    for entity_id in THROTTLED:
        assert writes.count(entity_id) <= 21, entity_id
    assert events.count() == len(writes.calls)  # each write is a new state
