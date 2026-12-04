"""Frame protocol: documented and captured byte sequences and the unit handling
of sensor frames."""

from __future__ import annotations

import pytest

from custom_components.difluid_scale.protocol import (
    CMD_AUTO_SEND_ON,
    CMD_DEVICE_DLINK_PRESS,
    CMD_DEVICE_DOUBLE_CLICK,
    CMD_DEVICE_LONG_PRESS,
    CMD_DEVICE_SENSOR,
    CMD_DEVICE_STATUS,
    CMD_GET_SERIAL,
    CMD_GET_SENSOR,
    CMD_GET_STATUS,
    CMD_INFO_FIRMWARE,
    CMD_INFO_MODEL,
    CMD_INFO_SERIAL,
    CMD_POWER_OFF,
    CMD_SETTINGS_UNIT_SWITCH_LOCK,
    CMD_SETTINGS_WEIGHT_UNIT,
    CMD_TARE,
    CMD_TIMER_START,
    CMD_TIMER_STOP,
    FUNC_DEVICE,
    FUNC_INFO,
    FUNC_SETTINGS,
    GRAMS_PER_OUNCE,
    KEY_EVENT_TYPES,
    KEY_POWER_CLICK,
    KEY_POWER_DOUBLE,
    KEY_POWER_LONG,
    KEY_TIMER_CLICK,
    KEY_TIMER_DOUBLE,
    KEY_TIMER_LONG,
    KEY_TIMER_PRESS,
    DeviceState,
    Frame,
    FrameBuffer,
    SensorData,
    SerialAssembler,
    StatusData,
    WeightUnit,
    build_frame,
    build_get_setting,
    build_set_setting,
    is_key_frame,
    parse_info_string,
    parse_key_event,
    parse_sensor,
    parse_setting,
    parse_status,
)

SENSOR_NEG = "df df 03 00 0d ff ff fc ac 00 00 00 00 00 00 e9 c0 00 1d"
SENSOR_NEG_2 = "df df 03 00 0d ff ff fc ac 00 00 00 00 00 00 eb f0 00 4f"
STATUS_IDLE_30 = "df df 03 05 08 05 1e 00 00 00 00 00 00 f1"
STATUS_IDLE_100_CHARGING = "df df 03 05 08 05 64 01 00 00 00 00 00 38"
SERIAL_PACKETS = (
    "df df 00 00 06 00 36 38 42 36 42 ec "
    "df df 00 00 06 01 33 32 34 31 37 c6 "
    "df df 00 00 06 02 42 30 30 30 30 c8"
)


def _hex(text: str) -> bytes:
    return bytes.fromhex(text)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (CMD_GET_STATUS, "df df 03 05 00 c6"),
        (CMD_GET_SENSOR, "df df 03 00 00 c1"),
        (CMD_AUTO_SEND_ON, "df df 01 00 01 01 c1"),
        (CMD_TARE, "df df 03 02 01 01 c5"),
        (CMD_TIMER_START, "df df 03 02 01 00 c4"),
        (CMD_TIMER_STOP, "df df 03 01 01 00 c3"),
        (CMD_GET_SERIAL, "df df 00 00 00 be"),
    ],
)
def test_commands_match_documented_byte_sequences(command: bytes, expected: str) -> None:
    assert command == _hex(expected)


def test_single_sensor_frame_decodes_negative_weight() -> None:
    frames = FrameBuffer().feed(_hex(SENSOR_NEG))
    assert len(frames) == 1
    sensor = parse_sensor(frames[0])
    assert sensor is not None
    assert sensor.weight == -85.2 and sensor.weight_grams == -85.2
    assert sensor.flow_rate == 0 and sensor.timer == 0
    assert sensor.unit == WeightUnit.GRAM


def test_echo_and_sensor_frame_in_one_notification() -> None:
    frames = FrameBuffer().feed(_hex("df df 01 00 01 01 c1 " + SENSOR_NEG_2))
    assert len(frames) == 2
    assert (frames[0].func, frames[0].cmd, frames[0].data) == (1, 0, b"\x01")
    sensor = parse_sensor(frames[1])
    assert sensor is not None and sensor.weight_grams == -85.2


