"""Hand-over of the brew features to Coffee Assistant: entry migration to 1.6,
the repair issue, the import marker, the old Lovelace resource.

Data comes from the live installation (tests/fixtures, anonymised): the stores
and options of 0.4.0 to 0.8.0b3. 1.0.0b9 wrote entry 1.5, 0.7.0 wrote 1.4.
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

pytest.importorskip("pytest_homeassistant_custom_component")

from conftest import ADDR  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers import issue_registry as ir  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402
from test_integration import SCALE_ENTITIES, _setup  # noqa: E402

from custom_components.difluid_scale.const import DOMAIN  # noqa: E402
from custom_components.difluid_scale.legacy import (  # noqa: E402
    async_remove_legacy_resource,
    issue_id,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text())


LIVE_0_4_0 = _fixture("live_2026-11-21.json")
LIVE_0_8_0 = _fixture("live_recipes_2026-11-27.json")
LIVE_RECIPES = _fixture("live_recipe_store_2026-11-27.json")
STOP_0_6_0 = _fixture("stop_learning_0.6.0b2_written.json")

# The entities of the brew features exactly as 1.0.0b9 registered them
# (written out from its sensor/number/button/select/switch/event modules, not
# taken from the integration's own constant).
B9_BREW_ENTITIES = {
    "sensor": [
        "last_dose", "last_yield", "brew_ratio", "brew_duration", "brew_count",
        "coffee_total", "stop_latency", "stop_switch_latency", "stop_drip",
        "stop_samples", "stop_deviation", "predicted_shot_time", "last_pump_power",
        "throttle_power_exponent", "throttle_samples",
    ],
    "number": [
        "dose_correction", "target_ratio", "target_shot_time", "throttle_floor",
        "standard_pump_power", "allonge_flow", "full_flow", "grind_setting",
        "fallback_dose",
    ],
    "button": ["reset_stop_learning", "reset_throttle_learning"],
    "select": ["bean", "throttle_mode", "pump_profile", "recipe"],
    "switch": ["brew_ready", "throttle_learning"],
    "event": ["auto_stop", "throttle"],
}
# 0.7.0 also had the fixed target yield number (removed in 1.0.0b9).
V070_EXTRA = {"number": ["target_yield"]}

KEYS = {
    "brews": f"{DOMAIN}.brews.{{}}",
    "stop": f"{DOMAIN}.stop_learning.{{}}",
    "beans": f"{DOMAIN}.beans.{{}}",
    "recipes": f"{DOMAIN}.recipes.{{}}",
    "marker": f"{DOMAIN}.coffee_assistant_import.{{}}",
}
B9_OPTIONS = {
    **LIVE_0_8_0["options"],
    "pump_power": "number.espresso_pump_power",
    "grind_min": 0.0,
    "grind_max": 40.0,
    "grind_step": 0.5,
}


def _store(entry_id: str, name: str, version: int, minor: int, data: Any) -> dict:
    key = KEYS[name].format(entry_id)
    return {"version": version, "minor_version": minor, "key": key, "data": data}


def _b9_stores(entry_id: str) -> dict[str, dict]:
    stores = {
        "brews": _store(entry_id, "brews", 1, 2, LIVE_0_4_0["brews_store"]["data"]),
        "stop": _store(
            entry_id,
            "stop",
            1,
            6,
            {
                **LIVE_0_4_0["stop_store"]["data"],
                "settings": {"target_ratio": 2.8, "bean_id": "01KBEAN0000000000000000002"},
                "throttle": {"settings": LIVE_0_8_0["throttle_settings"]},
                "profiles": LIVE_0_8_0["throttle_profiles"],
            },
        ),
        "beans": _store(entry_id, "beans", 1, 1, LIVE_0_8_0["beans_store"]["data"]),
        "recipes": _store(
            entry_id,
            "recipes",
            1,
            1,
            {"recipes": LIVE_RECIPES["recipes"], "active": LIVE_RECIPES["active"]},
        ),
    }
    return {KEYS[k].format(entry_id): v for k, v in stores.items()}


def _v070_stores(entry_id: str) -> dict[str, dict]:
    """0.7.0 had brews and the stop learning store only (no bean/recipe store)."""
    stop = copy.deepcopy(STOP_0_6_0)
    stop["key"] = KEYS["stop"].format(entry_id)
    return {
        KEYS["brews"].format(entry_id): _store(
            entry_id, "brews", 1, 2, LIVE_0_4_0["brews_store"]["data"]
        ),
        stop["key"]: stop,
    }


def _v070_options(minor: int) -> dict[str, Any]:
    """Options of 0.7.0 (entry 1.4): the beans carry their runtime values
    (ratios per profile, profile) themselves."""
    options = {
        k: v for k, v in LIVE_0_8_0["options"].items() if k != "beans"
    }
    options["beans"] = [
        {**bean, "ratios": {"standard": bean["ratio"]}, "profile": "standard"}
        for bean in LIVE_0_8_0["options"]["beans"]
    ]
    if minor < 2:
        options["tare_window"] = 5.0  # dropped by the old migration 1.1 -> 1.2
    return options


def _brew_entity_registry(
    hass: HomeAssistant, entry: MockConfigEntry, extra: bool = False
) -> list[str]:
    registry = er.async_get(hass)
    ids = []
    layout = dict(B9_BREW_ENTITIES)
    if extra:
        layout["number"] = layout["number"] + V070_EXTRA["number"]
    for platform, keys in layout.items():
        for key in keys:
            ent = registry.async_get_or_create(
                platform,
                DOMAIN,
                f"{ADDR}_{key}",
                suggested_object_id=f"microbalance_{key}",
                config_entry=entry,
            )
            ids.append(ent.entity_id)
    return ids


def _entry(options: dict | None = None, minor: int = 5) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"address": ADDR},
        title="Microbalance",
        unique_id=ADDR,
        version=1,
        minor_version=minor,
        options=options or {},
    )


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, issue_id(entry.entry_id))


def _prepare(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    entry: MockConfigEntry,
    stores: dict[str, dict],
    extra: bool = False,
) -> list[str]:
    entry.add_to_hass(hass)
    for key, value in stores.items():
        hass_storage[key] = copy.deepcopy(value)
    hass.config.components.add("bluetooth_adapters")
    hass.config.components.add("bluetooth")
    return _brew_entity_registry(hass, entry, extra)


# --------------------------------------------------- b9 and 0.7.0 migration


async def test_b9_entry_1_5_to_1_6(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    entry = _entry(copy.deepcopy(B9_OPTIONS), minor=5)
    stores = _b9_stores(entry.entry_id)
    removed_ids = _prepare(hass, hass_storage, entry, stores)
    assert len(removed_ids) == 15 + 9 + 2 + 4 + 2 + 2
    await _setup(hass, entry)
    assert entry.state.name == "LOADED"
    assert (entry.version, entry.minor_version) == (1, 6)
    registry = er.async_get(hass)
    for entity_id in removed_ids:
        assert registry.async_get(entity_id) is None, entity_id
    # The scale's own entities are there.
    ours = {
        e.unique_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert ours == {f"{ADDR}_{key}" for _, key, _ in SCALE_ENTITIES}
    # Stores and options are exactly as they were (nothing imported yet).
    for key, value in stores.items():
        assert hass_storage[key] == value, key
    assert dict(entry.options) == B9_OPTIONS
    # The repair points to the import in Coffee Assistant.
    issue = _issue(hass, entry)
    assert issue is not None
    assert issue.translation_key == "coffee_assistant_available"
    assert issue.is_fixable is False and issue.is_persistent is True
    assert issue.translation_placeholders == {"name": "Microbalance"}


@pytest.mark.parametrize("minor", [1, 2, 3, 4])
async def test_v070_entry_chains_to_1_6_and_leaves_data_alone(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock, minor
) -> None:
    """0.7.0 wrote 1.4 (1.1 to 1.3 are older 0.x); all end at 1.6 with stores
    and options exactly as they were; Coffee Assistant converts them."""
    options = _v070_options(minor)
    entry = _entry(copy.deepcopy(options), minor=minor)
    stores = _v070_stores(entry.entry_id)
    removed_ids = _prepare(hass, hass_storage, entry, stores, extra=True)
    assert len(removed_ids) == 15 + 10 + 2 + 4 + 2 + 2
    await _setup(hass, entry)
    assert (entry.version, entry.minor_version) == (1, 6)
    registry = er.async_get(hass)
    assert all(registry.async_get(e) is None for e in removed_ids)
    for key, value in stores.items():
        assert hass_storage[key] == value, key
    assert dict(entry.options) == options
    # No bean or recipe store was created on the way.
    assert KEYS["beans"].format(entry.entry_id) not in hass_storage
    assert KEYS["recipes"].format(entry.entry_id) not in hass_storage
    assert _issue(hass, entry) is not None


async def test_migration_is_idempotent_and_keeps_the_issue(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    entry = _entry(copy.deepcopy(B9_OPTIONS))
    stores = _b9_stores(entry.entry_id)
    _prepare(hass, hass_storage, entry, stores)
    await _setup(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (entry.version, entry.minor_version) == (1, 6)
    assert _issue(hass, entry) is not None
    assert dict(entry.options) == B9_OPTIONS
    for key, value in stores.items():
        assert hass_storage[key] == value


async def test_stores_are_not_rewritten_by_the_probe(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    """Loading a store with a different version would make Home Assistant save
    it again with the loader's version; the stop store (1.6) must stay 1.6."""
    entry = _entry(copy.deepcopy(B9_OPTIONS))
    stores = _b9_stores(entry.entry_id)
    _prepare(hass, hass_storage, entry, stores)
    saved: list[str] = []
    from homeassistant.helpers.storage import Store

    original = Store.async_save

    async def _spy(self, data):
        saved.append(self.key)
        return await original(self, data)

    with patch.object(Store, "async_save", _spy):
        await _setup(hass, entry)
    assert [k for k in saved if k.startswith(f"{DOMAIN}.")] == []
    assert hass_storage[KEYS["stop"].format(entry.entry_id)]["minor_version"] == 6


