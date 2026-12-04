"""Documentation and icons: every YAML example of the README is a valid
automation that uses only entities of the integration, and ``icons.json``
fits the entities."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.components.automation.config import (  # noqa: E402
    async_validate_config_item,
)
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.util.yaml import parse_yaml  # noqa: E402
from test_integration import SCALE_ENTITIES, _setup  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "difluid_scale"
EXAMPLE_ENTITY = re.compile(
    r"\b(?:sensor|binary_sensor|button|event|select|switch)\.[a-z0-9_]+"
)


def _readme_examples() -> list[str]:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("## Automation examples", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"```yaml\n(.*?)```", section, flags=re.DOTALL)


def test_readme_has_at_least_two_examples() -> None:
    assert len(_readme_examples()) >= 2


@pytest.mark.parametrize("index", range(len(_readme_examples())))
async def test_readme_example_is_a_valid_automation(
    hass: HomeAssistant, index: int
) -> None:
    config = parse_yaml(_readme_examples()[index])
    result = await async_validate_config_item(hass, "example", config)
    assert result is not None
    assert result.validation_error is None


async def test_the_example_validation_rejects_a_broken_automation(
    hass: HomeAssistant,
) -> None:
    """Guard of the test above: the validator raises on an invalid config."""
    config = parse_yaml(_readme_examples()[0])
    config["triggers"][0]["trigger"] = "no_such_trigger"
    with pytest.raises(Exception):  # noqa: B017 - the error type varies by version
        await async_validate_config_item(hass, "example", config)


async def test_readme_examples_use_only_entities_of_the_integration(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    ours = {entity_id for _, _, entity_id in SCALE_ENTITIES}
    registry = er.async_get(hass)
    assert {
        e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    } == ours
    used = set()
    for example in _readme_examples():
        lines = [ln for ln in example.splitlines() if "action:" not in ln]
        used |= set(EXAMPLE_ENTITY.findall("\n".join(lines)))
    assert used
    assert used <= ours


def test_event_types_in_readme_examples_exist() -> None:
    from custom_components.difluid_scale.protocol import KEY_EVENT_TYPES

    for example in _readme_examples():
        for event_type in re.findall(r"event_type == '([a-z_]+)'", example):
            assert event_type in KEY_EVENT_TYPES


# ------------------------------------------------------------------- icons


def test_icons_json_is_valid_and_translated() -> None:
    icons = json.loads((INTEGRATION / "icons.json").read_text(encoding="utf-8"))
    strings = json.loads((INTEGRATION / "strings.json").read_text(encoding="utf-8"))
    assert set(icons) == {"entity"}
    for platform, keys in icons["entity"].items():
        for key, spec in keys.items():
            assert key in strings["entity"][platform], (platform, key)
            assert spec["default"].startswith("mdi:")
            for icon in spec.get("state", {}).values():
                assert icon.startswith("mdi:")


async def test_icons_json_fits_the_entities(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    """Each icon key is a ``translation_key`` of an entity of that platform.
    Each entity without a device class (and so without a default icon of its
    class) has an icon."""
    icons = json.loads((INTEGRATION / "icons.json").read_text(encoding="utf-8"))
    await _setup(hass, entry)
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert len(entities) == len(SCALE_ENTITIES)
    keys = {(e.domain, e.translation_key) for e in entities}
    for platform, by_key in icons["entity"].items():
        for key in by_key:
            assert (platform, key) in keys, (platform, key)
    for e in entities:
        assert e.translation_key, e.entity_id
        assert e.icon is None and e.original_icon is None, e.entity_id
        if e.original_device_class is None:
            assert e.translation_key in icons["entity"].get(e.domain, {}), e.entity_id


def test_switch_icons_have_on_and_off_states() -> None:
    icons = json.loads((INTEGRATION / "icons.json").read_text(encoding="utf-8"))
    for key, spec in icons["entity"]["switch"].items():
        assert set(spec["state"]) == {"on", "off"}, key


def test_no_icon_in_code() -> None:
    for path in INTEGRATION.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "_attr_icon" not in text, path.name
        assert not re.search(r"\bicon\s*=", text), path.name