def test_status_frame_idle_30_percent_not_charging() -> None:
    frames = FrameBuffer().feed(_hex(STATUS_IDLE_30))
    assert len(frames) == 1
    status = parse_status(frames[0])
    assert status is not None
    assert status.state == DeviceState.IDLE and status.state_name == "idle"
    assert status.battery == 30 and status.charging is False


def test_status_doc_example_idle_100_percent_charging() -> None:
    status = parse_status(FrameBuffer().feed(_hex(STATUS_IDLE_100_CHARGING))[0])
    assert status is not None and status.battery == 100 and status.charging


def test_frame_buffer_split_junk_bad_checksum_and_resync() -> None:
    buf = FrameBuffer()
    data = _hex("00 11 " + SENSOR_NEG)
    assert buf.feed(data[:5]) == []
    assert buf.feed(data[5:12]) == []
    assert len(buf.feed(data[12:])) == 1
    assert buf.feed(_hex("df df 03 05 00 c7")) == []  # bad checksum dropped
    assert len(buf.feed(CMD_GET_STATUS)) == 1  # resyncs afterwards


def test_frame_buffer_keeps_trailing_header_byte_and_clears() -> None:
    buf = FrameBuffer()
    assert buf.feed(b"\x00\x11\xdf") == []  # trailing 0xDF may start a header
    (frame,) = buf.feed(CMD_GET_STATUS[1:])
    assert (frame.func, frame.cmd) == (FUNC_DEVICE, CMD_DEVICE_STATUS)
    assert buf.feed(CMD_GET_STATUS[:4]) == []
    buf.clear()  # e.g. after a reconnect: the partial frame is dropped
    assert buf.feed(CMD_GET_STATUS[4:]) == []


def test_frame_buffer_discards_long_junk_and_recovers() -> None:
    buf = FrameBuffer()
    assert buf.feed(b"\x00" * (FrameBuffer.MAX_BUFFER + 10)) == []
    assert buf.feed(b"\xdf") == []  # a lone 0xDF may start the next header
    assert len(buf.feed(CMD_GET_STATUS[1:])) == 1


def test_serial_number_assembles_from_three_packets() -> None:
    frames = FrameBuffer().feed(_hex(SERIAL_PACKETS))
    assert len(frames) == 3
    asm = SerialAssembler()
    assert asm.feed(frames[0]) is None
    assert asm.feed(frames[1]) is None
    assert asm.feed(frames[2]) == "68B6B32417B0000"


def test_serial_number_assembles_out_of_order() -> None:
    frames = FrameBuffer().feed(_hex(SERIAL_PACKETS))
    asm = SerialAssembler()
    assert asm.feed(frames[2]) is None and asm.feed(frames[0]) is None
    assert asm.feed(frames[1]) == "68B6B32417B0000"


def test_serial_assembler_is_reusable_after_a_full_serial() -> None:
    """A complete serial clears the packets: the same instance assembles the
    next serial (here out of order) and does not return early."""
    frames = FrameBuffer().feed(_hex(SERIAL_PACKETS))
    asm = SerialAssembler()
    for frame in frames:
        asm.feed(frame)
    assert asm.feed(frames[2]) is None and asm.feed(frames[0]) is None
    assert asm.feed(frames[1]) == "68B6B32417B0000"


def test_serial_assembler_ignores_foreign_and_malformed_frames_and_resets() -> None:
    frames = FrameBuffer().feed(_hex(SERIAL_PACKETS))
    asm = SerialAssembler()
    assert asm.feed(Frame(FUNC_DEVICE, CMD_INFO_SERIAL, b"\x00AAAAA")) is None
    assert asm.feed(Frame(FUNC_INFO, CMD_INFO_MODEL, b"\x00AAAAA")) is None
    assert asm.feed(Frame(FUNC_INFO, CMD_INFO_SERIAL, b"\x00")) is None  # too short
    assert asm.feed(Frame(FUNC_INFO, CMD_INFO_SERIAL, b"\x03AAAAA")) is None  # no 4th packet
    asm.feed(frames[0])
    asm.feed(frames[1])
    asm.reset()  # a stale partial serial must not leak into the next attempt
    assert asm.feed(frames[2]) is None


