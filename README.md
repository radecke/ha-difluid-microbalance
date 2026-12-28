<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/custom_components/difluid_scale/brand/dark_logo@2x.png">
    <img alt="DiFluid Microbalance" src="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/custom_components/difluid_scale/brand/logo@2x.png" width="412">
  </picture>
</p>

# DiFluid Microbalance for Home Assistant

A Home Assistant custom integration for the **DiFluid Microbalance** coffee scale. It connects to the scale through Bluetooth Low Energy (BLE).

- **Live scale:** the integration shows weight, flow rate, brew timer and battery. You can tare the scale and control its timer from Home Assistant. You can change the settings of the scale: weight unit, auto timer start and auto timer stop. An event entity reports the buttons on the scale.
- **Scale interface for Coffee Assistant:** the integration sends each weight frame and the timer of the scale to [Coffee Assistant](https://github.com/radecke/ha-coffee-assistant). Coffee Assistant is a separate integration (1.0.0 or newer). It can send the commands tare and stop timer to the scale. The **Tare** button of the station uses the tare command. Coffee Assistant uses these data for brew recording, auto-stop, pump profiles, beans and recipes. Without Coffee Assistant, the scale operates as before.
- **Preferred Bluetooth proxy:** you can choose the adapter or proxy that connects to the scale.
- **Diagnostics:** you can download a diagnostics file.

Tested with model `DFT-S101`, firmware `V320` and `V326`.

> This project is not affiliated with DiFluid. DiFluid does not endorse this project.

**The brew features moved.** Up to 1.0.0b9, DiFluid Microbalance contained these features: brew recording and history, the brew card, auto-stop, pump profiles and pump throttle, beans, recipes and the profile editor. These features are now in **[Coffee Assistant](https://github.com/radecke/ha-coffee-assistant)**. They use all data of this scale. With any other scale, they use the entities of that scale. If you used DiFluid 0.7.0 or 1.0.0b, read the [upgrade guide](docs/upgrading.md). You can import your brews, learned stop model, beans and recipes.

## Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Setup](#setup)
- [Entities](#entities)
- [How the data updates](#how-the-data-updates)
- [Update rate of the entities](#update-rate-of-the-entities)
- [Automation examples](#automation-examples)
- [Use with Coffee Assistant](#use-with-coffee-assistant)
- [Upgrade from 0.7.0 or 1.0.0b](#upgrade-from-070-or-100b)
- [Removal](#removal)
- [Limitations](#limitations)
- [Troubleshooting](#troubleshooting)
- [Development and tests](#development-and-tests)

## Requirements

- **Home Assistant 2026.5.4 or newer.**
- A [Bluetooth](https://www.home-assistant.io/integrations/bluetooth/) integration that operates correctly. Its adapter or proxy must support **active connections**, for example an ESPHome Bluetooth proxy.

## Installation

### HACS (recommended)

1. In HACS, search for **DiFluid Microbalance**.
2. Download the integration.
3. Restart Home Assistant.

### HACS custom repository (fallback)

If the HACS search does not show the integration, do these steps:

1. In HACS, open the menu and select **Custom repositories**.
2. Add `https://github.com/radecke/ha-difluid-microbalance` with the type **Integration**.
3. Download **DiFluid Microbalance**.
4. Restart Home Assistant.

### Manual

1. Copy `custom_components/difluid_scale` into the folder `config/custom_components/`.
2. Restart Home Assistant.

## Setup

1. Start the scale. Home Assistant discovers the scale automatically.
2. In **Settings → Devices & services**, add the discovered **DiFluid Microbalance**.

If Home Assistant does not discover the scale, select **Settings → Devices & services → Add integration → DiFluid Microbalance**.

When Home Assistant discovers the scale, the setup shows a confirmation form with no field. Confirm the form to add the scale. When you add the integration by hand from **Settings → Devices & services → Add integration**, and in **Reconfigure**, the form has one field:

- **Device**: the scale to use. Home Assistant shows the list as "name (address)". The list contains the DiFluid scales that Home Assistant receives at that moment through a Bluetooth adapter or proxy that can connect. When you add the integration by hand, the list leaves out scales that you already set up. In **Reconfigure**, the list leaves out scales that other entries use, and the current scale is preselected when it is in the list. If no scale is found, Home Assistant shows "No scale found. Turn the scale on and try again."

You can replace a scale and keep all data. Select **Settings → Devices & services → DiFluid Microbalance → Reconfigure**. This keeps the history, the settings and the entity IDs.

### Preferred Bluetooth proxy

If more than one adapter or proxy receives the scale, Home Assistant chooses one at the moment of the connection. This is not always the one next to the scale, and a connection through a distant one can fail several times.

Select **Settings → Devices & services → DiFluid Microbalance → Configure** and choose a **Preferred Bluetooth proxy**. The list shows the adapters and proxies that can connect at that moment, and **Automatic** (the default: Home Assistant chooses).

With a preferred proxy, the integration does this each time the scale appears:

- It waits until this proxy itself receives the scale, then connects through it, even if another one has a better signal. An attempt that fails is repeated through the same proxy.
- 10 seconds after the start, it connects through any adapter or proxy. This also happens at once if the preferred proxy is offline, cannot connect or has no free connection slot. The first attempt after the preferred proxy received the scale always goes through it; the 10 seconds limit only the repeated attempts.
- The log and the diagnostics name a reason only if another proxy was used or the connection failed. If Home Assistant chooses the preferred proxy itself after the 10 seconds, there is no reason, and the waiting time shows the delay.
- A change of the setting applies from the next connection. It does not disconnect the scale.

If a future Home Assistant version does not support this setting, Home Assistant chooses the proxy and the log contains one warning.

## Entities

The examples use a scale with the name "Microbalance", for example `sensor.microbalance_weight`.

| Group | Entities |
|---|---|
| Scale | **Weight** (g. The integration converts ounce values to grams.) · **Flow rate** (g/s) · **Timer** (brew timer. It counts in seconds on the device. The DiFluid documentation does not give the unit.) · **Battery** (%. Attributes `charging` and `device_state`.) · **Device state** (for example Idle, Timing, Timer paused) · **Connected** (binary sensor for the BLE connection. It is always available.) |
| Scale controls | **Tare**, **Start / Stop / Reset timer** (buttons) · **Auto timer start** and **Auto timer stop** (switches for the settings "auto detect timing" and "auto stop timing" of the scale) · **Weight unit** (select: Gram, Ounce or Gering. "Gering" is the name of the third unit in the DiFluid protocol. The protocol gives no conversion to grams. Thus the weight shows no value in this mode.) |
| Scale buttons | **Key press** (event entity for the buttons *on the scale*: `power_click`, `timer_click`, `power_double`, `timer_double`, `power_long`, `timer_long`, `timer_press`) |

## How the data updates

The integration does not poll the scale for weight data. The scale pushes them (Bluetooth notifications).

1. The integration connects when the scale advertises. If the scale is off, the integration waits. If a connection attempt fails while the scale is still in range, the integration tries again up to three times. With a [preferred Bluetooth proxy](#preferred-bluetooth-proxy), it first waits for this proxy. Each connection setup writes one line to the log (level info): the proxy used, the time waited for the preferred proxy, the total time and, if it applies, why another proxy was used.
2. After the connection, the integration asks the scale for its status and switches on the automatic data sending of the scale. Then the scale sends each weight frame by itself. The weight, flow rate and timer follow the weight frames, at most twice a second (see [Update rate of the entities](#update-rate-of-the-entities)). The device state and the battery level update with each status frame. The integration asks for a status frame after the connection, every 5 minutes and when you use a timer button.
3. The integration reads the settings of the scale (auto timer start, auto timer stop, weight unit) once after each connection. The integration also reads the firmware version then. It reads the serial number and the model once each time Home Assistant loads the integration. It reads them again after a connection where the scale did not answer.
4. While the scale is connected, the integration asks for the status every 5 minutes. The status contains the battery level and the charging state.
5. When the scale disconnects or switches off, the entities become unavailable. The **Connected** binary sensor stays available and shows `off`. The integration connects again when the scale advertises again.

The integration sends no command to get weight data. It sends a command in these cases:

- After each connection: the status request, the switch-on of the automatic data sending, the requests for the settings and for the device information.
- Every 5 minutes while the scale is connected: the status request.
- When you use a button, a switch or the select.
- When Coffee Assistant uses the scale interface.

## Update rate of the entities

The scale sends 4 to 5 weight frames per second. The entities do not write a new state for each frame. This keeps the load on Home Assistant and on the recorder low.

- **Weight**, **Flow rate** and **Timer** write a new state normally at most twice a second (every 0.5 s).
  - The first change writes at once.
  - If the value changes again within 0.5 s, the sensor waits. It writes the last value with the first frame that shows no change (the scale stands still). If no frame comes, it writes the last value 0.5 s after the last write at the latest.
  - The final value after standstill, a change of the weight unit, a tare (the weight goes to zero), a lost connection and the return of the connection write at once. They do not wait for the 0.5 s.
  - A value that the scale showed only briefly can stay as the state for up to 0.5 s. With a shorter `for:`, an automation on a weight window (`numeric_state`) can trigger on such a value. Use a `for:` of at least 0.5 s.
- All other entities write a new state only when their own state or attributes change. A weight frame does not write them.

If you need every frame, use the scale interface (provider interface) and not the sensors. The scale interface gets each frame, without a limit. [Coffee Assistant](#use-with-coffee-assistant) does this. See [docs/entity-rate.md](docs/entity-rate.md).

## Automation examples

The examples use the entity IDs of a scale with the name "Microbalance". Replace them with the entity IDs of your scale.

### Tare the scale with a double click on the timer key

The **Key press** event entity reports the buttons on the scale. This automation presses the **Tare** button when you double-click the timer key.

```yaml
alias: Scale - tare on timer double click
description: Press the Tare button when the timer key is double-clicked.
mode: single
triggers:
  - trigger: state
    entity_id: event.microbalance_key_press
    not_from:
      - unavailable
      - unknown
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.attributes.event_type == 'timer_double' }}"
actions:
  - action: button.press
    target:
      entity_id: button.microbalance_tare
```

### Warn when the battery is low

This automation sends a notification when the battery level goes below 15 %. Replace `notify.notify` with your notification service.

```yaml
alias: Scale - low battery
description: Send a notification when the scale battery is below 15 %.
mode: single
triggers:
  - trigger: numeric_state
    entity_id: sensor.microbalance_battery
    below: 15
actions:
  - action: notify.notify
    data:
      title: Scale battery low
      message: "The battery of the scale is at {{ states('sensor.microbalance_battery') }} %."
```

## Use with Coffee Assistant

1. Install [Coffee Assistant](https://github.com/radecke/ha-coffee-assistant).
2. Add a **coffee station**.
3. For **Scale**, select *Scale integration*. Then select this scale.

The station then gets each weight frame, the timer and the state of the scale. It gets them from the scale interface, not from the sensors, so the update rate of the sensors does not limit it. The station can tare the scale (the **Tare** button of the station) and stop the timer of the scale. DiFluid and Coffee Assistant do not import each other. If Coffee Assistant is not installed, DiFluid operates without changes.

The [scale interface documentation](https://github.com/radecke/ha-coffee-assistant/blob/main/docs/scale_provider.md) of Coffee Assistant describes the scale interface for developers of other scale integrations. This integration supplies these capabilities: timer count, timer state, tare, flow, and the state of the *Auto timer stop* setting of the scale.

## Upgrade from 0.7.0 or 1.0.0b

With 1.0.0, the brew features left this integration. At the first start, the integration does these steps:

- It removes the brew entities from the entity registry. The entities of the scale stay.
- It keeps your stored brews, learned stop model, beans, recipes and options without changes until Coffee Assistant imports them. A repair issue tells you this.
- It removes the old resource of the brew card (`/difluid_scale/…`) from your dashboards.

Then do these steps:

1. Install Coffee Assistant.
2. When you add the station, select *Import data from DiFluid*.

The [upgrade guide](docs/upgrading.md) lists all changes: entity IDs, services, event and card. It also tells how to return to the old version.

## Removal

1. Go to **Settings** > **Devices & services** > **DiFluid Microbalance**.
2. Select the menu (three dots) of the scale, then **Delete**.
3. If you installed the integration with HACS, remove the repository in HACS. Then restart Home Assistant.
4. If you installed the integration manually, delete the folder `custom_components/difluid_scale`. Then restart Home Assistant.

When you delete the scale, the integration does these steps:

- It stops the connection to the scale and removes the scale from the scale interface.
- It deletes the repair issue of the scale.
- It deletes the old stores of the brew features: brews, learned stop model, beans and recipes.
- It deletes the import marker that Coffee Assistant wrote after the import.

> **Warning:** The integration deletes the old stores also when Coffee Assistant did not import them. Then the data is lost. Import the data into Coffee Assistant before you delete the scale.

Coffee Assistant cannot use this scale any more.

## Limitations

- The integration sets itself up when the scale is off. Until the first connection, the entities of the scale are not available, except the **Connected** binary sensor. Start the scale to connect.
- The setup does not test the connection. The list in the setup shows only scales that Home Assistant receives at that moment. If the scale is out of range later, the setup still finishes and the integration connects when the scale advertises.
- The integration writes connection loss and connection return only to the debug log. The scale is often switched off on purpose, so these changes are normal. Use the **Connected** binary sensor to see the connection state.
- The scale accepts only **one** BLE connection. When Home Assistant is connected, the DiFluid app cannot connect. To use the app, disable the integration for that time.
- The Bluetooth command for power-off does not operate correctly. The scale acknowledges the documented command, but the scale stays on.
- The scale does not accept settings when its timer runs.
- The scale sends no weight when its timer is paused. The weight updates start again when the timer runs again or after a reset of the timer.
- If the scale uses **ounces**, the integration reads the flow as g/s, the same as in grams. Not tested with a recording.
- The unit "Gering" has no conversion to grams. The weight shows no value, and Coffee Assistant gets frames without a usable weight.
- The integration uses only the cleartext channel. The encrypted channel must have a server-side activation by DiFluid. The integration does not support the encrypted channel.

## Troubleshooting

- **Home Assistant does not find the scale, or the scale does not connect.**
  - The scale must have an adapter or proxy with active connections.
  - The DiFluid app must not be connected.
  - Directly after start, the scale sometimes does not accept the notification subscription (`Insufficient authorization`). Thus the integration waits 1 s after the connection before it subscribes. It waits 0.3 s between its setup commands.
- **A repair issue says that the brew features moved to Coffee Assistant.** Read the [upgrade guide](docs/upgrading.md). The issue closes automatically after the import of the data. If you do not use the brew features, you can ignore the issue. The integration keeps the old data until you remove the scale.
- **Diagnostics:** select **Settings → Devices & services → DiFluid Microbalance → ⋮ → Download diagnostics**. The file contains these data:
  - the entry, the device info and the firmware,
  - the connection state and the settings of the scale,
  - the scale interface: contract version, capabilities and number of listeners,
  - the state of the Coffee Assistant import,
  - the last connection setup: the proxy used, the waiting time, the total time and the reason if the preferred proxy was not used.

  The file does not contain the Bluetooth address and the serial number.
- **Debug log:** if the raw weight changes by 50 g or more between two readings, the integration writes a debug log entry. The entry contains the frame data and the last raw notifications. Use it to find broken frames. A cup that you put on the scale or lift from the scale also causes this entry.

Issues: [github.com/radecke/ha-difluid-microbalance/issues](https://github.com/radecke/ha-difluid-microbalance/issues)

## Development and tests

The tests use the test helpers of Home Assistant:

- Up to Home Assistant 2026.10: `pytest-homeassistant-custom-component`.
- From Home Assistant 2026.11: `pytest-homeassistant`, with the same version as Home Assistant.

Run `pytest` from the root of the repository. The CI runs the tests against the minimum version from `hacs.json` and against the current release (see `.github/workflows/tests.yml`).

- `tests/test_protocol.py`: frame encoding and command encoding of the DiFluid protocol.
- `tests/test_connection.py`: connection handling, frame input, races at setup and unload, device info, timer buttons and reconfigure.
- `tests/test_integration.py`: helpers (a fake scale that sends frames), setup, entities, unload and buttons.
- `tests/test_provider.py`: the scale interface for Coffee Assistant (registration, one event per frame, timer state, connection, commands, unregistration).
- `tests/test_coordinator.py`: error paths of the coordinator (advertisements, connection retries, errors and timeouts during the setup, stale disconnect callbacks, unload, status poll, device information, malformed notifications).
- `tests/test_proxy.py`: the preferred Bluetooth proxy (waiting, connecting through it, fallbacks, options and the connection report), against the real Bluetooth manager with two fake proxies.
- `tests/test_entities.py`: buttons, select, switches and sensor attributes (what an action writes to the scale and what the entity shows afterward).
- `tests/test_config_flow.py`: Bluetooth discovery, the user step and reconfigure (abort reasons, selection lists, move of the registry entries).
- `tests/test_docs.py`: the YAML examples of this README and the icons.
- `tests/test_migration.py`: the hand-over of the brew features (migration of 0.7.0 and 1.0.0b entries, import marker, repair issue, old resource). The tests use anonymized stores from real installations in `tests/fixtures`.

The type check uses `mypy` in strict mode (configuration in `mypy.ini`). Run `python -m mypy custom_components/difluid_scale`. The CI runs it against the current release.

## Protocol

This integration uses the public protocol description of DiFluid in [DiFluid/difluid-sdk-demo](https://github.com/DiFluid/difluid-sdk-demo/blob/master/docs/protocolMicrobalance.md) (MIT). Some behavior is not in the documentation. It was found on the device, for example timer state `15` ("timer ready").

## License

MIT
