<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/custom_components/difluid_scale/brand/dark_logo@2x.png">
    <img alt="DiFluid Microbalance" src="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/custom_components/difluid_scale/brand/logo@2x.png" width="412">
  </picture>
</p>

# DiFluid Microbalance for Home Assistant

A Home Assistant custom integration for the **DiFluid Microbalance** coffee scale over Bluetooth Low Energy.

- **Live scale:** weight, flow rate, brew timer and battery; tare and timer control from Home Assistant; an event for the buttons on the scale.
- **Brew recording:** every brew is saved automatically with dose, yield, ratio, brew time, the full flow profile and shot metrics (first drop, peak flow, mean flow and its variation), also when Home Assistant or Bluetooth stalls for a moment; sensors for the latest brew and running totals; an event for your own automations.
- **Brew card:** a bundled dashboard card draws the flow curve live, shows each brew's target, bean, pump profile and metrics, lets you browse (also by swiping), replay and delete the last 20 brews, and can expand to full screen while a brew is prepared or running.
- **Prepare brew:** a switch that puts the card into a ready view before the brew and gates the pump profiles.
- **Auto-stop:** switches the espresso machine (any switch, e.g. its smart plug) off early enough that the cup ends on a target ratio (× the dose) or on the *weight ≥* exit of the pump profile's last phase. It learns its timing from every shot, measures the stop switch's delay, retries a failed switch-off and reports every attempt on an event entity and in repair issues.
- **Bean profiles:** per coffee a target ratio for each pump profile (and optionally a target shot time); a bean remembers its pump profile. Pick the bean and profile and ratio follow.
- **Recipes:** save a bean, a pump profile, a brew ratio and the profile's own settings (e.g. the target shot time) under a name and set them all again with one choice. The tile shows when you have changed something since; save it, keep it as a new recipe or discard the changes. Each brew remembers its recipe.
- **Profile editor:** a dashboard card to create and change your own pump profiles — phases, pump power or flow, transitions and exit conditions — with a live preview of the pump course; built-in profiles can be duplicated and changed as a copy, or a new profile started from scratch.
- **Pump profiles and pump throttle (experimental):** on machines whose pump power can be set from Home Assistant (a number entity, e.g. a dimmer in the pump circuit), shape the shot — gentle preinfusion, blooming, allongé, a lever-like decline, or your own profiles in a subset of the GaggiMate format — or slow down a shot that would end too early (profile *Target time*). With the stop switch as the pump relay every brew also gets its real shot time.
- **Diagnostics** download, repair issues, automatic migration of older stores.

Tested with model `DFT-S101`, firmware `V320` and `V326`.

> Not affiliated with or endorsed by DiFluid.