def test_serial_assembler_empty_serial_yields_none() -> None:
    asm = SerialAssembler()
    results = [asm.feed(Frame(FUNC_INFO, CMD_INFO_SERIAL, bytes((i,)) + b"\x00\x00")) for i in range(3)]
    assert results == [None, None, None]


def test_model_and_firmware_strings_are_ascii_without_nul() -> None:
    buf = FrameBuffer()
    model = buf.feed(build_frame(FUNC_INFO, CMD_INFO_MODEL, b"DFT-S101"))[0]
    assert parse_info_string(model, CMD_INFO_MODEL) == "DFT-S101"
    assert parse_info_string(model, CMD_INFO_FIRMWARE) is None
    firmware = buf.feed(build_frame(FUNC_INFO, CMD_INFO_FIRMWARE, b"V001\x00\x00"))[0]
    assert parse_info_string(firmware, CMD_INFO_FIRMWARE) == "V001"


def test_info_string_rejects_other_function_and_empty_payload() -> None:
    assert parse_info_string(Frame(FUNC_DEVICE, CMD_INFO_MODEL, b"X"), CMD_INFO_MODEL) is None
    assert parse_info_string(Frame(FUNC_INFO, CMD_INFO_MODEL, b"\x00\x00"), CMD_INFO_MODEL) is None


def test_settings_responses_and_builders_match_doc_examples() -> None:
    buf = FrameBuffer()
    f = buf.feed(_hex("df df 01 04 01 01 c5"))
    assert len(f) == 1 and parse_setting(f[0]) == (CMD_SETTINGS_WEIGHT_UNIT, 1)
    assert WeightUnit(parse_setting(f[0])[1]) == WeightUnit.OUNCE
    f = buf.feed(_hex("df df 01 03 01 00 c3"))
    assert len(f) == 1
    assert parse_setting(f[0]) == (CMD_SETTINGS_UNIT_SWITCH_LOCK, 0)
    assert build_get_setting(CMD_SETTINGS_WEIGHT_UNIT) == _hex("df df 01 04 00 c3")
    assert build_set_setting(CMD_SETTINGS_WEIGHT_UNIT, 1) == _hex("df df 01 04 01 01 c5")
    assert build_set_setting(CMD_SETTINGS_UNIT_SWITCH_LOCK, 0) == _hex("df df 01 03 01 00 c3")


def test_parse_setting_rejects_other_function_and_empty_payload() -> None:
    assert parse_setting(Frame(FUNC_DEVICE, 4, b"\x01")) is None
    assert parse_setting(Frame(FUNC_SETTINGS, 4, b"")) is None


def test_key_frames_triggered_on_device() -> None:
    buf = FrameBuffer()
    f = buf.feed(_hex("df df 03 02 01 03 c7"))
    assert len(f) == 1 and parse_key_event(f[0]) == KEY_POWER_CLICK
    f = buf.feed(_hex("df df 03 02 01 02 c6"))
    assert len(f) == 1 and parse_key_event(f[0]) == KEY_TIMER_CLICK


@pytest.mark.parametrize(
    ("cmd", "timer_event", "power_event"),
    [
        (CMD_DEVICE_DOUBLE_CLICK, KEY_TIMER_DOUBLE, KEY_POWER_DOUBLE),
        (CMD_DEVICE_LONG_PRESS, KEY_TIMER_LONG, KEY_POWER_LONG),
    ],
)
def test_double_click_and_long_press_events(cmd: int, timer_event: str, power_event: str) -> None:
    assert parse_key_event(Frame(FUNC_DEVICE, cmd, b"\x02")) == timer_event
    assert parse_key_event(Frame(FUNC_DEVICE, cmd, b"\x03")) == power_event
    # 0/1 are echoes of app commands, not device events
    assert parse_key_event(Frame(FUNC_DEVICE, cmd, b"\x00")) is None
    assert parse_key_event(Frame(FUNC_DEVICE, cmd, b"\x01")) is None


def test_dlink_press_only_counts_when_triggered_on_device() -> None:
    assert parse_key_event(Frame(FUNC_DEVICE, CMD_DEVICE_DLINK_PRESS, b"\x01")) == KEY_TIMER_PRESS
    assert parse_key_event(Frame(FUNC_DEVICE, CMD_DEVICE_DLINK_PRESS, b"\x00")) is None


