# Brew card

Reference for [DiFluid Microbalance for Home Assistant](../README.md). The card plots the **flow rate** of a brew over time, with the weight as a second curve, and lets you browse the stored brews.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="brew-card-dark.png">
  <img alt="Brew card showing a real espresso: 16.0 g dose, 41.5 g yield (target 41.6 g), ratio 1:2.59, 24.1 s, with bean, shot metrics and the smoothed flow line" src="brew-card-light.png" width="720">
</picture>

- [Resource](#resource)
- [Options](#options)
- [Live mode](#live-mode)
- [Ready mode](#ready-mode)
- [Full screen while active](#full-screen-while-active)
- [Stored brews](#stored-brews)
- [Pump power band](#pump-power-band)
- [Profile preview (tile feature)](#profile-preview-tile-feature)
- [Recipe select (tile feature)](#recipe-select-tile-feature)
- [Profile editor (card)](#profile-editor-card)

## Resource

The integration registers the card as a dashboard resource automatically (dashboards in storage mode), with its version as `?v=` so that browsers load the new card after an update.

Dashboards in YAML mode need the resource by hand. Add the integration's version as `?v=` and change it with every update:

```yaml
lovelace:
  resources:
    - url: /difluid_scale/difluid-brew-card.js?v=0.7.0
      type: module
```

## Options

```yaml
type: custom:difluid-brew-card
device_id: <your scale's device id>   # optional with a single scale
title: Espresso                       # optional
chart_height: fill                    # optional: pixels (100–2000) or fill
expand_when_active: true              # optional: full screen while ready or brewing
flow_smoothing: 3                     # optional: seconds (0–10), 0 = raw scale flow
```

**`chart_height`.** Without it the chart is 200 px high. A number sets the height in pixels (100–2000). `fill` makes the card fill the rest of the screen: the chart grows until the card ends at the bottom of the visible window (never below 200 px), follows window resizes and rotation, and the live figures (time, flow, weight) get larger. Meant for a dashboard section that is shown only during a brew, e.g. on a tablet next to the machine. With a custom height the card lets its row in a sections view grow with it (`rows: auto`). Other values are rejected with an error in the card editor.

**`flow_smoothing`** (seconds, default `3`). The scale's own flow value lags the weight by 1–1.5 s (it is a trailing regression over about 3 s), and the weight jumps back by up to a few grams after upward jumps during a brew. With `flow_smoothing` the card computes the flow curve from the weight instead: the weight may only rise (a drop is ignored, the last maximum is held), and the flow at each point is the slope of that weight over the preceding `flow_smoothing` seconds. Before the weight first rises by more than 1 g the flow is 0. Only earlier readings are used, so in live mode a point once drawn never changes (except after [held-back data](brews.md#brew-detection)). The dashed weight curve, the hover readout and the live flow and weight figures use these values; the axes grow with them. `0` shows the scale's raw flow and weight. The stored profiles and the `Flow rate` sensor are not changed. Values outside 0–10 are rejected with an error in the card editor.

**`expand_when_active`** (default off): see [Full screen while active](#full-screen-while-active).

## Live mode

As soon as a brew starts, the card switches to it (also when you are looking at an older brew), shows elapsed time, flow rate and weight in large figures and draws the flow curve and the dashed weight curve as they come in. The axes start at an espresso range (30 s, 3 g/s, 40 g) and only grow. If the scale disconnects mid-brew, the card says so and continues when the scale is back. If the connection to Home Assistant fails, the card retries on its own. When the brew ends, the card shows the saved brew with dose, yield and ratio; a run that is not saved (too short, too little yield) is noted briefly and the card returns to the latest brew.

With the auto-stop on, the card shows the brew's **target** in small text under the weight, e.g. `target 40.0 g`.

## Ready mode

Turn on **Prepare brew** (`switch.microbalance_prepare_brew` for a scale named "Microbalance") just before a brew, by hand or from an automation. While it is on and no brew runs, the card shows the live view with empty axes (30 s, 3 g/s, 40 g), time, flow and weight at 0, the dose the next brew would get (the weighed dose as in brew detection, or "–") and "Ready – brew starts soon". With the auto-stop on it also shows the target the next brew would get (ratio × the dose, or the profile's *weight ≥* exit), or "no target" when there is none, and follows changes of the target at once. When the brew starts, the curves grow into that view; when it ends, the switch turns off and the card shows the saved brew. Turned off without a brew, the card returns to the brew history. `chart_height: fill` applies as in live mode. Turning on "Prepare brew" during a replay ends the replay.

The same switch gates the [pump profiles](pump-control.md#prepare-brew-gate).

To show a full-screen brew section only around a brew without `expand_when_active`, make it visible while the timer runs **or** the switch is on (section → Visibility, or in YAML):

```yaml
visibility:
  - condition: or
    conditions:
      - condition: numeric_state
        entity: sensor.microbalance_timer
        above: 0
      - condition: state
        entity: switch.microbalance_prepare_brew
        state: "on"
```

## Full screen while active

With `expand_when_active: true` the card lifts itself out of its place while it is active, that is while the ready view shows ("Prepare brew" on, no brew yet) or a brew runs, including its tail; replaying a stored brew does not count.

- It then covers the dashboard view below the app header (the whole screen in kiosk mode), keeps the view's padding, lies on an opaque backdrop in the theme's background, and the chart fills the height whatever `chart_height` says.
- Its place in the grid keeps its size, so nothing below moves.
- When the brew ends (or "Prepare brew" is turned off), the card shrinks back into its place and shows the saved brew; `chart_height` applies again.
- Opening and closing are animated; it opens instantly with the system's "reduce motion" setting and whenever the card appears while already active (page opened, or the dashboard view switched back, during a brew or with "Prepare brew" on).
- While the card is expanded, swiping or scrolling on it does not scroll the dashboard underneath.
- The card never expands in dashboard edit mode or in the card editor.

This replaces two card instances with section visibility conditions.

## Stored brews

**Swipe between brews (0.7.0).** On touch devices you can swipe between the stored brews: to the right for the older one, to the left for the newer one.

**Smoothed flow.** A stored brew also gets a second, calm flow line (dotted, "Smoothed flow" in the legend; the hover readout adds its value as `(Ø 2.1)`). Since the whole brew is known, it is centred rather than trailing: single outlier frames are replaced, the weight is fitted non-decreasing, and the flow is the slope of a Gaussian-weighted local fit (σ 2.5 s). It spans the brew from the first drop to the brew end (auto-stop cut, else timer stop), so the drips after the cut do not pull it down. Not shown live, in the ready view or during a replay.

**Recipe chip (0.9.0).** A brew saved with a [recipe](../README.md#recipes) chosen shows the recipe's name as a chip next to the title (pointing at it: "Recipe of this brew", with "changed from the recipe" when the settings differed from it at the brew's start). Brews without a recipe show none.

**Detail line.** Under the date of a stored brew the card shows its bean, its grind setting (1.0.0b5, plain text, only when the brew stored one; with the decimals of the step in force at the brew, e.g. `14.0` at step 0.5; older records without a step: the value's own decimals), its pump profile and [metrics](brews.md#brew-metrics), e.g. `Kenya · Grind setting 14 · Allongé · first drop 8.8 s · peak flow 3.3 g/s · Ø 2.8 g/s ±19 %`; parts that are not known are left out. The pump profile (0.7.0) is the one the brew started with, shown when a stop switch or a pump power entity is set up (with the scale alone there is none); older brews may not have one. During a live brew the line shows the running brew's profile.

**Target.** Under the yield of a stored brew the card shows the brew's stored target (`target`, see [Stored brew](brews.md#stored-brew)), with "(profile)" when it came from the last phase's exit of the pump profile (1.0.0b3, `target_source: profile`, see [Target from the pump profile](auto-stop.md#target-from-the-pump-profile)): "target 48.6 g (profile)". Nothing is shown for brews stored without one (auto-stop off, or saved before 0.5.0).

**Ratio.** Stored brews show the ratio with two decimals (`1:2.43`), as saved.

**Replay.** The play button next to the brew navigation plays a stored brew back in real time, exactly like a live brew (curves building up, growing axes, time, flow and weight). The stop button ends it early; a brew that starts in the meantime takes over the card.

**Delete.** The bin icon next to the navigation of a stored brew deletes that brew after a confirmation in the card ("Delete the brew of Nov 23, 07:47 PM?"; for a brew the auto-stop learned from, followed by "It is also removed from the auto-stop learning."). The card then shows the next older brew (or the newer one if it was the oldest). The icon is not shown in the live view, the ready view or during a replay. It calls the [`delete_brew`](services.md#difluid_scaledelete_brew) service; the totals are not reduced.

## Pump power band

For brews with a pump relay start, the card uses the shot time (from the relay start) for the time and the first drop. With the pump throttle or a pump profile it draws the pump power as a step line in a band under the chart (dashed when only observed, i.e. the integration did not control the pump: mode `observe` or no usable pump entity; the legend key too), names the profile in the legend and marks the target shot time of the Target time throttle. Pointing at the chart also shows the pump power at that time ("Pump 62 %") with a marker on the line, only when the pump was controlled (an observed power was never set). The band, its legend key and the hover value need a *Pump power* entity (0.7.0): without one the power is neither set nor read, and nothing is drawn.

The line is yellow by default; the theme variable `difluid-pump-color` changes it (fallback `yellow-color`). A shot the throttle found too fast (it triggered, also in `observe`; `grind_finer` in the record) shows **grind finer** under the time, a skipped profile "*profile* skipped (not prepared): full power" under the time. Details: [Pump control](pump-control.md).

**Brews stored by the 0.7.0 test versions:** records without the new fields `pump` and `controlled` are read as before for the line style (dashed: mode `observe` or the power never written), but their band is drawn only when the power was really written (`applied`). Older observed brews therefore show no band any more, also those that had a pump entity: their records cannot tell whether one was set up.

## Profile preview (tile feature)

A tile feature for the **Pump profile** select (0.7.0): under the select's own dropdown it shows the selected profile's pump power course; for *Target time* (the adaptive throttle, it has no fixed course) the **Target shot time** and for *Standard* the **Standard pump power** (0.7.0) of the same scale as − value + buttons instead. Under every view a **Brew Ratio** row sets the target ratio ("1 : 2.8", − and +); for a profile whose last phase ends the shot a read-only **Target** row instead (1.0.0b3), for an own profile without such an exit a read-only **Manual** row (1.0.0b4, stopped by hand). It follows the profile when you change it. Part of the card's resource, no extra setup. Screenshot: [README, Profile preview](../README.md#profile-preview).

```yaml
type: tile
entity: select.<your scale>_pump_profile
features:
  - type: select-options
  - type: custom:difluid-profile-preview
grid_options:
  rows: auto   # sections view: let the card grow with the preview
```

In a sections view the grid sizes a tile card from the number of its features, one feature row each; the preview is taller than one row and would overflow into the next card, so the card needs `rows: auto`.

From top to bottom (0.7.0):

- **Chips:** at every phase end what ends that phase, centred on the border: its exits in their order, then its duration, separated by " / " — "1.5 g / 12 s" (the cup weight the scale shows, after the tare), "≥ 1.5 g/s" or "≤ 0.8 g/s" (the scale flow, counted after the first drops), "1 : 2" (× the brew's dose); "≤" before a weight or ratio exit that ends the phase when the value falls to it. Only a duration: "30 s"; flow values with the decimals they have ("2.25 g/s"). At the right end the exits of an open last phase (one with a maximum over 60 s, e.g. "1 : 2.7"; 1.0.0b2: always shown) and "Target weight": the last phase runs until the auto-stop ends the shot — the latter only when the auto-stop has a target (a stop switch and a target ratio or yield); 1.0.0b3: when the last phase's *weight ≥* or *ratio ≥* exit is the shot's target ([Target from the pump profile](auto-stop.md#target-from-the-pump-profile)), the end chip shows that target instead, e.g. "Target 1 : 2.7", and that exit is not repeated as a phase exit; a last phase with a maximum of up to 60 s carries it in its own chip ("Target 1 : 3 / 60 s"); without exits and without a target there is no end chip. Chips that would overlap are moved apart, at most half their width from their border; what still does not fit is left out whole, never shortened (first the end chip, then the latest chip in the way): no chip rather than one that tells only part of what ends a phase. A ratio exit is shown even though the engine ignores it in a brew without a detected dose.
- **Graph:** what the integration would set: steps and ramps with their curves. The height is **profile %** (1.0.0b2): 0 % is the *Pump minimum* (the lowest power at which the pump delivers), 100 % full power — the integration scales the profile onto that range, see [Pump minimum and scaled powers](pump-control.md#pump-minimum-and-scaled-powers). A **pause** (pump off) is drawn apart from 0 %: a dotted line on the axis under an unfilled, dashed frame, never a solid line; a pause that may end early (exits) has a stronger dashed frame; a very short pause keeps a visible width. A pause right after a pause stays off (no ramp between them). A phase with a set pump power is always a solid line drawn to its maximum duration, also when a weight, flow or ratio exit may end it earlier (1.0.0b5: every phase has an exit, at least its duration); its ramps too. Hatched over the full height: a flow phase (the controller sets the power live), with its target flow in the middle (left out where the area is too narrow), and a transition that starts from it; a flow phase with an exit (weight, flow or ratio) gets a dashed outline. With the **Flow at 100 %** setting (1.0.0, see [Pump control](pump-control.md#how-to-measure-the-flow-at-100-)) a flow phase is hatched only up to the height its flow needs on the profile % axis (flow ÷ flow at 100 % × 100, at most 100 %: the pump model works in profile % too, with no flow at 0 % = the pump minimum), and the transitions into and out of it are drawn as curves like any other. The profile editor draws its preview the same way, with the same chips and wording. The end fades out (its length there is not a time). Fine ticks at the phase borders, no axis labels.
- **Names:** each phase's `name`, centred under its section including its own transition (the engine runs a phase's transition from that phase's start); cut with an ellipsis, left out where too narrow. The return to full power after a short last phase is no phase and has no name.
- **Labelled inputs (0.7.0):** Target time shows "Target time" and Standard "Pump power" next to a compact − value + (like the Brew Ratio row), right-aligned, the label outside the grey area.
- **Standard:** the *Standard pump power* instead of a graph, operable only when the pump power is really controlled (mode `throttle` and a pump power entity that is available); otherwise greyed out at a fixed 100 % with disabled buttons (that is what the pump then runs at). It follows mode, options and the pump's availability without a page reload.
- **Brew Ratio:** the target ratio of the same scale ("off" at 0, "–" while unavailable); no row without that entity. Without the Target time or Standard number the row is shown alone.
- **Target from the profile (1.0.0b3):** when the selected profile's last phase has a *weight ≥* or *ratio ≥* exit and the auto-stop has a target (a stop switch), that exit is the shot's target and the Brew Ratio does not apply to it. Instead of the Brew Ratio row the tile shows a read-only row "Target 1 : 2.7 (from profile)" ("Target 40 g (from profile)"; with both "Target 1 : 2.7 or 40 g (from profile)"), with a chosen recipe's value for the exit when it is adjustable in recipe; marked "modified" like the other rows when the current value differs from the chosen recipe's. Change the value in the profile editor (or in the recipe). Without a stop switch the normal Brew Ratio row shows.
- **Manual (1.0.0b4):** an own profile whose last phase has no *weight ≥* or *ratio ≥* exit is [stopped by hand](auto-stop.md#own-profiles-without-a-target-stop-by-hand): instead of the Brew Ratio row the tile shows a read-only row "Manual" ("Manuell"), also without a stop switch, and the graph has no "Target weight" chip. Built-in profiles always keep the Brew Ratio row.

Profile and phase names follow Home Assistant's language (built-ins; imported ones as they are). The preview shows the selected profile whatever the mode, the pump entity or *Prepare brew*, in the same colour as the card's pump line (`difluid-pump-color`).

## Recipe select (tile feature)

A tile feature for the **Pump profile** select (0.9.0): the scale's **Recipe** select as a dropdown with a recipe icon, meant as the first row of the profile tile, followed by a ⋮ button. It looks and works like Home Assistant's *Select options* feature; "—" is no recipe. It finds the recipe select of the same scale by itself and stays hidden without one.

```yaml
type: tile
entity: select.<your scale>_pump_profile
features:
  - type: custom:difluid-recipe-select
  - type: custom:difluid-bean-select
  - type: select-options
  - type: custom:difluid-profile-preview
  - type: custom:difluid-grind-select
grid_options:
  columns: full
  rows: auto
```

- **modified:** a badge in the dropdown when the current bean, pump profile, brew ratio or one of the recipe's settings differs from the chosen recipe. The profile preview marks the changed **Brew Ratio**, **Target time** or **Pump power** row (label and outline in the theme's warning colour), the bean select its dropdown. The pump profile dropdown is not marked; a different profile shows only through the badge.
- **Grind setting:** since 1.0.0b7 a feature of its own, see [Grind setting](#grind-setting-tile-feature) below. Up to 1.0.0b6 it was a row of this feature; after updating, add `custom:difluid-grind-select` to the tile.
- **⋮ menu:** **Save** (the current settings into the chosen recipe), **Save as new recipe…**, **Discard changes** (sets the chosen recipe again), **Rename…**, **Delete…**. Entries that need a chosen recipe are disabled without one; *Discard changes* only while modified. Only *Delete…* asks for a confirmation.
- **Save as new recipe…** opens a dialog with the name (1.0.0b5: suggested *<bean> <pump profile>*, e.g. *Pacandé Caicedonia Blooming* — built-in profiles by their name in the UI language, your own by their label; only the profile without a bean; numbered *(2)*, *(3)* … when taken; at most 60 characters — a long bean name is shortened with "…", the profile stays whole; the suggestion is selected, so typing replaces it) and the values it takes over: bean, pump profile, brew ratio, the grind setting (when set, 1.0.0b5), the dose (when set, 1.0.0b8) and the profile's settings. For a profile whose last phase ends the shot (1.0.0b3) the brew ratio does not apply: the dialog leaves it out (the recipe stores the current ratio anyway and ignores it), and the exit is listed if it is adjustable in recipe. An empty name, or one that is taken or not allowed, is refused with the reason in the dialog (also when renaming). The dialog also notes that a target shot time is set as the *Target shot time* setting and stays there without a recipe.

All colours come from the theme (warning colour for "modified", error colour for delete, the primary colour for the dialog's buttons). The menu opens under the ⋮ button above the dashboard (it closes when the page scrolls); in older browsers (e.g. Safari before 17) it opens as a small dialog instead. The name dialog opens over the dashboard.

## Grind setting (tile feature)

A tile feature for the **Pump profile** select (1.0.0b7, `custom:difluid-grind-select`): the scale's number *Grind setting* as a row with − / value / +, meant as the last row of the profile tile, under the profile preview (see the YAML above). It finds the number of the same scale by itself and shows nothing without one (an integration older than 1.0.0b5).

- "—" while not set; from there only + starts (at the range's minimum), − is disabled; + stops at the maximum, − at the minimum clears the value (1.0.0b8: "—", through the service `clear_value`; the button is then labelled *Clear grind setting* for screen readers). Taps show at once and are sent once you pause (about 0.4 s), so fast tapping loses nothing; no confirmation. Before any action in the recipe feature of the same scale (choosing a recipe, a menu entry, a dialog) a waiting value is sent first, so *Save* stores it and the dialog lists it. A value from elsewhere (an automation, a recipe, *Discard changes*) wins: while taps wait or are on their way, any value that is not the confirmation of one the row sent drops them, and the row shows it; a value of the row's that was already confirmed counts as from elsewhere when it comes again. Choosing a recipe or any menu action ends the tap series (a waiting value is sent first); taps that end on the value the number ends with anyway send nothing. A value outside the range (after narrowing it in the options) is shown in the warning colour, the first step towards the range lands on its edge. When it differs from the chosen recipe the row is marked like the other recipe values; a recipe without a grind setting clears it when chosen (1.0.0b6: "—"), so any value set then is marked. The row is 32 px high; at 390 px width the tile with all five features fits without horizontal scrolling.
- **Dose** (1.0.0b8): a second row under the grind setting in the same feature, for the scale's number *Dose* (the dose a brew uses when none was weighed). It works like the grind row: steps of 0.5 g, shown with the unit, "—" while not set, from "—" only + starts, at the dose of the last brew (the number's attribute `first_step`: rounded to 0.5 g, within the range; without one the minimum), − at the minimum clears it again (labelled *Clear dose*), marked when it differs from the chosen recipe, sent before any recipe action. Without the number (older integration) only the grind row shows; the feature needs no new configuration. The brew card shows a set dose like a weighed one, without a mark.
- The grind feature and the recipe feature of the same scale share one state per grind number (in the card's module), so the order of operations holds across both features, and in several tiles of the same scale.

## Profile editor (card)

A card of its own (1.0.0) to create and change pump profiles without writing JSON. Part of the card's resource, no extra setup.

```yaml
type: custom:difluid-profile-editor
entity: select.<your scale>_pump_profile   # optional with a single scale (any entity of the scale)
profile: allonge                           # optional: the profile shown first (id or label); default the active one
grid_options:
  columns: full
  rows: auto
```

From top to bottom:

- **Header:** the profile to edit (built-in profiles first, then your own), a badge *built-in* or *own*, **modified** while there are unsaved changes, and the buttons **Save**, **New** (1.0.0b4), **Duplicate** and **Delete** (on a phone *New* and *Duplicate* are icons). Choosing another profile, or *New*, while there are unsaved changes asks first: **Keep editing** or **Discard**.
- **New** (1.0.0b4) starts an own profile from scratch: no phase yet, the name "New profile" ("Neues Profil"; numbered "New profile 2", … when taken — you can change it, a name a built-in or another profile has is refused at the name field when saving). The chooser shows it as "(not saved yet)" until it is saved; nothing is stored before. **Save** stays disabled until it has at least one phase, and the phase list says "At least one phase". Without a *weight ≥* or *ratio ≥* exit in its last phase it is [stopped by hand](auto-stop.md#own-profiles-without-a-target-stop-by-hand).
- **Name** of your own profile. Built-in profiles are read-only: their fields are shown but cannot be changed; **Duplicate** makes an editable copy ("Standard (copy)"); 1.0.0b4: the copy of a built-in gets *Ratio ≥ <the original's ratio>* (the ratio the built-in would stop at if chosen now: for the active profile the ratio in use (also after changing it by hand while a recipe is chosen); otherwise the chosen recipe's ratio if that recipe uses this built-in, else the active bean's remembered ratio for it, else the bean's ratio, else (no bean) the Brew Ratio; none at 0) in its last phase (adjustable in recipe), so it stops like the original — delete that exit to stop the copy by hand. *Target time* cannot be duplicated: it is an adaptive throttle, not a course of phases. Duplicating your own profile while it has unsaved changes opens the copy with those changes (still to be saved); the original stays as stored.
- **Preview:** the pump power course of the profile as you edit it, drawn like the [profile preview](#profile-preview-tile-feature) (redrawn a moment after each change). The phase that is open below is highlighted. **Tap a phase in the preview** to open it in the list (the open one closes) and scroll to it; very short phases can be tapped too.
- **Phases** (1–20) as cards. A closed card shows one line: pump, maximum duration and exits. One card is open with the full form:
  - **Name** of the phase (at most 40 characters);
  - **Pump:** *Power* (0–100 %, profile %: a hint under the field says "0 % = pump minimum (F %)", or without a measured pump minimum "Pump minimum not measured: 0 % = pump at 0 %; use Pause for a bloom"), *Flow* (g/s, a target on the scale flow) or *Pause* (pump off; 1.0.0b2: its own kind, no longer 0 %). The editor saves profiles in the current format (`x_format: 2`, see [Profile format](pump-control.md#profile-format));
  - **Transition:** *instant*, *linear*, *ease-in*, *ease-out* or *ease-in-out*, with its duration (s);
  - **max. duration** (s, required): the phase ends at the latest after it;
  - **Exit conditions** (0–8): *Weight* (g), *Flow* (g/s) or *Ratio* (× the dose), *≥* or *≤*, a value. The first one met ends the phase. 1.0.0b3: in the **last** phase a *Weight ≥* or *Ratio ≥* exit ends the shot instead — with a stop switch configured, a note under it says so ("Ends the shot. Without a target in the last phase the shot is stopped by hand."), and the preview's end chip shows it as the target. 1.0.0b4: an own profile whose last phase has no such exit shows the line "Stopped by hand: the last phase has no target (Weight ≥ or Ratio ≥)." under its name.
- **Reorder** a phase by dragging its handle, with the arrow keys on the focused handle, or with the up and down buttons of the open card. **Add phase** appends one, the bin removes the open one.
- **Recipe values:** while a recipe is chosen whose values run instead of the profile's (see below), each such field shows the recipe's value under it, e.g. "Recipe Morning: 70 %". The field itself keeps the profile's stored value.
- **Adjustable in recipe** (own profiles only): a switch next to a phase's pump power or flow, its maximum duration and each exit value. Switched on, the value becomes one of the profile's settings that a [recipe](../README.md#recipes) stores. See [Recipes with your own profiles](../README.md#recipes-with-your-own-profiles).

Values can be typed (comma or point as the decimal sign) or changed with − and +. Problems are shown at the field (e.g. "Must be > 0 and ≤ 600 s"), the phase card is outlined and the header says how many there are; the profile is not saved while any remain. A name that another profile has is refused. **Save** stores the profile under the same id: beans, recipes and the profile select keep it, also after a rename. If the profile was changed elsewhere since you opened it (another device, an import), saving is refused and **Reload** shows the stored version. **Delete** asks for a confirmation; a profile a recipe uses cannot be deleted and the card names the recipes. Pressure options are not offered (no pressure sensor).

On a phone the form uses one column, the transition is a dropdown and the switch is labelled *Recipe*; buttons and fields are sized for touch. All colours come from the theme: fields and surfaces are mixed from the text and card colours, selection from the primary colour, problems in the error colour, the curve in the pump colour (`difluid-pump-color`). Texts follow Home Assistant's language (English or German).

