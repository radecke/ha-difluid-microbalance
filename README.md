<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/custom_components/difluid_scale/brand/dark_logo@2x.png">
    <img alt="DiFluid Microbalance" src="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/custom_components/difluid_scale/brand/logo@2x.png" width="412">
  </picture>
</p>

# DiFluid Microbalance for Home Assistant

A Home Assistant custom integration for the **DiFluid Microbalance** coffee scale over Bluetooth Low Energy.

- **Live scale:** weight, flow rate, brew timer and battery; tare and timer control from Home Assistant; the scale's settings (weight unit, auto timer start and stop); an event for the buttons on the scale.
- **Scale interface for Coffee Assistant:** the integration offers every weight frame, the scale's timer and the commands tare (used by the station's Tare button) and stop timer to [Coffee Assistant](https://github.com/radecke/ha-coffee-assistant) (a separate integration, 1.0.0 or newer), which turns them into brew recording, auto-stop, pump profiles, beans and recipes. Without Coffee Assistant the scale works as before.
- **Diagnostics** download.

Tested with model `DFT-S101`, firmware `V320` and `V326`.

> Not affiliated with or endorsed by DiFluid.

**Brew features moved.** Brew recording and history, the brew card, auto-stop, pump profiles and pump throttle, beans, recipes and the profile editor were part of DiFluid Microbalance up to 1.0.0b9 and are now in **[Coffee Assistant](https://github.com/radecke/ha-coffee-assistant)**. They work with this scale precisely, and with any other scale through its entities. Coming from DiFluid 0.7.0 or 1.0.0b? See [Upgrading](docs/upgrading.md): your brews, learning, beans and recipes can be imported.

## Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Setup](#setup)
- [Entities](#entities)
- [Using it with Coffee Assistant](#using-it-with-coffee-assistant)
- [Upgrading from 0.7.0 or 1.0.0b](#upgrading-from-070-or-100b)
- [Limitations](#limitations)
- [Troubleshooting](#troubleshooting)
- [Development and tests](#development-and-tests)

## Requirements

- **Home Assistant 2026.5.4 or newer.**
- A working [Bluetooth](https://www.home-assistant.io/integrations/bluetooth/) setup with an adapter or proxy that supports **active connections** (e.g. an ESPHome Bluetooth proxy).

## Installation

### HACS (recommended)

1. In HACS, search for **DiFluid Microbalance**.
2. Download it and restart Home Assistant.

### HACS custom repository (fallback)

If the integration does not show up in the search yet:

1. In HACS, open the menu → **Custom repositories**.
2. Add `https://github.com/radecke/ha-difluid-microbalance` with type **Integration**.
3. Download **DiFluid Microbalance** and restart Home Assistant.

### Manual

Copy `custom_components/difluid_scale` into your `config/custom_components/` folder and restart Home Assistant.

## Setup

Turn the scale on. Home Assistant discovers it automatically; confirm the discovery. You can also add it via **Settings → Devices & services → Add integration → DiFluid Microbalance**.

A scale can be replaced without losing anything: **Settings → Devices & services → DiFluid Microbalance → Reconfigure** keeps history, settings and entity IDs.

## Entities

Entity IDs in the examples assume a scale named "Microbalance", e.g. `sensor.microbalance_weight`.

| Group | Entities |
|---|---|
| Scale | **Weight** (g; ounce readings are converted to grams), **Flow rate** (g/s), **Timer** (brew timer, counts in seconds as observed; unit not documented), **Battery** (%; attributes `charging`, `device_state`), **Device state** (idle, timing, paused, …), **Connected** (binary sensor for the BLE connection, always available) |
| Scale controls | **Tare**, **Start / Stop / Reset timer** (buttons); **Auto timer start** / **Auto timer stop** (switches for the scale's "auto detect / auto stop timing" settings); **Weight unit** (select: gram / ounce / gering — the third unit as named in the DiFluid protocol; no gram conversion is documented, so the weight shows no value in this mode) |
| Scale buttons | **Key press** (event entity for buttons pressed *on the scale*: `power_click`, `timer_click`, `power_double`, `timer_double`, `power_long`, `timer_long`, `timer_press`) |

## Using it with Coffee Assistant

Install [Coffee Assistant](https://github.com/radecke/ha-coffee-assistant) and add a **coffee station**; choose this scale as the station's *Scale integration*. The station then receives every weight frame, the scale's timer and its state, and can tare the scale (the station's **Tare** button) and stop its timer. DiFluid and Coffee Assistant do not import each other: if Coffee Assistant is not installed, DiFluid runs unchanged.

The scale interface is described in Coffee Assistant's [scale interface documentation](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/scale_provider.md) (for developers of other scale integrations). This integration implements it with these capabilities: timer count, timer state, tare, flow, and whether the scale's *Auto timer stop* setting is on.

## Upgrading from 0.7.0 or 1.0.0b

With 1.0.0 the brew features left this integration. On the first start it

- removes the brew entities from the entity registry (the entities of the scale stay),
- keeps your stored brews, learning, beans, recipes and options untouched until Coffee Assistant has imported them, and shows a repair issue that says so,
- removes the old brew card resource (`/difluid_scale/…`) from your dashboards.

Install Coffee Assistant and use *Import data from DiFluid* when you add the station. Everything that changed (entity IDs, services, event, card) and how to go back is listed in the [upgrade guide](docs/upgrading.md).

## Limitations

- The scale accepts **one** BLE connection. While Home Assistant is connected, the DiFluid app cannot connect. Disable the integration temporarily to use the app.
- Powering the scale off via Bluetooth does not work. The documented command is acknowledged, but the scale stays on.
- The scale does not accept settings while the timer is running.
- The scale sends no weight while its timer is paused; weight updates resume when the timer runs again or is reset.
- With the scale set to **ounces** the flow is taken as g/s like in grams (not verified with a recording). The unit "gering" has no gram conversion: the weight shows no value, and Coffee Assistant sees frames without a usable weight.
- Only the cleartext channel is used. The encrypted channel requires DiFluid's server-side activation and is not supported.

## Troubleshooting

- **The scale is not found or does not connect.** It needs an adapter or proxy with active connections, and the DiFluid app must not be connected. Right after power-on the scale sometimes refuses the notification subscription (`Insufficient authorization`), so the integration waits 1 s after connecting before it subscribes and leaves 0.3 s between its setup commands.
- **A repair issue says the brew features moved to Coffee Assistant.** See [Upgrading](docs/upgrading.md). It disappears by itself once the data was imported. If you do not use the brew features you can ignore it; the old data is kept until you remove the scale.
- **Diagnostics:** **Settings → Devices & services → DiFluid Microbalance → ⋮ → Download diagnostics** gives the entry, device info and firmware, the connection state, the scale's settings, the scale interface (contract version, capabilities, number of listeners) and the state of the Coffee Assistant import. The Bluetooth address and the serial number are redacted.
- **Debug log:** a raw weight jump of 50 g or more between two readings is logged at debug level with the frame data and the last raw notifications, to track down broken frames (placing or lifting a cup does this too).

Issues: [github.com/radecke/ha-difluid-microbalance/issues](https://github.com/radecke/ha-difluid-microbalance/issues)

## Development and tests

The suite needs the Home Assistant test helpers: `pytest-homeassistant-custom-component` up to Home Assistant 2026.10, `pytest-homeassistant` (same version as Home Assistant) from 2026.11 on; then `pytest` from the repository root. It is run against the minimum version from `hacs.json` and the current release (see `.github/workflows/tests.yml`).

- `tests/test_protocol.py`: frame and command encoding of the DiFluid protocol.
- `tests/test_connection.py`: connection handling, frame input, setup and unload races, device info, timer buttons and reconfigure.
- `tests/test_integration.py`: helpers (a fake scale that sends frames) and setup, entities, unload and buttons.
- `tests/test_provider.py`: the scale interface for Coffee Assistant (registration, one event per frame, timer state, connection, commands, unregistration).
- `tests/test_migration.py`: the hand-over of the brew features (migration of 0.7.0 and 1.0.0b entries, import marker, repair issue, old resource), with anonymised stores from real installations in `tests/fixtures`.

## Protocol

Based on DiFluid's public protocol description in [DiFluid/difluid-sdk-demo](https://github.com/DiFluid/difluid-sdk-demo/blob/master/docs/protocolMicrobalance.md) (MIT).
Some behaviour (e.g. timer state `15`, "timer ready") was observed on the device and is not in the documentation.

## License

MIT