@pytest.mark.parametrize("cmd_frame", [CMD_TARE, CMD_TIMER_START, CMD_TIMER_STOP, CMD_POWER_OFF])
def test_echoes_of_own_commands_are_key_frames_without_event(cmd_frame: bytes) -> None:
    echo = FrameBuffer().feed(cmd_frame)[0]
    assert is_key_frame(echo) and parse_key_event(echo) is None


def test_key_event_types_cover_every_device_event() -> None:
    assert set(KEY_EVENT_TYPES) == {
        parse_key_event(Frame(FUNC_DEVICE, c, bytes((v,)))) for c in (2, 3, 4) for v in (2, 3)
    } | {KEY_TIMER_PRESS}


def test_key_event_rejects_non_key_and_empty_frames() -> None:
    assert not is_key_frame(Frame(FUNC_INFO, CMD_DEVICE_DOUBLE_CLICK, b"\x02"))
    assert not is_key_frame(Frame(FUNC_DEVICE, CMD_DEVICE_STATUS, b"\x02"))
    assert parse_key_event(Frame(FUNC_DEVICE, CMD_DEVICE_STATUS, b"\x03")) is None
    assert parse_key_event(Frame(FUNC_DEVICE, CMD_DEVICE_DOUBLE_CLICK, b"")) is None


def test_parse_sensor_and_status_reject_foreign_or_short_frames() -> None:
    assert parse_sensor(Frame(FUNC_INFO, CMD_DEVICE_SENSOR, bytes(13))) is None
    assert parse_sensor(Frame(FUNC_DEVICE, CMD_DEVICE_STATUS, bytes(13))) is None
    assert parse_sensor(Frame(FUNC_DEVICE, CMD_DEVICE_SENSOR, bytes(12))) is None
    assert parse_status(Frame(FUNC_INFO, CMD_DEVICE_STATUS, bytes(3))) is None
    assert parse_status(Frame(FUNC_DEVICE, CMD_DEVICE_SENSOR, bytes(3))) is None
    assert parse_status(Frame(FUNC_DEVICE, CMD_DEVICE_STATUS, bytes(2))) is None


def test_state_name_for_known_and_unknown_state() -> None:
    assert StatusData(DeviceState.TIMER_READY, 50, False, b"").state_name == "timer_ready"
    assert StatusData(99, 50, False, b"").state_name == "unknown_99"


@pytest.mark.parametrize(
    ("unit", "raw", "own_unit"),
    [(WeightUnit.GRAM, 364, 36.4), (WeightUnit.OUNCE, 1270, 1.27), (WeightUnit.GERING, 364, 36.4)],
)
def test_weight_in_display_unit(unit: int, raw: int, own_unit: float) -> None:
    assert SensorData(raw, 0, 0, 0, int(unit)).weight == own_unit


@pytest.mark.parametrize(
    ("unit", "raw", "grams"),
    [
        (WeightUnit.GRAM, 364, 36.4),  # raw is x10 g
        (WeightUnit.GRAM, -852, -85.2),
        (WeightUnit.OUNCE, 1270, 36.0),  # raw is x1000 oz: 1.270 oz
        (WeightUnit.OUNCE, 635, round(0.635 * GRAMS_PER_OUNCE, 2)),
        (WeightUnit.GERING, 364, None),  # no documented gram conversion
        (7, 364, None),  # unknown unit value: never guessed
    ],
)
def test_weight_in_grams_by_display_unit(unit: int, raw: int, grams: float | None) -> None:
    data = SensorData(weight_raw=raw, flow_raw=18, timer_raw=14, tick=0, unit=int(unit))
    assert data.weight_grams == grams
    assert data.flow_rate == 1.8 and data.timer == 14


def test_sensor_frame_decodes_flow_and_timer_counter() -> None:
    # data: weight 0x0000016c (36.4 g), flow 0x0012, timer 0x000e, tick, unit
    frame = build_frame(3, CMD_DEVICE_SENSOR, bytes.fromhex("0000016c0012000e0000000000"))
    (decoded,) = FrameBuffer().feed(frame)
    sensor = parse_sensor(decoded)
    assert sensor is not None
    assert (sensor.weight_grams, sensor.flow_rate, sensor.timer) == (36.4, 1.8, 14)