**Upgrading from 0.7.0?** See [Upgrading from 0.7.0 to 1.0.0](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/upgrading.md#upgrading-from-070-to-100) (also how to go back). **From 0.5.1?** See [Upgrading from 0.5.1 to 0.7.0](#upgrading-from-051-to-070).

**Reference documentation:** [Brew detection and websocket API](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/brews.md) · [Brew card](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/card.md) · [Auto-stop](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md) · [Pump control](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/pump-control.md) · [Services](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/services.md) · [Upgrading from older versions](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/upgrading.md)

## Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Setup](#setup)
- [Entities](#entities)
- [Brew recording](#brew-recording)
- [Brew card](#brew-card)
- [Auto-stop](#auto-stop)
- [Bean profiles](#bean-profiles)
- [Recipes](#recipes)
- [Pump profiles and pump throttle (experimental)](#pump-profiles-and-pump-throttle-experimental)
- [Services](#services)
- [Events](#events)
- [Upgrading from 0.5.1 to 0.7.0](#upgrading-from-051-to-070)
- [Limitations](#limitations)
- [Troubleshooting](#troubleshooting)
- [Development and tests](#development-and-tests)

## Requirements

- **Home Assistant 2026.5.4 or newer.**
- A working [Bluetooth](https://www.home-assistant.io/integrations/bluetooth/) setup with an adapter or proxy that supports **active connections** (e.g. an ESPHome Bluetooth proxy).
- For the auto-stop: a switch that ends the shot when turned off (e.g. the machine's smart plug or pump relay).
- For pump profiles and the pump throttle, additionally: the stop switch is the pump relay. Setting the pump power (mode `throttle`) needs a number entity for it; `observe` works without one.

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

1. Turn the scale on. Home Assistant discovers it automatically; confirm the discovery. You can also add it via **Settings → Devices & services → Add integration → DiFluid Microbalance**.
2. Optional: **Settings → Devices & services → DiFluid Microbalance → Configure**:
   - **Brew detection and stop switch:** the brew detection thresholds (the defaults fit espresso; each has an explanation in the form), the **Stop switch** for the [auto-stop](#auto-stop) and the **Pump power** entity for [pump control](#pump-profiles-and-pump-throttle-experimental).
   - **Grind setting range** (1.0.0b5): minimum, maximum and step of the number *Grind setting* (default 0–100 in steps of 1; e.g. 0–40 in steps of 0.5), see [Recipes](#recipes).
   - **Add / Edit / Delete bean profile:** see [Bean profiles](#bean-profiles).
3. Add the [brew card](#brew-card) to a dashboard.

A scale can be replaced without losing anything: **Settings → Devices & services → DiFluid Microbalance → Reconfigure** keeps history, learning, settings and entity IDs.

## Entities

Entity IDs in the examples assume a scale named "Microbalance".

| Group | Entities |
|---|---|
| Scale | **Weight** (g; ounce readings are converted to grams), **Flow rate** (g/s), **Timer** (brew timer, counts in seconds as observed; unit not documented), **Battery** (%; attributes `charging`, `device_state`), **Device state** (idle, timing, paused, …), **Connected** (binary sensor for the BLE connection, always available) |
| Scale controls | **Tare**, **Start / Stop / Reset timer** (buttons); **Auto timer start** / **Auto timer stop** (switches for the scale's "auto detect / auto stop timing" settings); **Weight unit** (select: gram / ounce / gering — the third unit as named in the DiFluid protocol; no gram conversion is documented, so the weight shows no value in this mode) |
| Scale buttons | **Key press** (event entity for buttons pressed *on the scale*: `power_click`, `timer_click`, `power_double`, `timer_double`, `power_long`, `timer_long`, `timer_press`) |
| Brews | **Last dose**, **Last yield**, **Brew ratio**, **Brew duration**, **Brew count**, **Coffee ground total**, **Dose correction** (number: sets the dose of the latest brew), **Prepare brew** (switch) — [details](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/brews.md#brew-entities) |
| Auto-stop | **Target ratio**, **Learned stop latency**, **Stop drip**, **Last switch latency**, **Stop learning samples**, **Stop deviation**, **Auto-stop** (event), **Reset stop learning** — [details](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md#entities) |
| Beans and recipes | **Bean**, **Recipe** (selects), **Grind setting** (number, 1.0.0b5), **Dose** (number, 1.0.0b8: used when no dose was weighed) — [recipes](#recipes) |
| Pump control | **Pump profile**, **Pump throttle** (mode select), **Target shot time**, **Pump minimum**, **Standard pump power**, **Allongé flow target**, **Pump throttle learning**, **Predicted shot time**, **Last pump power**, **Pump power exponent**, **Pump throttle learning samples**, **Reset pump throttle learning**, **Pump throttle** (event) — [details](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/pump-control.md#entities) |

The brew entities keep their values while the scale is off.

## Brew recording

The integration records each brew automatically, following the **scale's own timer**: a brew starts when the timer starts and ends when it stops, plus a short capture tail (`tail_seconds`, default 3 s).

- Runs shorter than 5 s or with less than 5 g yield are discarded.
- **Dose** = the last stable weight between 12 and 25 g (stable within ±0.3 g for at least 3 s) within 30 minutes before the brew: tare the dosing cup or portafilter, add the beans, then brew. Each weighed dose is used for one saved brew only. Without a weighed dose the brew uses the dose set in the number *Dose* (1.0.0b8, see [Recipes](#recipes)), if any.
- **Yield** = the last weight recorded; lifting the cup after the stop does not count. **Ratio** = yield / dose.
- Without the auto-stop, stop the timer once the drips are in: the paused scale sends no weight.
- Bluetooth drops, a Home Assistant restart mid-brew and pause/resume (e.g. pour-over, within 5 minutes) do not split a brew.
- The last 20 brews, including their flow profiles, are stored in Home Assistant. Each gets shot metrics: `first_drop`, `peak_flow`, `mean_flow`, `flow_cv`.

All rules and stored fields: [Brew detection and brew data](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/brews.md).

## Brew card

The integration ships a Lovelace card and registers it as a dashboard resource automatically (storage mode). It plots the **flow rate** of a brew over time, with the weight as a second curve, and lets you browse the stored brews — with the arrow buttons or, on touch devices, by swiping (to the right for older brews, to the left for newer ones).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/docs/brew-card-dark.png">
  <img alt="Brew card showing a real espresso: 16.0 g dose, 43.2 g yield (target 43.2 g), ratio 1:2.70, 24.9 s shot time, with bean, pump profile Standard, shot metrics and the smoothed flow line" src="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/docs/brew-card-light.png" width="100%">
</picture>

<sub>A real brew recorded by the integration with the auto-stop: 16.0 g dose, 43.2 g yield, 24.9 s shot time (pump on to off).</sub>

```yaml
type: custom:difluid-brew-card
device_id: <your scale's device id>   # optional with a single scale
title: Espresso                       # optional
chart_height: fill                    # optional: pixels (100–2000) or fill
expand_when_active: true              # optional: full screen while ready or brewing
flow_smoothing: 3                     # optional: seconds (0–10), 0 = raw scale flow
```

- **Live:** as soon as a brew starts, the card switches to it and shows time, flow and weight in large figures, with the auto-stop target under the weight.
- **Ready:** while **Prepare brew** is on and no brew runs, the card shows empty axes, the weighed dose and the target the next brew would get.
- **Full screen** (`expand_when_active: true`): the card covers the dashboard view while ready or brewing and shrinks back when the brew is saved.
- **Stored brews:** a calm smoothed flow line, bean and metrics, the target, the brew's recipe as a chip next to the title, **replay** in real time, and **delete** (with a confirmation in the card).
- **Pump control:** the commanded pump power as a band under the chart (with a *Pump power* entity; dashed when only observed), and its value where you point when the pump was controlled.
- **Profile preview**, **bean select** and **recipe select:** tile features for the *Pump profile* select, see [below](#profile-preview).
- **Profile editor:** a second card, see [Profile editor](#profile-editor).

Dashboards in YAML mode need the resource by hand, with the integration's version as `?v=` (change it with every update so that browsers load the new card):

```yaml
lovelace:
  resources:
    - url: /difluid_scale/difluid-brew-card.js?v=0.7.0
      type: module
```

All options and views: [Brew card](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/card.md).

### Profile preview

A tile feature for the *Pump profile* select. Under the select's dropdown it draws the selected profile: the pump power of each phase, what ends each phase (weight, time, flow) above the graph and the phase names below it. For *Target time* it shows the target shot time and for *Standard* the Standard pump power instead, each with − and + buttons. Under every profile a **Brew Ratio** row sets the target ratio — except for a profile whose last phase ends the shot (see [Auto-stop](#auto-stop)): then a read-only row shows its target, e.g. *Target 1 : 2.7 (from profile)* — and except for your own profile without such an exit (1.0.0b4): it is stopped by hand, and a read-only row shows *Manual*.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/docs/profile-preview-dark.png">
  <img alt="Tile card for the Pump profile select with the profile preview: Blooming - fill at full power until 1.5 g or 12 s, bloom with the pump off for 30 s, then a flow phase at 2.2 g/s until the target weight; Brew Ratio 1 : 2.7" src="https://raw.githubusercontent.com/radecke/ha-difluid-microbalance/main/docs/profile-preview-light.png" width="480">
</picture>

<sub>The built-in profile Blooming with a target ratio of 1 : 2.7 (43.2 g for a 16 g dose).</sub>

The second tile feature, **bean select**, puts the scale's *Bean* select into the same tile as a dropdown with a coffee icon, above the profile's own dropdown. It looks and works like Home Assistant's *Select options* feature; choosing a bean also selects its pump profile and ratio (see [Bean profiles](#bean-profiles)), and the tile shows the new profile right away; during a running brew the new profile applies from the next brew. It finds the bean of the same scale by itself; `entity:` (YAML only, the feature has no editor) sets another select. Without bean profiles it stays hidden and appears with the first bean.

The third, **recipe select**, adds the scale's *Recipe* as the first row, with a ⋮ menu for saving, renaming and deleting recipes — see [Recipes](#recipes).

The fourth, **grind select** (`custom:difluid-grind-select`, 1.0.0b7), adds the scale's *Grind setting* as the last row, under the preview, with − and +; since 1.0.0b8 a row *Dose* follows under it (same feature, nothing to change in the dashboard). Up to 1.0.0b6 that row was part of the recipe select: after updating, add this feature to see it again.

Add them to a tile card of the select:

```yaml
type: tile
entity: select.<your scale>_pump_profile
name: Profile
features:
  - type: custom:difluid-recipe-select
  - type: custom:difluid-bean-select
  - type: select-options
  - type: custom:difluid-profile-preview
  - type: custom:difluid-grind-select
grid_options:
  columns: full
  rows: auto   # sections view: lets the card grow with the preview
```

In a sections view the card needs `rows: auto`, otherwise the preview overlaps the next card.

### Profile editor

A card to create and change pump profiles without JSON. Pick a profile at the top; below the preview of its pump course each phase is a card — open one to set its pump (*Power* in %, *Flow* in g/s or *Pause*), transition, maximum duration and exit conditions (weight, flow or ratio). Drag phases by their handle (or use the arrow keys or the up and down buttons) to reorder them; tap a phase in the preview to open it. Problems are shown at the field and nothing is saved while any remain. Built-in profiles are read-only: **Duplicate** makes an editable copy (not for *Target time*); the copy of a built-in gets *Ratio ≥ <the ratio the built-in would stop at if chosen now>* (the active profile: the ratio in use; another: recipe, bean or Brew Ratio) in its last phase, so it stops at that ratio by itself. **New** starts an empty own profile; it can be saved once it has a phase. **Delete** asks first, and a profile a recipe uses cannot be deleted; choosing another profile with unsaved changes asks whether to discard them.

```yaml
type: custom:difluid-profile-editor
entity: select.<your scale>_pump_profile   # optional with a single scale
grid_options:
  columns: full
  rows: auto
```

All details: [Brew card → Profile editor](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/card.md#profile-editor-card).

## Auto-stop

Set a **target ratio** (e.g. 2.5, yield ÷ dose) and choose a **stop switch** (Configure → Brew detection and stop switch → *Stop switch*; turning it off must end the shot at once). While a brew runs, the integration turns that switch off early enough that the weight in the cup **after the dripping has settled** lands on the target. Without a stop switch the feature is off. The target is ratio × dose: the weighed dose, else the [set dose](#recipes) (number *Dose*) for a brew that starts with *Prepare brew* on. For a fixed target in grams, use a pump profile whose last phase has a *weight ≥* exit (below); there is no separate target yield (see [Upgrading](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/upgrading.md) if you used one).

**No target.** With a stop switch set, a brew for which no target can be found — no dose for the ratio (or ratio 0) and no *weight ≥* exit — is **not stopped**: the card shows "no target", the brew stores `target_source: none`, and the event entity **Auto-stop** fires `no_target` once for that brew. A profile you stop by hand on purpose (an own profile without an exit in its last phase) is not reported.

**Target from the pump profile.** If the last phase of the active pump profile has an exit *weight ≥* or *ratio ≥* (e.g. *ratio ≥ 2.7*), that exit is the target instead of the target ratio: the shot is stopped there, predictively as always. With both, the one reached first wins; a ratio exit needs the dose (without one there is no target). The Brew Ratio, the bean's ratio and a recipe's ratio do not apply to such a profile. Details: [Auto-stop → Target from the pump profile](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md#target-from-the-pump-profile).

**How it works, briefly.** After the switch goes off the weight still rises (switching delay, pump, drips). The overshoot is modelled as `c + tau × flow at the cut` and learned from every saved shot (recursive least squares; roughly the last 14 shots count). The scale's timer keeps running after the cut until the weight is calm plus `tail_seconds`, so the saved yield includes the drips; the brew time ends at the cut. Broken weight samples, lifted cups and unclear shots are not learned. Deleting a brew takes its sample out of the learning again.

**Stop switch delay.** Each cut measures how long the switch takes to report `off`, and the learning is corrected for it. A switch that does not report `off` within 5 s three times in a row raises a repair issue.

**Failed switch-off.** If the switch cannot be turned off (call failed or did not answer within 5 s, switch missing or unavailable), the cut is retried for 2 minutes, and at once when the switch comes back; a reload or restart in between does not end the retries. A repair issue appears with the first failed attempt.

**Cup not tared.** A weight more than 5 g above the target that was never below it in this brew is not cut (a full, untared cup would be stopped at once otherwise); the event `cut_skipped` reports it once per brew.

Every step is reported on the event entity **Auto-stop**: `cut`, `switch_failed`, `cut_failed`, `no_target`, `cut_skipped`, then how it ended (`learned` or a reason).

### Notify on a failed cut

The repair issue shows up in the settings, which nobody watches mid-shot. Example, also for the brews the auto-stop does not stop (no target, cup not tared):

```yaml
automation:
  - alias: "Coffee: auto-stop could not switch off"
    triggers:
      - trigger: state
        entity_id: event.microbalance_auto_stop
        # Event entities restore their last event after a restart. Without this
        # line the last switch_failed/cut_failed would notify again after every restart.
        not_from: ["unavailable", "unknown"]
    conditions:
      - condition: template
        value_template: >
          {{ trigger.to_state.attributes.event_type in
             ['switch_failed', 'cut_failed', 'no_target', 'cut_skipped'] }}
      # Flushes and rinses have no dose, so they have no target either:
      # report "no target" only for brews started with "Prepare brew" on.
      - condition: template
        value_template: >
          {{ trigger.to_state.attributes.event_type != 'no_target'
             or trigger.to_state.attributes.prepared == true }}
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "Coffee machine"
          message: >
            {% set kind = trigger.to_state.attributes.event_type %}
            {% if kind == 'cut_failed' %}Gave up switching it off
            {% elif kind == 'switch_failed' %}Could not switch it off, still trying
            {% elif kind == 'no_target' %}No target for this brew (no dose?), it will not stop
            {% else %}Cup not tared, it will not stop{% endif %} – check the cup!
```

`no_target` fires for every brew without a target while a stop switch is set, flushes and rinses included (they have no dose). Its attribute `prepared` says whether *Prepare brew* was on when that brew started on the scale (kept for the brew across a reload or restart); the second condition uses it. Without a *Prepare brew* automation, remove that condition to be told about every brew without a target.

The model, every attribute, the retry timing, late cuts after a Bluetooth gap and the repair issues: [Auto-stop](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md).

## Bean profiles

Under **Configure → Add / Edit / Delete bean profile** each coffee gets a name, a target ratio and optionally a note, a target shot time (pump throttle) and a pump profile. The select **Bean** picks the active one:

- **A bean remembers its pump profile** (0.7.0). Choose a pump profile while a bean is active and it becomes that bean's profile; choosing the bean later selects it again. A bean without a profile leaves the active profile as it is.
- **One target ratio per bean and pump profile** (0.7.0), e.g. Pacandé with *Standard* 1 : 2.7 and with *Allongé* 1 : 5. Choosing a bean or a profile loads the matching ratio; changing the target ratio stores it for the active bean and profile (not while a recipe is chosen, see [Recipes](#recipes)). A profile the bean has no ratio for yet starts with the bean's current ratio. This holds for the **built-in** profiles: your own profiles either end the shot by their last phase (1.0.0b3) or are stopped by hand (1.0.0b4), see [Auto-stop](#auto-stop); they get no ratio from the bean and none is remembered for them. The ratio in the bean form belongs to the profile chosen in that form. Existing beans are taken over unchanged.
- **During a brew** (0.7.0) the running shot keeps its target: a bean or profile chosen meanwhile applies from the next brew. A target ratio set by hand applies at once.
- The active bean is kept across restarts.
- As soon as there is a bean profile, one is always active: the first one you add becomes active, and if the active one is deleted the newest remaining one (the one created last; editing does not move a profile) takes over — its ratio becomes the target (during a brew only once that brew has ended, see below; the brew keeps the bean it started with). After deleting the last profile no bean is active and the target ratio stays; `none` is offered only while there are no profiles.
- If no active bean is stored (e.g. after an update) the newest one becomes active at startup; otherwise a restart keeps the stored target ratio, also one set by hand.
- Every saved brew stores the bean's name (`bean`, or null). Renaming or deleting a profile does not change brews saved before.

Beans can also be added and deleted from a dashboard with the services [`add_bean` and `delete_bean`](#services), e.g. a text helper for the name and two buttons. When a button is pressed on a dashboard, a service error (empty or taken name) shows up as a notification in the frontend.

```yaml
# Helper: input_text.new_bean, max length 60 (Settings → Devices & services → Helpers)
script:
  add_bean:
    alias: Add bean
    sequence:
      - action: difluid_scale.add_bean   # ratio: the current target ratio; empty/taken names are rejected with a message
        data:
          name: "{{ states('input_text.new_bean') }}"
      - action: input_text.set_value
        target: {entity_id: input_text.new_bean}
        data: {value: ""}

# Dashboard
type: vertical-stack
cards:
  - type: entities
    entities:
      - select.microbalance_bean        # your scale's "Bean" entity
      - input_text.new_bean
  - type: horizontal-stack
    cards:
      - type: button
        name: Add bean
        icon: mdi:seed-plus-outline
        tap_action: {action: perform-action, perform_action: script.add_bean}
      - type: button
        name: Delete bean
        icon: mdi:seed-off-outline
        tap_action:
          action: perform-action
          perform_action: difluid_scale.delete_bean
          data: {active: true}           # the bean selected above
```

## Recipes

A recipe is a named set of a **bean**, a **pump profile**, a **brew ratio** and the **settings of that profile**: *Standard pump power* for Standard; *Target shot time* for Target time; *Allongé flow target* for Allongé; for your own profiles the values you made adjustable in the [profile editor](#profile-editor) (see [below](#recipes-with-your-own-profiles)). Other profiles have no settings of their own, so their recipes store bean, profile and ratio. Your own profiles have no ratio: one whose last phase ends the shot (an exit *weight ≥* or *ratio ≥*, see [Auto-stop](#auto-stop)) stops there, one without such an exit is stopped by hand (1.0.0b4). Their recipes keep the current ratio stored but ignore it; the exit is a setting if you make it adjustable in recipe.

- **Choose a recipe** with the select **Recipe** (or the recipe row in the profile tile): the bean is selected first (with its own profile and ratio, as when you pick the bean), then the recipe's pump profile, then its ratio and settings (no ratio for your own profiles — their last phase ends the shot, or they are stopped by hand: the recipe's stored ratio is ignored then). During a brew the running shot keeps its target; the recipe's ratio applies from the next brew, like a bean's.
- **Modified.** Change the bean, the profile, the ratio or one of the recipe's settings (for *Target time* recipes: the target shot time) by hand and the recipe shows **modified** (the select's attribute `modified`; `modified_fields` names what differs). In the profile tile the changed bean, ratio, target shot time or Standard pump power is marked. A recipe never changes by itself.
- **Save** stores the current settings in the chosen recipe; **Save as new recipe…** asks for a name (suggested: bean and pump profile, e.g. *Pacandé Caicedonia Blooming*; numbered *(2)* when taken; a long bean name is shortened to fit 60 characters), lists the values it takes over and makes the new recipe the chosen one; **Discard changes** sets the chosen recipe again; **Rename…**; **Delete…** asks first and leaves the current settings as they are. The same actions are available as [services](#services).
- **No recipe** ("—"): no recipe is applied; the beans and the pump profile settings work as without recipes. Choosing "—" does **not** reset anything: the target ratio and the profile settings keep the values the last recipe (or you) set. If you never use recipes, nothing changes at all.
- **Beans with recipes.** A recipe's own profile, ratio and settings are not stored in the bean. A ratio you change by hand while a recipe is chosen is a live value, like the grind setting: the recipe shows **modified**, *Save* takes it over, choosing the recipe again discards it, and the bean's remembered ratio stays as it is. The target shot time works the same way for a recipe that stores one (profile *Target time*). With any other recipe a changed target shot time applies to the next shots, but the recipe does not show it as modified, *Save* does not store it, and it is gone after choosing a recipe again or a restart. Choosing a recipe selects its bean like picking the bean by hand, though: a bean that has no ratio yet for its own pump profile remembers the ratio it gets then.
- **Target shot time.** The *Target shot time* number shows the value the next shot gets. While a recipe that stores a target shot time is chosen (profile *Target time*), that is the recipe's value (the recipe sets it), not a bean's own target shot time. With any other recipe or none, a bean's own target shot time applies as before. Changed without a recipe, the new value becomes the active bean's own target shot time (without a bean: the global one). *Save* stores the target shot time the next shot would get (a bean's own, if it has one) and also sets the *Target shot time* entity to that value, so saving never changes the next shot. That value stays on the entity after choosing "—", like every value a recipe set.
- A bean or an imported pump profile that a recipe uses cannot be deleted; the error names the recipes.
- Every saved brew stores the name of the recipe chosen at its start (`recipe`, or null).
- **Grind setting** (1.0.0b5). The number *Grind setting* holds your grinder's current setting; you can set it with or without a recipe (in the profile tile: the feature *DiFluid grind setting*, a row with − and + under the profile preview, 1.0.0b7). On a new installation it has no value (state `unknown`, the tile shows "—"); from "—" the first + sets the range's minimum (− does nothing there), from there one step at a time; + stops at the maximum, and − at the minimum clears the value again ("—", 1.0.0b8). Range and step are set in the options (*Grind setting range*); the state shows as many decimals as the step (step 1: `14`, step 0.5: `14.5`). A recipe stores the grind setting like its other values: choosing it sets the number, a different number shows the recipe **modified** (and marks the row), *Save* and *Save as new recipe…* take it over (the dialog lists it). A recipe without a grind setting (saved before 1.0.0b5, or while none was set) means "not set" (1.0.0b6): choosing it clears the number (`unknown`, the tile shows "—"); any grind setting set then shows the recipe **modified**, and *Save* takes it over. No recipe ("—") leaves the number as it is. A value outside a new range (in the number or in a recipe) is **kept, not changed**: the number shows it with the attribute `in_range: false`, the tile shows it in the warning colour, and the first step towards the range lands on its edge. Every brew stores the grind setting of its start (`grind`; nothing when not set), and the brew card shows it after the bean.
- **Dose** (1.0.0b8). For brewing **without weighing the beans on the scale**: the number *Dose* is the dose a brew uses when no dose was weighed. A weighed dose always wins. A weighing that is not recognised — outside the dose range of the options, or longer ago than the lookback time — counts as no weighed dose, so the set dose is used then. It works like the grind setting: set it with or without a recipe (row *Dose* under *Grind setting* in the profile tile, steps of 0.5 g), stored in recipes (choosing a recipe sets it, one without a dose clears it, a different value shows the recipe **modified**, *Save* and *Save as new recipe…* take it over). Until set it has no value (`unknown`, the tile shows "—"); from "—" the first + starts at the dose of your last brew (rounded to 0.5 g, within the range; without one at the minimum; the number's attribute `first_step` shows that value), − does nothing there. To **clear** it, press − at the minimum (the same clears the grind setting), or call `difluid_scale.clear_value`. Its range is the dose range of the brew detection options; a value outside it is kept (`in_range: false`). Order for the auto-stop target, the live view and the saved brew: the weighed dose, else the set dose (taken at the brew's start), else none (no target). The set dose counts only for a brew that starts like a coffee brew: *Prepare brew* is on when the brew starts on the scale (timer start). It is the same switch that lets pump profiles run, but a profile checks it when the pump relay goes on; normally both see the same state, since the switch stays on until the brew ends. The answer is kept for that brew, also across a reload, a restart or a Bluetooth drop. A flush or rinse without it gets no dose: no ratio target from the set dose, nothing added to *Coffee ground total*; the number keeps its value. A brew without a weighed dose saves the set dose as its dose and computes its ratio from it, shown like any other dose; a dose corrected by hand stays.

Recipes are kept per scale across restarts.

### Recipes with your own profiles

In the [profile editor](#profile-editor), switch on **adjustable in recipe** next to a phase's pump power or flow, its maximum duration or an exit value of your own profile. Such a value has no entity of its own; the profile's definition holds it:

- **Save** and **Save as new recipe…** store the value the profile runs with now (the definition's, or the chosen recipe's, see next point). The dialog lists it as "phase · value".
- **Choosing the recipe** runs the profile with the recipe's values instead of the definition's, and the profile preview shows them; the definition itself is not changed (the profile editor shows the recipe's value under the field). Several recipes can use the same profile with different values. Importing the profile again over itself counts like a save in the editor.
- **Modified.** Change such a value in the profile editor and save the profile: from then on the new value runs, and the chosen recipe shows **modified** until you save the recipe (it takes the new value) or choose it again (back to the recipe's value).
- Moving phases keeps each value with its phase. Switching a value off, removing its phase or exit, or changing the pump between power and flow takes it out of the profile; recipes keep their stored value, which is ignored from then on.
- With no recipe chosen the profile runs as defined.

## Pump profiles and pump throttle (experimental)

**Status: experimental, untuned.** Needs hardware most machines do not have. No profile has been run on a real machine yet; all built-in values are starting points. Try everything in `observe` first.

**What you need:** the auto-stop's **stop switch** is the relay that starts and stops the pump (shot time 0 = its `off → on`), and a **number entity that sets the pump power**, chosen as *Pump power* in the options (e.g. an ESPHome phase-angle or pulse-skip dimmer in the pump circuit; powers are in % of its maximum). The pump must fall back to full power **on its own** when Home Assistant or the connection is gone. In `throttle` mode the integration sets it to its maximum at every shot start and end and remembers a pump it left low, but it cannot guarantee it.

**Mode** (select *Pump throttle*, applies to every profile): `off` – nothing runs, the pump is untouched; `observe` (default) – a dry run: computed and stored with the brew, the pump is never written; `throttle` – the pump power is set.

**Pump profile** (select): the profile for the next shot.

Powers in the table are profile % (0 % = the pump minimum, see below).

| Profile | Shape (untuned starting values) |
|---|---|
| `standard` — Standard | The *Standard pump power* for the whole shot (default 100 %: as without profiles) |
| `soft_preinfusion` — Soft preinfusion | 40 % until 2 g in the cup or 15 s, then a 4 s ramp to 100 % |
| `blooming` — Blooming | 100 % until the first drops or 12 s, pump off for 30 s, 5 s ramp into a flow target of 2.2 g/s |
| `allonge` — Allongé | 100 % until the first drops or 12 s, then the *Allongé flow target* (default 4.5 g/s; coarse grind, ~1:5) |
| `lever` — Lever approximation | 100 % until 4 g (at most 20 s), hold 8 s, then a 20 s decline to 60 % |
| `target_time` — Target time | 100 %, plus the **pump throttle** below |

Built-in profiles are stored, selected and exported by their id (0.7.0) and shown in Home Assistant's language (English or German); their old German labels are still accepted by the integration's services. **Coming from 0.7.0:** automations that call `select.select_option` with an old German label or compare the select's state with one must use the id — see [Upgrading](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/upgrading.md#upgrading-to-070b5-test-version). Imported profiles keep their label.

The auto-stop still ends the shot; a profile only shapes the pump power on the way. An exit *weight ≥* or *ratio ≥* in a profile's **last** phase is the auto-stop's target instead of the Brew Ratio (1.0.0b3; none of the built-ins has one). An **own** profile without such an exit is **stopped by hand** (1.0.0b4): no auto-stop target, no Brew Ratio, the profile tile shows *Manual* — see [Auto-stop](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md#own-profiles-without-a-target-stop-by-hand). Built-in profiles stop at the Brew Ratio. Create your own profiles in the [profile editor](#profile-editor), or import them in a subset of the [GaggiMate profile format](https://docs.gaggimate.eu/docs/profiles/) (no pressure targets: there is no pressure sensor) with the [profile services](#services).

**Prepare brew gate.** A profile runs only if the **Prepare brew** switch is **on when the pump relay goes on**; otherwise the shot runs at full power. This keeps flushes, rinsing and cleaning programs at full power. Turn the switch on before the shot, by hand or from an automation (e.g. the one that tares the cup). A skipped profile is shown on the card and stored with the brew (`not_prepared`). Target time does not need the switch.

**Pump throttle (profile *Target time*).** From the first drop + 3 s the throttle predicts when the auto-stop will cut. A shot that would end at least **5 s before the target shot time** (entity *Target shot time*, 10–90 s, default 30, or the bean's own) is slowed down by lowering the pump power so that it ends at the target. It never goes below the *Pump minimum*, and it acts only once that is measured: with the pump minimum at 0 (not measured) mode `throttle` only observes, and a repair issue says so. With *Pump throttle learning* on it learns how your pump responds. A shot it found too fast shows **grind finer** on the card.

**Pump minimum** (setting, 1.0.0b2): the lowest power at which your pump still delivers, measured once (portafilter out, raise the pump power by hand until water comes, enter a few % more as a margin; see [Pump control](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/pump-control.md#pump-minimum-and-scaled-powers)). Profile powers are **profile %**: 0–100 % is scaled onto the range from the pump minimum to full power (pump minimum 40 %: 0 % → 40 %, 50 % → 70 %), so every value delivers; a **pause** (pump off) is its own kind, not 0 %. At 0 (not measured, the default) profiles act 1:1 and Target time in mode `throttle` only observes (a repair issue says so).

**Flow at 100 %** (setting): measure once how much your pump gives at full power (cup on the scale, pump at 100 %, read the steady flow) and enter it (0 = not measured); the profile previews then draw flow phases at the height they need and the transitions into and out of them. See [Pump control](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/pump-control.md#how-to-measure-the-flow-at-100-).

For profiles with a pause, turn off the scale's **Auto timer stop** (it may end the brew during the pause); a repair issue tells you when it is on, or when the pump entity cannot go to 0.

Requirements, safety rules, the profile format, the first-drop deadline for "no coffee" automations, the throttle's maths and simulation results, all entities and stored fields: [Pump control](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/pump-control.md).

## Services

All services except `clear_value` return response data. With a single scale the scale can be omitted (else `entry_id`/`device_id` for the brew services, `config_entry_id` for the others).

| Service | Purpose |
|---|---|
| `difluid_scale.delete_brew` | Delete a saved brew and take it out of the auto-stop and throttle learning (`brew_id`). Brew count and coffee total stay. |
| `difluid_scale.learn_stop_from_brew` | Teach the auto-stop from a past brew (`brew_id`, `cut_offset`; optional `target`, `switch_latency`). |
| `difluid_scale.add_bean` | Add a bean profile (`name`; optional `ratio`, `note`, `shot_time`, `profile`, `activate`). |
| `difluid_scale.delete_bean` | Delete a bean profile (exactly one of `name`, `bean_id`, `active: true`). |
| `difluid_scale.import_profile` | Import a pump profile (`profile` as JSON; optional `overwrite`, `activate`). |
| `difluid_scale.delete_profile` | Delete an imported pump profile (`label`). |
| `difluid_scale.export_profile` | Return a pump profile's JSON (`label`, default the active one). |
| `difluid_scale.save_recipe` | Save the current settings in the chosen recipe, or as a new recipe (`name`). |
| `difluid_scale.rename_recipe` | Rename a recipe (`recipe`, `name`). |
| `difluid_scale.delete_recipe` | Delete a recipe (`recipe`). |
| `difluid_scale.clear_value` | Leave the number *Grind setting* or *Dose* without a value (target: entities, a device, an area or a label; 1.0.0b8). |

Fields, rules and responses: [Services](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/services.md).

## Events

| Event | Fires |
|---|---|
| `difluid_scale_brew_completed` (bus event) | When a brew is saved (again with `updated: true` when a resumed brew replaced it). Data: `brew_id`, `start`, `dose`, `yield`, `ratio`, `duration`, `bean`, `recipe`, `target`, `target_source`, `metrics`, relay timing and pump data — [all fields](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/brews.md#event-difluid_scale_brew_completed) |
| **Key press** (event entity) | A button pressed on the scale |
| **Auto-stop** (event entity) | `cut`, `switch_failed`, `cut_failed`, then `learned`, `outlier`, `not_settled`, `cup_lifted`, `brew_discarded`, `brew_truncated`, `switch_latency_unknown` or `delayed_data` — [details](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md#event-entity-auto-stop) |
| **Pump throttle** (event entity) | `triggered`, `corrected`, `ended` — [details](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/pump-control.md#entities) |

Event entities restore their last event after a restart: a state trigger on them needs `not_from: ["unavailable", "unknown"]` (see the [example](#notify-on-a-failed-cut)).

Own frontends can use the [websocket API](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/brews.md#websocket-api).

## Upgrading from 0.5.1 to 0.7.0

0.6.0 was never released; 0.7.0 follows 0.5.1. Everything is converted on the first start.

- **Minimum Home Assistant version 2026.5.4.**
- The learning store is converted to 1.4: the auto-stop model, its journal, the targets and bean profiles stay as they are. The pump throttle is added in mode `observe` with its start values, and the pump profile **Standard** is active. Without a *Pump power* entity nothing changes at the machine; with one, choose a profile and the mode yourself.
- New: pump profiles and the pump throttle (entities, the option *Pump power*, the services `import_profile`, `export_profile`, `delete_profile`); built-in profiles are named by ids (`standard`, `soft_preinfusion`, `blooming`, `allonge`, `lever`, `target_time`) and shown in your language; bean profiles keep a target ratio per pump profile, remember their pump profile and can carry a target shot time (each bean's ratio becomes its ratio for *Standard*); every brew with a pump relay start stores its relay timing, and with a stop switch or pump entity the pump profile it ran with.
- **Pump profiles need *Prepare brew*:** a profile runs only if the *Prepare brew* switch is on when the pump relay goes on; otherwise the shot runs at full power. Target time is the exception ([details](#pump-profiles-and-pump-throttle-experimental)).
- **Check automations on the Auto-stop event entity.** `switch_failed` now means "the first attempt failed, still retrying", not a final state; the new event type `cut_failed` marks giving up after 2 minutes. Trigger on both, with `not_from: ["unavailable", "unknown"]` (see [the example](#notify-on-a-failed-cut)).
- New repair issues: the auto-stop cannot / could not switch the machine off (`auto_stop_cut_failed*`: still trying, gave up, gave up with the pump set back to full power), and for bloom profiles the scale's auto stop timing is on or the pump entity cannot go to 0 % (`profile_bloom_*`).
- New auto-stop behaviour: a failed cut is retried for 2 minutes, and a brew that passed its target during a Bluetooth gap is cut at once when the scale is back ([details](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/auto-stop.md#late-cuts-after-a-gap-in-the-scale-data)).
- The config entry moves to version 1.4; a downgrade to 0.5.1 still loads it, with each bean's ratio for its own profile.
- A scale can now be replaced: **Reconfigure** keeps history, learning, settings and entity IDs.
- Weight-jump diagnostics are debug messages now (0.5.x logged a warning with the device address for every cup).
- New auto-stop conclusion `delayed_data`: a shot whose stop fell on scale readings delayed by a Home Assistant or Bluetooth stall is not learned.

Coming from an older version, or from a 0.6.0/0.7.0 test version: [Upgrading from older versions](https://github.com/radecke/ha-difluid-microbalance/blob/main/docs/upgrading.md).

## Limitations

- The scale accepts **one** BLE connection. While Home Assistant is connected, the DiFluid app cannot connect. Disable the integration temporarily to use the app.
- Powering the scale off via Bluetooth does not work. The documented command is acknowledged, but the scale stays on.
- The scale does not accept settings while the timer is running.
- The scale sends no weight while its timer is paused; weight updates resume when the timer runs again or is reset.
- A reload of the integration (or a restart) in the middle of a brew gives that brew the bean that is active when it ends, not the one at its start.
- A reload, restart or Bluetooth drop between an auto-stop cut and the timer stop: the timer keeps running until it is stopped by hand, and the saved brew time is the full timer time (the cut time is only kept in memory).
- With bean profiles there is no "no bean" choice; delete all profiles to brew without one.
- The pump throttle only acts after the first drop + 3 s, and the remaining main phase is short: very fast shots stay too fast (marked `unreachable`). Its prediction and controller were developed in simulation; the effect on taste of a throttled shot is not measured.
- Pump profiles are untuned and untested on a machine; they control the pump power only (no pressure, no temperature, no valve). They run only while *Prepare brew* is on at the relay start.
- With the scale set to **ounces** the flow is taken as g/s like in grams (not verified with a recording); auto-stop and throttle are tested in grams only. The unit "gering" has no gram conversion: then there is no auto-stop, no throttle and no pump profile (a running throttle or profile ends with `no_weight`, the pump goes back to full power, and a warning is logged).
- After a Home Assistant or Bluetooth stall, the delayed readings are put back to within about a second of when the scale took them.
- In the profile tile, the pump profile dropdown is not marked when it differs from the chosen recipe; the **modified** badge and `modified_fields` still show it. The pump minimum and the Allongé flow target have no control in the tile: change them on their entities.
- The bean select tile feature hosts Home Assistant's own *Select options* feature; should a Home Assistant version no longer provide it, the bean select stays hidden (with a warning in the browser console).
- Two scales (config entries) set up with the **same** pump power entity both write to that pump; use one pump entity per integration entry.
- Only the cleartext channel is used. The encrypted channel requires DiFluid's server-side activation and is not supported.

## Troubleshooting

- **The scale is not found or does not connect.** It needs an adapter or proxy with active connections, and the DiFluid app must not be connected. Right after power-on the scale sometimes refuses the notification subscription (`Insufficient authorization`), so the integration waits 1 s after connecting before it subscribes and leaves 0.3 s between its setup commands.
- **The card still shows the old version after an update.** Reload the dashboard (in the companion app: refresh). With dashboards in YAML mode, update `?v=` in the resource URL.
- **No dose or ratio.** The dose must be a stable weight between 12 and 25 g within 30 minutes before the brew; adjust the range under Configure if your doses differ.
- **The auto-stop does nothing.** Check that a stop switch is configured, the brew has a target (a dose for the target ratio — weighed, or the set *Dose* with *Prepare brew* on — or a *weight ≥* exit in the profile's last phase; the card shows "no target" otherwise) and the cup was tared (a weight more than 5 g above the target never triggers a cut). Watch the **Auto-stop** event entity (`no_target`, `cut_skipped`) and **Settings → Repairs**.
- **A pump profile never runs.** *Prepare brew* must be on when the pump relay goes on; otherwise the *Pump profile* select's attribute `last_outcome` is `not_prepared`, and the first skip in `throttle` mode is logged at info level.
- **Repair issues** (they disappear by themselves once the cause is gone): stop switch missing or unavailable; stop switch does not report `off` in time; auto-stop cannot / could not switch the machine off; profile with a pause and the scale's auto stop timing on; profile with a pause and a pump entity whose `min` is above 0; Target time in mode `throttle` without a measured pump minimum (1.0.0b2).
- **Diagnostics:** **Settings → Devices & services → DiFluid Microbalance → ⋮ → Download diagnostics** gives the options, the learned stop model (`tau`, `c`, covariance, sample count) with its learning journal, the measured switch latencies, the last auto-stop result, targets and bean profiles, device info and firmware, the connection state, the last five brews without their profiles, the pump throttle (settings, pump entity and its range, model, journal, prediction exponent), the active pump profile and the number of imported profiles (not their contents), and the shot timing of the last ten brews with their flow profile and throttle record (to re-check the prediction later). The Bluetooth address and the serial number are redacted.
- **Debug log:** a raw weight jump of 50 g or more between two readings is logged at debug level with the frame data and the last raw notifications, to track down broken frames (placing or lifting a cup does this too).

Issues: [github.com/radecke/ha-difluid-microbalance/issues](https://github.com/radecke/ha-difluid-microbalance/issues)

## Development and tests

Without Home Assistant: `python3 tests/test_brew.py` (brew detection), `python3 tests/test_stop_model.py` (auto-stop model), `python3 tests/test_throttle.py` (pump throttle on simulated shots of two different machines, see `tests/throttle_sim.py`) and `python3 tests/test_profiles.py` (pump profile format, executor, every built-in profile on both simulated machines with a fine and a coarse grind).

The full suite needs the Home Assistant test helpers: `pytest-homeassistant-custom-component` up to Home Assistant 2026.10, `pytest-homeassistant` (same version as Home Assistant) from 2026.11 on; then `pytest` from the repository root. It is run against the minimum version from `hacs.json` and the current release. Its fixtures in `tests/fixtures` are copies of real stores (brews with profiles, the learned model, the restored targets).

Card tests (also run by `pytest` when node is installed): `node tests/card_retry_test.mjs` (reconnect handling), `node tests/card_flow_test.mjs` (flow smoothing, the smoothed flow line, the ready view, deleting a brew), `node tests/card_expand_test.mjs` (expansion while active), `node tests/card_throttle_test.mjs` (the pump power band, also of pump profiles with the profile's name, and the shot time), `node tests/card_profile_preview_test.mjs` (the profile preview tile feature), `node tests/card_swipe_test.mjs` (swiping between brews).

## Protocol

Based on DiFluid's public protocol description in [DiFluid/difluid-sdk-demo](https://github.com/DiFluid/difluid-sdk-demo/blob/master/docs/protocolMicrobalance.md) (MIT).
Some behaviour (e.g. timer state `15`, "timer ready") was observed on the device and is not in the documentation.

## License

MIT