async def test_downgrade_is_refused(
    hass: HomeAssistant, no_ble, lovelace, clock
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={"address": ADDR}, title="Microbalance",
        unique_id=ADDR, version=2, minor_version=0,
    )
    entry.add_to_hass(hass)
    hass.config.components.add("bluetooth_adapters")
    hass.config.components.add("bluetooth")
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state.name == "MIGRATION_ERROR"


# ---------------------------------------------------------------- fresh


async def test_fresh_install_has_no_repair_and_writes_nothing(
    hass: HomeAssistant, hass_storage: dict[str, Any], entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    assert _issue(hass, entry) is None
    assert not ir.async_get(hass).issues
    assert not [k for k in hass_storage if k.startswith(DOMAIN)]
    assert dict(entry.options) == {}


async def test_fresh_entry_at_1_5_without_data_gets_no_repair(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    """A b9 entry that never brewed: migrated, no repair (nothing to import)."""
    entry = _entry({}, minor=5)
    _prepare(hass, hass_storage, entry, {})
    await _setup(hass, entry)
    assert (entry.version, entry.minor_version) == (1, 6)
    assert _issue(hass, entry) is None


@pytest.mark.parametrize("what", ["options", "store"])
async def test_repair_when_only_options_or_only_a_store_exist(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock, what
) -> None:
    entry = _entry(
        {"tail_seconds": 3.0, "stop_switch": "switch.coffee_machine_relay"}
        if what == "options"
        else {},
        minor=5,
    )
    stores = (
        {}
        if what == "options"
        else {KEYS["recipes"].format(entry.entry_id): _b9_stores(entry.entry_id)[
            KEYS["recipes"].format(entry.entry_id)
        ]}
    )
    _prepare(hass, hass_storage, entry, stores)
    await _setup(hass, entry)
    assert _issue(hass, entry) is not None


# ------------------------------------------------------------ import marker


def _marker(entry_id: str) -> dict:
    return _store(
        entry_id,
        "marker",
        1,
        1,
        {
            "imported": True,
            "station_entry_id": "01STATION0000000000000000001",
            "imported_at": "2026-11-28T20:15:00+00:00",
        },
    )


async def test_marker_present_deletes_stores_options_and_repair(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    options = {**B9_OPTIONS, "custom_other": 1}  # not one of the brew options
    entry = _entry(copy.deepcopy(options))
    stores = _b9_stores(entry.entry_id)
    marker = _marker(entry.entry_id)
    _prepare(hass, hass_storage, entry, {**stores, marker["key"]: marker})
    # The repair of an earlier run is gone with the import.
    ir.async_create_issue(
        hass, DOMAIN, issue_id(entry.entry_id), is_fixable=False,
        severity=ir.IssueSeverity.WARNING, translation_key="coffee_assistant_available",
    )
    await _setup(hass, entry)
    assert _issue(hass, entry) is None
    for key in stores:
        assert key not in hass_storage, key
    assert dict(entry.options) == {"custom_other": 1}
    assert hass_storage[marker["key"]] == marker  # stays
    assert entry.state.name == "LOADED"


async def test_marker_written_after_setup_cleans_up_on_reload(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    """Coffee Assistant writes the marker, then reloads this entry."""
    entry = _entry(copy.deepcopy(B9_OPTIONS))
    stores = _b9_stores(entry.entry_id)
    _prepare(hass, hass_storage, entry, stores)
    await _setup(hass, entry)
    assert _issue(hass, entry) is not None
    marker = _marker(entry.entry_id)
    hass_storage[marker["key"]] = marker
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, entry) is None
    assert not [k for k in stores if k in hass_storage]
    assert dict(entry.options) == {}
    # Again: nothing left to do, nothing fails.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state.name == "LOADED" and _issue(hass, entry) is None


async def test_marker_that_says_not_imported_does_not_delete(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    entry = _entry(copy.deepcopy(B9_OPTIONS))
    stores = _b9_stores(entry.entry_id)
    marker = _marker(entry.entry_id)
    marker["data"]["imported"] = False
    _prepare(hass, hass_storage, entry, {**stores, marker["key"]: marker})
    await _setup(hass, entry)
    for key, value in stores.items():
        assert hass_storage[key] == value
    assert _issue(hass, entry) is not None


async def test_marker_migrates_a_1_5_entry_in_one_go(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    """Imported while the entry was still at 1.5 (Coffee Assistant ran first)."""
    entry = _entry(copy.deepcopy(B9_OPTIONS), minor=5)
    stores = _b9_stores(entry.entry_id)
    marker = _marker(entry.entry_id)
    removed = _prepare(hass, hass_storage, entry, {**stores, marker["key"]: marker})
    await _setup(hass, entry)
    assert (entry.version, entry.minor_version) == (1, 6)
    registry = er.async_get(hass)
    assert all(registry.async_get(e) is None for e in removed)
    assert not [k for k in stores if k in hass_storage]
    assert _issue(hass, entry) is None


async def test_remove_entry_deletes_stores_marker_and_repair(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    entry = _entry(copy.deepcopy(B9_OPTIONS))
    stores = _b9_stores(entry.entry_id)
    marker = _marker(entry.entry_id)
    _prepare(hass, hass_storage, entry, {**stores, marker["key"]: marker})
    marker["data"]["imported"] = False  # not imported: the data goes anyway
    hass_storage[marker["key"]] = copy.deepcopy(marker)
    await _setup(hass, entry)
    assert _issue(hass, entry) is not None
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not [k for k in hass_storage if k.startswith(DOMAIN)]
    assert _issue(hass, entry) is None


# ----------------------------------------------- the old Lovelace resource

OLD_URL = f"/{DOMAIN}/difluid-brew-card.js?v=1.0.0b9"


async def _resources(hass: HomeAssistant):
    resources = hass.data["lovelace"].resources
    if not resources.loaded:
        await resources.async_load()
        resources.loaded = True
    return resources


async def test_old_resource_is_unregistered_at_setup(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    resources = await _resources(hass)
    await resources.async_create_item({"res_type": "module", "url": OLD_URL})
    await resources.async_create_item(
        {"res_type": "module", "url": "/hacsfiles/other-card/other-card.js"}
    )
    await resources.async_create_item(
        {"res_type": "module", "url": "/coffee_assistant/coffee-assistant-card.js?v=1.0.0b1"}
    )
    await _setup(hass, entry)
    urls = [r["url"] for r in resources.async_items()]
    assert sorted(urls) == [
        "/coffee_assistant/coffee-assistant-card.js?v=1.0.0b1",
        "/hacsfiles/other-card/other-card.js",
    ]


async def test_no_card_resource_registered_and_no_http_dependency(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    resources = await _resources(hass)
    assert not [r for r in resources.async_items() if DOMAIN in r["url"]]
    manifest = json.loads(
        (Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
         / "manifest.json").read_text()
    )
    assert manifest["version"] == "1.0.1b1"
    assert manifest["dependencies"] == ["bluetooth_adapters"]
    assert manifest["requirements"] == []
    assert not (Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
                / "www").exists()


async def test_lovelace_yaml_mode_does_not_crash(
    hass: HomeAssistant, entry, no_ble, clock, caplog
) -> None:
    assert await async_setup_component(
        hass, "lovelace", {"lovelace": {"mode": "yaml", "resource_mode": "yaml"}}
    )
    await _setup(hass, entry)
    assert entry.state.name == "LOADED"
    assert not [
        r for r in caplog.records
        if r.levelno >= logging.WARNING and "Lovelace resource" in r.getMessage()
    ]


async def test_no_lovelace_does_not_crash(hass: HomeAssistant, caplog) -> None:
    assert "lovelace" not in hass.data
    await async_remove_legacy_resource(hass)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_failing_resource_delete_only_warns(
    hass: HomeAssistant, entry, no_ble, lovelace, clock, caplog
) -> None:
    resources = await _resources(hass)
    await resources.async_create_item({"res_type": "module", "url": OLD_URL})

    async def _boom(_item_id: str) -> None:
        raise RuntimeError("storage broke")

    with (
        patch.object(resources, "async_delete_item", _boom),
        caplog.at_level(logging.WARNING),
    ):
        await _setup(hass, entry)
    assert entry.state.name == "LOADED"
    assert "Could not remove the old Lovelace resource" in caplog.text


async def test_repair_name_and_diagnostics_title_without_address(
    hass: HomeAssistant, hass_storage: dict[str, Any], no_ble, lovelace, clock
) -> None:
    """A manual setup without a name: the entry's title is the BLE address.
    Neither the repair that points to Coffee Assistant nor the diagnostics
    may show it (successor of b9's test of the same name, which covered the
    stop-switch repair that moved to Coffee Assistant)."""
    from custom_components.difluid_scale.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"address": ADDR},
        title=ADDR,
        unique_id=ADDR,
        version=1,
        minor_version=5,
        options=copy.deepcopy(B9_OPTIONS),
    )
    _prepare(hass, hass_storage, entry, _b9_stores(entry.entry_id))
    await _setup(hass, entry)
    assert entry.state.name == "LOADED"
    issue = _issue(hass, entry)
    assert issue is not None
    assert issue.translation_placeholders == {"name": "DiFluid Microbalance"}
    assert ADDR not in json.dumps(issue.translation_placeholders)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"]["title"] == "**REDACTED**"
    assert ADDR not in json.dumps(diag)


# ----------------------------------------------- stores, registry, resources


async def test_downgrade_is_refused_without_touching_the_entry(hass: HomeAssistant) -> None:
    """Called directly: Home Assistant 2026.11 refuses a newer major version
    before the migration runs, 2026.5 does not."""
    from custom_components.difluid_scale import async_migrate_entry

    entry = MockConfigEntry(
        domain=DOMAIN, data={"address": ADDR}, title="Microbalance",
        unique_id=ADDR, version=2, minor_version=0,
    )
    entry.add_to_hass(hass)
    assert await async_migrate_entry(hass, entry) is False
    assert (entry.version, entry.minor_version) == (2, 0)


@pytest.mark.parametrize(
    ("major", "minor"),
    [(1, 6), (2, 1)],  # another layout of the same major; a newer major version
)
async def test_store_of_another_layout_counts_as_present_and_stays_untouched(
    hass: HomeAssistant, hass_storage: dict[str, Any], major: int, minor: int
) -> None:
    from custom_components.difluid_scale.legacy import async_has_legacy_data

    entry = _entry()
    entry.add_to_hass(hass)
    key = KEYS["stop"].format(entry.entry_id)
    stored = {"version": major, "minor_version": minor, "key": key, "data": {"samples": [1, 2]}}
    hass_storage[key] = copy.deepcopy(stored)
    assert await async_has_legacy_data(hass, entry) is True
    assert hass_storage[key] == stored  # not migrated, not saved again


async def test_unreadable_store_counts_as_present_and_is_logged(
    hass: HomeAssistant, caplog
) -> None:
    from custom_components.difluid_scale.legacy import (
        async_has_legacy_data,
        async_import_done,
    )

    entry = _entry()
    entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.difluid_scale.legacy._ReadOnlyStore.async_load",
            side_effect=OSError("disk"),
        ),
        caplog.at_level(logging.DEBUG),
    ):
        assert await async_has_legacy_data(hass, entry) is True
        assert await async_import_done(hass, entry) is False  # no marker proven
    assert "could not be read, treated as present" in caplog.text


async def test_only_brew_entities_of_this_entry_and_integration_are_removed(
    hass: HomeAssistant,
) -> None:
    from custom_components.difluid_scale.legacy import async_remove_assistant_entities

    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    def _add(platform: str, unique_id: str, name: str) -> str:
        return registry.async_get_or_create(
            "sensor", platform, unique_id, suggested_object_id=name, config_entry=entry
        ).entity_id

    brew = _add(DOMAIN, f"{ADDR}_last_dose", "brew")
    weight = _add(DOMAIN, f"{ADDR}_weight", "weight")  # a scale entity
    foreign_prefix = _add(DOMAIN, "11:22:33:44:55:66_last_dose", "other_scale")
    foreign_platform = _add("other_integration", f"{ADDR}_last_dose", "other_platform")
    assert async_remove_assistant_entities(hass, entry) == 1
    assert registry.async_get(brew) is None
    for kept in (weight, foreign_prefix, foreign_platform):
        assert registry.async_get(kept) is not None


class _Resources:
    """Lovelace resources of the older layout (a dict in ``hass.data``)."""

    def __init__(self, items: list[dict[str, str]], loaded: bool) -> None:
        self.items = items
        self.loaded = loaded
        self.load_calls = 0

    async def async_load(self) -> None:
        self.load_calls += 1

    def async_items(self) -> list[dict[str, str]]:
        return self.items

    async def async_delete_item(self, item_id: str) -> None:
        self.items = [i for i in self.items if i["id"] != item_id]


@pytest.mark.parametrize("loaded", [True, False])
async def test_old_resource_is_removed_from_the_dict_layout_of_older_homeassistant(
    hass: HomeAssistant, loaded: bool
) -> None:
    resources = _Resources(
        [{"id": "a", "url": OLD_URL}, {"id": "b", "url": "/hacsfiles/other.js"}], loaded
    )
    hass.data["lovelace"] = {"mode": "storage", "resources": resources}
    await async_remove_legacy_resource(hass)
    assert [i["id"] for i in resources.items] == ["b"]
    assert resources.load_calls == (0 if loaded else 1)  # loaded on demand only


@pytest.mark.parametrize(
    "lovelace_data",
    [
        {"mode": "yaml", "resources": _Resources([{"id": "a", "url": OLD_URL}], True)},
        {"mode": "storage", "resources": None},
    ],
)
async def test_dict_layout_in_yaml_mode_or_without_resources_is_left_alone(
    hass: HomeAssistant, lovelace_data: dict[str, Any]
) -> None:
    hass.data["lovelace"] = lovelace_data
    await async_remove_legacy_resource(hass)
    resources = lovelace_data["resources"]
    if resources is not None:
        assert [i["id"] for i in resources.items] == ["a"]
