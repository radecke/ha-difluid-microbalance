"""Frame protocol: the module's own self-test (documented and captured byte
sequences) and the unit handling of sensor frames."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

from custom_components.difluid_scale.protocol import (
    GRAMS_PER_OUNCE,
    FrameBuffer,
    SensorData,
    WeightUnit,
    build_frame,
    parse_sensor,
)

ROOT = Path(__file__).resolve().parents[1]


def test_protocol_self_test() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "custom_components.difluid_scale.protocol"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "protocol self-test OK" in result.stdout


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
    frame = build_frame(3, 0, bytes.fromhex("0000016c0012000e0000000000"))
    (decoded,) = FrameBuffer().feed(frame)
    sensor = parse_sensor(decoded)
    assert sensor is not None
    assert (sensor.weight_grams, sensor.flow_rate, sensor.timer) == (36.4, 1.8, 14)
