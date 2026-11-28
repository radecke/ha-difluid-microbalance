# Brew detection, brew data and the websocket API

Reference for [DiFluid Microbalance for Home Assistant](../README.md). The README has the overview; this page has the exact rules.

- [Brew detection](#brew-detection)
- [Brew entities](#brew-entities)
- [Brew metrics](#brew-metrics)
- [Stored brew](#stored-brew)
- [Event `difluid_scale_brew_completed`](#event-difluid_scale_brew_completed)
- [Websocket API](#websocket-api)

## Brew detection

Brew detection follows the **scale's own timer**.

- **Start and end.** A brew starts when the timer starts and ends when it stops, plus a short capture tail (`tail_seconds`, default 3 s).
  - With the [auto-stop](auto-stop.md) the tail is extra weighing *after the weight is calm*, before the integration stops the timer.
  - Without it (timer stopped by hand or by the scale) recording goes on for `tail_seconds` after the stop, but the paused scale sends no weight, so drops after the stop are not counted: stop the timer once the drips are in.
- **Discarded runs.** Runs shorter than `min_duration` (5 s) or with less than `min_yield` (5 g) are not saved. Resetting the timer without a run is not a brew.
- **Dose** = the last stable weight between `dose_min` and `dose_max` (12–25 g), stable within ±`stability_tolerance` (0.3 g) for at least `stability_seconds` (3 s), seen within `dose_lookback_minutes` (30 min) before the brew. Each weighed dose is used for one saved brew only; a discarded run (e.g. a purge) does not use it up. Without such a plateau the brew takes the dose set in the number *Dose* (1.0.0b8, the value at the brew's start; a weighed dose found for the brew later replaces it), and without one dose and ratio stay unknown.
- **Yield** = the last weight recorded (with the auto-stop: at the end of the extra weighing after the weight is calm). If the cup is lifted after the timer stop (weight drops by more than 5 g or below zero), the yield is the last weight before the drop, even if the lift comes before the stop was noticed.
- **Ratio** = yield / dose.
- **Bluetooth drops** during a brew do not split it. The brew waits for the scale to reconnect and continues if the scale's timer is still running from the same start.
  - If the timer was reset meanwhile, or the scale is not back within 30 s, the brew is saved with the data up to the drop; if the same timer turns up later (still running, or stopped at a higher count), that brew is updated.
  - If the timer stopped while the link was down, the first weight after the reconnect counts as the yield (unless the cup was already lifted).
  - A link that goes silent before the drop is reported is treated the same way, not as a timer stop.
  - When Home Assistant connects while the timer is already running, the brew starts at the timer's start.
  - A reload of the integration or a Home Assistant restart mid-brew (or during a pause) hands the brew to the new instance.
- **Held-back data** (0.7.0). If Home Assistant or its Bluetooth stack stalls for a moment, the scale's readings arrive late and all at once. The integration puts them back at the time the scale took them (to within about a second), so the saved profile, its [metrics](#brew-metrics) and the live curve show no gap or jump. The [auto-stop](auto-stop.md#learning) does not learn from a shot whose stop fell on such late data.
- **Pause and resume** (e.g. pour-over): if the timer is stopped and later counts on from where it stopped (not reset to 0) within 5 minutes, it is the same brew. The saved brew is updated in place (same id and brew count; the coffee total only grows if a larger dose is weighed when resuming) and `difluid_scale_brew_completed` fires again with `updated: true`. Resetting the timer ends that possibility, and so does lifting the cup or weighing a new dose during the pause: a timer that then counts on from its stop value is a new brew.

All thresholds in brackets are the defaults; change them under **Settings → Devices & services → DiFluid Microbalance → Configure → Brew detection and stop switch**. Each option has an explanation in the form.

## Brew entities

| Entity | Description |
|---|---|
| Last dose / Last yield | Grams, from the latest brew |
| Brew ratio | Yield / dose of the latest brew |
| Brew duration | Seconds from timer start to timer stop (a paused and resumed brew includes the pause); with the auto-stop up to the cut (pump off), not to the timer stop after the drips |
| Brew count | Total number of brews (total increasing) |
| Coffee ground total | Sum of all known doses in grams (total increasing); a dose set in the number *Dose* (1.0.0b8) counts too — only for brews that started with *Prepare brew* on, so flushes and rinses add nothing — and a smaller dose later (weighed or corrected) does not lower the sum |
| Dose correction | Number, 1–60 g: sets the dose of the latest brew manually; the ratio is recomputed. Correcting a dose down and up again does not add to the coffee total twice. |
| Prepare brew | Switch: a brew is about to start. The [card](card.md#ready-mode) shows an empty live chart, and [pump profiles](pump-control.md#prepare-brew-gate) run only if it is on at the pump relay start. Available while the scale is off. Turns itself off when the brew ends (saved or discarded) or after 10 minutes without a brew starting. Starts off after a restart. |

These entities keep their values while the scale is off. The last 20 brews, including their flow profiles, are stored in Home Assistant.

`brew_count` and `coffee_total` are *total increasing* sensors: Home Assistant's long-term statistics read a decrease as a meter reset. Deleting a brew therefore does not reduce them; they count every brew made.

## Brew metrics

Every saved brew gets `metrics`, computed from its stored profile:

| Key | Meaning |
|---|---|
| `first_drop` | Seconds from the timer start to the first drop: the weight is at least 1.5 g above the baseline and stays there for 1 s (the profile must show that second). Baseline: the median weight of the first second, at most 0; if it is above 1.5 g (cup not tared) there is no `first_drop`. Pump vibration moves an empty cup by 0.1–1.0 g, which does not count. |
| `peak_flow` | Highest flow in g/s |
| `mean_flow` | Mean flow in g/s in the main phase: weight gained ÷ time between 20 % and 90 % of the final weight (the ramp of the first drops and the end of the shot left out) |
| `flow_cv` | Variation of the flow in the main phase: standard deviation ÷ mean (0.15 = ±15 %) |

The flow is the one the brew card draws by default (`flow_smoothing: 3`): the weight made monotone (a drop is ignored), then the slope over the preceding 3 s. A value that cannot be computed (no drop, too little in the cup) is null. Brews saved by versions before 0.5.0 get their metrics computed when the integration loads, if they have a profile.

## Stored brew

Each stored brew has `id`, `start`, `dose`, `yield`, `ratio`, `duration`, the flow `profile` (points `[seconds since start, weight g, flow g/s]`, one per 0.25 s), and:

| Field | Meaning |
|---|---|
| `dose_source` | Where `dose` comes from: `auto` (weighed on the scale before the brew), `set` (the number *Dose*, used when nothing was weighed and *Prepare brew* was on when the brew started on the scale — the switch that also lets pump profiles run; a flush or rinse without it gets no dose; kept for the brew across a reload, restart or Bluetooth drop; a brew that carries on the same shot after a Bluetooth gap shows that dose but does not add it to *Coffee ground total* again), `manual` (corrected afterwards with *Dose correction*), or null (no dose) |
| `bean` | Name of the active [bean profile](../README.md#bean-profiles) at the brew, or null |
| `recipe` | Name of the [recipe](../README.md#recipes) chosen at the brew's start, or null (0.9.0; brews saved before have none). `recipe_modified: true` when the settings differed from it then |
| `grind` | The *Grind setting* at the brew's start (1.0.0b5); only present when it was set (choosing a recipe without one clears it, 1.0.0b6). `grind_step`: the range's step then (how many decimals the card shows) |
| `target`, `target_source` | The [auto-stop](auto-stop.md) target in g and `ratio` or `profile` (the last phase's exit of the pump profile, see [Target from the pump profile](auto-stop.md#target-from-the-pump-profile)); `yield` on brews saved while the fixed target yield existed. Both null with the auto-stop off; `target` null and `target_source` `none` when a stop switch is set but the brew had [no target](auto-stop.md#no-target). The target it cut at if it fired, otherwise the target shown live (the profile's exit or ratio × the brew's dose, at the end of the brew). It records what was aimed at: it stays when the dose is corrected later or the auto-stop is turned off afterwards. Brews saved before 0.5.0 have none. |
| `metrics` | See [Brew metrics](#brew-metrics) |
| `switch_latency` | Seconds from the auto-stop's `turn_off` call until the stop switch reported `off` (null without a cut). A cut whose latency could not be measured is marked `switch_latency_unknown: true`. Brews saved before 0.5.1 have neither key. |
| `relay_offset`, `first_drop_shot`, `shot_time`, `since_last_relay_off` | Relay timing, stored for every brew with a pump relay start, in every throttle mode: see [Pump control → relay timing](pump-control.md#relay-timing-stored-with-every-brew) |
| `throttle` | Pump throttle and pump profile record (throttle mode not `off`): see [Pump control → stored fields](pump-control.md#stored-with-every-brew) |

## Event `difluid_scale_brew_completed`

Fired when a brew is saved, and again with `updated: true` when a resumed brew replaces its earlier version. Data: `entry_id`, `device_id`, `brew_id`, `start`, `dose`, `dose_source`, `yield`, `ratio`, `duration`, `bean`, `recipe`, `recipe_modified`, `grind` (1.0.0b5; null when not set), `grind_step` (1.0.0b5; null when not set), `target`, `target_source`, `metrics`, `relay_offset`, `first_drop_shot`, `shot_time`, `since_last_relay_off`, `throttle` and `updated`. Deleting a brew or correcting its dose fires no brew-completed event.

## Websocket API

For your own frontends. All commands accept an optional `entry_id` or `device_id`; with a single scale both can be omitted.

| Command | Result |
|---|---|
| `difluid_scale/brews` | Brew summaries (no profiles), newest first; each with `bean`, `target`, `target_source`, `metrics` and `learned` (true: its sample is in the auto-stop learning journal) |
| `difluid_scale/brew` | One brew including its profile, `bean`, `metrics` and `learned` (`brew_id`, default newest) |
| `difluid_scale/subscribe_brews` | Event with the newest brew summary whenever a brew is saved or its dose corrected |
| `difluid_scale/subscribe_live` | Live data of the running brew (below) |
| `difluid_scale/recipes` | The scale's recipes (0.9.0): `recipes` (each `id`, `name`, `bean`, `bean_name`, `profile` (id), `profile_label`, `profile_name`, `ratio` (1.0.0b3: stored also for a profile whose last phase ends the shot, but ignored for it), `params`, `grind` (1.0.0b5; null: none), `dose` (1.0.0b8; null: none)), `active` (the chosen recipe's id or null), `modified_fields` (1.0.0b5: may contain `grind`; 1.0.0b8: `dose`), `current` (the current settings in the same form, as *save* would store them; 1.0.0b3: its `ratio` is null when the active profile ends the shot by itself; `grind` null while not set), `grind_config` (1.0.0b5: `min`, `max`, `step` from the options), `dose_config` (1.0.0b8: the dose range from the options, step 0.5), `param_entities` and `param_info` (1.0.0: per own profile id, its settings' `phase` name and `field`). Accepts `entity_id` like `profile` and an optional `language` for built-in profile names |
| `difluid_scale/profile` | A pump profile's definition (0.7.0, for the [profile preview](card.md#profile-preview-tile-feature)): `profile` (`label` (a built-in's id), `name` (0.7.0: for people, built-ins in `language`), `revision`, `builtin`, `standard` (0.7.0: the built-in Standard), `throttle` = `target_time` for Target time, `phases` with `name` (built-ins translated), `key` (the stored name), `duration`, `power` (profile %, 1.0.0b2) or `flow`, `pause` (1.0.0b2: true for a pause, pump off; `power` is 0 then), `transition`, `transition_duration`, `targets`; `stop_exits` (1.0.0b3): the last phase's `gte` weight/ratio exits that end the shot, each `type` and `value`, `[]` for none; `manual_stop` (1.0.0b4): `true` for an own profile without them, which is stopped by hand — no auto-stop target, no Brew Ratio), `pump_min` (1.0.0b2, replaces `floor`: the *Pump minimum*, physical %, 0 = not measured), `full_flow` (1.0.0: the *Flow at 100 %* setting in g/s, or null), `pump_min_entity` (1.0.0b2, replaces `floor_entity`), `target_time_entity`, `standard_power_entity`, `ratio_entity` (the target ratio number), `pump_controllable` (mode `throttle` and a usable pump power entity), `auto_stop_target` (a stop switch and a target ratio or yield, or the profile's `stop_exits`), `params` (0.9.0: the profile's settings a recipe stores), `stop_param_keys` (1.0.0b3: those of them that hold a stop exit's value) and `param_entities` (their numbers). The definition shows the profile as it runs with those settings (e.g. Allongé's flow target). The active profile, or `label` (an id, an old German label or an imported label); optional `language` (e.g. `en-GB`, `de`; default: the server's). Also accepts `entity_id` (any entity of the scale, e.g. the profile select) instead of `entry_id`/`device_id` |

**Profile editor (1.0.0).** These commands also accept `entity_id` (any entity of the scale) and an optional `language`. `profile` is a profile's id (or label); a draft is a profile definition in the [profile format](pump-control.md#profile-format).

| Command | Result |
|---|---|
| `difluid_scale/profile/list` | `profiles` (each `id`, `label`, `name`, `builtin`, `revision`), built-ins first, and `active` (the active profile's id) |
| `difluid_scale/profile/get` | One profile for editing (`profile`): `id`, `label`, `name`, `builtin`, `revision`, `draft` (its definition; built-ins with names in `language`), `recipes` (names of the recipes that use it), `preview` (as `difluid_scale/profile`'s `profile`), `pump_min` (1.0.0b2, was `floor`), `full_flow`, `auto_stop_target` (1.0.0b3: for this profile, its own stop exits included), `stop_switch` (1.0.0b3: a stop switch is configured), `limits`, `copyable` (false for Target time) and `recipe_overrides` (the chosen recipe's values that run instead of this own profile's stored ones: `recipe` (its name) and `values`, each `key`, `phase`, `field`, `value`; null without) |
| `difluid_scale/profile/validate` | Every problem of a draft (`profile`; `profile_id` of the profile it was loaded from): `valid` and `errors`, each with `path` (e.g. `phases[2].duration`, `x_params[0].field`, `label`), `code` (`required`, `number`, `range`, `choice`, `type`, `too_long`, `too_many`, `too_few`, `reserved`, `taken`, `stage2`, `param`, `invalid`), `params` (e.g. `min`, `max`) and an English `message`. A label another profile has is `taken`, a built-in's `reserved`; phase names are at most 40 characters here |
| `difluid_scale/profile/preview` | The curve of an unsaved draft (`profile`): `profile` in the shape of `difluid_scale/profile`'s (null while a phase has a problem), `valid`, `errors`, `pump_min` (1.0.0b2, was `floor`), `full_flow`, `auto_stop_target`, `stop_switch`. Name and `x_params` do not affect it. 1.0.0b4: optional `profile_id` — when it names a built-in, the draft is previewed as that built-in (stops at the Brew Ratio, `manual_stop: false`), otherwise as an own profile |
| `difluid_scale/profile/save` | Stores a draft (`profile`): with `profile_id` and the `revision` it was loaded at over that own profile (error `revision_conflict` if it changed since; `profile_builtin` for a built-in), without (`profile_id` missing or null) as a new profile (1.0.0b4: the editor's *New*; a draft without a phase is refused with the error `phases`/`too_few`). Result `saved: true` plus what `get` returns, or `saved: false` with `errors`. New `x_params` entries without `key` get one |
| `difluid_scale/profile/duplicate` | Stores a copy of a profile (`profile`, built-in or own; not Target time: error `profile_not_copyable`) under a free label ("… (copy)", "… (copy 2)", the word in `language`) and returns it like `get`. 1.0.0b4: the copy of a built-in gets a `ratio` `gte` exit at the original's ratio in its last phase (the ratio the built-in would stop at if chosen now: for the active profile the ratio in use (also after changing it by hand while a recipe is chosen); otherwise the chosen recipe's ratio if that recipe uses this built-in, else the active bean's remembered ratio for it, else the bean's ratio, else (no bean) the Brew Ratio; none at 0: then it is stopped by hand), listed in `x_params`; an own profile is copied unchanged |
| `difluid_scale/profile/delete` | Deletes an own profile (`profile`): `deleted`, `active`. Error `profile_in_recipe` (message: the recipes' names) while a recipe uses it, `profile_builtin` for a built-in |

`subscribe_live` events (`type` field):

- `live_start`: `start`, `start_ts`, `dose` (the dose this brew will get, or null), `points` (everything recorded so far, so a client subscribing mid-brew can draw the whole curve), plus the current values.
- `live_points`: only the new `points` since the last event, sent at most every 0.25 s, plus the current values. `replace_from` (0.7.0): normally `null`; a number (seconds since start) after [held-back data](#brew-detection) was put back in place: drop your points with `t >= replace_from`, then append `points`. Clients that ignore the field keep working. Apart from this, points once sent never change.
- `live_end`: `brew_id` and `brew` (summary) if saved, otherwise `reason` (`too_short`, `low_yield`, `no_samples`, `unloaded`) and `detail`, or `reason` `ended` without `detail` when the live brew ended without a result of its own (e.g. a parked brew taken over by another run).
- `live_idle`: sent once on subscribe when no brew is running.
- `live_ready`: `ready` (true/false, the state of the Prepare brew switch), `dose` (the dose the next brew would get, or null) and `target` / `target_source` (its auto-stop target, or null with the auto-stop off); `dose` and `target` are null while `ready` is false. Sent on subscribe right after `live_start` / `live_idle`, and again whenever the switch, the dose or the target changes; when a brew ends, `ready: false` comes just before `live_end`.

Points are `[seconds since start, weight g, flow g/s]`. Current values:

| Key | Meaning |
|---|---|
| `weight`, `flow`, `timer` | Latest values from the scale |
| `elapsed` | Seconds; stops at the auto-stop cut, else at the timer stop |
| `phase` | `brewing`, `tail`, `parked` (waiting for a reconnect) |
| `stop` | Seconds at the timer stop, or null |
| `cut` | Seconds at the auto-stop cut, or null |
| `target`, `target_source` | The brew's auto-stop target, or null with the auto-stop off |
| `throttle` | Live pump throttle / pump profile data (`profile`, the current `phase`, the power trace, `pump`: a pump power entity is set up, `controlled`: the pump is controlled), or null |
