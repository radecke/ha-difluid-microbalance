"""Config flow: Bluetooth discovery, user step and reconfigure (abort reasons,
selection lists, registry move)."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol

pytest.importorskip("pytest_homeassistant_custom_component")

from conftest import ADDR  # noqa: E402
from homeassistant.config_entries import (  # noqa: E402
    SOURCE_BLUETOOTH,
    SOURCE_IGNORE,
    SOURCE_USER,
)
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.data_entry_flow import FlowResultType  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402
from test_integration import _setup  # noqa: E402

from custom_components.difluid_scale.const import (  # noqa: E402
    DOMAIN,
    LOCAL_NAME_PREFIX,
    SERVICE_UUID,
)

OTHER = "11:22:33:44:55:66"
THIRD = "22:33:44:55:66:77"
FOREIGN = "99:88:77:66:55:44"
DISCOVERY = "custom_components.difluid_scale.config_flow.async_discovered_service_info"


@pytest.fixture(autouse=True)
def _bluetooth_loaded(hass: HomeAssistant) -> None:
    """The flow depends on ``bluetooth``; the tests patch the scanner list."""
    hass.config.components.add("bluetooth_adapters")
    hass.config.components.add("bluetooth")


@pytest.fixture
async def mock_setup_entry(hass: HomeAssistant) -> AsyncGenerator[AsyncMock]:
    """The flow tests do not set the entry up (no Bluetooth manager here);
    unload is patched too, as setup stores no runtime data."""
    with (
        patch(
            "custom_components.difluid_scale.async_setup_entry", return_value=True
        ) as mock,
        patch(
            "custom_components.difluid_scale.async_unload_entry", return_value=True
        ),
    ):
        yield mock
        # Unload inside the patch: the teardown of ``hass`` unloads the rest.
        for config_entry in hass.config_entries.async_entries(DOMAIN):
            await hass.config_entries.async_unload(config_entry.entry_id)


def _info(address: str, name: str | None, uuids: list[str] | None = None):
    return SimpleNamespace(address=address, name=name, service_uuids=uuids or [])


def _scale(address: str, name: str = f"{LOCAL_NAME_PREFIX} 1"):
    return _info(address, name, [SERVICE_UUID])


def _foreign(address: str = FOREIGN):
    return _info(address, "Kettle", ["0000180f-0000-1000-8000-00805f9b34fb"])


def _other_entry(hass: HomeAssistant, address: str) -> MockConfigEntry:
    e = MockConfigEntry(
        domain=DOMAIN, data={"address": address}, title=address, unique_id=address
    )
    e.add_to_hass(hass)
    return e


def _choices(result) -> dict:
    return result["data_schema"].schema["address"].container


# ------------------------------------------------------------- Bluetooth


async def test_bluetooth_discovery_confirm_creates_entry(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=_scale(OTHER, "Scale A")
    )
    progress = hass.config_entries.flow.async_progress()
    assert len(progress) == 1
    assert progress[0]["context"]["title_placeholders"] == {"name": "Scale A"}
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    assert result["description_placeholders"] == {"name": "Scale A"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Scale A"
    assert result["data"] == {"address": OTHER}
    assert result["result"].unique_id == OTHER
    assert len(mock_setup_entry.mock_calls) == 1


async def test_bluetooth_discovery_without_name_uses_address_as_title(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=_info(OTHER, None, [SERVICE_UUID]),
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["title"] == OTHER
    assert result["data"] == {"address": OTHER}
    assert len(mock_setup_entry.mock_calls) == 1


async def test_bluetooth_discovery_recognises_scale_by_name_only(
    hass: HomeAssistant,
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=_info(OTHER, f"{LOCAL_NAME_PREFIX} 7"),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"


async def test_bluetooth_discovery_of_configured_address_aborts(
    hass: HomeAssistant,
) -> None:
    _other_entry(hass, ADDR)
    _other_entry(hass, OTHER)
    for address in (ADDR, OTHER):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=_scale(address)
        )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


async def test_bluetooth_discovery_of_unsupported_device_aborts(
    hass: HomeAssistant,
) -> None:
    for info in (_foreign(), _foreign(THIRD), _info(OTHER, None)):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=info
        )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "not_supported"


# ------------------------------------------------------------------ user


async def test_user_step_lists_free_scales_and_creates_entry(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    _other_entry(hass, ADDR)
    found = [
        _scale(ADDR, "Configured"),
        _scale(OTHER, "Scale B"),
        _info(THIRD, None, [SERVICE_UUID]),
        _scale(OTHER, "Scale B again"),
        _foreign(),
    ]
    with patch(DISCOVERY, return_value=found):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"
        assert _choices(result) == {
            OTHER: f"Scale B ({OTHER})",
            THIRD: f"{THIRD} ({THIRD})",
        }
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"address": OTHER}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Scale B"
    assert result["data"] == {"address": OTHER}
    assert result["result"].unique_id == OTHER
    # The new entry and the configured one (loaded with the integration).
    assert len(mock_setup_entry.mock_calls) == 2
    assert {c.args[1].unique_id for c in mock_setup_entry.mock_calls} == {ADDR, OTHER}


async def test_user_step_keeps_ignored_scale_selectable(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    ignored = MockConfigEntry(
        domain=DOMAIN,
        data={},
        title="Ignored",
        unique_id=OTHER,
        source=SOURCE_IGNORE,
    )
    ignored.add_to_hass(hass)
    with patch(DISCOVERY, return_value=[_scale(OTHER, "Scale B")]) as discovery:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert _choices(result) == {OTHER: f"Scale B ({OTHER})"}
    discovery.assert_called_with(hass, connectable=True)


async def test_user_step_without_scale_aborts(hass: HomeAssistant) -> None:
    _other_entry(hass, ADDR)
    # Only a configured scale and a foreign device are in range.
    with patch(DISCOVERY, return_value=[_scale(ADDR), _foreign()]) as discovery:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    discovery.assert_called_with(hass, connectable=True)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_user_step_aborts_when_address_was_configured_meanwhile(
    hass: HomeAssistant,
) -> None:
    with patch(DISCOVERY, return_value=[_scale(ADDR), _scale(OTHER)]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert set(_choices(result)) == {ADDR, OTHER}
        _other_entry(hass, OTHER)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"address": OTHER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


# ------------------------------------------------------------- reconfigure


async def test_reconfigure_without_scale_aborts(
    hass: HomeAssistant, entry
) -> None:
    other = _other_entry(hass, OTHER)
    # The scale of this entry, the scale of the other entry and a foreign
    # device: no other free scale.
    with patch(DISCOVERY, return_value=[_scale(OTHER), _foreign()]):
        result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"
    assert other.data["address"] == OTHER
    assert entry.data["address"] == ADDR


async def test_reconfigure_form_offers_free_scales_and_defaults_to_old_address(
    hass: HomeAssistant, entry
) -> None:
    _other_entry(hass, OTHER)
    found = [
        _scale(ADDR, "Own scale"),
        _scale(OTHER, "Taken"),
        _scale(THIRD, "Free"),
        _scale(THIRD, "Free again"),
        _foreign(),
    ]
    with patch(DISCOVERY, return_value=found):
        result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert _choices(result) == {
        ADDR: f"Own scale ({ADDR})",
        THIRD: f"Free ({THIRD})",
    }
    key = next(iter(result["data_schema"].schema))
    assert key.default() == ADDR


async def test_reconfigure_keeps_ignored_scale_selectable_and_scans_connectable(
    hass: HomeAssistant, entry
) -> None:
    MockConfigEntry(
        domain=DOMAIN,
        data={},
        title="Ignored",
        unique_id=THIRD,
        source=SOURCE_IGNORE,
    ).add_to_hass(hass)
    with patch(DISCOVERY, return_value=[_scale(THIRD, "Free")]) as discovery:
        result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert _choices(result) == {THIRD: f"Free ({THIRD})"}
    discovery.assert_called_with(hass, connectable=True)


async def test_reconfigure_form_has_no_default_when_old_scale_is_out_of_range(
    hass: HomeAssistant, entry
) -> None:
    with patch(DISCOVERY, return_value=[_scale(THIRD, "Free")]):
        result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert list(_choices(result)) == [THIRD]
    key = next(iter(result["data_schema"].schema))
    assert key.default is vol.UNDEFINED


async def test_reconfigure_to_address_of_another_entry_aborts(
    hass: HomeAssistant, entry
) -> None:
    with patch(DISCOVERY, return_value=[_scale(OTHER), _scale(THIRD)]):
        result = await entry.start_reconfigure_flow(hass)
        assert set(_choices(result)) == {OTHER, THIRD}
        # Another entry takes the address while the form is open.
        _other_entry(hass, OTHER)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"address": OTHER}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data["address"] == ADDR
    assert entry.unique_id == ADDR


async def test_reconfigure_to_same_address_keeps_registries(
    hass: HomeAssistant, entry, no_ble, lovelace, clock
) -> None:
    await _setup(hass, entry)
    ent_reg = er.async_get(hass)
    weight = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{ADDR}_weight")
    assert weight is not None
    with patch(DISCOVERY, return_value=[_scale(ADDR), _scale(THIRD)]):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"address": ADDR}
        )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["address"] == ADDR
    assert entry.unique_id == ADDR
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{ADDR}_weight") == weight
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [d.identifiers for d in devices] == [{(DOMAIN, ADDR)}]


async def test_reconfigure_move_skips_devices_without_the_old_identifier(
    hass: HomeAssistant, entry, mock_setup_entry: AsyncMock
) -> None:
    dev_reg = dr.async_get(hass)
    own = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, ADDR)},
        connections={(dr.CONNECTION_BLUETOOTH, ADDR)},
    )
    stray = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "stray")},
        connections={(dr.CONNECTION_BLUETOOTH, "stray")},
    )
    with patch(DISCOVERY, return_value=[_scale(OTHER)]):
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"address": OTHER}
        )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert dev_reg.async_get(own.id).identifiers == {(DOMAIN, OTHER)}
    assert dev_reg.async_get(stray.id).identifiers == {(DOMAIN, "stray")}
    assert dev_reg.async_get(own.id).connections == {(dr.CONNECTION_BLUETOOTH, OTHER)}
    assert dev_reg.async_get(stray.id).connections == {
        (dr.CONNECTION_BLUETOOTH, "stray")
    }
    assert entry.data["address"] == OTHER
    assert entry.unique_id == OTHER
    # The entry reloads once to pick up the new address.
    assert len(mock_setup_entry.mock_calls) == 1
    assert mock_setup_entry.mock_calls[0].args[1] is entry
