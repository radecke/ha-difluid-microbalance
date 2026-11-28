/*
 * DiFluid brew card: flow-rate profile of the brews recorded by the
 * difluid_scale integration. Plain custom element, no dependencies.
 * All colours come from Home Assistant theme variables.
 *
 * Live mode: subscribes to difluid_scale/subscribe_live. While a brew runs
 * the card switches to it (even from an older brew), draws flow and weight
 * as they arrive and shows time, flow and weight. Rendering is batched to
 * requestAnimationFrame; axes only grow and ease to their new range.
 *
 * Replay: a stored brew can be played back in real time through the same
 * live view (points released by their recorded time, 0.25 s batches).
 *
 * Ready: while the integration's "Prepare brew" switch is on (live_ready)
 * and no brew runs, the live view shows empty axes and zero values; the
 * brew then continues in it seamlessly.
 *
 * Flow curve (flow_smoothing > 0): recomputed from the weight instead of the
 * scale's flow value, which is a trailing ~3 s regression (lags 1-1.5 s).
 * The weight may only rise (vibration makes it fall back after upward
 * jumps; drops are ignored), then flow = least-squares slope over the last
 * flow_smoothing seconds. Both use only earlier points, so the live curve is
 * never revised. Plotted weight, hover and live stats use these values.
 *
 * Smoothed flow (stored brews only): a second, calm flow line. The whole
 * brew is known, so it is centred: single outlier frames (more than
 * TREND_SPIKE_G from the median of their neighbours) are replaced, the
 * weight is fitted non-decreasing (isotonic regression), then flow = slope
 * of a Gaussian-weighted local linear fit (sigma TREND_SIGMA s). Only points
 * from the first drop (FLOW_START_DELTA above the start weight) to the brew
 * end (the stored duration: auto-stop cut, else timer stop) count, and the
 * line spans exactly that range, so the kernel neither invents flow before
 * the drops nor gets pulled down by the drips after the cut.
 *
 * Delete (stored brews only): a bin button next to the navigation asks in
 * the card itself (no window.confirm, which the iOS app's web view may not
 * show) and then calls the delete_brew service; the card moves on to the
 * next older brew (else the newer one, else the empty state). Never in the
 * live, ready or replay view.
 *
 * Detail line (stored brews): bean and the shot metrics the integration
 * computes per brew (time to first drop, peak flow, mean flow and its
 * variation in the main phase); parts that are missing are left out.
 *
 * Target: under the yield (stored brew) or the weight (live, ready) the
 * auto-stop target of that brew in small text; nothing while the auto-stop
 * is off or for brews stored without one. The line is always reserved, so
 * the stats do not change height between the views.
 *
 * Expansion (expand_when_active): while the card is active (ready view, or
 * a real live brew incl. its tail; not a replay) it lifts itself out of its
 * grid slot into a position: fixed layer over the dashboard view (below the
 * app header, inset like the sections view) on an opaque theme backdrop,
 * with the chart filling the height. Its slot keeps the old size, so the
 * grid does not reflow. The surface opens with a clip-path reveal from the
 * old rect, then the content enters; collapsing reverses it and the saved
 * brew fades in. Web Animations, cancellable mid-way; instant with reduced
 * motion and when the card appears while active (after the live
 * subscription's snapshot); never in edit mode or the editor.
 *
 * Pump throttle (0.6.0): for a brew with a known pump relay start the time
 * stat shows the shot time (relay on -> end) and the first drop in the
 * detail line is in shot time too. A brew the throttle followed gets a band
 * under the chart with the pump power as a step line (0-100 %, dashed when
 * only observed: what it would have set), a marker at the target shot time
 * (in profile time: target - relay offset) and "grind finer" under the
 * time when the shot was predicted too fast. Live and stored alike.
 *
 * Pump profiles (0.7.0): the same band shows a profile shot's commanded
 * power (dashed when only observed); the legend names the profile. The
 * target time marker only for the Zielzeit profile (its records alone
 * carry a target time). A profile skipped because the brew was not
 * prepared ("Prepare brew" off at the relay start) is named under the time
 * ("<profile> skipped (not prepared): full power").
 *
 * 0.7.0b3: the pump line, its hover marker and the legend key in the pump
 * colour token (--difluid-pump-color, default yellow); the key dashed like
 * the line when only observed (record "controlled": the pump was not
 * controlled; older records: observe or not applied); the hover readout
 * adds the pump power at that time (from the drawn step line), only when
 * the pump was controlled. No band, key or hover value without a pump
 * power entity (record "pump"; older records: only applied ones). The target time marker keeps the accent colour. The same file
 * registers the tile feature "custom:difluid-profile-preview" (below).
 *
 * 0.7.0b4: the profile preview has no axis labels: chips over the graph
 * name what ends each phase (exits, duration; "target weight" at the end),
 * the phase names under it, fine ticks at the borders, a flow phase's
 * target flow in its hatched area. Standard shows its power setting as
 * − value + (fixed 100 %, greyed out, without a pump entity); every view
 * ends with a Brew Ratio row.
 *
 * 0.7.0b5: built-in profiles by id, their names (and the preview's phase
 * names, sent by the integration) in Home Assistant's language; older
 * records' German labels shown as the built-in's name. The preview's
 * target time and pump power inputs are labelled rows like the ratio
 * row, with more room around the blocks.
 *
 * 0.7.0b6: live points from a backlog (frames held back, then delivered at
 * once) are replaced at their scale time (``replace_from``); the pump
 * profile of a brew shows in its info line.
 *
 * 0.7.0b7: swipe between brews - a quick horizontal flick anywhere on the
 * card does what "older" (finger to the right) / "newer" do, with the same
 * locks; a slow drag on the chart stays the hover readout.
 *
 * 0.7.0b8: the end-of-list spring only when the navigation was open as the
 * finger went down (no spring when a brew started or ended meanwhile).
 *
 * 0.8.0b1: tile feature difluid-bean-select - the bean select of the same
 * scale as a dropdown in the pump profile tile (Home Assistant's own
 * select-options feature, pointed at the bean entity, with a coffee icon).
 */

const CARD_VERSION = "1.0.0b9";
const DOMAIN = "difluid_scale";

const STRINGS = {
  en: {
    title: "Espresso",
    dose: "Dose",
    yield: "Yield",
    ratio: "Ratio",
    time: "Time",
    flow: "Flow",
    trend: "Smoothed flow",
    weight: "Weight",
    corrected: "corrected",
    older: "Older brew",
    newer: "Newer brew",
    delete: "Delete this brew",
    delete_confirm: "Delete the brew of {when}?",
    delete_confirm_learned: "It is also removed from the auto-stop learning.",
    delete_cancel: "Cancel",
    delete_ok: "Delete",
    delete_error: "Could not delete the brew",
    empty: "No brews yet. Start the scale's timer to record one.",
    loading: "Loading…",
    error: "Could not load brews",
    device: "Scale",
    card_title: "Title",
    picker_name: "DiFluid brew profile",
    picker_desc: "Flow-rate curve, dose, yield and ratio of the last brews.",
    live: "Live",
    brewing: "Brewing",
    tail: "Catching the last drops",
    parked: "Connection lost, waiting for the scale",
    discarded: "Not saved",
    discard_too_short: "Not saved: too short for a brew",
    discard_low_yield: "Not saved: too little in the cup",
    discard_no_samples: "Not saved: no data from the scale",
    flow_rate: "Flow",
    replay: "Replay",
    replay_start: "Replay this brew",
    replay_stop: "Stop replay",
    chart_height: "Chart height",
    chart_height_helper: "Pixels (e.g. 320) or \"fill\" to fill the screen below the card's top. Empty: default.",
    expand_when_active: "Full screen while active",
    expand_when_active_helper: "While \"Prepare brew\" is on or a brew runs, the card expands over the dashboard view and collapses afterwards.",
    ready: "Ready – brew starts soon",
    flow_smoothing: "Flow smoothing",
    flow_smoothing_helper: "Seconds (0–10): flow curve computed from the weight over this window. 0: the scale's raw values. Empty: 3.",
    first_drop: "first drop",
    peak_flow: "peak flow",
    target: "target",
    detail_hint: "Bean · pump profile · time to first drop · peak flow · mean flow ± variation in the main phase",
    pump_profile: "Pump profile",
    pump: "Pump",
    preview_name: "DiFluid pump profile",
    bean_select_name: "DiFluid bean",
    preview_target_weight: "Target weight",
    preview_label_stop: "Target",
    preview_from_profile: "(from profile)",
    preview_manual: "Manual",
    preview_or: "or",
    target_from_profile: "profile",
    no_target: "no target",
    preview_label_time: "Target time",
    preview_label_power: "Pump power",
    preview_label_ratio: "Brew Ratio",
    preview_off: "off",
    preview_dec_time: "Decrease target shot time",
    preview_inc_time: "Increase target shot time",
    preview_dec_power: "Decrease pump power",
    preview_inc_power: "Increase pump power",
    preview_dec_ratio: "Decrease Brew Ratio",
    preview_inc_ratio: "Increase Brew Ratio",
    grind_finer: "grind finer",
    profile_skipped: "skipped (not prepared): full power",
    profile_skipped_no_tare: "skipped (no tare): full power",
    unreachable_floor: "pump minimum reached",
    unreachable_rate_limit: "corrections limited",
    unreachable_late_trigger: "triggered too late",
    unreachable_trigger_cap: "pump not learned – enable learning",
    recipe: "Recipe",
    recipe_select_name: "DiFluid recipe",
    grind_select_name: "DiFluid grind setting",
    recipe_modified: "modified",
    recipe_modified_hint: "The settings differ from this recipe",
    recipe_actions: "Recipe actions",
    recipe_save: "Save",
    recipe_save_new: "Save as new recipe…",
    recipe_discard: "Discard changes",
    recipe_rename: "Rename…",
    recipe_delete: "Delete…",
    recipe_save_new_title: "Save as new recipe",
    recipe_rename_title: "Rename recipe",
    recipe_delete_title: "Delete recipe",
    recipe_delete_text: "Delete the recipe “{name}”? The bean, the pump profile and the current settings stay as they are.",
    recipe_name: "Name",
    recipe_values_hint: "The card's current settings are taken over. The pump profile decides which values are added.",
    recipe_target_time_hint: "The target time is also set as the Target shot time setting and stays there, also without a recipe.",
    recipe_name_required: "Enter a name",
    recipe_cancel: "Cancel",
    recipe_ok_save: "Save",
    recipe_ok_rename: "Rename",
    recipe_ok_delete: "Delete",
    recipe_error: "Could not save the recipe",
    recipe_bean: "Bean",
    recipe_grind: "Grind setting",
    grind_dec: "Lower grind setting",
    grind_inc: "Higher grind setting",
    grind_out_of_range: "Outside the range {min}–{max}",
    grind_unset: "Not set",
    recipe_dose: "Dose",
    dose_dec: "Lower dose",
    dose_inc: "Higher dose",
    dose_clear: "Clear dose",
    grind_clear: "Clear grind setting",
    recipe_profile: "Pump profile",
    recipe_ratio: "Brew Ratio",
    recipe_none: "—",
    param_target_shot_time: "Target time",
    param_standard_pump_power: "Pump power",
    param_allonge_flow: "Flow target",
    recipe_chip_hint: "Recipe of this brew",
    recipe_chip_modified: "changed from the recipe",
  },
  de: {
    title: "Espresso",
    dose: "Dosis",
    yield: "Ausbeute",
    ratio: "Verhältnis",
    time: "Zeit",
    flow: "Fluss",
    trend: "Fluss geglättet",
    weight: "Gewicht",
    corrected: "korrigiert",
    older: "Älterer Bezug",
    newer: "Neuerer Bezug",
    delete: "Diesen Bezug löschen",
    delete_confirm: "Bezug vom {when} löschen?",
    delete_confirm_learned: "Er wird auch aus dem Lernstopp entfernt.",
    delete_cancel: "Abbrechen",
    delete_ok: "Löschen",
    delete_error: "Bezug konnte nicht gelöscht werden",
    empty: "Noch keine Bezüge. Starte den Timer der Waage, um einen aufzuzeichnen.",
    loading: "Lädt …",
    error: "Bezüge konnten nicht geladen werden",
    device: "Waage",
    card_title: "Titel",
    picker_name: "DiFluid Bezugsprofil",
    picker_desc: "Flusskurve, Dosis, Ausbeute und Verhältnis der letzten Bezüge.",
    live: "Live",
    brewing: "Bezug läuft",
    tail: "Letzte Tropfen",
    parked: "Verbindung unterbrochen, warte auf die Waage",
    discarded: "Nicht gespeichert",
    discard_too_short: "Nicht gespeichert: zu kurz für einen Bezug",
    discard_low_yield: "Nicht gespeichert: zu wenig in der Tasse",
    discard_no_samples: "Nicht gespeichert: keine Daten von der Waage",
    flow_rate: "Fluss",
    replay: "Wiedergabe",
    replay_start: "Bezug abspielen",
    replay_stop: "Wiedergabe beenden",
    chart_height: "Diagrammhöhe",
    chart_height_helper: "Pixel (z. B. 320) oder \"fill\", um den Bildschirm unterhalb des Kartenanfangs zu füllen. Leer: Standard.",
    expand_when_active: "Vollbild während aktiv",
    expand_when_active_helper: "Solange \"Bezug vorbereiten\" an ist oder ein Bezug läuft, legt sich die Karte über die Dashboard-Ansicht und kehrt danach zurück.",
    ready: "Bereit – Bezug startet gleich",
    flow_smoothing: "Flussglättung",
    flow_smoothing_helper: "Sekunden (0–10): Flusskurve aus dem Gewicht über dieses Fenster berechnet. 0: Rohwerte der Waage. Leer: 3.",
    first_drop: "erster Tropfen",
    peak_flow: "Spitzenfluss",
    target: "Ziel",
    detail_hint: "Bohne · Brühprofil · Zeit bis zum ersten Tropfen · Spitzenfluss · mittlerer Fluss ± Schwankung in der Hauptphase",
    pump_profile: "Brühprofil",
    pump: "Pumpe",
    preview_name: "DiFluid Brühprofil",
    bean_select_name: "DiFluid Bohne",
    preview_target_weight: "Zielgewicht",
    preview_label_stop: "Ziel",
    preview_from_profile: "(aus Profil)",
    preview_manual: "Manuell",
    preview_or: "oder",
    target_from_profile: "Profil",
    no_target: "kein Ziel",
    preview_label_time: "Zielzeit",
    preview_label_power: "Pumpenleistung",
    preview_label_ratio: "Brew Ratio",
    preview_off: "aus",
    preview_dec_time: "Zielzeit verringern",
    preview_inc_time: "Zielzeit erhöhen",
    preview_dec_power: "Pumpenleistung verringern",
    preview_inc_power: "Pumpenleistung erhöhen",
    preview_dec_ratio: "Brew Ratio verringern",
    preview_inc_ratio: "Brew Ratio erhöhen",
    grind_finer: "feiner mahlen",
    profile_skipped: "übersprungen (nicht vorbereitet): volle Leistung",
    profile_skipped_no_tare: "übersprungen (nicht tariert): volle Leistung",
    unreachable_floor: "Fördergrenze erreicht",
    unreachable_rate_limit: "Korrekturen begrenzt",
    unreachable_late_trigger: "zu spät ausgelöst",
    unreachable_trigger_cap: "Pumpe nicht gelernt – Lernen einschalten",
    recipe: "Rezept",
    recipe_select_name: "DiFluid Rezept",
    grind_select_name: "DiFluid Mahlgrad",
    recipe_modified: "geändert",
    recipe_modified_hint: "Die Einstellungen weichen von diesem Rezept ab",
    recipe_actions: "Rezept-Aktionen",
    recipe_save: "Speichern",
    recipe_save_new: "Als neues Rezept …",
    recipe_discard: "Änderungen verwerfen",
    recipe_rename: "Umbenennen …",
    recipe_delete: "Löschen …",
    recipe_save_new_title: "Als neues Rezept speichern",
    recipe_rename_title: "Rezept umbenennen",
    recipe_delete_title: "Rezept löschen",
    recipe_delete_text: "Das Rezept „{name}“ löschen? Bohne, Brühprofil und die aktuellen Einstellungen bleiben, wie sie sind.",
    recipe_name: "Name",
    recipe_values_hint: "Übernommen wird der aktuelle Stand der Karte. Welche Werte dazukommen, legt das Brühprofil fest.",
    recipe_target_time_hint: "Die Zielzeit wird auch als Einstellung Zielzeit gesetzt und bleibt, auch ohne Rezept.",
    recipe_name_required: "Namen eingeben",
    recipe_cancel: "Abbrechen",
    recipe_ok_save: "Speichern",
    recipe_ok_rename: "Umbenennen",
    recipe_ok_delete: "Löschen",
    recipe_error: "Das Rezept konnte nicht gespeichert werden",
    recipe_bean: "Bohne",
    recipe_grind: "Mahlgrad",
    grind_dec: "Mahlgrad verringern",
    grind_inc: "Mahlgrad erhöhen",
    grind_out_of_range: "Außerhalb des Bereichs {min}–{max}",
    grind_unset: "Nicht gesetzt",
    recipe_dose: "Dosis",
    dose_dec: "Dosis verringern",
    dose_inc: "Dosis erhöhen",
    dose_clear: "Dosis leeren",
    grind_clear: "Mahlgrad leeren",
    recipe_profile: "Brühprofil",
    recipe_ratio: "Brew Ratio",
    recipe_none: "—",
    param_target_shot_time: "Zielzeit",
    param_standard_pump_power: "Pumpenleistung",
    param_allonge_flow: "Sollfluss",
    recipe_chip_hint: "Rezept dieses Bezugs",
    recipe_chip_modified: "vom Rezept abgewichen",
  },
};

const ICON_LEFT = "M15.41,16.58L10.83,12L15.41,7.41L14,6L8,12L14,18L15.41,16.58Z";
// mdi:file-document-outline (a recipe)
const ICON_RECIPE = "M6,2A2,2 0 0,0 4,4V20A2,2 0 0,0 6,22H18A2,2 0 0,0 20,20V8L14,2H6M6,4H13V9H18V20H6V4M8,12V14H16V12H8M8,16V18H13V16H8Z";
const ICON_RIGHT = "M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z";
const ICON_PLAY = "M8,5.14V19.14L19,12.14L8,5.14Z";
const ICON_STOP = "M18,18H6V6H18V18Z";
const ICON_DELETE = "M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19M8,9H16V19H8V9M15.5,4L14.5,3H9.5L8.5,4H5V6H19V4H15.5Z"; // mdi:delete-outline
const REPLAY_BATCH_MS = 250; // like the integration's live push
const SVG_NS = "http://www.w3.org/2000/svg";
const CHART_HEIGHT = 200; // default; also the minimum in fill mode
const CHART_HEIGHT_MIN = 100; // bounds for a fixed chart_height (px)
const CHART_HEIGHT_MAX = 2000;
const FILL_MARGIN = 8; // px kept free below the card in fill mode
// Expansion (expand_when_active): fixed layer over the dashboard view.
const EXPAND_Z = 3; // HA's app header is z-index 4, the sections lie below
const EXPAND_INSET = 16; // px around the card when the view padding is unknown
const EXPAND_INSET_MAX = 64; // a measured inset above this is not the padding
const EXPAND_MS = 380; // surface reveal
const EXPAND_EASE = "cubic-bezier(0.2, 0, 0, 1)";
const BACKDROP_MS = 200;
const ENTER_MS = 150; // content after the surface; stats staggered
const ENTER_STAGGER = 50;
const CHART_ENTER_DELAY = 40;
const CHART_ENTER_MS = 260;
const LEAVE_MS = 120; // content out before collapsing
const COLLAPSE_MS = 300;
const COLLAPSE_EASE = "cubic-bezier(0.4, 0, 0.2, 1)";
const RETURN_MS = 150; // saved brew fading in after the collapse
// Ancestors that mean "dashboard edit mode / card editor": never expand.
const EDITOR_TAGS = new Set([
  "hui-card-preview",
  "hui-card-picker",
  "hui-dialog-edit-card",
  "hui-card-edit-mode",
  "hui-card-options",
  "hui-dialog-edit-section",
  "hui-section-edit-mode",
]);
const PAD = { left: 36, right: 40, top: 10, bottom: 24 };
const BAND_H = 26; // pump power band under the plot (gap + band)
// Pump power line, its hover marker and legend key: a theme token, yellow
// by default.
const PUMP_COLOR = "var(--difluid-pump-color, var(--yellow-color, #fdd835))";
const BAND_GAP = 6;
// Live axes start at an espresso-sized range and only grow.
const LIVE_MIN = { t: 30, f: 3, w: 40 };
const LIVE_T_STEP = 10; // seconds the time axis extends by
const NOTE_MS = 6000;
// Backoff (ms) for retrying a failed subscribe/load; the last value repeats.
const RETRY_MS = [2000, 5000, 10000, 30000];
// Live line reveal: drawn up to a time that advances continuously (real
// time, faster when behind) instead of jumping with every 0.25 s batch.
const REVEAL_LAG = 0.3; // s behind the newest point before catching up
const REVEAL_MAX_LAG = 1.5; // never further behind than this
// Flow from weight (see the header). Window in seconds; 0 = raw scale values.
const FLOW_SMOOTHING_DEFAULT = 3;
const FLOW_SMOOTHING_MAX = 10;
// Flow starts at the first point this far above the initial weight (g);
// before it flow is 0, so the centred window shows no flow before the drops.
const FLOW_START_DELTA = 1.0;
const FLOW_MIN_POINTS = 3; // fewer points in the window: flow 0
// Smoothed flow line of stored brews (see the header).
const TREND_SIGMA = 2.5; // s, Gaussian kernel of the local slope
const TREND_SPIKE_K = 2; // neighbours on each side for the outlier median
const TREND_SPIKE_G = 1.0; // g away from that median: outlier frame
// Swipe between brews (0.7.0b7): a quick, mostly horizontal flick with a
// finger or pen anywhere on the card (never with a mouse: there dragging
// reads values or selects text). A slow drag or a hold on the chart stays
// the hover readout.
// SWIPE_MIN_PX: well above finger jitter on a tap (~10 px) and about a
// sixth of a phone-width card, so a readout drag ending in a twitch is no
// swipe.
// SWIPE_MIN_SPEED (px/ms) over the last SWIPE_SPEED_MS before lifting the
// finger: a flick is fast as it leaves the glass (0.8-3 px/ms), even after
// resting first (70 px in 80 ms = 0.88); a quick readout drag moves evenly
// at up to ~0.65 px/ms (200 px in 300 ms) and must not switch. 80 ms is a
// few pointer samples (60-120 Hz) and no more than a flick itself lasts.
// SWIPE_MAX_MS: a hold longer than this is a readout, whatever follows.
// SWIPE_RATIO: |dx| > 2 |dy| (within ~27 degrees of horizontal), so a
// scroll (vertical, handed to the browser by touch-action) never counts.
const SWIPE_MIN_PX = 60;
const SWIPE_MIN_SPEED = 0.8;
const SWIPE_SPEED_MS = 80;
const SWIPE_MAX_MS = 800;
const SWIPE_RATIO = 2;
// Clicks right after a swipe (its pointerup lands on a button) are dropped:
// a swipe never presses "delete" or "replay".
const SWIPE_CLICK_GUARD_MS = 400;
const SWIPE_SLIDE_PX = 24; // the new brew slides in from this far
const SWIPE_ANIM_MS = 180;
const SWIPE_BOUNCE_PX = 10; // end of the list: a small spring, no change

const reducedMotion = () =>
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

function lang(hass) {
  const l = (hass && (hass.locale?.language || hass.language)) || "en";
  return l.toLowerCase().startsWith("de") ? "de" : "en";
}

// Axis with a "nice" step; the maximum is the first step at or above value.
function axis(value, minimum, count) {
  const v = Math.max(value, minimum);
  const raw = v / count;
  const exp = Math.pow(10, Math.floor(Math.log10(raw)));
  let step = 10 * exp;
  for (const m of [1, 2, 2.5, 5]) {
    if (m * exp >= raw) {
      step = m * exp;
      break;
    }
  }
  const max = Math.ceil(v / step - 1e-9) * step;
  const ticks = [];
  for (let i = 0; i * step <= max + 1e-9; i++) ticks.push(Math.round(i * step * 100) / 100);
  return { max, step, ticks };
}

// Smooth path through the points without overshoot (monotone cubic,
// Fritsch-Carlson tangents, as d3.curveMonotoneX): peaks stay where the
// data has them, flow never dips below zero between samples.
function monotonePath(xy) {
  const n = xy.length;
  const f = (v) => v.toFixed(1);
  if (n < 3) return xy.map((p, i) => `${i ? "L" : "M"}${f(p[0])},${f(p[1])}`).join("");
  const dx = [];
  const m = [];
  for (let i = 0; i < n - 1; i++) {
    dx.push(xy[i + 1][0] - xy[i][0]);
    m.push(dx[i] > 0 ? (xy[i + 1][1] - xy[i][1]) / dx[i] : 0);
  }
  const tan = new Array(n);
  tan[0] = m[0];
  tan[n - 1] = m[n - 2];
  for (let i = 1; i < n - 1; i++) {
    if (m[i - 1] * m[i] <= 0 || dx[i - 1] <= 0 || dx[i] <= 0) tan[i] = 0;
    else
      tan[i] =
        (3 * (dx[i - 1] + dx[i])) /
        ((2 * dx[i] + dx[i - 1]) / m[i - 1] + (dx[i] + 2 * dx[i - 1]) / m[i]);
  }
  let d = `M${f(xy[0][0])},${f(xy[0][1])}`;
  for (let i = 0; i < n - 1; i++) {
    const [x0, y0] = xy[i];
    const [x1, y1] = xy[i + 1];
    if (dx[i] <= 0) {
      d += `L${f(x1)},${f(y1)}`;
      continue;
    }
    const h = dx[i] / 3;
    d += `C${f(x0 + h)},${f(y0 + tan[i] * h)},${f(x1 - h)},${f(y1 - tan[i + 1] * h)},${f(x1)},${f(y1)}`;
  }
  return d;
}

// Weight that only rises: a drop (machine vibration, the load cell springing
// back after a jump) is ignored, the last maximum is held. Causal, so a
// point once drawn never changes when later points arrive.
function monotone(values) {
  const out = [];
  let max = -Infinity;
  for (const v of values) {
    if (v > max) max = v;
    out.push(max);
  }
  return out;
}

// Flow at each point: least-squares slope of the weight over the points in
// [t - window, t] (only earlier points: the live curve is never revised). >= FLOW_MIN_POINTS points or 0;
// never negative; 0 before the flow starts (FLOW_START_DELTA).
function smoothedFlow(times, weights, window) {
  const n = times.length;
  const out = new Array(n).fill(0);
  if (!n) return out;
  let first = n;
  for (let i = 0; i < n; i++) {
    if (weights[i] > weights[0] + FLOW_START_DELTA) {
      first = i;
      break;
    }
  }
  let lo = 0;
  for (let i = 0; i < n; i++) {
    const t = times[i];
    while (lo < i && times[lo] < t - window - 1e-9) lo++;
    const hi = i;
    const count = hi - lo + 1;
    if (i < first || count < FLOW_MIN_POINTS) continue;
    let st = 0;
    let sw = 0;
    for (let j = lo; j <= hi; j++) {
      st += times[j];
      sw += weights[j];
    }
    const mt = st / count;
    const mw = sw / count;
    let num = 0;
    let den = 0;
    for (let j = lo; j <= hi; j++) {
      const d = times[j] - mt;
      num += d * (weights[j] - mw);
      den += d * d;
    }
    out[i] = den > 0 ? Math.max(0, num / den) : 0;
  }
  return out;
}

// Replace single outlier frames by the median of their neighbourhood. The
// window is symmetric (shrunk at the edges), so a steady rise is left alone.
function despike(values, k = TREND_SPIKE_K, limit = TREND_SPIKE_G) {
  const n = values.length;
  return values.map((v, i) => {
    const kk = Math.min(k, i, n - 1 - i);
    if (kk < 1) return v;
    const win = values.slice(i - kk, i + kk + 1).sort((a, b) => a - b);
    const m = win.length % 2 ? win[(win.length - 1) / 2] : (win[win.length / 2 - 1] + win[win.length / 2]) / 2;
    return Math.abs(v - m) > limit ? m : v;
  });
}

// Least-squares non-decreasing fit (pool adjacent violators).
function isotonic(values) {
  const blocks = []; // [mean, count]
  for (const v of values) {
    blocks.push([v, 1]);
    while (blocks.length > 1 && blocks[blocks.length - 2][0] > blocks[blocks.length - 1][0]) {
      const [m2, n2] = blocks.pop();
      const b = blocks[blocks.length - 1];
      b[0] = (b[0] * b[1] + m2 * n2) / (b[1] + n2);
      b[1] += n2;
    }
  }
  const out = [];
  for (const [m, n] of blocks) for (let i = 0; i < n; i++) out.push(m);
  return out;
}

// Smoothed flow of a stored brew: [[t, flow], ...] from the first drop to
// `end` (the stored duration; all points without one). Centred Gaussian
// local linear slope of the despiked, isotonic weight; never negative.
function trendFlow(points, end, sigma = TREND_SIGMA) {
  const upTo = end ? points.filter((p) => p[0] <= end + 1e-9) : points;
  if (upTo.length < FLOW_MIN_POINTS) return [];
  const all = isotonic(despike(upTo.map((p) => p[1])));
  const first = all.findIndex((w) => w > all[0] + FLOW_START_DELTA);
  if (first < 0 || upTo.length - first < FLOW_MIN_POINTS) return [];
  const times = upTo.slice(first).map((p) => p[0]);
  const weights = all.slice(first);
  const reach = 3 * sigma;
  return times.map((t0) => {
    let sk = 0;
    let sd = 0;
    let swt = 0;
    for (let j = 0; j < times.length; j++) {
      const d = times[j] - t0;
      if (Math.abs(d) > reach) continue;
      const k = Math.exp(-0.5 * (d / sigma) ** 2);
      sk += k;
      sd += k * d;
      swt += k * weights[j];
    }
    const md = sd / sk;
    const mw = swt / sk;
    let num = 0;
    let den = 0;
    for (let j = 0; j < times.length; j++) {
      const d = times[j] - t0;
      if (Math.abs(d) > reach) continue;
      const k = Math.exp(-0.5 * (d / sigma) ** 2);
      num += k * (d - md) * (weights[j] - mw);
      den += k * (d - md) ** 2;
    }
    return [t0, den > 0 ? Math.max(0, num / den) : 0];
  });
}

// Smoothed point at time t (same timestamps as the raw points); none after
// the line's end.
function trendAt(trend, t) {
  if (!trend || !trend.length || t > trend[trend.length - 1][0] + 1e-9) return null;
  let best = trend[0];
  for (const p of trend) if (Math.abs(p[0] - t) < Math.abs(best[0] - t)) best = p;
  return best;
}

// Points as drawn: [t, monotone weight, flow from weight]; the raw points
// unchanged for smoothing 0.
function displayProfile(points, smoothing) {
  if (!smoothing || !points.length) return points;
  const times = points.map((p) => p[0]);
  const weights = monotone(points.map((p) => p[1]));
  const flow = smoothedFlow(times, weights, smoothing);
  return points.map((p, i) => [p[0], weights[i], flow[i]]);
}

// flow_smoothing option: absent -> default, else seconds 0..max.
function parseFlowSmoothing(value) {
  if (value === undefined || value === null || value === "") return FLOW_SMOOTHING_DEFAULT;
  const v = typeof value === "string" && /^\s*\d+(\.\d+)?\s*$/.test(value) ? Number(value) : value;
  if (typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= FLOW_SMOOTHING_MAX) return v;
  throw new Error(
    `flow_smoothing must be a number of seconds from 0 to ${FLOW_SMOOTHING_MAX} (0 = the scale's raw flow), got ${JSON.stringify(value)}`
  );
}

function svgEl(name, attrs) {
  const el = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, String(v));
  return el;
}

// clip-path inset() with [top, right, bottom, left] in px.
function insetCss(v, radius) {
  return `inset(${v.map((n) => `${Math.round(n * 10) / 10}px`).join(" ")} round ${radius}px)`;
}

// Computed clip-path "inset(a b c d round r)" -> [top, right, bottom, left];
// null for anything else (none, unparsable).
function parseInset(value) {
  const m = /^\s*inset\(([^)]*)\)/.exec(value || "");
  if (!m) return null;
  const nums = m[1].split(/\s+round\s+/)[0].trim().split(/\s+/).map(parseFloat);
  if (!nums.length || nums.some((n) => !Number.isFinite(n))) return null;
  const [t, r = t, b = t, l = r] = nums;
  return [t, r, b, l];
}

// Inset that clips the rect `outer` down to the rect `inner` (both
// viewport rects); parts of `inner` outside `outer` are clamped.
function insetBetween(inner, outer) {
  return [
    Math.max(0, inner.top - outer.top),
    Math.max(0, outer.right - inner.right),
    Math.max(0, outer.bottom - inner.bottom),
    Math.max(0, inner.left - outer.left),
  ];
}

// Composed parent: through shadow roots to their host.
function composedParent(node) {
  if (!node) return null;
  if (node.assignedSlot) return node.assignedSlot;
  return node.parentNode || node.host || null;
}

// chart_height option: absent -> null (default), "fill", or pixels.
// Throws a readable error for anything else (shown by setConfig).
function parseChartHeight(value) {
  if (value === undefined || value === null || value === "") return null;
  if (typeof value === "string") {
    const v = value.trim().toLowerCase();
    if (v === "fill") return "fill";
    const m = /^(\d+)(px)?$/.exec(v);
    if (m) value = Number(m[1]);
  }
  if (
    typeof value === "number" &&
    Number.isInteger(value) &&
    value >= CHART_HEIGHT_MIN &&
    value <= CHART_HEIGHT_MAX
  ) {
    return value;
  }
  throw new Error(
    `chart_height must be a whole number of pixels from ${CHART_HEIGHT_MIN} to ${CHART_HEIGHT_MAX} or "fill", got ${JSON.stringify(value)}`
  );
}

// Which scale the card shows (websocket target fields), not a brew target.
// Pump throttle view of a brew: power trace [[t, %]] in profile time, the
// target shot time in profile time, observe mode, grind-finer hint.
// ``throttle``: the brew's (or live) throttle record; ``offset``: relay on ->
// profile t = 0 (s). Null when there is nothing to draw.
// ``pump``: the power is real (set or read through a configured pump power
// entity). Without one the trace is an assumption and is not shown: no band,
// no legend key, no hover value; the target time marker stays.
function throttleView(throttle, offset) {
  if (!throttle || !throttle.mode || throttle.mode === "off") return null;
  const pump = hasPump(throttle);
  const power = pump && Array.isArray(throttle.power) ? throttle.power : [];
  const target =
    throttle.target_time != null && offset != null ? throttle.target_time - offset : null;
  if (!pump && target == null) return null;
  if (power.length < 1 && target == null) return null;
  return {
    pump,
    power,
    targetT: target,
    observe: observedOnly(throttle),
    grindFiner: !!throttle.grind_finer,
    profile: typeof throttle.profile === "string" && throttle.profile ? throttle.profile : null,
  };
}

// Whether the power was only observed (dashed line, no hover value): the
// engine did not control the pump (mode observe, or no usable pump entity).
// Since 0.7.0b3 the record and the live info say so ("controlled"), the
// same for a brew live and stored. Older records: mode observe or not
// applied (a controlled shot that never had to write the pump counts as
// observed there).
function observedOnly(throttle) {
  if (typeof throttle.controlled === "boolean") return !throttle.controlled;
  return throttle.mode === "observe" || throttle.applied === false;
}

// Whether a throttle record had a pump power entity. Since 0.7.0b3 the
// record says so ("pump"). Older records: only a brew whose power was really
// written ("applied") proves a pump; an observed one may have had none (its
// trace then is a 100 % assumption), so it shows no band.
function hasPump(throttle) {
  if (typeof throttle.pump === "boolean") return throttle.pump;
  return throttle.applied === true;
}

// Built-in pump profiles (0.7.0b5): ids, their names (the same as the
// integration's select state translations; a test keeps them equal) and
// the German labels they had up to 0.7.0b4 (older records carry those).
const BUILTIN_PROFILES = {
  standard: { en: "Standard", de: "Standard" },
  soft_preinfusion: { en: "Soft preinfusion", de: "Sanfte Vorbrühung" },
  blooming: { en: "Blooming", de: "Blooming" },
  allonge: { en: "Allongé", de: "Allongé" },
  lever: { en: "Lever approximation", de: "Hebel-Annäherung" },
  target_time: { en: "Target time", de: "Zielzeit" },
};
const LEGACY_PROFILES = {
  "sanfte vorbrühung": "soft_preinfusion",
  "allongé": "allonge",
  "hebel-annäherung": "lever",
  zielzeit: "target_time",
};

// A profile's name for people: built-ins (by id or old label) in the
// language, imported ones as they are.
function profileName(label, language) {
  const key = String(label).trim().toLowerCase();
  const id = BUILTIN_PROFILES[key] ? key : LEGACY_PROFILES[key];
  return id ? BUILTIN_PROFILES[id][language === "de" ? "de" : "en"] : label;
}

// Text for innerHTML (profile labels are user data).
function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

// Step line points for a power trace up to tEnd: each value holds until the
// next change.
function powerSteps(power, tEnd) {
  const out = [];
  for (let i = 0; i < power.length; i++) {
    const [t, d] = power[i];
    if (out.length) out.push([t, out[out.length - 1][1]]);
    out.push([t, d]);
  }
  if (out.length && tEnd != null && tEnd > out[out.length - 1][0]) {
    out.push([tEnd, out[out.length - 1][1]]);
  }
  return out;
}

// Value of a drawn step line (powerSteps points) at t: the step that holds
// there (at a change the new value), null outside the drawn line.
function stepAt(pts, t) {
  if (!pts.length || t == null) return null;
  if (t < Math.max(0, pts[0][0]) - 1e-6 || t > pts[pts.length - 1][0] + 1e-6) return null;
  let v = pts[0][1];
  for (const p of pts) {
    if (p[0] <= t + 1e-6) v = p[1];
    else break;
  }
  return v;
}

function scaleOf(config) {
  const t = {};
  if (config.device_id) t.device_id = config.device_id;
  if (config.entry_id) t.entry_id = config.entry_id;
  return t;
}

class DifluidBrewCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._brews = null; // summaries, newest first
    this._index = 0;
    this._cache = new Map(); // brew id -> full brew
    this._error = null;
    this._confirm = null; // brew asked to delete: { id, start, busy, error }
    this._pendingDelete = null; // { id, keep }: delete call running
    this._unsub = null;
    this._loadToken = 0;
    this._hover = null;
    this._width = 0;
    this._built = false;
    this._live = null; // active brew from subscribe_live
    this._liveAxes = null;
    this._liveUnsub = null;
    this._liveIdles = 0; // live_idle messages since our own subscribe
    this._ready = false; // "Prepare brew" switch (live_ready)
    this._readyDose = null; // dose of the next brew (live_ready)
    this._readyTarget = null; // its auto-stop target in g (live_ready)
    this._readyTargetSource = null; // "none": a stop switch but no target
    this._smoothing = FLOW_SMOOTHING_DEFAULT;
    this._displayCache = new WeakMap(); // points array -> displayed points
    this._trendCache = new WeakMap(); // stored brew -> smoothed flow line
    this._readyConn = null;
    this._onReady = () => {
      // Reconnected: make what failed meanwhile, then reload.
      this._cancelRetry();
      this._retryCount = 0;
      this._subscribe();
      this._resync();
    };
    this._retryTimer = null;
    this._retryCount = 0;
    this._brewFailed = false; // fetching the shown brew failed (_step): retried
    this._resyncing = null; // { keepId } of the reconnect reload in flight
    this._conn = null; // connection the last hass object carried
    this._note = null;
    this._noteTimer = null;
    this._clock = null;
    this._raf = 0;
    this._pending = { stats: false, chart: false };
    this._heightMode = null; // null (default) | "fill" | pixels
    this._chartH = CHART_HEIGHT; // current chart height in px
    this._fitRaf = 0;
    this._onViewport = () => this._scheduleFit();
    // Expansion state: idle | expanding | expanded | collapsing.
    this._xPhase = "idle";
    this._expanded = false; // card in the fixed layer (incl. both animations)
    this._expandRect = null; // card rect while expanded (viewport px)
    this._anims = { surface: null, backdrop: null, content: [] };
    this._enterPending = false; // content enters after the next render
    this._relayout = false; // chart width/height to re-measure after render
    this._renderHeld = false; // collapse running: keep the live view
    this._renderDeferred = false;
    this._instant = true; // initial state snapshot: expand without animation
    this._liveKnown = false; // live_start or live_ready arrived since (re)subscribing
    this._enterFrom = null; // content opacities when an expand interrupts a collapse
    this._hostHeight = null; // host's inline height before the placeholder
    this._editMode = false;
    this._preview = false;
    this._onExpandResize = () => {
      if (!this._expanded) return;
      // A running animation ends at its end state first (its rects are
      // stale), then the layer is laid out anew.
      if (this._xPhase === "collapsing") {
        this._finishCollapse(true);
        return;
      }
      if (this._xPhase === "expanding") {
        this._stopExpandAnims();
        this._xPhase = "expanded";
      }
      this._layoutExpanded();
      this._fit();
    };
    // Swipes and wheel on the fixed layer must not scroll the dashboard
    // underneath (the slot would move away from the collapse target).
    this._blockScroll = (ev) => {
      if (ev.cancelable) ev.preventDefault();
    };
  }

  // Set by Home Assistant on cards in edit mode / the editor preview.
  set editMode(v) {
    if (!!v === this._editMode) return;
    this._editMode = !!v;
    if (this._built) this._render();
  }

  get editMode() {
    return this._editMode;
  }

  set preview(v) {
    if (!!v === this._preview) return;
    this._preview = !!v;
    if (this._built) this._render();
  }

  get preview() {
    return this._preview;
  }

  static getStubConfig() {
    return {};
  }

  static getConfigElement() {
    return document.createElement("difluid-brew-card-editor");
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    const heightMode = parseChartHeight(config.chart_height);
    this._smoothing = parseFlowSmoothing(config.flow_smoothing);
    const changed =
      JSON.stringify(scaleOf(config)) !== JSON.stringify(scaleOf(this._config));
    this._config = { ...config };
    // A confirmation or a delete in flight belongs to the old config.
    this._confirm = null;
    this._pendingDelete = null;
    this._setHeightMode(heightMode);
    if (changed) {
      this._brews = null;
      this._cache.clear();
      this._index = 0;
      this._error = null;
      this._brewFailed = false;
      this._ready = false;
      this._readyDose = null;
      this._setLive(null);
      this._instant = true;
      this._liveKnown = false;
      if (this._hass && this.isConnected) {
        this._unsubscribe();
        this._subscribe();
        this._load();
      }
    }
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    const newConn = !first && hass && hass.connection !== this._conn;
    this._conn = hass ? hass.connection : null;
    if (first && this.isConnected) {
      this._subscribe();
      this._load();
    } else if (newConn && this.isConnected) {
      // New websocket connection object: retry at once what failed.
      this._retryNow();
    }
    // Edit mode is not always announced to the card: re-check it.
    if (this._built && this._config.expand_when_active === true) {
      const on = this._xPhase === "expanding" || this._xPhase === "expanded";
      if (this._wantExpanded() !== on) this._render();
    }
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    // Units of ~50 px. Fill: about the visible viewport.
    if (this._heightMode === "fill") {
      const vh = typeof window !== "undefined" && window.innerHeight ? window.innerHeight : 800;
      return Math.max(5, Math.ceil(vh / 50));
    }
    if (typeof this._heightMode === "number") {
      return Math.max(3, 5 + Math.ceil((this._heightMode - CHART_HEIGHT) / 50));
    }
    return 5;
  }

  getGridOptions() {
    // The card's height depends on its content (empty state, stored brew,
    // live view, custom chart height); a fixed row count let a stored brew
    // overflow into the sections below. Let the row follow the card.
    return { columns: 12, min_columns: 6, rows: "auto", min_rows: 4 };
  }

  // ------------------------------------------------------- chart height

  _setHeightMode(mode) {
    const wasFill = this._heightMode === "fill";
    this._heightMode = mode;
    if (mode !== "fill") this._unwatchViewport();
    if (this._expanded) {
      // Expanded: the chart fills the layer whatever the configured mode;
      // the mode applies again after the collapse.
      if (mode === "fill" && this.isConnected) this._watchViewport();
      this._scheduleFit();
      return;
    }
    // Fill keeps its fitted height across setConfig calls (no flicker).
    if (!(mode === "fill" && wasFill)) {
      this._applyChartHeight(typeof mode === "number" ? mode : CHART_HEIGHT);
    }
    if (mode === "fill" && this.isConnected) {
      this._watchViewport();
      this._scheduleFit();
    }
  }

  _applyChartHeight(h) {
    const changed = h !== this._chartH;
    this._chartH = h;
    if (this._chartBox) this._chartBox.style.height = `${h}px`;
    if (this._card) this._card.classList.toggle("fill", this._fills());
    return changed;
  }

  // Chart fills the height: chart_height: fill, or expanded.
  _fills() {
    return this._heightMode === "fill" || this._expanded;
  }

  // Configured chart height again (after a collapse).
  _restoreHeight() {
    if (this._heightMode === "fill") {
      if (this._card) this._card.classList.add("fill");
      if (this.isConnected) this._watchViewport();
      this._fit();
    } else {
      this._applyChartHeight(typeof this._heightMode === "number" ? this._heightMode : CHART_HEIGHT);
    }
  }

  // Fill mode: grow the chart so the card ends at the bottom of the visible
  // viewport. Only what lies above the chart (card offset, head, stats,
  // legend) and the card's bottom padding count, so the chart's own height
  // never feeds back into the result.
  _fit() {
    this._fitRaf = 0;
    if (!this._fills() || !this._chartBox || !this.isConnected) return;
    const box = this._chartBox.getBoundingClientRect();
    if (this._expanded) {
      // The card has a fixed height: the chart takes what is left of it.
      const card = this._card.getBoundingClientRect();
      const pad = parseFloat(getComputedStyle(this._card).paddingBottom) || 0;
      const fit = Math.max(CHART_HEIGHT_MIN, Math.floor(card.bottom - box.top - pad));
      if (this._applyChartHeight(fit)) this._renderChart();
      return;
    }
    if (!box.width && !box.height) return; // hidden (e.g. conditional section)
    // Document coordinates: window scrolling does not change the result.
    const top = box.top + (window.scrollY || 0);
    // Layout viewport: pinch zoom must not shrink the chart.
    const vh = window.innerHeight;
    const padBottom = parseFloat(getComputedStyle(this._card).paddingBottom) || 0;
    const h = Math.max(CHART_HEIGHT, Math.floor(vh - top - padBottom - FILL_MARGIN));
    if (this._applyChartHeight(h)) this._renderChart();
  }

  _scheduleFit() {
    if (!this._fills() || this._fitRaf) return;
    this._fitRaf = requestAnimationFrame(() => this._fit());
  }

  _watchViewport() {
    if (this._fillObs) return;
    window.addEventListener("resize", this._onViewport);
    window.addEventListener("orientationchange", this._onViewport);
    // The card's own size (head/stats change, section shown) and the page
    // layout above it (moves the card) both trigger a refit.
    this._fillObs = new ResizeObserver(() => this._scheduleFit());
    this._fillObs.observe(this);
    this._fillObs.observe(document.documentElement);
  }

  _unwatchViewport() {
    if (this._fitRaf) cancelAnimationFrame(this._fitRaf);
    this._fitRaf = 0;
    if (!this._fillObs) return;
    window.removeEventListener("resize", this._onViewport);
    window.removeEventListener("orientationchange", this._onViewport);
    this._fillObs.disconnect();
    this._fillObs = null;
  }

  connectedCallback() {
    this._build();
    if (this._hass) {
      this._subscribe();
      this._load();
    }
    this._resize = new ResizeObserver((entries) => {
      const w = Math.round(entries[0].contentRect.width);
      if (w && w !== this._width) {
        this._width = w;
        this._renderChart();
      }
    });
    this._resize.observe(this._chartBox);
    if (this._heightMode === "fill") {
      this._watchViewport();
      this._scheduleFit();
    }
    // (Re)connected: no expansion until the live subscription's snapshot
    // has arrived, then at once without animation (page load or view
    // switch during a brew, edit mode left).
    this._instant = true;
    this._liveKnown = false;
    if (this._hass) this._render();
  }

  disconnectedCallback() {
    this._teardownExpansion();
    this._unsubscribe();
    this._cancelRetry();
    if (this._resize) this._resize.disconnect();
    this._unwatchViewport();
    this._setLive(null);
    // The ready state comes again with the next subscription's snapshot.
    this._ready = false;
    this._readyDose = null;
    this._readyTarget = null;
    this._readyTargetSource = null;
    this._liveKnown = false;
    if (this._raf) cancelAnimationFrame(this._raf);
    this._raf = 0;
    this._pending = { stats: false, chart: false };
    clearTimeout(this._noteTimer);
    this._note = null;
  }

  _t(key) {
    return STRINGS[lang(this._hass)][key];
  }

  // ------------------------------------------------------------------ data

  _subscribe() {
    if (!this._hass) return;
    const conn = this._hass.connection;
    const scale = scaleOf(this._config);
    // The websocket library resubscribes by itself after a reconnect;
    // anything saved or corrected meanwhile was missed: reload then.
    if (this._readyConn !== conn) {
      if (this._readyConn) this._readyConn.removeEventListener("ready", this._onReady);
      conn.addEventListener("ready", this._onReady);
      this._readyConn = conn;
    }
    // Each subscription separately: only a missing one is (re)made.
    if (!this._unsub) {
      this._unsub = this._track("_unsub", conn.subscribeMessage((msg) => this._onUpdate(msg), {
        type: `${DOMAIN}/subscribe_brews`,
        ...scale,
      }));
    }
    if (!this._liveUnsub) {
      this._liveIdles = 0;
      this._liveUnsub = this._track("_liveUnsub", conn.subscribeMessage((msg) => this._onLive(msg), {
        type: `${DOMAIN}/subscribe_live`,
        ...scale,
      }));
    }
  }

  _track(key, promise) {
    // A failed subscribe frees its slot and is retried with backoff.
    const tracked = Promise.resolve(promise).then(
      (unsub) => {
        if (this[key] === tracked) this._retrySucceeded();
        return unsub;
      },
      () => {
        if (this[key] === tracked) {
          this[key] = null;
          this._scheduleRetry();
        }
        return null;
      }
    );
    return tracked;
  }

  _scheduleRetry() {
    if (this._retryTimer || !this.isConnected) return;
    const delay = RETRY_MS[Math.min(this._retryCount, RETRY_MS.length - 1)];
    this._retryCount++;
    this._retryTimer = setTimeout(() => {
      this._retryTimer = null;
      this._retry();
    }, delay);
  }

  _retrySucceeded() {
    // Backoff starts over once nothing is failing any more.
    if (
      !this._retryTimer &&
      this._unsub &&
      this._liveUnsub &&
      this._brews !== null &&
      !this._brewFailed
    ) {
      this._retryCount = 0;
    }
  }

  _retryNow() {
    this._cancelRetry();
    this._retryCount = 0;
    this._retry();
  }

  _retry() {
    if (!this.isConnected || !this._hass) return;
    const failed =
      !this._unsub || !this._liveUnsub || this._brews === null || this._brewFailed;
    if (!failed) return;
    this._subscribe();
    if (this._brews === null) this._load();
    else if (this._brewFailed) this._fetchBrew();
  }

  _cancelRetry() {
    clearTimeout(this._retryTimer);
    this._retryTimer = null;
  }

  _unsubscribe() {
    this._cancelRetry();
    this._retryCount = 0;
    if (this._readyConn) {
      this._readyConn.removeEventListener("ready", this._onReady);
      this._readyConn = null;
    }
    for (const key of ["_unsub", "_liveUnsub"]) {
      const pending = this[key];
      this[key] = null;
      if (pending) pending.then((unsub) => unsub && unsub()).catch(() => {});
    }
  }

  // ------------------------------------------------------------------ live

  _onLive(msg) {
    if (!msg || !msg.type) return;
    if (msg.type === "live_start") {
      this._liveKnown = true;
      this._setLive({
        startTs: msg.start_ts,
        dose: msg.dose,
        points: (msg.points || []).slice(),
      });
      this._applyLiveValues(msg);
      this._growAxes(true);
      const pts = this._live.points;
      this._live.drawT = pts.length ? pts[pts.length - 1][0] : 0;
      this._hover = null;
      this._render();
    } else if (msg.type === "live_points") {
      // Start missed (wait for the next subscribe), or a replay is showing.
      if (!this._live || this._live.replay) return;
      const pts = msg.points || [];
      // 0.7.0b6: frames that came in a backlog (held back, then delivered
      // at once) were placed back at their scale time: the points from
      // replace_from on are replaced by this message's points. Live points
      // are otherwise never changed once drawn.
      if (msg.replace_from != null) {
        const live = this._live.points;
        let cut = live.length;
        while (cut > 0 && live[cut - 1][0] >= msg.replace_from) cut--;
        live.splice(cut);
      }
      for (const p of pts) this._live.points.push(p);
      const phaseChanged = msg.phase !== this._live.phase;
      this._applyLiveValues(msg);
      this._growAxes(false);
      this._schedule(true, pts.length > 0 || phaseChanged);
    } else if (msg.type === "live_end") {
      const live = this._live;
      const wasLive = !!live;
      this._setLive(null);
      if (msg.brew_id && msg.brew) {
        // Show the stored brew at once (live points as a stand-in profile
        // until the stored one is fetched), no flash of the previous brew.
        const brews = (this._brews || []).filter((b) => b.id !== msg.brew_id);
        this._brews = [msg.brew, ...brews];
        this._cache.set(msg.brew_id, {
          ...msg.brew,
          profile: live ? live.points : [],
          provisional: true,
        });
      } else if (msg.brew_id) {
        this._cache.delete(msg.brew_id);
      } else if (wasLive && msg.reason !== "unloaded") {
        this._showNote(this._t(`discard_${msg.reason}`) || this._t("discarded"));
      }
      // The stored brew, or back to the previous latest one.
      this._index = 0;
      this._render();
      this._load(null);
    } else if (msg.type === "live_ready") {
      const ready = !!msg.ready;
      const dose = ready && msg.dose != null ? msg.dose : null;
      const target = ready && msg.target != null ? msg.target : null;
      const targetSource = ready && msg.target_source != null ? msg.target_source : null;
      const known = this._liveKnown;
      this._liveKnown = true;
      // With expand_when_active, "Prepare brew" turned on ends a replay so
      // the ready view shows and the card expands. Without it: unchanged.
      const endReplay =
        ready &&
        this._config.expand_when_active === true &&
        !!(this._live && this._live.replay);
      if (endReplay) this._setLive(null);
      if (
        endReplay ||
        !known ||
        ready !== this._ready ||
        dose !== this._readyDose ||
        target !== this._readyTarget ||
        targetSource !== this._readyTargetSource
      ) {
        this._ready = ready;
        this._readyDose = dose;
        this._readyTarget = target;
        this._readyTargetSource = targetSource;
        // Only the empty ready view changes; a live brew goes on.
        if (!this._live) {
          this._hover = null;
          this._render();
        }
      }
      // live_ready closes the snapshot a new subscription starts with;
      // from now on (de)activation is animated.
      this._instant = false;
    } else if (msg.type === "live_idle") {
      // Not yet known: the ready state follows in live_ready.
      const resubscribed = this._liveIdles++ > 0;
      if (this._live && !this._live.replay) {
        // Missed the end (e.g. websocket reconnect): back to the history.
        this._setLive(null);
        this._index = 0;
        this._resync();
      } else if (resubscribed) {
        this._resync();
      }
    }
  }

  _resync() {
    // After a reconnect: brews saved or corrected meanwhile were missed.
    // One reconnect asks twice (the connection's ready event, then the
    // resubscribed live snapshot): while that reload is in flight a second
    // one for the same brew would only fetch the same list again.
    const keepId =
      (this._index > 0 && this._brews ? this._brews[this._index]?.id : null) || null;
    if (this._resyncing && this._resyncing.keepId === keepId) return;
    this._cache.clear();
    const run = { keepId };
    this._resyncing = run;
    Promise.resolve(this._load(keepId)).finally(() => {
      if (this._resyncing === run) this._resyncing = null;
    });
  }

  _applyLiveValues(msg) {
    const l = this._live;
    l.weight = msg.weight;
    l.flow = msg.flow;
    l.timer = msg.timer;
    l.elapsed = msg.elapsed || 0;
    l.phase = msg.phase || "brewing";
    l.stop = msg.stop;
    l.cut = msg.cut != null ? msg.cut : null;
    // Replay ticks carry no target: the stored brew's one stays.
    if ("target" in msg) {
      l.target = msg.target;
      l.targetSource = msg.target_source != null ? msg.target_source : null;
    }
    if ("throttle" in msg) l.throttle = msg.throttle || null;
    l.recvAt = performance.now();
  }

  _setLive(live) {
    // Any change (real brew starting, end, card removed) ends a replay.
    clearInterval(this._replayTimer);
    this._replayTimer = null;
    this._live = live;
    if (!live) this._liveAxes = null;
    if (live && !this._clock) {
      // Elapsed time runs on locally between messages (text only).
      this._clock = setInterval(() => this._schedule(true, false), 100);
    } else if (!live && this._clock) {
      clearInterval(this._clock);
      this._clock = null;
    }
  }

  _liveElapsed() {
    const l = this._live;
    if (!l) return 0;
    // Auto-stop cut: the brew time stops there (pump off), weighing goes on.
    if (l.cut != null) return l.cut;
    if (l.phase === "tail" && l.stop != null) return l.stop;
    if (l.phase === "tail") return l.elapsed;
    // Between messages, run on locally; never more than 1 s ahead.
    const ahead = Math.min(1, (performance.now() - (l.recvAt || 0)) / 1000);
    return l.elapsed + Math.max(0, ahead);
  }

  // Grow-only targets; the drawn range eases towards them (see _frame).
  _growAxes(snap) {
    const l = this._live;
    const pts = this._display(l.points); // the displayed (smoothed) values
    let fMax = 0;
    let wMax = 0;
    const tLast = pts.length ? pts[pts.length - 1][0] : 0;
    for (const p of pts) {
      if (p[2] > fMax) fMax = p[2];
      if (p[1] > wMax) wMax = p[1];
    }
    const now = this._liveNow();
    if (now.weight > wMax) wMax = now.weight;
    if (now.flow > fMax) fMax = now.flow;
    const th = l.throttle ? throttleView(l.throttle, l.throttle.relay_offset) : null;
    const tTarget = th && th.targetT != null ? th.targetT + 1 : 0;
    const tSpan = Math.max(tLast, l.elapsed || 0, tTarget) + 3;
    const tNeed = Math.max(LIVE_MIN.t, Math.ceil(tSpan / LIVE_T_STEP) * LIVE_T_STEP);
    const fNeed = axis(fMax * 1.1, LIVE_MIN.f, 4).max;
    const wNeed = axis(wMax * 1.05, LIVE_MIN.w, 4).max;
    const prev = this._liveAxes;
    const grow = (key, need) => {
      const target = Math.max(need, prev ? prev[key].target : 0);
      const cur = snap || !prev || reducedMotion() ? target : prev[key].cur;
      return { cur, target };
    };
    this._liveAxes = { t: grow("t", tNeed), f: grow("f", fNeed), w: grow("w", wNeed) };
  }

  _schedule(stats, chart) {
    this._pending.stats = this._pending.stats || stats;
    this._pending.chart = this._pending.chart || chart;
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => this._frame());
  }

  _frame() {
    this._raf = 0;
    const { stats, chart } = this._pending;
    this._pending = { stats: false, chart: false };
    if (!this._live) return;
    if (stats) this._renderLiveStats();
    // The live throttle info (pump key, observed or applied) can arrive or
    // change after the brew start: the legend follows without a full render.
    if (this._pumpKey() !== this._legendPumpKey) this._renderLegend();
    let animating = this._advanceReveal();
    const axes = this._liveAxes;
    if (axes) {
      for (const a of Object.values(axes)) {
        if (a.cur < a.target) {
          a.cur += (a.target - a.cur) * 0.2;
          if (a.target - a.cur < a.target * 0.002) a.cur = a.target;
          animating = true;
        }
      }
    }
    if (chart || animating) this._renderChart();
    if (animating) this._schedule(false, true);
  }

  // Moves the drawn end of the live line towards the newest point; true
  // while it still has to move (keeps the frame loop running).
  _advanceReveal() {
    const l = this._live;
    const pts = l.points;
    const target = pts.length ? pts[pts.length - 1][0] : 0;
    const now = performance.now();
    if (l.drawT == null || reducedMotion()) l.drawT = target;
    if (l.drawT >= target) {
      l.lastFrame = null; // idle: next batch starts moving from here
      return false;
    }
    const dt = l.lastFrame == null ? 0 : Math.min(0.1, (now - l.lastFrame) / 1000);
    l.lastFrame = now;
    const lag = target - l.drawT;
    const speed = 1 + Math.max(0, lag - REVEAL_LAG) * 3;
    l.drawT = Math.min(target, Math.max(l.drawT + dt * speed, target - REVEAL_MAX_LAG));
    return true;
  }

  // Displayed points (see displayProfile), cached per points array; live
  // and replay arrays only grow, so their length tells when to recompute.
  _display(points) {
    const hit = this._displayCache.get(points);
    if (hit && hit.length === points.length && hit.smoothing === this._smoothing) {
      return hit.out;
    }
    const out = displayProfile(points, this._smoothing);
    this._displayCache.set(points, { length: points.length, smoothing: this._smoothing, out });
    return out;
  }

  // Current live flow and weight as displayed: the smoothed values at the
  // newest point (the scale's values with smoothing 0 or before any point).
  _liveNow() {
    const l = this._live;
    if (!l) return { weight: 0, flow: 0 };
    if (this._smoothing && l.points.length) {
      const pts = this._display(l.points);
      const last = pts[pts.length - 1];
      return { weight: last[1], flow: last[2] };
    }
    return { weight: l.weight, flow: l.flow };
  }

  // Ready view: "Prepare brew" is on and no brew (or replay) is showing.
  _readyView() {
    return this._ready && !this._live;
  }

  // Active: the ready view, or a real live brew (any phase incl. tail);
  // a replay of a stored brew is not.
  _isActive() {
    return this._readyView() || !!(this._live && !this._live.replay);
  }

  // Live points up to the drawn end, with an interpolated end point.
  _liveVisible(pts) {
    const l = this._live;
    const drawT = l.drawT == null ? Infinity : l.drawT;
    let k = pts.length;
    while (k > 0 && pts[k - 1][0] > drawT) k--;
    const out = pts.slice(0, k);
    if (k > 0 && k < pts.length) {
      const a = pts[k - 1];
      const b = pts[k];
      const r = (drawT - a[0]) / (b[0] - a[0] || 1);
      out.push([drawT, a[1] + (b[1] - a[1]) * r, a[2] + (b[2] - a[2]) * r]);
    }
    return out;
  }

  // ---------------------------------------------------------------- replay

  _toggleReplay() {
    if (this._live && this._live.replay) {
      this._setLive(null);
      this._render();
      return;
    }
    const brew = this._currentBrew();
    const src = (brew && brew.profile) || [];
    if (this._live || !src.length) return;
    this._setLive({
      replay: true,
      source: src,
      cursor: 0,
      duration: brew.duration,
      dose: brew.dose,
      target: brew.target != null ? brew.target : null,
      targetSource: brew.target_source != null ? brew.target_source : null,
      points: [],
      startedAt: performance.now(),
    });
    this._applyLiveValues({ weight: 0, flow: 0, elapsed: 0, phase: "brewing", stop: null });
    this._growAxes(true);
    this._live.drawT = 0;
    this._hover = null;
    this._render();
    this._replayTimer = setInterval(() => this._replayTick(), REPLAY_BATCH_MS);
  }

  _replayTick() {
    const l = this._live;
    if (!l || !l.replay) return;
    const t = (performance.now() - l.startedAt) / 1000;
    const src = l.source;
    let added = 0;
    while (l.cursor < src.length && src[l.cursor][0] <= t) {
      l.points.push(src[l.cursor++]);
      added++;
    }
    const last = l.points[l.points.length - 1];
    const inTail = l.duration != null && t >= l.duration;
    const phaseBefore = l.phase;
    this._applyLiveValues({
      weight: last ? last[1] : 0,
      flow: last ? last[2] : 0,
      elapsed: inTail ? l.duration : t,
      phase: inTail ? "tail" : "brewing",
      stop: inTail ? l.duration : null,
    });
    this._growAxes(false);
    this._schedule(true, added > 0 || phaseBefore !== l.phase);
    // Done once every point is out and drawn: back to the stored view.
    if (l.cursor >= src.length && l.drawT >= src[src.length - 1][0]) {
      this._setLive(null);
      this._render();
    }
  }

  _showNote(text) {
    clearTimeout(this._noteTimer);
    this._note = text;
    this._noteTimer = setTimeout(() => {
      this._note = null;
      this._render();
    }, NOTE_MS);
  }

  _onUpdate(msg) {
    // A new brew or a dose correction: drop the cached copy and reload.
    if (msg && msg.last) this._cache.delete(msg.last.id);
    const viewingLatest = this._index === 0;
    const currentId = this._brews && this._brews[this._index]?.id;
    const pending = this._pendingDelete;
    if (pending && currentId === pending.id) {
      // Our own delete: go on to its neighbour, not to the newest brew.
      this._load(pending.keep);
      return;
    }
    this._load(viewingLatest ? null : currentId);
  }

  // --------------------------------------------------------------- delete

  _askDelete() {
    if (this._live || this._readyView() || !this._brews) return;
    const summary = this._brews[this._index];
    if (!summary) return;
    this._confirm = {
      id: summary.id,
      start: summary.start,
      learned: summary.learned === true, // in the auto-stop learning journal
      busy: false,
      error: null,
    };
    this._render();
    this._els.confirmCancel.focus?.();
  }

  _cancelDelete() {
    if (!this._confirm || this._confirm.busy) return;
    this._confirm = null;
    this._render();
  }

  // "23.11. 19:47" (de) / "Nov 23, 7:47 PM" (en): the brew start, local time.
  _deleteWhen(start) {
    const d = new Date(start);
    const l = lang(this._hass);
    const date = d.toLocaleDateString(
      l,
      l === "de" ? { day: "2-digit", month: "2-digit" } : { day: "numeric", month: "short" }
    );
    const time = d.toLocaleTimeString(l, { hour: "2-digit", minute: "2-digit" });
    return l === "de" ? `${date} ${time}` : `${date}, ${time}`;
  }

  _renderConfirm() {
    const e = this._els;
    const c = this._confirm;
    e.confirm.classList.toggle("hidden", !c);
    if (!c) return;
    const ask = this._t("delete_confirm").replace("{when}", this._deleteWhen(c.start));
    e.confirmText.textContent = c.learned ? `${ask} ${this._t("delete_confirm_learned")}` : ask;
    e.confirmError.textContent = c.error || "";
    e.confirmError.classList.toggle("hidden", !c.error);
    e.confirmCancel.textContent = this._t("delete_cancel");
    e.confirmOk.textContent = this._t("delete_ok");
    e.confirmCancel.disabled = c.busy;
    e.confirmOk.disabled = c.busy;
  }

  // A failed service call's message in the UI language (the integration's
  // translated exception, as HA's own toast does), else its raw message.
  async _serviceError(err) {
    const key = err && err.translation_key;
    const hass = this._hass;
    if (key && hass && typeof hass.loadBackendTranslation === "function") {
      try {
        const domain = err.translation_domain || DOMAIN;
        const localize = (await hass.loadBackendTranslation("exceptions", domain)) || hass.localize;
        const text =
          typeof localize === "function" &&
          localize(`component.${domain}.exceptions.${key}.message`, err.translation_placeholders || {});
        if (text) return text;
      } catch (_e) {
        // fall through to the raw message
      }
    }
    return (err && err.message) || this._t("delete_error");
  }

  async _confirmDelete() {
    const c = this._confirm;
    if (!c || c.busy || !this._hass) return;
    const brews = this._brews || [];
    const idx = brews.findIndex((b) => b.id === c.id);
    // Next older brew, else the newer one, else none (empty state).
    const neighbour = idx >= 0 ? brews[idx + 1] || brews[idx - 1] || null : null;
    const keep = neighbour ? neighbour.id : null;
    c.busy = true;
    c.error = null;
    const pending = { id: c.id, keep };
    this._pendingDelete = pending;
    this._renderConfirm();
    try {
      // No HA toast (notifyOnError false): the card shows the error.
      await this._hass.callService(
        DOMAIN,
        "delete_brew",
        { brew_id: c.id, ...scaleOf(this._config) },
        undefined,
        false
      );
    } catch (err) {
      if (this._pendingDelete === pending) this._pendingDelete = null;
      const message = await this._serviceError(err);
      if (this._confirm === c) {
        c.busy = false;
        c.error = message;
        this._render();
      }
      return;
    }
    // setConfig meanwhile (other scale): its state is not ours to change.
    if (this._pendingDelete !== pending) return;
    this._pendingDelete = null;
    if (this._confirm === c) this._confirm = null;
    this._cache.delete(c.id);
    if (this._brews) {
      this._brews = this._brews.filter((b) => b.id !== c.id);
      const k = keep ? this._brews.findIndex((b) => b.id === keep) : -1;
      this._index = k > 0 ? k : 0;
    }
    this._hover = null;
    this._render();
    this._load(keep);
  }

  async _load(keepId) {
    if (!this._hass) return;
    const token = ++this._loadToken;
    try {
      const res = await this._hass.callWS({
        type: `${DOMAIN}/brews`,
        ...scaleOf(this._config),
      });
      if (token !== this._loadToken) return;
      this._brews = res.brews || [];
      this._error = null;
      this._brewFailed = false;
      this._retrySucceeded();
      const idx = keepId ? this._brews.findIndex((b) => b.id === keepId) : 0;
      this._index = idx > 0 ? idx : 0;
      await this._ensureBrew();
    } catch (err) {
      if (token !== this._loadToken) return;
      this._error = (err && err.message) || this._t("error");
      this._brews = null;
      this._scheduleRetry();
    }
    this._render();
  }

  async _ensureBrew() {
    const summary = this._brews && this._brews[this._index];
    if (!summary) return;
    const cached = this._cache.get(summary.id);
    if (cached && !cached.provisional) return;
    const res = await this._hass.callWS({
      type: `${DOMAIN}/brew`,
      brew_id: summary.id,
      ...scaleOf(this._config),
    });
    if (res.brew) this._cache.set(summary.id, res.brew);
  }

  // Whether the "older" (delta 1) / "newer" (-1) button can be used right
  // now: shown (not live, ready, replaying, no message, no confirmation
  // open) and enabled (not at the end of the list). The swipe uses the same.
  _navUsable(delta) {
    if (!this._navOpen()) return false;
    const btn = delta > 0 ? this._els.prev : this._els.next;
    return !!btn && !btn.disabled;
  }

  // The navigation is shown at all (stored brews, no live/ready view, no
  // replay, no message, no confirmation open); a button may still be
  // disabled at the end of the list.
  _navOpen() {
    const e = this._els;
    if (!e || !this._brews || !this._brews.length) return false;
    if (this._live || this._readyView() || this._confirm) return false;
    return !(e.nav.classList.contains("hidden") || e.nav.classList.contains("replaying"));
  }

  // The buttons' path (and the swipe's): one step if the button is usable.
  _navStep(delta) {
    if (!this._navUsable(delta)) return false;
    this._step(delta);
    return true;
  }

  // --------------------------------------------------------------- swipe

  // Swipe between brews (0.7.0b7), anywhere on the card.
  _wireSwipe(card) {
    card.addEventListener("pointerdown", (ev) => this._swipeStart(ev));
    card.addEventListener("pointermove", (ev) => this._swipeMove(ev));
    card.addEventListener("pointerup", (ev) => this._swipeEnd(ev));
    card.addEventListener("pointercancel", () => { this._swipe = null; });
    // Capture: a click from a swipe's pointerup never reaches a button.
    card.addEventListener("click", (ev) => this._swipeClickGuard(ev), true);
  }

  _swipeStart(ev) {
    // Touch and pen only; a second finger (pinch) ends a running swipe.
    if (!ev.isPrimary || ev.pointerType === "mouse") {
      this._swipe = null;
      return;
    }
    this._swipe = {
      id: ev.pointerId,
      x: ev.clientX,
      y: ev.clientY,
      t: ev.timeStamp,
      samples: [[ev.timeStamp, ev.clientX]],
      // The buttons' locks as the finger went down: a brew that starts
      // (or ends) meanwhile does not make the card jump.
      usable: { 1: this._navUsable(1), [-1]: this._navUsable(-1) },
      open: this._navOpen(),
    };
  }

  _swipeMove(ev) {
    const s = this._swipe;
    if (!s || ev.pointerId !== s.id) return;
    s.samples.push([ev.timeStamp, ev.clientX]);
    // Keep only what the end speed needs (and one sample before it).
    const from = ev.timeStamp - SWIPE_SPEED_MS;
    while (s.samples.length > 2 && s.samples[1][0] <= from) s.samples.shift();
  }

  // Speed (px/ms) over the last SWIPE_SPEED_MS up to (t, x): from the
  // newest sample at or before that window's start.
  static _endSpeed(samples, t, x) {
    const from = t - SWIPE_SPEED_MS;
    let ref = samples[0];
    for (const smp of samples) {
      if (smp[0] <= from) ref = smp;
    }
    return Math.abs(x - ref[1]) / Math.max(1, t - ref[0]);
  }

  // Classify the gesture at pointerup: a swipe needs distance, speed, a
  // short duration and a mostly horizontal direction (constants above).
  // Returns the step made (1 older, -1 newer), 0 for a swipe without a
  // step, null for no swipe.
  _swipeEnd(ev) {
    const s = this._swipe;
    this._swipe = null;
    if (!s || ev.pointerId !== s.id) return null;
    const dx = ev.clientX - s.x;
    const dy = ev.clientY - s.y;
    const dt = Math.max(1, ev.timeStamp - s.t);
    const swipe =
      Math.abs(dx) >= SWIPE_MIN_PX &&
      Math.abs(dx) > SWIPE_RATIO * Math.abs(dy) &&
      dt <= SWIPE_MAX_MS &&
      DifluidBrewCard._endSpeed(s.samples, ev.timeStamp, ev.clientX) >= SWIPE_MIN_SPEED;
    if (!swipe) return null;
    this._swipedAt = ev.timeStamp;
    // Finger to the right = the older brew (as the "older" button).
    const dir = dx > 0 ? 1 : -1;
    // Usable when the finger went down and still now.
    const moved = s.usable[dir] ? this._navStep(dir) : false;
    if (moved) {
      this._swipeSlide(dir);
      return dir;
    }
    // No step (end of the list, live, ...): no readout left frozen by the
    // swipe's pointermoves; at the end of the list a small spring.
    if (this._hover) {
      this._hover = null;
      this._renderChart();
      this._renderLegend();
    }
    // A spring only at the end of the list: the navigation was open when
    // the finger went down (and still is), this direction only blocked by
    // the list's end - not by a brew that started or ended meanwhile.
    if (s.open && !s.usable[dir] && this._navOpen()) this._swipeBounce(dir);
    return 0;
  }

  _swipeClickGuard(ev) {
    if (this._swipedAt != null && ev.timeStamp - this._swipedAt <= SWIPE_CLICK_GUARD_MS) {
      ev.stopPropagation();
      ev.preventDefault();
    }
  }

  // The content a swipe moves: header, stats, legend, chart.
  _swipeTargets() {
    return [this._head, this._els.stats, this._els.legend, this._chartBox].filter(
      (el) => el && typeof el.animate === "function"
    );
  }

  // An expand/collapse animation still runs on the content (e.g. the
  // fade-in after a live brew collapsed): no swipe animation on top.
  _contentAnimating() {
    return (this._anims.content || []).some((a) => a && a.playState === "running");
  }

  // New brew: slides in from the side the finger came from.
  _swipeSlide(dir) {
    if (reducedMotion() || this._contentAnimating()) return;
    const frames = [
      { transform: `translateX(${-dir * SWIPE_SLIDE_PX}px)`, opacity: 0.4 },
      { transform: "none", opacity: 1 },
    ];
    for (const el of this._swipeTargets()) {
      el.animate(frames, { duration: SWIPE_ANIM_MS, easing: "cubic-bezier(0.2, 0, 0, 1)" });
    }
  }

  // End of the list: a small spring in the swipe's direction, no change.
  _swipeBounce(dir) {
    if (reducedMotion() || this._contentAnimating()) return;
    const frames = [
      { transform: "none" },
      { transform: `translateX(${dir * SWIPE_BOUNCE_PX}px)` },
      { transform: "none" },
    ];
    for (const el of this._swipeTargets()) {
      el.animate(frames, { duration: SWIPE_ANIM_MS + 60, easing: "ease-out" });
    }
  }

  async _step(delta) {
    if (!this._brews) return;
    const next = this._index + delta;
    if (next < 0 || next >= this._brews.length) return;
    this._index = next;
    this._hover = null;
    this._render();
    await this._fetchBrew();
  }

  // The shown brew's profile (after a step, or retried after it failed).
  // A failure shows the error (which hides the navigation), so it is
  // retried with the subscribe/load backoff until the brew arrives; the
  // list and the position are kept.
  async _fetchBrew() {
    const token = this._loadToken;
    const index = this._index;
    try {
      await this._ensureBrew();
    } catch (err) {
      // A reload or another step since then owns the card now.
      if (token !== this._loadToken || index !== this._index) return;
      this._error = (err && err.message) || this._t("error");
      this._brewFailed = true;
      this._scheduleRetry();
      this._render();
      return;
    }
    if (token !== this._loadToken || index !== this._index) return;
    if (this._brewFailed) {
      this._brewFailed = false;
      this._error = null;
      this._retrySucceeded();
    }
    this._render();
  }

  // ------------------------------------------------------------- expansion

  _wantExpanded() {
    return (
      this._built &&
      this.isConnected &&
      this._config.expand_when_active === true &&
      this._liveKnown &&
      this._isActive() &&
      !this._inEditor()
    );
  }

  // Dashboard edit mode or the card editor preview: properties Home
  // Assistant sets on the card, an editor ancestor, or a lovelace object in
  // edit mode on the way up to hui-root.
  _inEditor() {
    if (this._editMode || this._preview) return true;
    let n = composedParent(this);
    for (let i = 0; n && i < 200; i++) {
      const tag = (n.localName || "").toLowerCase();
      if (EDITOR_TAGS.has(tag)) return true;
      if (n.editMode === true || n.preview === true) return true;
      if (n.lovelace && n.lovelace.editMode) return true;
      if (tag === "hui-root") break;
      n = composedParent(n);
    }
    return false;
  }

  // Area the card expands over (viewport px): the dashboard view below the
  // app header, to the viewport's right and bottom edges; the whole viewport
  // when HA's structure is not found. Plus the inset the sections view uses.
  _expandArea() {
    const de = document.documentElement || {};
    const vw = de.clientWidth || window.innerWidth || 0;
    const vh = de.clientHeight || window.innerHeight || 0;
    const path = [];
    let view = null;
    let root = null;
    let n = composedParent(this);
    for (let i = 0; n && i < 200; i++) {
      const tag = (n.localName || "").toLowerCase();
      if (tag) path.push(n);
      if (tag === "hui-view-container" || tag === "hui-view") view = n; // outermost wins
      if (tag === "hui-root") {
        root = n;
        break;
      }
      n = composedParent(n);
    }
    let left = 0;
    let top = 0;
    if (view && view.getBoundingClientRect) {
      left = Math.max(0, Math.min(vw, view.getBoundingClientRect().left));
    }
    const header = root && root.shadowRoot && root.shadowRoot.querySelector(".header");
    if (header && header.getBoundingClientRect) {
      const cs = getComputedStyle(header);
      const r = header.getBoundingClientRect();
      if (cs.display !== "none" && cs.visibility !== "hidden" && r.height > 0) {
        top = Math.max(0, Math.min(vh, r.bottom));
      }
    }
    return { left, top, right: vw, bottom: vh, inset: this._expandInset(path, view) };
  }

  // Padding of the view around its sections: the computed paddings of the
  // ancestors between the card's section and the view (inclusive). The
  // default when the structure is not found or the sum is implausible.
  _expandInset(path, view) {
    const fallback = { x: EXPAND_INSET, y: EXPAND_INSET };
    if (!view) return fallback;
    const end = path.indexOf(view);
    let start = path.findIndex((el) => /^hui-(grid-)?section$/.test(el.localName || ""));
    if (end < 0 || start < 0 || start >= end) return fallback;
    let x = 0;
    let y = 0;
    for (let i = start + 1; i <= end; i++) {
      const cs = getComputedStyle(path[i]);
      x += (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.borderLeftWidth) || 0);
      y += (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.borderTopWidth) || 0);
    }
    if (!(x >= 0 && x <= EXPAND_INSET_MAX && y >= 0 && y <= EXPAND_INSET_MAX)) return fallback;
    return { x, y };
  }

  // Positions backdrop and card in the fixed layer (also on resize).
  _layoutExpanded() {
    const a = this._expandArea();
    const w = Math.max(0, a.right - a.left);
    const h = Math.max(0, a.bottom - a.top);
    const ix = Math.min(a.inset.x, w / 4);
    const iy = Math.min(a.inset.y, h / 4);
    const rect = {
      left: a.left + ix,
      top: a.top + iy,
      width: Math.max(0, w - 2 * ix),
      height: Math.max(0, h - 2 * iy),
    };
    rect.right = rect.left + rect.width;
    rect.bottom = rect.top + rect.height;
    this._expandRect = rect;
    const bs = this._backdrop.style;
    bs.left = `${a.left}px`;
    bs.top = `${a.top}px`;
    bs.width = `${w}px`;
    bs.height = `${h}px`;
    this._backdrop.classList.add("on");
    const cs = this._card.style;
    cs.left = `${rect.left}px`;
    cs.top = `${rect.top}px`;
    cs.width = `${rect.width}px`;
    cs.height = `${rect.height}px`;
    this._card.classList.add("expanded");
    this._relayout = true;
  }

  _cardRadius() {
    const r = parseFloat(getComputedStyle(this._card).borderTopLeftRadius);
    return Number.isFinite(r) ? r : 12;
  }

  // Cancels every expansion animation; returns what was visible just before
  // (clip inset of the surface, backdrop opacity, content opacities), so the
  // next animation starts where the last one stopped.
  _stopExpandAnims() {
    const a = this._anims;
    const seen = { clip: null, backdrop: null, content: new Map() };
    if (a.surface) seen.clip = parseInset(getComputedStyle(this._card).clipPath);
    if (a.backdrop) {
      const o = parseFloat(getComputedStyle(this._backdrop).opacity);
      if (Number.isFinite(o)) seen.backdrop = o;
    }
    for (const anim of a.content) {
      const el = anim.effect && anim.effect.target;
      if (el && !seen.content.has(el)) {
        const o = parseFloat(getComputedStyle(el).opacity);
        if (Number.isFinite(o)) seen.content.set(el, o);
      }
    }
    for (const anim of [a.surface, a.backdrop, ...a.content]) if (anim) anim.cancel();
    this._anims = { surface: null, backdrop: null, content: [] };
    return seen;
  }

  // Called by every render: expands or collapses when the wanted state
  // differs from the current one.
  _syncExpansion() {
    const want = !!this._wantExpanded();
    const on = this._xPhase === "expanding" || this._xPhase === "expanded";
    if (want === on) return;
    const animate =
      !this._instant && !reducedMotion() && typeof this._card.animate === "function";
    if (want) this._expand(animate);
    else this._collapse(animate);
  }

  _expand(animate) {
    const seen = this._stopExpandAnims();
    let from = seen.clip;
    if (this._xPhase === "idle") {
      // The host stays in the grid with its current size (placeholder).
      const slot = this.getBoundingClientRect();
      this._hostHeight = this.style.height;
      this.style.height = `${slot.height}px`;
      this._expanded = true;
      this._layoutExpanded();
      from = insetBetween(slot, this._expandRect);
      window.addEventListener("resize", this._onExpandResize);
      window.addEventListener("orientationchange", this._onExpandResize);
      for (const el of [this._backdrop, this._card]) {
        el.addEventListener("touchmove", this._blockScroll, { passive: false });
        el.addEventListener("wheel", this._blockScroll, { passive: false });
      }
      this._enterFrom = null;
    } else {
      // Interrupting a collapse: the content fades in from where it is.
      this._enterFrom = seen.content;
    }
    // From collapsing: the deferred render now shows the active view.
    this._renderHeld = false;
    this._renderDeferred = false;
    this._card.classList.add("fill");
    if (!animate) {
      this._xPhase = "expanded";
      this._enterPending = false;
      return;
    }
    this._xPhase = "expanding";
    const radius = this._cardRadius();
    const surface = this._card.animate(
      [{ clipPath: insetCss(from || [0, 0, 0, 0], radius) }, { clipPath: insetCss([0, 0, 0, 0], radius) }],
      { duration: EXPAND_MS, easing: EXPAND_EASE }
    );
    surface.onfinish = () => {
      if (this._anims.surface !== surface) return;
      this._anims.surface = null;
      this._xPhase = "expanded";
    };
    this._anims.surface = surface;
    const b0 = seen.backdrop != null ? seen.backdrop : 0;
    this._anims.backdrop = this._backdrop.animate([{ opacity: b0 }, { opacity: 1 }], {
      duration: BACKDROP_MS * (1 - b0),
      easing: "linear",
    });
    this._enterPending = true; // after the render: the new elements enter
  }

  _collapse(animate) {
    const seen = this._stopExpandAnims();
    this._enterPending = false;
    if (!animate || !this._expandRect) {
      this._finishCollapse(false);
      return;
    }
    this._xPhase = "collapsing";
    // The live view stays visible while it fades and the surface shrinks.
    this._renderHeld = true;
    this._renderDeferred = true;
    const radius = this._cardRadius();
    const to = insetBetween(this.getBoundingClientRect(), this._expandRect);
    const content = [];
    for (const el of Array.from(this._card.children)) {
      const o0 = seen.content.has(el) ? seen.content.get(el) : 1;
      content.push(
        el.animate([{ opacity: o0 }, { opacity: 0 }], { duration: LEAVE_MS, easing: "ease-in", fill: "forwards" })
      );
    }
    this._anims.content = content;
    const surface = this._card.animate(
      [{ clipPath: insetCss(seen.clip || [0, 0, 0, 0], radius) }, { clipPath: insetCss(to, radius) }],
      { duration: COLLAPSE_MS, delay: LEAVE_MS, easing: COLLAPSE_EASE, fill: "both" }
    );
    surface.onfinish = () => {
      if (this._anims.surface === surface) this._finishCollapse(true);
    };
    this._anims.surface = surface;
    const b0 = seen.backdrop != null ? seen.backdrop : 1;
    this._anims.backdrop = this._backdrop.animate([{ opacity: b0 }, { opacity: 0 }], {
      duration: BACKDROP_MS,
      delay: LEAVE_MS + COLLAPSE_MS - BACKDROP_MS,
      easing: "linear",
      fill: "both",
    });
  }

  // Back into the grid slot. `fade`: after an animated collapse, render the
  // deferred view and fade it in.
  _finishCollapse(fade) {
    this._stopExpandAnims();
    this._unfix();
    this._xPhase = "idle";
    this._restoreHeight();
    this._relayout = true;
    const deferred = this._renderDeferred;
    this._renderHeld = false;
    this._renderDeferred = false;
    if (!fade) return; // called from a render, which goes on
    if (deferred) this._render();
    else this._afterRender();
    if (typeof this._card.animate !== "function") return;
    for (const el of Array.from(this._card.children)) {
      this._anims.content.push(
        el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: RETURN_MS, easing: "ease-out" })
      );
    }
  }

  // Removes the fixed layer and the placeholder size.
  _unfix() {
    window.removeEventListener("resize", this._onExpandResize);
    window.removeEventListener("orientationchange", this._onExpandResize);
    for (const el of [this._backdrop, this._card]) {
      if (!el) continue;
      el.removeEventListener("touchmove", this._blockScroll, { passive: false });
      el.removeEventListener("wheel", this._blockScroll, { passive: false });
    }
    this._expanded = false;
    this._expandRect = null;
    this._enterFrom = null;
    if (this._card) {
      this._card.classList.remove("expanded");
      for (const k of ["left", "top", "width", "height"]) this._card.style[k] = "";
      this._card.classList.toggle("fill", this._heightMode === "fill");
    }
    if (this._backdrop) this._backdrop.classList.remove("on");
    if (this._hostHeight !== null) {
      this.style.height = this._hostHeight;
      this._hostHeight = null;
    }
  }

  // Card removed: nothing may stay fixed, clipped or animating.
  _teardownExpansion() {
    if (!this._built) return;
    this._stopExpandAnims();
    const wasExpanded = this._expanded;
    this._unfix();
    this._xPhase = "idle";
    this._enterPending = false;
    this._renderHeld = false;
    this._renderDeferred = false;
    if (wasExpanded) this._restoreHeight();
  }

  // After the content is rendered: re-measure the chart for a new layout,
  // then let the content enter (expand animation).
  _afterRender() {
    if (this._relayout) {
      this._relayout = false;
      const w = Math.round(this._chartBox.getBoundingClientRect().width);
      if (w && w !== this._width) {
        this._width = w;
        this._renderChart();
      }
    }
    if (this._expanded) this._fit();
    if (this._enterPending) {
      this._enterPending = false;
      this._enter();
    }
  }

  // Ready/live content entering after the surface: head, stats and legend
  // (stable containers; the live stats replace their children every frame)
  // fade in and move up a little, staggered; the chart wipes in from the
  // left. After an interrupted collapse each starts at its current opacity.
  _enter() {
    if (typeof this._card.animate !== "function") return;
    const from = this._enterFrom;
    this._enterFrom = null;
    const o0 = (el) => (from && from.has(el) ? from.get(el) : 0);
    const opts = (delay, duration) => ({ duration, delay, easing: EXPAND_EASE, fill: "backwards" });
    const lift = (el) => [
      { opacity: o0(el), transform: from ? "none" : "translateY(6px)" },
      { opacity: 1, transform: "none" },
    ];
    const content = this._anims.content;
    // The legend ends ENTER_STAGGER * 2 + ENTER_MS = 250 ms, the chart
    // CHART_ENTER_DELAY + CHART_ENTER_MS = 300 ms after the surface.
    [this._head, this._els.stats, this._els.legend].forEach((el, i) =>
      content.push(el.animate(lift(el), opts(EXPAND_MS + i * ENTER_STAGGER, ENTER_MS)))
    );
    const chart = this._chartBox;
    const chartFrames = from
      ? [{ opacity: o0(chart) }, { opacity: 1 }]
      : [
          { opacity: 0, clipPath: "inset(0 100% 0 0)" },
          { opacity: 1, clipPath: "inset(0 0 0 0)" },
        ];
    content.push(chart.animate(chartFrames, opts(EXPAND_MS + CHART_ENTER_DELAY, CHART_ENTER_MS)));
  }

  // ---------------------------------------------------------------- render

  _build() {
    if (this._built) return;
    this._built = true;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { height: 100%; box-sizing: border-box; padding: 16px; display: flex; flex-direction: column; gap: 12px; touch-action: pan-y pinch-zoom; }
        .head { display: flex; align-items: center; gap: 8px; }
        .titles { flex: 1; min-width: 0; }
        .title { font-size: 1.1rem; font-weight: 500; color: var(--primary-text-color); line-height: 1.3; }
        .when { font-size: 0.85rem; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .detail { font-size: 0.75rem; line-height: 1.3; min-height: 1.3em; height: 1.3em; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
        .detail .brew-profile { display: inline-block; max-width: 40%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: top; }
        .invisible { visibility: hidden; }
        .nav { display: flex; align-items: center; gap: 2px; color: var(--secondary-text-color); font-size: 0.8rem; font-variant-numeric: tabular-nums; }
        button { all: unset; cursor: pointer; width: 36px; height: 36px; display: grid; place-items: center; border-radius: 50%; color: var(--primary-text-color); }
        button:hover { background: var(--secondary-background-color); }
        button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
        button[disabled] { cursor: default; color: var(--disabled-text-color, var(--secondary-text-color)); opacity: 0.4; background: none; }
        button svg { width: 22px; height: 22px; fill: currentColor; }
        .stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
        .stat .label { font-size: 0.75rem; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: 0.04em; }
        .stat .value { font-size: 1.35rem; color: var(--primary-text-color); font-variant-numeric: tabular-nums; white-space: nowrap; }
        .stat .unit { font-size: 0.85rem; color: var(--secondary-text-color); margin-left: 2px; }
        .stat-note { font-size: 0.7rem; line-height: 1.3; min-height: 1.3em; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        /* One row that never wraps (the chart height counts it): on a narrow
           card long keys (a profile name) shrink with an ellipsis instead of
           overflowing the card. */
        .legend { display: flex; gap: 16px; font-size: 0.8rem; color: var(--secondary-text-color); align-items: center; min-height: 1.2em; min-width: 0; overflow: hidden; white-space: nowrap; }
        .legend .key { display: inline-flex; align-items: center; gap: 6px; flex: 0 1 auto; min-width: 0; }
        .legend .key-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .legend .swatch { width: 14px; height: 0; border-top: 2px solid; flex: none; }
        .legend .flow .swatch { border-color: var(--primary-color); }
        .legend .trend .swatch { border-color: var(--primary-color); border-top-style: dotted; }
        .legend .weight .swatch { border-color: var(--secondary-text-color); border-top-style: dashed; }
        .legend .pump .swatch { border-color: ${PUMP_COLOR}; }
        .legend .pump.observe .swatch { border-top-style: dashed; }
        .legend .readout { margin-left: auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-variant-numeric: tabular-nums; color: var(--primary-text-color); }
        .chart { position: relative; height: ${CHART_HEIGHT}px; touch-action: pan-y; }
        .chart svg { display: block; overflow: visible; pointer-events: none; }
        .message { color: var(--secondary-text-color); padding: 24px 0; text-align: center; }
        .title { display: flex; align-items: center; gap: 8px; }
        /* 0.9.0: the recipe chosen at a stored brew's start, next to the title. */
        .recipe-chip { display: inline-flex; align-items: center; gap: 4px; min-width: 0; max-width: 60%; padding: 2px 8px; border-radius: 10px; font-size: 0.72rem; line-height: 1.4; color: var(--primary-text-color); background: color-mix(in srgb, var(--primary-color) 18%, transparent); }
        .recipe-chip svg { width: 12px; height: 12px; fill: currentColor; flex: none; }
        .recipe-chip-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .nav.replaying .prev, .nav.replaying .next, .nav.replaying .pos { display: none; }
        .nav .replay svg { width: 20px; height: 20px; }
        .nav .delete svg { width: 20px; height: 20px; }
        .nav.replaying .delete { display: none; }
        ha-card { position: relative; }
        .confirm { position: absolute; inset: 0; z-index: 1; display: grid; place-items: center; padding: 16px; border-radius: inherit; background: color-mix(in srgb, var(--ha-card-background, var(--card-background-color)) 85%, transparent); }
        .confirm-box { max-width: 320px; display: flex; flex-direction: column; gap: 12px; padding: 16px; border-radius: 12px; background: var(--ha-card-background, var(--card-background-color)); border: 1px solid var(--divider-color); color: var(--primary-text-color); font-size: 0.95rem; line-height: 1.4; }
        .confirm-error { font-size: 0.85rem; color: var(--error-color); }
        .confirm-actions { display: flex; justify-content: flex-end; gap: 8px; }
        .confirm-actions button { width: auto; height: 36px; padding: 0 12px; border-radius: 18px; font-weight: 500; }
        .confirm-actions .confirm-cancel { color: var(--primary-color); }
        .confirm-actions .confirm-ok { color: var(--error-color); }
        .badge { display: inline-flex; align-items: center; gap: 6px; font-size: 0.72rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; color: var(--primary-color); padding: 1px 8px 1px 6px; border-radius: 999px; border: 1px solid currentColor; line-height: 1.4; }
        .badge .dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: pulse 1.6s ease-in-out infinite; }
        .badge.parked { color: var(--warning-color, var(--secondary-text-color)); }
        .badge.parked .dot, .badge.tail .dot { animation: none; }
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.25; } }
        @media (prefers-reduced-motion: reduce) { .badge .dot { animation: none; } }
        .note { font-size: 0.85rem; color: var(--secondary-text-color); background: var(--secondary-background-color); border-radius: 8px; padding: 6px 10px; }
        .stats.live .stat.big .value { font-size: 2rem; font-weight: 500; line-height: 1.15; }
        .stats.live .stat.big .unit { font-size: 0.95rem; }
        .stats.live .stat.flow .value { color: var(--primary-color); }
        ha-card.fill .stats.live .stat.big .value { font-size: 2.75rem; }
        ha-card.fill .stats.live .stat.big .unit { font-size: 1.1rem; }
        ha-card.fill .stats.live .stat.big .label { font-size: 0.85rem; }
        .hidden { display: none !important; }
        .backdrop { display: none; position: fixed; z-index: ${EXPAND_Z}; background: var(--lovelace-background, var(--primary-background-color)); background-attachment: fixed; }
        .backdrop.on { display: block; }
        ha-card.expanded { position: fixed; z-index: ${EXPAND_Z}; margin: 0; overflow: hidden; transition: none; overscroll-behavior: contain; }
        .backdrop.on { overscroll-behavior: contain; }
        ha-card.expanded .chart { touch-action: none; }
      </style>
      <div class="backdrop" aria-hidden="true"></div>
      <ha-card>
        <div class="head">
          <div class="titles">
            <div class="title"><span class="title-text"></span><span class="recipe-chip hidden"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON_RECIPE}"></path></svg><span class="recipe-chip-text"></span></span><span class="badge hidden"><span class="dot"></span><span class="badge-text"></span></span></div>
            <div class="when"></div>
            <div class="detail invisible"></div>
          </div>
          <div class="nav">
            <button class="delete"><svg viewBox="0 0 24 24"><path d="${ICON_DELETE}"></path></svg></button>
            <button class="replay"><svg viewBox="0 0 24 24"><path d="${ICON_PLAY}"></path></svg></button>
            <button class="prev"><svg viewBox="0 0 24 24"><path d="${ICON_LEFT}"></path></svg></button>
            <span class="pos"></span>
            <button class="next"><svg viewBox="0 0 24 24"><path d="${ICON_RIGHT}"></path></svg></button>
          </div>
        </div>
        <div class="message hidden"></div>
        <div class="note hidden" role="status"></div>
        <div class="stats"></div>
        <div class="legend"></div>
        <div class="chart"></div>
        <div class="confirm hidden" role="alertdialog" aria-modal="true">
          <div class="confirm-box">
            <div class="confirm-text"></div>
            <div class="confirm-error hidden" role="alert"></div>
            <div class="confirm-actions">
              <button class="confirm-cancel"></button>
              <button class="confirm-ok"></button>
            </div>
          </div>
        </div>
      </ha-card>`;
    const $ = (s) => this.shadowRoot.querySelector(s);
    this._els = {
      title: $(".title-text"),
      recipeChip: $(".recipe-chip"),
      recipeChipText: $(".recipe-chip-text"),
      badge: $(".badge"),
      badgeText: $(".badge-text"),
      note: $(".note"),
      when: $(".when"),
      detail: $(".detail"),
      nav: $(".nav"),
      prev: $(".prev"),
      replay: $(".replay"),
      replayIcon: $(".replay path"),
      del: $(".delete"),
      confirm: $(".confirm"),
      confirmText: $(".confirm-text"),
      confirmError: $(".confirm-error"),
      confirmCancel: $(".confirm-cancel"),
      confirmOk: $(".confirm-ok"),
      next: $(".next"),
      pos: $(".pos"),
      message: $(".message"),
      stats: $(".stats"),
      legend: $(".legend"),
    };
    this._chartBox = $(".chart");
    this._card = $("ha-card");
    this._backdrop = $(".backdrop");
    this._head = $(".head");
    this._applyChartHeight(this._chartH);
    // Brews are newest first: "older" moves up the list.
    this._els.prev.addEventListener("click", () => this._navStep(1));
    this._els.next.addEventListener("click", () => this._navStep(-1));
    this._wireSwipe(this._card);
    this._els.replay.addEventListener("click", () => this._toggleReplay());
    this._els.del.addEventListener("click", () => this._askDelete());
    this._els.confirmCancel.addEventListener("click", () => this._cancelDelete());
    this._els.confirmOk.addEventListener("click", () => this._confirmDelete());
    this._chartBox.addEventListener("pointermove", (ev) => this._onPointer(ev));
    this._chartBox.addEventListener("pointerleave", () => {
      this._hover = null;
      this._renderChart();
      this._renderLegend();
    });
  }

  _fmt(value, digits) {
    if (value === null || value === undefined) return "–";
    return Number(value).toLocaleString(lang(this._hass), {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  _render() {
    if (!this._built) this._build();
    this._syncExpansion();
    if (this._renderHeld) {
      // Collapsing: the live view stays until the card is back in its slot.
      this._renderDeferred = true;
      return;
    }
    this._renderContent();
    this._afterRender();
  }

  _renderContent() {
    const e = this._els;
    e.title.textContent = this._config.title || this._t("title");
    e.prev.title = this._t("older");
    e.prev.setAttribute("aria-label", this._t("older"));
    e.next.title = this._t("newer");
    e.next.setAttribute("aria-label", this._t("newer"));
    e.note.textContent = this._note || "";
    const readyView = this._readyView();
    e.note.classList.toggle("hidden", !this._note || !!this._live || readyView);
    e.badge.classList.toggle("hidden", !this._live);
    // Recipe chip (0.9.0): stored brews only; set below.
    if (e.recipeChip) e.recipeChip.classList.add("hidden");
    e.stats.classList.toggle("live", !!this._live || readyView);
    const replaying = !!(this._live && this._live.replay);
    const replayLabel = this._t(replaying ? "replay_stop" : "replay_start");
    e.replay.title = replayLabel;
    e.replay.setAttribute("aria-label", replayLabel);
    e.replayIcon.setAttribute("d", replaying ? ICON_STOP : ICON_PLAY);
    e.nav.classList.toggle("replaying", replaying);
    e.del.title = this._t("delete");
    e.del.setAttribute("aria-label", this._t("delete"));
    if (this._live || readyView) {
      // Deleting is for stored brews only: a brew (or replay) taking over
      // the card drops an open confirmation.
      if (this._confirm && !this._confirm.busy) this._confirm = null;
      e.confirm.classList.add("hidden");
      // Space kept (not hidden): the header does not jump at the brew end.
      // A running brew shows its pump profile there (0.7.0b6).
      const l = this._live;
      const shown = l && l.replay ? (this._brews || [])[this._index] : null;
      const liveProfile = l ? this._profileHtml(shown ? shown.throttle : l.throttle) : "";
      e.detail.innerHTML = liveProfile;
      e.detail.title = liveProfile ? this._t("pump_profile") : "";
      e.detail.classList.toggle("invisible", !liveProfile);
      e.message.classList.add("hidden");
      // A real live brew has no navigation; a replay keeps its stop button.
      e.nav.classList.toggle("hidden", !replaying);
      for (const el of [e.stats, e.legend, this._chartBox]) el.classList.remove("hidden");
      this._hover = null;
      this._renderLegend();
      this._renderLiveStats();
      this._renderChart();
      return;
    }
    this._lastStatsHtml = null;

    let message = null;
    if (this._error) message = this._error;
    else if (this._brews === null) message = this._t("loading");
    else if (this._brews.length === 0) message = this._t("empty");

    const showData = message === null;
    e.message.textContent = message || "";
    e.message.classList.toggle("hidden", showData);
    for (const el of [e.stats, e.legend, this._chartBox, e.nav]) {
      el.classList.toggle("hidden", !showData);
    }
    if (!showData && this._confirm && !this._confirm.busy) this._confirm = null;
    this._renderConfirm();
    if (!showData) {
      e.when.textContent = "";
      e.detail.classList.add("invisible");
      return;
    }

    const summary = this._brews[this._index];
    const total = this._brews.length;
    e.pos.textContent = `${total - this._index} / ${total}`;
    e.prev.disabled = this._index >= total - 1;
    e.replay.disabled = !((this._currentBrew() || {}).profile || []).length;
    e.next.disabled = this._index <= 0;
    e.del.disabled = !!this._confirm;
    e.when.textContent = new Date(summary.start).toLocaleString(lang(this._hass), {
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });

    this._renderRecipeChip(summary);
    const detail = this._detailHtml(summary);
    e.detail.innerHTML = detail;
    e.detail.title = this._t("detail_hint");
    e.detail.classList.toggle("invisible", !detail);

    const stat = (label, value, unit, note) => `
      <div class="stat">
        <div class="label">${label}</div>
        <div class="value">${value}${unit ? `<span class="unit">${unit}</span>` : ""}</div>
        <div class="stat-note">${note || ""}</div>
      </div>`;
    // Stored brews: two decimals (1:2.43), as stored.
    const ratio = summary.ratio == null ? "–" : `1:${this._fmt(summary.ratio, 2)}`;
    e.stats.innerHTML =
      stat(
        this._t("dose"),
        this._fmt(summary.dose, 1),
        summary.dose == null ? "" : "g",
        summary.dose_source === "manual" ? this._t("corrected") : ""
      ) +
      stat(this._t("yield"), this._fmt(summary.yield, 1), "g", this._targetText(summary.target, summary.target_source)) +
      stat(this._t("ratio"), ratio, "") +
      stat(
        this._t("time"),
        this._fmt(summary.shot_time != null ? summary.shot_time : summary.duration, 1),
        "s",
        this._timeNote(summary.throttle)
      );

    this._renderLegend();
    this._renderChart();
  }

  // The recipe chosen at the brew's start (0.9.0, ``recipe``), as a chip
  // next to the title; none for brews without one (or stored before).
  _renderRecipeChip(summary) {
    const e = this._els;
    if (!e.recipeChip) return; // test doubles without it
    const name = summary && summary.recipe != null ? String(summary.recipe).trim() : "";
    e.recipeChip.classList.toggle("hidden", !name);
    e.recipeChipText.textContent = name;
    const hint = summary && summary.recipe_modified
      ? `${this._t("recipe_chip_hint")}: ${name} (${this._t("recipe_chip_modified")})`
      : `${this._t("recipe_chip_hint")}: ${name}`;
    e.recipeChip.title = name ? hint : "";
  }

  // Under the time: "grind finer" for a shot the throttle found too fast.
  // With the reason when the target time was not reached.
  _timeNote(throttle) {
    // A pump profile that did not run: "Prepare brew" was off at the relay
    // start. Brews stored before 0.7.0b2 carry the old gate "no_tare"; they
    // keep their own text, which is what really happened to them.
    const reason = throttle && throttle.profile ? throttle.profile_reason : null;
    const skipped = reason === "not_prepared"
      ? "profile_skipped"
      : reason === "no_tare" ? "profile_skipped_no_tare" : null;
    if (skipped) return `${escapeHtml(profileName(throttle.profile, lang(this._hass)))} ${this._t(skipped)}`;
    if (!throttle || !throttle.grind_finer) return "";
    const why = throttle.unreachable && throttle.unreachable_reason
      ? this._t(`unreachable_${throttle.unreachable_reason}`)
      : "";
    return why ? `${this._t("grind_finer")} · ${why}` : this._t("grind_finer");
  }

  // Throttle view of what the chart shows (live or stored), or null.
  _chartThrottle() {
    if (this._readyView()) return null;
    if (this._live) {
      const th = this._live.throttle;
      return th ? throttleView(th, th.relay_offset) : null;
    }
    const summary = this._brews && this._brews[this._index];
    if (!summary) return null;
    return throttleView(summary.throttle, summary.relay_offset);
  }

  // "target 40.0 g" for a target in grams; "" without one. 1.0.0b3: a
  // target from the profile's last phase exit (``target_source``
  // "profile") says so: "target 40.0 g (profile)". 1.0.0b9: a stop switch
  // but no target (``target_source`` "none": no dose for the ratio, no
  // weight exit) shows "no target": the machine is not stopped.
  _targetText(target, source) {
    if (source === "none") return this._t("no_target");
    if (target === null || target === undefined) return "";
    const from = source === "profile" ? ` (${this._t("target_from_profile")})` : "";
    return `${this._t("target")} ${this._fmt(target, 1)} g${from}`;
  }

  // The pump profile a brew ran with (0.7.0b6, its throttle record's
  // profile), as HTML: a span of its own so a long name is cut by an
  // ellipsis without pushing the rest out. "" for records without one
  // (before 0.7.0) - never a made-up "Standard".
  _profileHtml(throttle) {
    const label = throttle && throttle.profile;
    if (label == null || String(label).trim() === "") return "";
    const name = escapeHtml(profileName(label, lang(this._hass)));
    return `<span class="brew-profile" title="${name}">${name}</span>`;
  }

  // Bean, pump profile and shot metrics of a stored brew as HTML (user
  // data escaped), "" when there is nothing.
  _detailHtml(summary) {
    const parts = this._detailParts(summary).map((p) => escapeHtml(p));
    const profile = this._profileHtml(summary.throttle);
    const grind = summary.grind != null && Number.isFinite(Number(summary.grind));
    if (profile) parts.splice((summary.bean ? 1 : 0) + (grind ? 1 : 0), 0, profile);
    return parts.join(" · ");
  }

  // Bean, grind setting (1.0.0b5: plain text right after the bean, only
  // when the brew stored one) and shot metrics of a stored brew (plain
  // text parts).
  _detailParts(summary) {
    const parts = [];
    if (summary.bean) parts.push(summary.bean);
    if (summary.grind != null && Number.isFinite(Number(summary.grind))) {
      // With the range's step at the brew (1.0.0b5, ``grind_step``), like
      // the tile; without one the value's own decimals.
      parts.push(`${this._t("recipe_grind")} ${formatGrind(summary.grind, summary.grind_step, lang(this._hass))}`);
    }
    const m = summary.metrics || {};
    // In shot time (relay on) when known, else from the scale timer start.
    const drop = summary.first_drop_shot != null ? summary.first_drop_shot : m.first_drop;
    if (drop != null) parts.push(`${this._t("first_drop")} ${this._fmt(drop, 1)} s`);
    if (m.peak_flow != null) parts.push(`${this._t("peak_flow")} ${this._fmt(m.peak_flow, 1)} g/s`);
    if (m.mean_flow != null) {
      const cv = m.flow_cv != null ? ` ±${this._fmt(m.flow_cv * 100, 0)} %` : "";
      parts.push(`Ø ${this._fmt(m.mean_flow, 1)} g/s${cv}`);
    }
    return parts;
  }

  _renderLiveStats() {
    const e = this._els;
    const l = this._live;
    if (!e || (!l && !this._readyView())) return;
    let elapsed = 0;
    let now = { weight: 0, flow: 0 };
    let dose = null;
    let target = null;
    let targetSource = null;
    if (l) {
      const phase = l.phase || "brewing";
      e.badgeText.textContent = this._t(l.replay ? "replay" : "live");
      e.badge.classList.toggle("parked", phase === "parked");
      e.badge.classList.toggle("tail", phase === "tail");
      e.when.textContent = this._t(phase) || "";
      elapsed = this._liveElapsed();
      now = this._liveNow();
      dose = l.dose;
      target = l.target;
      targetSource = l.targetSource || null;
    } else {
      e.when.textContent = this._t("ready");
      dose = this._readyDose;
      target = this._readyTarget;
      targetSource = this._readyTargetSource;
    }
    const stat = (cls, label, value, unit, note) => `
      <div class="stat ${cls}">
        <div class="label">${label}</div>
        <div class="value">${value}${unit ? `<span class="unit">${unit}</span>` : ""}</div>
        <div class="stat-note">${note || ""}</div>
      </div>`;
    // Shot time (from the pump relay) once the relay start is known.
    const th = l ? l.throttle : null;
    const offset = th && th.relay_offset != null ? th.relay_offset : 0;
    const html =
      stat("big", this._t("time"), this._fmt(elapsed + offset, 1), "s", this._timeNote(th)) +
      stat("big flow", this._t("flow_rate"), this._fmt(now.flow, 1), "g/s") +
      stat("big", this._t("weight"), this._fmt(now.weight, 1), "g", this._targetText(target, targetSource)) +
      stat("", this._t("dose"), this._fmt(dose, 1), dose == null ? "" : "g");
    if (html !== this._lastStatsHtml) {
      e.stats.innerHTML = html;
      this._lastStatsHtml = html;
    }
  }

  _renderLegend() {
    const e = this._els;
    if (!e) return;
    let readout = "";
    const trend = !this._live && !this._readyView() ? this._chartBrew()?.trend || [] : [];
    if (this._hover) {
      const [t, w, f] = this._hover;
      const tp = trendAt(trend, t);
      const smooth = tp ? ` (Ø ${this._fmt(tp[1], 1)})` : "";
      const pump = this._pumpAt(t);
      const pumpText = pump != null ? ` · ${this._t("pump")} ${this._fmt(pump, 0)} %` : "";
      readout = `${this._fmt(t, 1)} s · ${this._fmt(f, 1)} g/s${smooth} · ${this._fmt(w, 1)} g${pumpText}`;
    }
    const trendKey = trend.length
      ? `<span class="key trend"><span class="swatch"></span><span class="key-text">${this._t("trend")}</span></span>`
      : "";
    // A picked point replaces the keys, so the row never wraps on a phone
    // (the chart height counts the legend and would jump).
    this._legendPumpKey = this._pumpKey();
    e.legend.innerHTML = readout
      ? `<span class="readout">${readout}</span>`
      : `
      <span class="key flow"><span class="swatch"></span><span class="key-text">${this._t("flow")} (g/s)</span></span>
      ${trendKey}
      <span class="key weight"><span class="swatch"></span><span class="key-text">${this._t("weight")} (g)</span></span>
      ${this._legendPumpKey}
      <span class="readout"></span>`;
  }

  // Legend key of the pump band: "Pump (%)", with the profile's name; its
  // swatch dashed like the line when the power was only observed.
  _pumpKey() {
    const view = this._chartThrottle();
    if (!view || !view.pump) return "";
    const name = view.profile
      ? ` · <span class="profile-name">${escapeHtml(profileName(view.profile, lang(this._hass)))}</span>`
      : "";
    const cls = view.observe ? "key pump observe" : "key pump";
    return `<span class="${cls}"><span class="swatch"></span><span class="key-text">${this._t("pump")} (%)${name}</span></span>`;
  }

  // Drawn pump power step line of the chart's brew (profile time, like the
  // flow points), [] when there is none. ``g``: geometry; ``tLast``: the
  // newest drawn point (the end without a timer stop).
  _pumpSteps(view, brew, g, tLast) {
    if (!view || !view.pump || !g.band || !view.power.length) return [];
    let tEnd = brew.duration != null ? brew.duration : tLast;
    if (tEnd == null || tEnd > g.tMax) tEnd = g.tMax;
    return powerSteps(view.power, tEnd).filter((p) => p[0] <= g.tMax + 1e-6);
  }

  // Pump power (%) at chart time t as drawn; null without a pump band and
  // when the power was only observed (not set: no value to read).
  _pumpAt(t) {
    const view = this._chartThrottle();
    if (!view || !view.pump || view.observe || !view.power.length) return null;
    const brew = this._chartBrew();
    if (!brew) return null;
    const g = this._geometry(brew);
    const pts = g.pts;
    return stepAt(this._pumpSteps(view, brew, g, pts.length ? pts[pts.length - 1][0] : null), t);
  }

  _currentBrew() {
    if (this._live) {
      const l = this._live;
      return { profile: l.points, duration: l.phase === "tail" ? l.stop : null, live: true };
    }
    const summary = this._brews && this._brews[this._index];
    return summary ? this._cache.get(summary.id) : null;
  }

  // What the chart draws: displayed points (live: up to the drawn end);
  // the ready view is an empty live chart.
  _chartBrew() {
    if (this._readyView()) return { profile: [], duration: null, live: true };
    const brew = this._currentBrew();
    if (!brew) return null;
    const pts = this._display(brew.profile || []);
    if (brew.live) return { ...brew, profile: this._liveVisible(pts) };
    let trend = this._trendCache.get(brew);
    if (!trend) {
      trend = trendFlow(brew.profile || [], brew.duration);
      this._trendCache.set(brew, trend);
    }
    return { ...brew, profile: pts, trend };
  }

  _geometry(brew) {
    const pts = brew.profile || [];
    const width = this._width || this._chartBox.clientWidth || 300;
    const plotW = Math.max(10, width - PAD.left - PAD.right);
    const tCount = Math.max(2, Math.floor(plotW / 70));
    let tAxis;
    let fAxis;
    let wAxis;
    let tMax;
    let fMax;
    let wMax;
    if (brew.live) {
      // Ticks from the target range, drawn on the (easing) current range.
      // Ready view (no live axes yet): the range a live brew starts with.
      const start = (v) => ({ cur: v, target: v });
      const a = this._liveAxes || { t: start(LIVE_MIN.t), f: start(LIVE_MIN.f), w: start(LIVE_MIN.w) };
      const keep = (ax, max) => ({ ...ax, ticks: ax.ticks.filter((v) => v <= max + 1e-6) });
      tMax = a.t.cur;
      fMax = a.f.cur;
      wMax = a.w.cur;
      tAxis = keep(axis(a.t.target, LIVE_MIN.t, tCount), tMax);
      fAxis = keep(axis(a.f.target, LIVE_MIN.f, 4), fMax);
      wAxis = keep(axis(a.w.target, LIVE_MIN.w, 4), wMax);
    } else {
      let fPeak = 0;
      let wPeak = 0;
      for (const p of pts) {
        if (p[2] > fPeak) fPeak = p[2];
        if (p[1] > wPeak) wPeak = p[1];
      }
      for (const p of brew.trend || []) if (p[1] > fPeak) fPeak = p[1];
      // The axis reaches the target shot time marker too (a shot that
      // ended early still shows where it should have ended).
      const view = this._chartThrottle();
      const tTarget = view && view.targetT != null ? view.targetT + 1 : 0;
      tAxis = axis(Math.max(pts.length ? pts[pts.length - 1][0] : 0, tTarget), 5, tCount);
      fAxis = axis(fPeak, 1, 4);
      wAxis = axis(wPeak, 10, 4);
      tMax = tAxis.max;
      fMax = fAxis.max;
      wMax = wAxis.max;
    }
    const th = this._chartThrottle();
    const band = th && th.pump ? BAND_H : 0;
    const plotH = this._chartH - PAD.top - PAD.bottom - band;
    return {
      band,
      pts,
      width,
      tAxis,
      fAxis,
      wAxis,
      tMax,
      fMax,
      wMax,
      plotW,
      plotH,
      x: (t) => PAD.left + (t / tMax) * plotW,
      yF: (f) => PAD.top + plotH - (Math.max(0, f) / fMax) * plotH,
      yW: (w) => PAD.top + plotH - (Math.max(0, w) / wMax) * plotH,
    };
  }

  _renderChart() {
    const box = this._chartBox;
    if (!box) return;
    box.textContent = "";
    const brew = this._chartBrew();
    // Live: draw the empty axes right away, the lines grow into them.
    if (!brew || (!(brew.profile || []).length && !brew.live)) return;
    const g = this._geometry(brew);
    const svg = svgEl("svg", {
      width: g.width,
      height: this._chartH,
      viewBox: `0 0 ${g.width} ${this._chartH}`,
      role: "img",
      "aria-label": `${this._t("flow")} / ${this._t("weight")}`,
    });
    const text = (x, y, anchor, label) => {
      const el = svgEl("text", {
        x,
        y,
        "text-anchor": anchor,
        "font-size": 11,
        fill: "var(--secondary-text-color)",
      });
      el.textContent = label;
      svg.appendChild(el);
    };

    // Grid + left (flow) axis
    for (const f of g.fAxis.ticks) {
      const y = g.yF(f);
      svg.appendChild(
        svgEl("line", {
          x1: PAD.left,
          x2: PAD.left + g.plotW,
          y1: y,
          y2: y,
          stroke: "var(--divider-color)",
          "stroke-width": 1,
        })
      );
      text(PAD.left - 6, y + 4, "end", this._fmt(f, g.fAxis.step < 1 ? 1 : 0));
    }
    // Right (weight) axis: own scale, labels only
    for (const w of g.wAxis.ticks) {
      text(PAD.left + g.plotW + 6, g.yW(w) + 4, "start", this._fmt(w, 0));
    }
    // Time axis
    for (const t of g.tAxis.ticks) {
      text(g.x(t), this._chartH - 6, "middle", `${this._fmt(t, 0)}s`);
    }
    // Timer stop marker (the rest is the capture tail)
    if (brew.duration && brew.duration < g.tMax) {
      const xs = g.x(brew.duration);
      svg.appendChild(
        svgEl("line", {
          x1: xs,
          x2: xs,
          y1: PAD.top,
          y2: PAD.top + g.plotH,
          stroke: "var(--secondary-text-color)",
          "stroke-width": 1,
          "stroke-dasharray": "2 3",
          opacity: 0.6,
        })
      );
    }

    const base = PAD.top + g.plotH;
    if (!g.pts.length) {
      this._renderThrottle(svg, g, brew, null);
      box.appendChild(svg);
      return;
    }
    // Same smoothing in the live and the stored view, so the curve does not
    // change shape when a live brew turns into the stored one.
    const line = (yFn, idx) => monotonePath(g.pts.map((p) => [g.x(p[0]), yFn(p[idx])]));
    const flowPath = line(g.yF, 2);
    const first = g.pts[0];
    const last = g.pts[g.pts.length - 1];
    svg.appendChild(
      svgEl("path", {
        d: `${flowPath}L${g.x(last[0]).toFixed(1)},${base}L${g.x(first[0]).toFixed(1)},${base}Z`,
        fill: "var(--primary-color)",
        "fill-opacity": 0.12,
        stroke: "none",
      })
    );
    svg.appendChild(
      svgEl("path", {
        d: line(g.yW, 1),
        fill: "none",
        stroke: "var(--secondary-text-color)",
        "stroke-width": 1.5,
        "stroke-dasharray": "4 3",
        "stroke-linejoin": "round",
      })
    );
    svg.appendChild(
      svgEl("path", {
        d: flowPath,
        fill: "none",
        stroke: "var(--primary-color)",
        "stroke-width": 2.25,
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
      })
    );
    if (brew.trend && brew.trend.length) {
      svg.appendChild(
        svgEl("path", {
          d: monotonePath(brew.trend.map((p) => [g.x(p[0]), g.yF(p[1])])),
          fill: "none",
          stroke: "var(--primary-color)",
          "stroke-width": 1.5,
          "stroke-dasharray": "1 4",
          "stroke-linejoin": "round",
          "stroke-linecap": "round",
        })
      );
    }

    this._renderThrottle(svg, g, brew, last[0]);
    if (brew.live) {
      // "Now" marker at the newest flow point.
      svg.appendChild(
        svgEl("circle", {
          cx: g.x(last[0]),
          cy: g.yF(last[2]),
          r: 4,
          fill: "var(--primary-color)",
          stroke: "var(--card-background-color, var(--ha-card-background))",
          "stroke-width": 2,
        })
      );
    }
    if (this._hover && !brew.live) {
      const [t, w, f] = this._hover;
      const xh = g.x(t);
      svg.appendChild(
        svgEl("line", {
          x1: xh,
          x2: xh,
          y1: PAD.top,
          y2: base,
          stroke: "var(--primary-text-color)",
          "stroke-width": 1,
          opacity: 0.35,
        })
      );
      svg.appendChild(
        svgEl("circle", {
          cx: xh,
          cy: g.yF(f),
          r: 4,
          fill: "var(--primary-color)",
          stroke: "var(--card-background-color, var(--ha-card-background))",
          "stroke-width": 2,
        })
      );
      svg.appendChild(
        svgEl("circle", {
          cx: xh,
          cy: g.yW(w),
          r: 3,
          fill: "var(--secondary-text-color)",
        })
      );
      const tp = trendAt(brew.trend, t);
      if (tp) {
        svg.appendChild(
          svgEl("circle", { cx: xh, cy: g.yF(tp[1]), r: 3, fill: "var(--primary-color)" })
        );
      }
      const pump = this._pumpAt(t);
      if (pump != null) {
        svg.appendChild(
          svgEl("circle", {
            cx: xh,
            cy: this._bandY(g)(pump),
            r: 3,
            fill: PUMP_COLOR,
            "data-role": "pump-hover",
          })
        );
      }
    }
    box.appendChild(svg);
  }

  // Pump power band (step line, 0-100 %) under the plot and the target
  // shot time marker. Colours from theme variables only.
  _renderThrottle(svg, g, brew, tLast) {
    const view = this._chartThrottle();
    if (!view) return;
    const accent = "var(--accent-color, var(--primary-text-color))";
    if (view.targetT != null && view.targetT > 0 && view.targetT <= g.tMax) {
      const xt = g.x(view.targetT);
      svg.appendChild(
        svgEl("line", {
          x1: xt,
          x2: xt,
          y1: PAD.top,
          y2: PAD.top + g.plotH + (g.band ? g.band - 2 : 0),
          stroke: accent,
          "stroke-width": 1,
          "stroke-dasharray": "6 3",
          opacity: 0.8,
          "data-role": "target-time",
        })
      );
    }
    if (!g.band) return;
    const top = PAD.top + g.plotH + BAND_GAP;
    const h = g.band - BAND_GAP - 2;
    const yP = this._bandY(g);
    svg.appendChild(
      svgEl("line", {
        x1: PAD.left,
        x2: PAD.left + g.plotW,
        y1: top + h,
        y2: top + h,
        stroke: "var(--divider-color)",
        "stroke-width": 1,
      })
    );
    const label = svgEl("text", {
      x: PAD.left + g.plotW + 6,
      y: top + 8,
      "text-anchor": "start",
      "font-size": 9,
      fill: "var(--secondary-text-color)",
    });
    label.textContent = "100%";
    svg.appendChild(label);
    const pts = this._pumpSteps(view, brew, g, tLast);
    if (!pts.length) return;
    const d = pts
      .map((p, i) => `${i ? "L" : "M"}${g.x(Math.max(0, p[0])).toFixed(1)},${yP(p[1]).toFixed(1)}`)
      .join("");
    svg.appendChild(
      svgEl("path", {
        d,
        fill: "none",
        stroke: PUMP_COLOR,
        "stroke-width": 1.5,
        "stroke-dasharray": view.observe ? "3 3" : "none",
        "stroke-linejoin": "round",
        "data-role": "pump-power",
      })
    );
  }

  // y of a pump power (0-100 %) in the band.
  _bandY(g) {
    const top = PAD.top + g.plotH + BAND_GAP;
    const h = g.band - BAND_GAP - 2;
    return (d) => top + h - (Math.max(0, Math.min(100, d)) / 100) * h;
  }

  _onPointer(ev) {
    if (this._live || this._readyView()) return;
    const brew = this._chartBrew();
    if (!brew || !(brew.profile || []).length) return;
    const g = this._geometry(brew);
    const rect = this._chartBox.getBoundingClientRect();
    const t = ((ev.clientX - rect.left - PAD.left) / g.plotW) * g.tMax;
    let best = g.pts[0];
    for (const p of g.pts) {
      if (Math.abs(p[0] - t) < Math.abs(best[0] - t)) best = p;
    }
    if (this._hover === best) return;
    this._hover = best;
    this._renderChart();
    this._renderLegend();
  }
}

class DifluidBrewCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    const s = STRINGS[lang(this._hass)];
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (schema) =>
        ({
          device_id: s.device,
          chart_height: s.chart_height,
          expand_when_active: s.expand_when_active,
          flow_smoothing: s.flow_smoothing,
        }[schema.name] || s.card_title);
      this._form.computeHelper = (schema) =>
        ({
          chart_height: s.chart_height_helper,
          expand_when_active: s.expand_when_active_helper,
          flow_smoothing: s.flow_smoothing_helper,
        }[schema.name]);
      this._form.addEventListener("value-changed", (ev) => {
        const value = { ...ev.detail.value };
        for (const k of Object.keys(value)) {
          if (value[k] === "" || value[k] === undefined || value[k] === null) delete value[k];
        }
        // "320" from the text field -> 320 in the YAML.
        if (typeof value.chart_height === "string" && /^\s*\d+\s*$/.test(value.chart_height)) {
          value.chart_height = Number(value.chart_height);
        }
        this._config = { type: this._config.type, ...value };
        this.dispatchEvent(
          new CustomEvent("config-changed", {
            detail: { config: this._config },
            bubbles: true,
            composed: true,
          })
        );
      });
      this.appendChild(this._form);
    }
    this._form.schema = [
      { name: "device_id", selector: { device: { integration: DOMAIN } } },
      { name: "title", selector: { text: {} } },
      { name: "chart_height", selector: { text: {} } },
      { name: "expand_when_active", selector: { boolean: {} } },
      {
        name: "flow_smoothing",
        selector: { number: { min: 0, max: FLOW_SMOOTHING_MAX, step: 0.5, mode: "box", unit_of_measurement: "s" } },
      },
    ];
    this._form.hass = this._hass;
    // The text field shows numbers as strings.
    const data = { ...this._config };
    if (typeof data.chart_height === "number") data.chart_height = String(data.chart_height);
    this._form.data = data;
  }
}

// ------------------------------------------------- profile preview feature
//
// Tile feature "custom:difluid-profile-preview" (0.7.0b3) for the pump
// profile select of this integration: the selected profile's pump power
// course as a small graph; for the adaptive throttle profile (x_throttle
// "target_time", the built-in Zielzeit) the target shot time number of the
// same scale as − value + buttons instead. The definition comes from the
// websocket command difluid_scale/profile (built-in and imported alike).

// A last phase whose cap is longer than this runs "until the shot ends"
// (built-ins: 120 s, longer than any espresso; the auto-stop ends it).
const PREVIEW_OPEN_PHASE = 60; // s
const PREVIEW_SAMPLES = 12; // points per eased transition
const PREVIEW_TAIL_MIN = 4; // s, open end drawn after the defined part
const PREVIEW_TAIL_SHARE = 0.25; // of the defined part
// Layout (px): end criteria chips over the graph, the graph, the phase
// names under it; the brew ratio row under everything.
const PREVIEW_CHIP_H = 14;
const PREVIEW_GRAPH_H = 36;
const PREVIEW_NAMES_H = 12;
const PREVIEW_LABEL_PAD = 2; // px between neighbouring names
const PREVIEW_LABEL_MIN = 20; // px: narrower sections get no name (< ~3 characters)
const PREVIEW_CHAR_W = 5.6; // px, estimated mean character width at 10 px
const PREVIEW_CHIP_PAD = 12; // px, a chip's horizontal padding (both sides)
const PREVIEW_CHIP_GAP = 3; // px, at least between two chips
const PREVIEW_RATIO_W = 156; // px, a compact − value + input
const PREVIEW_ROW_H = 32; // px, a labelled input row
const PREVIEW_TOP = 4; // px over the tile's feature gap (12): room under the dropdown
const PREVIEW_BLOCK_GAP = 16; // px between the graph (or the main row) and the ratio row
const PREVIEW_RETRY_MS = 10000; // first retry after a failed fetch
const PAUSE_MIN_W = 6; // px, the narrowest drawn pause
const PREVIEW_RETRY_MAX_MS = 300000; // longest pause between retries

// Transition curve 0..1 -> 0..1 (profiles.ease).
function previewEase(kind, x) {
  x = Math.min(1, Math.max(0, x));
  if (kind === "ease-in") return x * x;
  if (kind === "ease-out") return 1 - (1 - x) ** 2;
  if (kind === "ease-in-out") return 3 * x * x - 2 * x * x * x;
  if (kind === "linear") return x;
  return 1;
}

// A profile power on the preview's y axis (1.0.0b2): profile % 0-100,
// where 0 % is the pump minimum (the engine scales it onto [F, 100]); a
// pause (pump off) is no power and drawn apart.
function previewPower(value) {
  return Math.min(100, Math.max(0, Number(value) || 0));
}

// A flow phase's place on the profile % axis (1.0.0b2, decision U1): the
// flow's share of the flow at 100 %, flow / fullFlow x 100, 0-100 %. The
// pump model works in profile % too (the flow is ~0 at 0 % = the pump
// minimum), so no pump minimum term.
function previewFlowLevel(flow, fullFlow) {
  return Math.min(100, Math.max(0, (Number(flow) / fullFlow) * 100));
}

// What ends a phase, for its chip (tile and editor alike): the exit
// targets in their order — weight = the cup weight the scale shows (net,
// after the tare), flow = the scale flow (after the first drops), ratio =
// x the brew's dose as "1 : x"; "≤" before a weight or ratio exit that ends
// the phase when the value falls to it, "≥"/"≤" before a flow — then the
// duration, which ends it at the latest. ``num`` formats a number.
// The exits that end the shot (1.0.0b3, profiles.stop_exits): the
// last phase's "≥" weight and ratio exits, the auto-stop's target instead
// of the Brew Ratio. From the definition's ``stop_exits``, else from its
// last phase (a definition from an older integration has none: []).
function stopExits(profile) {
  if (!profile) return [];
  if (Array.isArray(profile.stop_exits)) return profile.stop_exits;
  const phases = Array.isArray(profile.phases) ? profile.phases : [];
  const last = phases[phases.length - 1];
  return ((last && last.targets) || [])
    .filter((t) => (t.type === "volumetric" || t.type === "ratio") && (t.operator || "gte") === "gte")
    .map((t) => ({ type: t.type, value: t.value }));
}

// A stop exit is one of ``exits`` (same type and value).
function isStopExit(tg, exits) {
  return (tg.operator || "gte") === "gte"
    && exits.some((e) => e.type === tg.type && Number(e.value) === Number(tg.value));
}

// "1 : 2.7", "40 g", both joined with ``or``.
function stopTargetText(exits, num, or) {
  return exits
    .map((e) => (e.type === "ratio" ? `1 : ${num(Number(e.value))}` : `${num(Number(e.value))} g`))
    .join(` ${or} `);
}

function previewCriteria(ph, num) {
  const out = [];
  for (const tg of ph.targets || []) {
    const lte = tg.operator === "lte";
    const v = Number(tg.value);
    if (tg.type === "volumetric") out.push(`${lte ? "≤ " : ""}${num(v)} g`);
    else if (tg.type === "flow") out.push(`${lte ? "≤" : "≥"} ${num(v)} g/s`);
    else if (tg.type === "ratio") out.push(`${lte ? "≤ " : ""}1 : ${num(v)}`);
  }
  if (ph.duration != null) out.push(`${num(ph.duration)} s`);
  return out;
}

// Profile definition (websocket difluid_scale/profile) -> what the feature
// shows. {kind: "target"} for the adaptive throttle profile; null without
// phases; else {kind: "graph", segments, phases, defined, tMax}. Segments:
// {type: "line", pts: [[t, %]], dashed, fade} or {type: "open", t0, t1,
// fade} (a range where the power is not fixed: 0-100 % open). Rules (what
// the engine does, nothing invented):
// - phases in order, each from the power at its start; transitions sampled
//   with their curve, cut at the phase end;
// - a power phase is drawn to its cap, solid also with exit targets
//   (1.0.0b5: every phase has an exit, at least its duration); only a
//   pause's frame and a flow phase's edge are dashed for exits;
// - a flow phase: the controller sets the power live: an open range over
//   the full height; a transition starting after it starts from an unknown
//   power: open as well until it ends;
// - the last phase with a cap over PREVIEW_OPEN_PHASE runs until the shot
//   ends: drawn to the end of its transition, then an open end that fades
//   out (schematic length, not a time); after a shorter last phase the
//   pump goes back to 100 %, also as an open end.
// ``defined``: where the defined part ends (s; the open end follows);
// ``phases``: [{name, t0, t1}] per profile phase, for the labels on the
// x axis. A phase includes its own transition (the engine runs a phase's
// transition from the phase start: ProfileRun._transition); the open last
// phase runs to the end of the drawing; the return to 100 % after a short
// last phase is no phase (not in the list). ``targets`` (exit targets)
// and ``duration`` (s; null for the open last phase): its end criteria;
// ``open``: the last phase runs until the shot ends. Open segments of a
// flow phase carry its target ``flow`` (g/s).
// 1.0.0, ``fullFlow`` (g/s, the measured flow at 100 %; optional): a flow
// phase is drawn at ``level`` (previewFlowLevel, profile %) on the power
// axis (open segments carry it), and transitions into and out of flow
// phases are drawn like power transitions. Without it flow phases stay
// over the full height and those transitions are not drawn.
// 1.0.0b2: the y axis is profile % (0 % = the pump minimum ``pumpMin``,
// physical %); a pause (``pause``: pump off) is a {type: "pause", t0, t1}
// segment, drawn apart from a 0 % line; a transition into a pause runs to
// 0 % first, one out of it starts at 0 %.
// The drawing is in profile % and needs no pump minimum.
function profilePreview(profile, fullFlow = null) {
  if (!profile || !Array.isArray(profile.phases) || !profile.phases.length) return null;
  if (profile.throttle === "target_time") return { kind: "target" };
  const cal = Number.isFinite(Number(fullFlow)) && Number(fullFlow) > 0 ? Number(fullFlow) : null;
  const segments = [];
  let t = 0;
  let prev = 100; // the engine's start power; null: unknown (after a flow phase)
  let tail = null; // {type: "line", value} | {type: "open"}
  let prevPause = false; // the phase before was a pause (pump off)
  const phases = profile.phases;
  const labels = [];
  for (let i = 0; i < phases.length; i++) {
    const ph = phases[i];
    const last = i === phases.length - 1;
    const isFlow = ph.flow != null;
    const hasTargets = Array.isArray(ph.targets) && ph.targets.length > 0;
    const open = last && ph.duration > PREVIEW_OPEN_PHASE;
    const span = open ? null : Number(ph.duration);
    labels.push({
      name: typeof ph.name === "string" && ph.name.trim() ? ph.name.trim() : `Phase ${i + 1}`,
      t0: t,
      t1: open ? null : t + span, // null: to the end of the drawing
      // End criteria (ProfileRun._exit): the exit targets, whichever is
      // met first, and the duration, a maximum beside targets. The open
      // last phase's cap is no criterion (it runs until the shot ends).
      targets: hasTargets ? ph.targets.map((tg) => ({ ...tg })) : [],
      duration: open ? null : Number(ph.duration),
      open, // runs until the shot ends (at the target weight)
      flow: isFlow ? Number(ph.flow) : null, // a flow phase's target (g/s)
    });
    if (isFlow && cal != null) {
      // Calibrated: the flow's place on the power axis, reached by the
      // phase's transition like a power.
      const level = previewFlowLevel(ph.flow, cal);
      const td = ph.transition === "instant" || !ph.transition ? 0 : Number(ph.transition_duration) || 0;
      const tdEff = span == null ? td : Math.min(td, span);
      let start = t;
      if (prev != null && tdEff > 0) {
        const pts = [[t, prev]];
        for (let k = 1; k <= PREVIEW_SAMPLES; k++) {
          const x = (k / PREVIEW_SAMPLES) * tdEff;
          pts.push([t + x, prev + (level - prev) * previewEase(ph.transition, x / td)]);
        }
        segments.push({ type: "line", pts, dashed: false, fade: false });
        start = t + tdEff;
      } else if (prev != null && prev !== level) {
        segments.push({ type: "line", pts: [[t, prev], [t, level]], dashed: false, fade: false });
      }
      if (open) {
        t = start;
        tail = { type: "open", flow: ph.flow, level };
      } else {
        if (t + span > start) {
          segments.push({ type: "open", t0: start, t1: t + span, fade: false, dashed: hasTargets, flow: ph.flow, level });
        }
        t += span;
        if (last) tail = { type: "line", value: 100 };
      }
      prev = level;
      prevPause = false;
      continue;
    }
    if (isFlow) {
      if (open) {
        tail = { type: "open", flow: ph.flow };
      } else {
        segments.push({ type: "open", t0: t, t1: t + span, fade: false, dashed: hasTargets, flow: ph.flow });
        t += span;
        if (last) tail = { type: "line", value: 100 };
      }
      prev = null;
      prevPause = false;
      continue;
    }
    const pause = ph.pause === true;
    const goal = pause ? 0 : previewPower(ph.power);
    const td = ph.transition === "instant" || !ph.transition ? 0 : Number(ph.transition_duration) || 0;
    const tdEff = span == null ? td : Math.min(td, span);
    if (pause) {
      // Pump off: a transition first runs to 0 % (the engine turns the
      // pump off at its end), then the pause.
      let start = t;
      if (prevPause) {
        // Pause after a pause: the pump stays off (no ramp to 0 %).
      } else if (prev != null && tdEff > 0) {
        const pts = [[t, prev]];
        for (let k = 1; k <= PREVIEW_SAMPLES; k++) {
          const xx = (k / PREVIEW_SAMPLES) * tdEff;
          pts.push([t + xx, previewPower(prev + (0 - prev) * previewEase(ph.transition, xx / td))]);
        }
        segments.push({ type: "line", pts, dashed: false, fade: false });
        start = t + tdEff;
      } else if (prev == null && tdEff > 0) {
        segments.push({ type: "open", t0: t, t1: t + tdEff, fade: false, dashed: false });
        start = t + tdEff;
      } else if (prev != null && prev !== 0) {
        segments.push({ type: "line", pts: [[t, prev], [t, 0]], dashed: false, fade: false });
      }
      if (open) {
        t = start;
        tail = { type: "pause" };
      } else {
        t += span;
        if (t > start) segments.push({ type: "pause", t0: start, t1: t, fade: false, dashed: hasTargets });
        if (last) tail = { type: "line", value: 100 };
      }
      prev = 0; // out of a pause: from 0 % (the pump minimum)
      prevPause = true;
      continue;
    }
    prevPause = false;
    let pts;
    if (prev == null) {
      // From an unknown power: open until the transition's end.
      if (tdEff > 0) {
        segments.push({ type: "open", t0: t, t1: t + tdEff, fade: false, dashed: false });
      }
      const v = tdEff > 0 && tdEff < td ? null : goal; // cut transition: still unknown
      pts = v == null ? null : [[t + tdEff, v]];
    } else {
      pts = [[t, prev]];
      if (tdEff > 0) {
        for (let k = 1; k <= PREVIEW_SAMPLES; k++) {
          const x = (k / PREVIEW_SAMPLES) * tdEff;
          const v = prev + (goal - prev) * previewEase(ph.transition, x / td);
          pts.push([t + x, previewPower(v)]);
        }
      } else {
        pts.push([t, goal]);
      }
    }
    const value = pts ? pts[pts.length - 1][1] : null;
    if (open) {
      t += tdEff;
      tail = value == null ? { type: "open" } : { type: "line", value };
    } else {
      t += span;
      // (Without pts the transition from an unknown power fills the
      // whole phase: already open.)
      if (pts) pts.push([t, value]);
      if (last) tail = { type: "line", value: 100 };
    }
    if (pts && (pts[pts.length - 1][0] > pts[0][0] || pts.some((p) => p[1] !== pts[0][1]))) {
      // 1.0.0b5 (decision 2026-11-28): a power phase is always solid, also
      // with exits (every phase has one, at least its duration); drawn to
      // its cap.
      segments.push({ type: "line", pts, dashed: false, fade: false });
    }
    prev = value;
  }
  const defined = t;
  const len = Math.max(PREVIEW_TAIL_MIN, defined * PREVIEW_TAIL_SHARE);
  if (tail.type === "open") {
    segments.push({ type: "open", t0: defined, t1: defined + len, fade: true, dashed: false, flow: tail.flow ?? null, level: tail.level ?? null });
  } else if (tail.type === "pause") {
    segments.push({ type: "pause", t0: defined, t1: defined + len, fade: true, dashed: false });
  } else {
    const from = prev == null ? tail.value : prev;
    segments.push({
      type: "line",
      pts: [[defined, from], [defined, tail.value], [defined + len, tail.value]],
      dashed: false,
      fade: true,
    });
  }
  const tMax = defined + len;
  for (const l of labels) if (l.t1 == null) l.t1 = tMax;
  return { kind: "graph", segments, phases: labels, defined, tMax };
}

// The drawing of a profile preview (profilePreview) in an SVG, shared by
// the profile preview feature and the profile editor: lines for set
// powers (solid, 1.0.0b5; fading at the open end),
// hatched areas where the power is open (a flow phase: from the axis up to
// its ``level`` when the flow at 100 % is known, else the full height),
// with the target flow in the middle where it fits. opts: x(t), y(%),
// top, bottom, H (px), num(v) for the flow label, color (default the pump
// colour).
function previewArt(preview, opts) {
  const { x, y, top, bottom, H, num } = opts;
  const color = opts.color || PUMP_COLOR;
  const last = preview.segments[preview.segments.length - 1];
  const span = last.type === "open" || last.type === "pause";
  const tailT0 = span ? last.t0 : last.pts[0][0];
  const tailT1 = span ? last.t1 : last.pts[last.pts.length - 1][0];
  const marks = preview.segments.map((seg) => {
    if (seg.type === "pause") {
      // Pump off (1.0.0b2): a dotted line on the axis and an unfilled
      // band above it, never a solid 0 % line (that is the pump minimum).
      // Very short pauses stay visible: at least PAUSE_MIN_W px wide,
      // centred on their place.
      const xa = x(seg.t0);
      const wa = Math.max(0, x(seg.t1) - xa);
      const w = Math.max(wa, PAUSE_MIN_W);
      const x0 = xa - (w - wa) / 2;
      const yb = bottom;
      const mask = seg.fade ? ' mask="url(#difluid-fade-mask)"' : "";
      // May end early (exits): its frame dashed like the other phases'
      // uncertain lines and stronger.
      const frame = seg.dashed
        ? 'stroke-opacity="0.7" stroke-width="1" stroke-dasharray="4 3"'
        : 'stroke-opacity="0.35" stroke-width="1" stroke-dasharray="2 3"';
      return `<g data-role="pause"${seg.dashed ? ' data-uncertain="true"' : ""}${mask}>`
        + `<rect x="${x0.toFixed(1)}" y="${top.toFixed(1)}" width="${w.toFixed(1)}" height="${Math.max(0, yb - top).toFixed(1)}" fill="none" stroke="${color}" ${frame}></rect>`
        + `<line x1="${x0.toFixed(1)}" x2="${(x0 + w).toFixed(1)}" y1="${yb.toFixed(1)}" y2="${yb.toFixed(1)}" stroke="${color}" stroke-width="2" stroke-dasharray="1 4" stroke-linecap="round"></line>`
        + `</g>`;
    }
    if (seg.type === "open") {
      const x0 = x(seg.t0);
      const w = Math.max(0, x(seg.t1) - x0);
      const y0 = seg.level != null ? y(seg.level) : top;
      const h = Math.max(0, bottom - y0);
      const mask = seg.fade ? ' mask="url(#difluid-fade-mask)"' : "";
      const edge = seg.dashed
        ? `<rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" fill="none" stroke="${color}" stroke-width="1" stroke-dasharray="4 3"></rect>`
        : "";
      // The level as a line on top of a calibrated flow phase.
      const levelLine = seg.level != null
        ? `<line x1="${x0.toFixed(1)}" x2="${(x0 + w).toFixed(1)}" y1="${y0.toFixed(1)}" y2="${y0.toFixed(1)}" stroke="${color}" stroke-width="2" data-role="flow-level"></line>`
        : "";
      const flowText = seg.flow != null ? `${num(seg.flow)} g/s` : "";
      // In the middle of the area; above it when the area is too low.
      const ty = h >= 14 ? (y0 + bottom) / 2 + 3.5 : Math.max(top + 8, y0 - 3);
      const label = flowText && flowText.length * PREVIEW_CHAR_W + 8 <= w
        ? `<text x="${(x0 + w / 2).toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="middle" data-role="flow-target">${escapeHtml(flowText)}</text>`
        : "";
      return `<g data-role="${seg.fade ? "open-end" : "open"}"${seg.level != null ? ` data-level="${seg.level.toFixed(1)}"` : ""}${mask}>`
        + `<rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" fill="${color}" fill-opacity="0.15"></rect>`
        + `<rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" fill="url(#difluid-hatch)"></rect>`
        + `${edge}${levelLine}</g>${label}`;
    }
    const d = seg.pts
      .map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`)
      .join("");
    const stroke = seg.fade ? "url(#difluid-fade)" : color;
    const dash = seg.dashed ? ' stroke-dasharray="4 3"' : "";
    const role = seg.fade ? "end" : seg.dashed ? "uncertain" : "fixed";
    return `<path d="${d}" fill="none" stroke="${stroke}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"${dash} data-role="${role}"></path>`;
  }).join("");
  const x0 = x(tailT0).toFixed(1);
  const x1 = x(tailT1).toFixed(1);
  const defs = `<defs>
            <linearGradient id="difluid-fade" gradientUnits="userSpaceOnUse" x1="${x0}" y1="0" x2="${x1}" y2="0">
              <stop offset="0" style="stop-color: ${color}; stop-opacity: 1"></stop>
              <stop offset="1" style="stop-color: ${color}; stop-opacity: 0"></stop>
            </linearGradient>
            <mask id="difluid-fade-mask" maskUnits="userSpaceOnUse" style="mask-type: alpha">
              <rect x="${x0}" y="0" width="${Math.max(0, x1 - x0).toFixed(1)}" height="${H}" fill="url(#difluid-fade)"></rect>
            </mask>
            <pattern id="difluid-hatch" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="6" stroke="${color}" stroke-width="1.5" stroke-opacity="0.6"></line>
            </pattern>
          </defs>`;
  return { defs, marks };
}

// Whether a card context is this integration's pump profile select.
function isProfileSelect(hass, context) {
  const id = context && context.entity_id;
  if (!hass || !id || !id.startsWith("select.")) return false;
  const ent = hass.entities && hass.entities[id];
  if (!ent || ent.platform !== DOMAIN) return false;
  if (ent.translation_key != null) return ent.translation_key === "pump_profile";
  // Without the translation key: the select's own attribute (a key, not a
  // display name).
  const st = hass.states && hass.states[id];
  return !!(st && st.attributes && "first_drop_deadline" in st.attributes);
}

// Candidates for the bean select of the scale a card context belongs to,
// from the entity registry only (no states; ``findBeanSelect`` picks from
// them): an explicit ``entity`` from the feature config (a select or
// input_select), otherwise this integration's selects with the translation
// key "bean" on the context entity's device.
function beanCandidates(hass, context, config) {
  if (!hass) return [];
  if (config && config.entity) {
    const id = String(config.entity);
    return id.startsWith("select.") || id.startsWith("input_select.") ? [id] : [];
  }
  const id = context && context.entity_id;
  const own = id && hass.entities && hass.entities[id];
  if (!own || !own.device_id) return [];
  return Object.keys(hass.entities)
    .filter((eid) => {
      const e = hass.entities[eid];
      return eid.startsWith("select.") && e && e.platform === DOMAIN && e.translation_key === "bean"
        && e.device_id === own.device_id;
    })
    .sort();
}

// This integration's selects with translation key ``key`` on the device of
// a card context's entity (0.9.0: the recipe select), from the registry.
// Cached per registry object (it changes only when the registry does).
const SIBLING_CACHE = new WeakMap();
function siblingSelects(hass, context, key, domain = "select") {
  const id = context && context.entity_id;
  const own = id && hass && hass.entities && hass.entities[id];
  if (!own || !own.device_id) return [];
  let byKey = SIBLING_CACHE.get(hass.entities);
  if (!byKey) {
    byKey = new Map();
    SIBLING_CACHE.set(hass.entities, byKey);
  }
  const cacheKey = `${own.device_id}\u0000${domain}\u0000${key}`;
  if (!byKey.has(cacheKey)) {
    byKey.set(cacheKey, Object.keys(hass.entities)
      .filter((eid) => {
        const e = hass.entities[eid];
        return eid.startsWith(`${domain}.`) && e && e.platform === DOMAIN && e.translation_key === key
          && e.device_id === own.device_id;
      })
      .sort());
  }
  return byKey.get(cacheKey);
}

// The recipe select of the scale a card context belongs to (0.9.0), or
// null.
function findRecipeSelect(hass, context) {
  return pickBean(hass, siblingSelects(hass, context, "recipe"));
}

// The grind setting number of the scale a card context belongs to
// (1.0.0b5), or null (an older integration without it).
function findGrindNumber(hass, context) {
  return pickBean(hass, siblingSelects(hass, context, "grind_setting", "number"));
}

// The dose number of the scale a card context belongs to (1.0.0b8: the
// dose a brew gets when none was weighed), or null (an older integration).
function findDoseNumber(hass, context) {
  return pickBean(hass, siblingSelects(hass, context, "fallback_dose", "number"));
}

// Decimals of a number (at most 3), e.g. 0.5 -> 1, 14 -> 0.
function grindDecimals(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return 0;
  const text = n.toFixed(3).replace(/0+$/, "");
  const dot = text.indexOf(".");
  return dot < 0 ? 0 : text.length - dot - 1;
}

// A grind setting as text: as many decimals as the step (or the value
// itself, if it has more): step 1 -> "14", step 0.5 -> "14.5" / "14.0".
function formatGrind(value, step, language) {
  const d = Math.max(grindDecimals(step), grindDecimals(value));
  return Number(value).toLocaleString(language, { minimumFractionDigits: d, maximumFractionDigits: d });
}

// The value after − on the range's minimum (1.0.0b8, decision
// 2026-11-28): no value ("—"), sent with the service ``clear_value``.
const STEP_CLEAR = "clear";

// The grind setting (or dose) after a − (dir -1) or + (dir 1) tap
// (1.0.0b5), STEP_CLEAR (1.0.0b8: − on the minimum clears it) or null
// (nothing to do). ``value`` null (not set): + gives ``start`` if given
// (1.0.0b8, the dose: the last brew's), else the range's minimum; − does
// nothing (decision 2026-11-28, fix round 2). Outside the range: the first tap towards it lands
// on its edge, away from it nothing. Else one step on the grid from min,
// stopped at the maximum.
function grindStep(value, dir, min, max, step, start = null) {
  const lo = Number(min);
  const hi = Number(max);
  const st = Number(step) > 0 ? Number(step) : 1;
  const fix = (v) => Number(v.toFixed(6));
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi < lo) return null;
  if (value == null || !Number.isFinite(Number(value))) {
    if (dir < 0) return null;
    const s0 = start == null || start === "" ? NaN : Number(start);
    return Number.isFinite(s0) ? fix(Math.min(hi, Math.max(lo, s0))) : fix(lo);
  }
  const v = Number(value);
  if (dir < 0 && Math.abs(v - lo) < 1e-9) return STEP_CLEAR;
  if (v > hi) return dir < 0 ? fix(hi) : null;
  if (v < lo) return dir > 0 ? fix(lo) : null;
  // The next grid point in that direction (an off-grid value: the
  // neighbouring one, not one further).
  const k = (v - lo) / st;
  let next = lo + (dir > 0 ? Math.floor(k + 1e-9) + 1 : Math.ceil(k - 1e-9) - 1) * st;
  next = fix(Math.min(hi, Math.max(lo, next)));
  return next === v ? null : next;
}

// Where the settings differ from the chosen recipe (the recipe select's
// ``modified_fields``): a Set, empty without a recipe select.
function recipeModified(hass, context) {
  const id = findRecipeSelect(hass, context);
  const st = id ? hass.states[id] : null;
  const fields = st && st.attributes && Array.isArray(st.attributes.modified_fields)
    ? st.attributes.modified_fields : [];
  return new Set(fields);
}

// The first candidate with a state, or null.
function pickBean(hass, candidates) {
  const states = hass && hass.states;
  return (states && candidates.find((eid) => states[eid])) || null;
}

// The bean select of the scale a card context belongs to, or null.
function findBeanSelect(hass, context, config) {
  return pickBean(hass, beanCandidates(hass, context, config));
}

// Whether a bean select only offers "none" (no bean profiles yet: the
// integration's placeholder option). Unavailable (no options): false.
function beanNoneOnly(stateObj) {
  const opts = stateObj && stateObj.attributes && stateObj.attributes.options;
  return Array.isArray(opts) && !opts.some((o) => o !== "none");
}

// Hides a tile feature completely: its own host and the hui-card-feature
// wrapper around it (else the wrapper stays a grid/flex item and the card
// features' gap leaves an empty row). The wrapper's display is put back on
// showing again, on leaving it, or without a wrapper nothing else changes.
// shown: the host's display while visible.
function setFeatureHidden(el, hidden, shown = "") {
  el._featureHidden = hidden;
  el._featureShown = shown;
  if (el.style) el.style.display = hidden ? "none" : shown;
  const root = el.getRootNode ? el.getRootNode() : null;
  const host = root && root.host;
  const wrap = host && host.localName === "hui-card-feature" && host.style ? host : null;
  if (el._hiddenWrap && el._hiddenWrap !== wrap) restoreFeatureWrapper(el);
  if (!wrap) return;
  if (hidden && el._hiddenWrap !== wrap) {
    el._wrapDisplay = wrap.style.display;
    wrap.style.display = "none";
    el._hiddenWrap = wrap;
  } else if (!hidden && el._hiddenWrap === wrap) {
    restoreFeatureWrapper(el);
  }
}

function restoreFeatureWrapper(el) {
  if (!el._hiddenWrap) return;
  el._hiddenWrap.style.display = el._wrapDisplay || "";
  el._hiddenWrap = null;
  el._wrapDisplay = undefined;
}

// Places the end criteria chips: each centred on its x, kept inside
// [0, width]; overlapping neighbours are moved apart (each by half the
// overlap, inside the edges), but never further than half their width
// from their border. What does not fit that way is left out whole, never
// shortened (a chip without its duration would claim the phase ends only
// at its exit): first the end chip (``end``: the shot's end), then the
// latest chip that is still in conflict. items: [{x, parts, end?}] in x
// order.
// Chip items of a preview (shared by the tile and the editor): at every
// phase end the criteria that end it; at the right end an open last
// phase's own exits and, when the auto-stop has a target (``target``), the
// shot's end: the generic target weight, or (1.0.0b3) the profile's own
// target ``stopText(stop)`` when its last phase ends the shot (``stop``:
// its stop exits, which then leave the last phase's own chip). A closed
// last phase (a maximum of up to 60 s) carries that target in its own chip
// ("Target 1 : 3 / 60 s"): one chip at its end, not two that would collide.
function previewChipItems(preview, x, o) {
  const items = [];
  const last = [];
  const stop = o.target && Array.isArray(o.stop) ? o.stop : [];
  const n = preview.phases.length;
  let merged = false;
  preview.phases.forEach((ph, i) => {
    const isLast = stop.length && i === n - 1;
    const own = isLast
      ? { ...ph, targets: (ph.targets || []).filter((tg) => !isStopExit(tg, stop)) }
      : ph;
    if (ph.open) last.push(...o.criteria(own));
    else if (isLast) {
      items.push({ x: x(ph.t1), parts: [o.stopText(stop), ...o.criteria(own)] });
      merged = true;
    } else items.push({ x: x(ph.t1), parts: o.criteria(own) });
  });
  if (o.target && !merged) last.push(stop.length ? o.stopText(stop) : o.targetWeight);
  if (last.length) items.push({ x: x(preview.tMax), parts: last, end: true });
  return items.filter((it) => it.parts.length);
}

function layoutChips(items, width) {
  const chips = items.map((it) => ({
    x: it.x, end: !!it.end, text: it.parts.join(" / "),
    width: it.parts.join(" / ").length * PREVIEW_CHAR_W + PREVIEW_CHIP_PAD,
  }));
  for (;;) {
    if (!chips.length) return [];
    const placed = chips.map((c) => ({ ...c, left: Math.min(Math.max(0, c.x - c.width / 2), width - c.width) }));
    // Overlapping neighbours share the move (half each), inside the edges,
    // until nothing overlaps (or nothing moves any more).
    for (let round = 0; round < 100; round++) {
      let moved = false;
      for (let i = 1; i < placed.length; i++) {
        const a = placed[i - 1];
        const b = placed[i];
        const overlap = a.left + a.width + PREVIEW_CHIP_GAP - b.left;
        if (overlap <= 1e-6) continue;
        const aLeft = Math.max(0, a.left - overlap / 2);
        const bLeft = Math.min(width - b.width, b.left + overlap / 2);
        if (aLeft !== a.left || bLeft !== b.left) moved = true;
        a.left = aLeft;
        b.left = bLeft;
      }
      if (!moved) break;
    }
    const overlaps = (i) => i > 0
      && placed[i - 1].left + placed[i - 1].width + PREVIEW_CHIP_GAP - placed[i].left > 1e-6;
    const bad = placed.map((c, i) => c.left < -1e-6 || c.width > width + 1e-6 || overlaps(i)
      || Math.abs(c.left + c.width / 2 - c.x) > c.width / 2 + 1e-6);
    if (!bad.some(Boolean)) {
      return placed.map((c) => ({ text: c.text, left: Math.max(0, c.left), width: c.width, x: c.x }));
    }
    const end = chips.findIndex((c) => c.end);
    if (end >= 0) chips.splice(end, 1);
    else chips.splice(bad.lastIndexOf(true), 1);
  }
}

const ICON_MINUS = "M19,13H5V11H19V13Z";
const ICON_PLUS = "M19,13H13V19H11V13H5V11H11V5H13V11H19V13Z";

class DifluidProfilePreview extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._context = null;
    this._def = null; // websocket result
    this._key = null; // what the definition was fetched for
    this._token = 0;
    this._width = 0;
    this._pending = {}; // entity id -> {value sent, for: the state object it was sent from}
    this._lastHeight = 0;
    this._pumpMinEntity = null; // from the first definition (refetch key)
    this._loading = false;
    this._failures = 0;
    this._retryAt = null; // a failed fetch: retry from this time (ms)
    this._html = null;
    if (this.shadowRoot && this.shadowRoot.addEventListener) {
      this.shadowRoot.addEventListener("click", (ev) => {
        const btn = ev.target && ev.target.closest ? ev.target.closest("[data-step]") : null;
        if (btn) {
          ev.stopPropagation();
          this._step(Number(btn.dataset.step), btn.dataset.target || "main");
        }
      });
    }
  }

  static getStubConfig() {
    return { type: "custom:difluid-profile-preview" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  get hass() {
    return this._hass;
  }

  set context(context) {
    this._context = context;
    this._update();
  }

  // Before the context API (older Home Assistant): the entity's state.
  set stateObj(stateObj) {
    if (!this._context && stateObj) this._context = { entity_id: stateObj.entity_id };
    this._update();
  }

  connectedCallback() {
    if (!this._resize && typeof ResizeObserver !== "undefined") {
      this._resize = new ResizeObserver((entries) => {
        const w = Math.round(entries[0].contentRect.width);
        if (w && w !== this._width) {
          this._width = w;
          this._render();
        }
      });
      this._resize.observe(this);
    }
    // The wrapper is known only now (hidden before it was attached).
    if (this._featureHidden != null) setFeatureHidden(this, this._featureHidden, this._featureShown);
  }

  disconnectedCallback() {
    if (this._resize) this._resize.disconnect();
    this._resize = null;
    restoreFeatureWrapper(this);
  }

  _t(key) {
    return STRINGS[lang(this._hass)][key] || STRINGS.en[key] || key;
  }

  _entityId() {
    return this._context && this._context.entity_id;
  }

  // Refetch when the entity, the selected profile, its definition
  // (revision: a profile imported over it), the profile list or the pump
  // minimum change.
  _fetchKey() {
    const id = this._entityId();
    const st = this._hass && id ? this._hass.states[id] : null;
    if (!st) return null;
    const a = st.attributes || {};
    const minId = this._pumpMinEntity;
    const pumpMin = minId && this._hass.states[minId] ? this._hass.states[minId].state : "";
    const options = a.options || [];
    // The language too: the phase names come translated (0.7.0b5).
    return [id, st.state, a.profile_revision ?? "", options.join("\u0001"), pumpMin, this._language() || ""]
      .join("\u0000");
  }

  // The frontend's language (the user's profile first).
  _language() {
    const h = this._hass;
    return (h && ((h.locale && h.locale.language) || h.language)) || undefined;
  }

  _update() {
    if (!this._hass || !this._config || !this._entityId()) {
      this._render();
      return;
    }
    const key = this._fetchKey();
    if (key !== null && key !== this._key) {
      this._key = key;
      this._failures = 0;
      // Another profile (or entity): its old definition is not shown while
      // the new one loads, a placeholder of the same height instead (no
      // jump). The same profile (pump minimum, list, revision changed) stays until
      // the answer.
      const sel = key.split("\u0000").slice(0, 2).join("\u0000");
      if (sel !== this._defSel) {
        this._def = null;
        this._loading = true;
      }
      this._defSel = sel;
      this._fetch(key);
    } else if (key !== null && this._retryAt != null && Date.now() >= this._retryAt) {
      // A failed fetch is retried on a later update, with a growing pause.
      this._fetch(key);
    }
    this._render();
  }

  async _fetch(key) {
    const token = ++this._token;
    this._retryAt = null;
    const id = this._entityId();
    const st = this._hass.states[id];
    let def = null;
    let failed = false;
    try {
      def = await this._hass.callWS({
        type: `${DOMAIN}/profile`,
        entity_id: id,
        label: st ? st.state : undefined,
        // Built-in profile and phase names in the frontend's language.
        language: this._language(),
      });
    } catch (_err) {
      failed = true; // unknown profile, scale not loaded, connection lost
    }
    // A newer fetch (or a newer selection) wins, in any answer order.
    if (token !== this._token || key !== this._key) return;
    this._loading = false;
    if (failed) {
      this._failures = (this._failures || 0) + 1;
      this._retryAt = Date.now() + Math.min(
        PREVIEW_RETRY_MAX_MS, PREVIEW_RETRY_MS * 2 ** (this._failures - 1));
      this._def = null;
    } else {
      this._failures = 0;
      this._def = def;
      if (def && def.pump_min_entity !== this._pumpMinEntity) {
        // The pump minimum entity is known now: key it in (no refetch).
        this._pumpMinEntity = def.pump_min_entity;
        this._key = this._fetchKey();
      }
    }
    this._render();
  }

  // What the feature shows: {mode: "graph", preview} | {mode: "target"} |
  // {mode: "standard"} (0.7.0b4: the Standard power instead of a flat
  // line), each with the brew ratio row when its number exists; null:
  // nothing (no definition; Zielzeit/Standard without their number).
  _view() {
    const def = this._def;
    if (!def || !def.profile) return null;
    const preview = profilePreview(def.profile, def.full_flow);
    if (!preview) return null;
    const ratio = this._numberState(def.ratio_entity);
    let view;
    if (preview.kind === "target") {
      const st = this._numberState(def.target_time_entity);
      view = st ? { mode: "target", entity: def.target_time_entity, state: st } : null;
    } else if (def.profile.standard) {
      const st = this._numberState(def.standard_power_entity);
      view = st ? { mode: "standard", entity: def.standard_power_entity, state: st } : null;
    } else {
      view = { mode: "graph", preview };
    }
    // Zielzeit/Standard without their number: the ratio row alone.
    if (!view) view = ratio ? { mode: "none" } : null;
    if (!view) return null;
    // 1.0.0b3: a profile whose last phase ends the shot (weight or ratio
    // exit) while the auto-stop has a target (a stop switch): its target,
    // read-only, instead of the Brew Ratio row.
    // 1.0.0b4: an own profile without such an exit is stopped by hand
    // (``manual_stop``): no Brew Ratio applies, a read-only "Manual" row.
    const stop = this._flag("auto_stop_target") ? stopExits(def.profile) : [];
    if (def.profile.manual_stop) view.manual = true;
    else if (stop.length) view.stop = stop;
    else if (ratio) view.ratio = { entity: def.ratio_entity, state: ratio };
    return view;
  }

  _numberState(id) {
    return id && this._hass ? this._hass.states[id] || null : null;
  }

  // A flag of the integration: the select's attribute (live: mode,
  // options, pump state, auto-stop changes), else the definition's.
  // "pump_controllable": the pump power is really controlled;
  // "auto_stop_target": the auto-stop ends the shot at a target.
  _flag(key) {
    const st = this._hass && this._entityId() ? this._hass.states[this._entityId()] : null;
    const attr = st && st.attributes ? st.attributes[key] : undefined;
    if (typeof attr === "boolean") return attr;
    return !!(this._def && this._def[key]);
  }

  _render() {
    const view = this._view();
    let html = "";
    if (view) {
      // 0.9.0: a control whose value differs from the chosen recipe is
      // marked (the recipe select's modified_fields).
      const mod = this._hass ? recipeModified(this._hass, this._context) : new Set();
      let main;
      if (view.mode === "graph") main = this._graphHtml(view.preview);
      else if (view.mode === "target") {
        main = this._rowHtml("main", view.state, { kind: "time", modified: mod.has("target_shot_time") });
      } else if (view.mode === "standard") {
        main = this._rowHtml("main", view.state, {
          kind: "power", locked: !this._flag("pump_controllable"), modified: mod.has("standard_pump_power"),
        });
      } else main = "";
      const stopKeys = (this._def && this._def.stop_param_keys) || [];
      const ratio = view.manual
        ? this._manualRowHtml()
        : view.stop
        ? this._stopRowHtml(view.stop, stopKeys.some((k) => mod.has(k)))
        : view.ratio
          ? this._rowHtml("ratio", view.ratio.state, { kind: "ratio", modified: mod.has("ratio") })
          : "";
      html = `<div class="mode-${view.mode}">${main}${ratio}</div>`;
    } else if (this._loading && this._html) {
      // Same height as before while the next definition loads.
      html = `<div class="placeholder" data-role="loading" style="height: ${Math.max(0, (this._lastHeight || 46) - PREVIEW_TOP)}px"></div>`;
    }
    // Nothing to show: no height of its own.
    setFeatureHidden(this, !html);
    if (html === this._html) return;
    this._html = html;
    if (view) this._lastHeight = this._heightOf(view);
    this.shadowRoot.innerHTML = html ? `<style>${DifluidProfilePreview.styles}</style>${html}` : "";
  }

  // Height of a view (px): stable per kind, whatever the profile. The top
  // padding adds to the tile's own feature gap (more room under the
  // dropdown); the block gap separates the graph or the main row from the
  // ratio row.
  _heightOf(view) {
    const main = view.mode === "graph"
      ? PREVIEW_CHIP_H + 4 + PREVIEW_GRAPH_H + PREVIEW_NAMES_H
      : view.mode === "none" ? 0 : PREVIEW_ROW_H;
    const row = view.ratio || view.stop || view.manual;
    return PREVIEW_TOP + main + (row ? (main ? PREVIEW_BLOCK_GAP : 0) + PREVIEW_ROW_H : 0);
  }

  // The profile's own target (1.0.0b3), read-only: "Target 1 : 2.7 (from
  // profile)" in place of the Brew Ratio row.
  // ``modified``: the chosen recipe differs in a value of a stop exit.
  _stopRowHtml(stop, modified = false) {
    const value = stopTargetText(stop, (v) => this._num(v), this._t("preview_or"));
    const mark = modified
      ? ` data-modified="true" title="${escapeHtml(this._t("recipe_modified_hint"))}"`
      : "";
    return `
      <div class="row stop${modified ? " modified" : ""}" data-role="stop-row"${mark}>
        <span class="row-label">${escapeHtml(this._t("preview_label_stop"))}</span>
        <span class="stop-value" data-role="stop-target">${escapeHtml(value)}</span>
        <span class="stop-from">${escapeHtml(this._t("preview_from_profile"))}</span>
      </div>`;
  }

  // 1.0.0b4: a profile stopped by hand, read-only, in place of the Brew
  // Ratio row (styled as the profile's own target row).
  _manualRowHtml() {
    return `
      <div class="row stop" data-role="manual-row">
        <span class="row-label">${escapeHtml(this._t("preview_manual"))}</span>
      </div>`;
  }

  _fmt(value, digits) {
    return Number(value).toLocaleString(lang(this._hass), {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  // A number with as many decimals as it has (up to 2).
  _num(v) {
    const d = Number.isInteger(v) ? 0 : Number.isInteger(Math.round(v * 1000) / 100) ? 1 : 2;
    return this._fmt(v, d);
  }

  // What ends a phase (ProfileRun._exit), for its chip: the exit targets in
  // their order — weight = the cup weight the scale shows (net, after the
  // tare), flow = the scale flow (after the first drops), ratio = x the
  // brew's dose as a weight; "≥" (gte, the default) or "≤" (lte), each held
  // 1 s; the first met ends the phase — then the duration, which ends it at
  // the latest. The open last phase's cap is not shown (it runs until the
  // shot ends).
  _criteria(ph) {
    return previewCriteria(ph, (v) => this._num(v));
  }

  // Chips: at every phase end the criteria that end it; at the right end
  // an open last phase's own exits and, when the auto-stop has a target,
  // the shot's end at the target weight (without exits and target the shot
  // ends by hand and there is no end chip).
  _chipItems(preview, x) {
    return previewChipItems(preview, x, {
      criteria: (ph) => this._criteria(ph),
      // 1.0.0b4: never a target weight for a profile stopped by hand.
      target: this._flag("auto_stop_target") && !(this._def && this._def.profile && this._def.profile.manual_stop),
      stop: stopExits(this._def && this._def.profile),
      targetWeight: this._t("preview_target_weight"),
      stopText: (stop) => `${this._t("preview_label_stop")} ${stopTargetText(stop, (v) => this._num(v), this._t("preview_or"))}`,
    });
  }

  _graphHtml(preview) {
    const W = this._width || this.clientWidth || 300;
    const H = PREVIEW_GRAPH_H;
    const plotW = Math.max(20, W - 8);
    const top = 3;
    const bottom = H - 2;
    const x = (t) => 4 + (t / preview.tMax) * plotW;
    const y = (p) => bottom - (Math.max(0, Math.min(100, p)) / 100) * (bottom - top);
    const art = previewArt(preview, { x, y, top, bottom, H, num: (v) => this._num(v) });
    // Phase borders: fine ticks (also where the unnamed return to 100 %
    // starts); not at the drawing's ends.
    const ticks = preview.phases
      .filter((ph) => ph.t1 < preview.tMax - 1e-9)
      .map((ph) => {
        const xt = x(ph.t1).toFixed(1);
        return `<line x1="${xt}" x2="${xt}" y1="${top}" y2="${H}" stroke="var(--divider-color)" stroke-width="1" data-role="phase-tick"></line>`;
      })
      .join("");
    const chips = layoutChips(this._chipItems(preview, x), W)
      .map((c) => `<span class="chip" data-role="chip" style="left: ${c.left.toFixed(1)}px; width: ${c.width.toFixed(1)}px">${escapeHtml(c.text)}</span>`)
      .join("");
    // Names centred under their section, cut with an ellipsis (CSS); left
    // out where the section is too narrow for a few characters.
    const names = preview.phases
      .map((ph) => {
        const left = x(ph.t0) + PREVIEW_LABEL_PAD;
        const width = x(ph.t1) - x(ph.t0) - 2 * PREVIEW_LABEL_PAD;
        if (width < PREVIEW_LABEL_MIN) return "";
        return `<span class="phase" data-role="phase-label" style="left: ${left.toFixed(1)}px; width: ${width.toFixed(1)}px">${escapeHtml(ph.name)}</span>`;
      })
      .join("");
    return `
      <div class="graph">
        <div class="chips">${chips}</div>
        <svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" aria-hidden="true">
          ${art.defs}
          <line x1="4" x2="${(4 + plotW).toFixed(1)}" y1="${bottom}" y2="${bottom}" stroke="var(--divider-color)" stroke-width="1"></line>
          ${ticks}
          ${art.marks}
        </svg>
        <div class="phases">${names}</div>
      </div>`;
  }

  // The value a number shows: a sent one until the entity's state changes
  // (to it, or by anyone else) or the call fails; else its state.
  _shownValue(id, st) {
    const p = this._pending[id];
    if (p && p.for !== st) delete this._pending[id];
    return this._pending[id] ? this._pending[id].value : Number(st.state);
  }

  // − value + (HA's number buttons, their tokens), compact. opts.kind:
  // "time", "power" (locked: the power is not controlled, fixed 100 %, not
  // operable) or "ratio" ("1 : x").
  _buttonsHtml(role, st, opts) {
    const a = st.attributes || {};
    const locked = !!opts.locked;
    const unavailable = st.state === "unavailable" || st.state === "unknown";
    const current = this._shownValue(st.entity_id, st);
    const step = Number(a.step) || 1;
    const digits = step < 1 ? Math.min(3, String(step).split(".")[1]?.length || 1) : 0;
    let value;
    if (locked) value = "100 %";
    else if (unavailable || !Number.isFinite(current)) value = "–";
    else if (opts.kind === "ratio") value = current > 0 ? `1 : ${this._fmt(current, digits)}` : this._t("preview_off");
    else value = `${this._fmt(current, digits)}${a.unit_of_measurement ? ` ${escapeHtml(a.unit_of_measurement)}` : ""}`;
    const off = locked || unavailable;
    const dis = (cond) => (off || cond ? ' disabled aria-disabled="true"' : "");
    const atMin = a.min != null && current <= Number(a.min);
    const atMax = a.max != null && current >= Number(a.max);
    const icon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"></path></svg>`;
    const cls = ["number", "compact", off ? "unavailable" : "", locked ? "locked" : ""]
      .filter(Boolean).join(" ");
    const what = opts.kind;
    return `
      <div class="${cls}" data-role="${role}">
        <button class="button minus" data-step="-1" data-target="${role}" aria-label="${this._t(`preview_dec_${what}`)}"${dis(atMin)}>${icon(ICON_MINUS)}</button>
        <span class="value" data-role="value">${value}</span>
        <button class="button plus" data-step="1" data-target="${role}" aria-label="${this._t(`preview_inc_${what}`)}"${dis(atMax)}>${icon(ICON_PLUS)}</button>
      </div>`;
  }

  // A labelled row: the label right next to the compact − value +, the
  // pair right-aligned; the label outside the grey area (greyed out with
  // a locked input).
  _rowHtml(role, st, opts) {
    const label = this._t(`preview_label_${opts.kind}`);
    const rowRole = role === "ratio" ? "ratio-row" : "main-row";
    const modified = opts.modified
      ? ` data-modified="true" title="${escapeHtml(this._t("recipe_modified_hint"))}"`
      : "";
    return `
      <div class="row${opts.locked ? " locked" : ""}${opts.modified ? " modified" : ""}" data-role="${rowRole}"${modified}>
        <span class="row-label">${escapeHtml(label)}</span>
        ${this._buttonsHtml(role, st, opts)}
      </div>`;
  }

  // − / + : one step, snapped and clamped like HA's number buttons; sent
  // at once (number.set_value). target: "main" (target shot time or
  // Standard power) or "ratio".
  _step(dir, target = "main") {
    const view = this._view();
    if (!view || !this._hass) return;
    let entity;
    let st;
    if (target === "ratio") {
      if (!view.ratio) return;
      ({ entity, state: st } = view.ratio);
    } else {
      if (view.mode === "graph") return;
      if (view.mode === "none") return;
      if (view.mode === "standard" && !this._flag("pump_controllable")) return; // locked
      ({ entity, state: st } = view);
    }
    if (st.state === "unavailable" || st.state === "unknown") return;
    const a = st.attributes || {};
    const base = this._shownValue(entity, st);
    if (!Number.isFinite(base)) return;
    const step = Number(a.step) || 1;
    let value = Math.round((base + dir * step) / step) * step;
    if (a.min != null) value = Math.max(Number(a.min), value);
    if (a.max != null) value = Math.min(Number(a.max), value);
    value = Number(value.toFixed(6));
    if (value === base) return;
    this._pending[entity] = { value, for: st };
    this._render();
    const done = this._hass.callService("number", "set_value", { entity_id: entity, value });
    if (done && typeof done.catch === "function") {
      done.catch(() => {
        // Failed: back to the entity's state.
        const p = this._pending[entity];
        if (p && p.value === value) {
          delete this._pending[entity];
          this._render();
        }
      });
    }
  }
}

// Theme tokens only (the graph's yellow is the pump colour token); the
// buttons use the tokens of HA's number buttons (numeric-input feature).
DifluidProfilePreview.styles = `
  :host { display: block; width: 100%; padding-top: ${PREVIEW_TOP}px; box-sizing: border-box; }
  .graph { position: relative; display: flex; flex-direction: column; gap: 0; border-radius: var(--feature-border-radius, 12px); }
  .graph svg { display: block; }
  .graph svg text { font-family: var(--ha-font-family-body, inherit); font-size: 10px; fill: var(--primary-text-color); font-variant-numeric: tabular-nums; paint-order: stroke; stroke: var(--card-background-color, var(--ha-card-background, var(--primary-background-color))); stroke-width: 4px; stroke-linejoin: round; }
  .chips { position: relative; height: ${PREVIEW_CHIP_H}px; margin-bottom: 4px; }
  .chip { position: absolute; top: 0; box-sizing: border-box; height: ${PREVIEW_CHIP_H}px; padding: 0 6px; border-radius: 7px; background: color-mix(in srgb, var(--primary-text-color) 9%, transparent); color: var(--secondary-text-color); font-family: var(--ha-font-family-body, inherit); font-size: 10px; line-height: ${PREVIEW_CHIP_H}px; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
  .phases { position: relative; height: ${PREVIEW_NAMES_H}px; }
  .phase { position: absolute; top: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: center; font-family: var(--ha-font-family-body, inherit); font-size: var(--ha-font-size-xs, 10px); line-height: ${PREVIEW_NAMES_H}px; color: var(--secondary-text-color); }
  .number { pointer-events: auto; position: relative; display: flex; align-items: center; justify-content: space-between; height: var(--feature-height, 42px); border-radius: var(--feature-border-radius, 12px); overflow: hidden; color: var(--primary-text-color); font-weight: var(--ha-font-weight-medium, 500); }
  .number::before { content: ""; position: absolute; inset: 0; background-color: var(--control-number-buttons-background-color, var(--disabled-color)); opacity: var(--control-number-buttons-background-opacity, 0.2); pointer-events: none; }
  .number.unavailable { color: var(--disabled-text-color, var(--disabled-color)); }
  .number.locked { opacity: 0.6; }
  .number.compact { width: ${PREVIEW_RATIO_W}px; height: ${PREVIEW_ROW_H}px; flex: none; }
  .value { position: relative; flex: 1; text-align: center; font-variant-numeric: tabular-nums; }
  .button { position: relative; width: 35px; height: 100%; padding: 0; border: none; background: none; color: inherit; cursor: pointer; display: flex; align-items: center; justify-content: center; }
  .button svg { width: 16px; height: 16px; fill: currentColor; }
  .button[disabled] { opacity: 0.4; cursor: not-allowed; }
  .button:focus-visible { outline: 2px solid var(--control-number-buttons-focus-color, var(--secondary-text-color)); outline-offset: -2px; border-radius: var(--feature-border-radius, 12px); }
  .row { display: flex; align-items: center; justify-content: flex-end; gap: 10px; height: ${PREVIEW_ROW_H}px; min-width: 0; }
  .graph + .row, .row + .row { margin-top: ${PREVIEW_BLOCK_GAP}px; }
  .row-label { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; font-family: var(--ha-font-family-body, inherit); font-size: 12px; color: var(--secondary-text-color); white-space: nowrap; }
  .row.locked .row-label { color: var(--disabled-text-color, var(--disabled-color)); }
  .row.stop { gap: 6px; }
  .stop-value { font-size: 14px; color: var(--primary-text-color); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .stop-from { font-size: 12px; color: var(--secondary-text-color); white-space: nowrap; }
  .row.modified .row-label { color: var(--warning-color); }
  .row.modified .row-label::after { content: " ●"; }
  .row.modified .number { outline: 1px solid var(--warning-color); outline-offset: -1px; }
`;

const ICON_COFFEE = "M2,21V19H20V21H2M20,8V5H18V8H20M20,3A2,2 0 0,1 22,5V8A2,2 0 0,1 20,10H18V13A4,4 0 0,1 14,17H8A4,4 0 0,1 4,13V3H20M16,5H6V13A2,2 0 0,0 8,15H14A2,2 0 0,0 16,13V5Z";
const NATIVE_SELECT = "hui-select-options-card-feature";

// Tile feature: the bean select of the same scale, in the pump profile tile
// (a native feature only serves its own tile's entity). It hosts Home
// Assistant's own select-options feature, pointed at the bean, so it looks
// and works like the profile's select-options feature (dropdown, disabled
// while unavailable, select.select_option); only the coffee icon is added.
// That element ships with the tile's card features (the same module creates
// this one); until it is defined, nothing is shown.
class DifluidBeanSelect extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._context = null;
    this._inner = null;
    this._bean = null;
    this._waiting = false;
    this._cacheKey = null; // [hass.entities, context entity, config]
    this._candidates = [];
  }

  static getStubConfig() {
    return { type: "custom:difluid-bean-select" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  get hass() {
    return this._hass;
  }

  set context(context) {
    this._context = context;
    this._update();
  }

  // Before the context API (older Home Assistant): the entity's state.
  set stateObj(stateObj) {
    if (!this._context && stateObj) this._context = { entity_id: stateObj.entity_id };
    this._update();
  }

  connectedCallback() {
    // The wrapper is known only now (hidden before it was attached).
    if (this._featureHidden != null) setFeatureHidden(this, this._featureHidden, this._featureShown);
  }

  disconnectedCallback() {
    restoreFeatureWrapper(this);
  }

  _native() {
    if (this._inner) return this._inner;
    if (!customElements.get(NATIVE_SELECT)) {
      if (!this._waiting && customElements.whenDefined) {
        this._waiting = true;
        const timer = setTimeout(() => {
          if (customElements.get(NATIVE_SELECT) || DifluidBeanSelect.warned) return;
          DifluidBeanSelect.warned = true;
          console.warn(`difluid-bean-select: Home Assistant's ${NATIVE_SELECT} is not available; the bean select stays hidden`);
        }, DifluidBeanSelect.WAIT_WARN_MS);
        customElements.whenDefined(NATIVE_SELECT).then(() => {
          clearTimeout(timer);
          this._update();
        });
      }
      return null;
    }
    const el = document.createElement(NATIVE_SELECT);
    // The base class's dropdown icon (an SVG path; select-options has none).
    // Internal to Home Assistant: should it ever refuse the value, the
    // dropdown just has no icon.
    try {
      el._dropdownIconPath = ICON_COFFEE;
    } catch (_err) {
      // no icon
    }
    el.setConfig({ type: "select-options" });
    // Full width like the native feature directly in the tile.
    if (el.style) {
      el.style.display = "block";
      el.style.width = "100%";
    }
    this.shadowRoot.appendChild(el);
    this._inner = el;
    return el;
  }

  // Registry lookup only when the registry, the tile's entity or the
  // config changed; which candidate has a state, and its options, on
  // every update.
  _beanCandidates() {
    const hass = this._hass;
    const key = [hass.entities, this._context && this._context.entity_id, this._config];
    const old = this._cacheKey;
    if (!old || old.some((v, i) => v !== key[i])) {
      this._cacheKey = key;
      this._candidates = beanCandidates(hass, this._context, this._config);
      DifluidBeanSelect.lookups++;
    }
    return this._candidates;
  }

  _update() {
    if (!this._config || !this._hass) return;
    let bean = pickBean(this._hass, this._beanCandidates());
    // No bean profiles yet: only the placeholder "none", nothing to choose.
    if (bean && beanNoneOnly(this._hass.states[bean])) bean = null;
    const inner = bean ? this._native() : null;
    // Nothing to show: no height, no row of its own.
    setFeatureHidden(this, !inner, "block");
    if (!inner) return;
    if (bean !== this._bean) {
      this._bean = bean;
      inner.context = { entity_id: bean };
    }
    inner.hass = this._hass;
    // 0.9.0: marked when the bean differs from the chosen recipe.
    const modified = recipeModified(this._hass, this._context).has("bean");
    if (inner.style && (modified || inner.style.outline)) {
      inner.style.outline = modified ? "1px solid var(--warning-color)" : "";
      inner.style.outlineOffset = modified ? "-1px" : "";
      inner.style.borderRadius = modified ? "var(--feature-border-radius, 12px)" : "";
    }
  }
}
DifluidBeanSelect.WAIT_WARN_MS = 10000;
DifluidBeanSelect.warned = false;
DifluidBeanSelect.lookups = 0; // registry lookups (tests)

// mdi:dots-vertical, content-save-outline, undo, pencil-outline
const ICON_MORE = "M12,16A2,2 0 0,1 14,18A2,2 0 0,1 12,20A2,2 0 0,1 10,18A2,2 0 0,1 12,16M12,10A2,2 0 0,1 14,12A2,2 0 0,1 12,14A2,2 0 0,1 10,12A2,2 0 0,1 12,10M12,4A2,2 0 0,1 14,6A2,2 0 0,1 12,8A2,2 0 0,1 10,6A2,2 0 0,1 12,4Z";
const ICON_SAVE = "M17 3H5C3.89 3 3 3.9 3 5V19C3 20.1 3.89 21 5 21H19C20.1 21 21 20.1 21 19V7L17 3M19 19H5V5H16.17L19 7.83V19M12 12C10.34 12 9 13.34 9 15S10.34 18 12 18 15 16.66 15 15 13.66 12 12 12M6 6H15V10H6V6Z";
const ICON_UNDO = "M12.5,8C9.85,8 7.45,9 5.6,10.6L2,7V16H11L7.38,12.38C8.77,11.22 10.54,10.5 12.5,10.5C16.04,10.5 19.05,12.81 20.1,16L22.47,15.22C21.08,11.03 17.15,8 12.5,8Z";
const ICON_RENAME = "M14.06,9L15,9.94L5.92,19H5V18.08L14.06,9M17.66,3C17.41,3 17.15,3.1 16.96,3.29L15.13,5.12L18.88,8.87L20.71,7.04C21.1,6.65 21.1,6 20.71,5.63L18.37,3.29C18.17,3.09 17.92,3 17.66,3M14.06,6.19L3,17.25V21H6.75L17.81,9.94L14.06,6.19Z";

// Whether the browser has the Popover API (Safari before 17 has not; Home
// Assistant still serves them its legacy build).
function popoverSupported() {
  const proto = globalThis.HTMLElement && globalThis.HTMLElement.prototype;
  return !!proto && typeof proto.showPopover === "function";
}

// The units of the profile parameters in the dialog's list.
const PARAM_UNITS = {
  target_shot_time: "s",
  standard_pump_power: "%",
  allonge_flow: "g/s",
};

// What the recipe feature offers for a recipe select state: the chosen
// recipe (null: none), whether it is modified, and which menu entries work.
// Save, discard, rename and delete need a chosen recipe (discard: a
// modified one); "save as new" always works while the select is available.
function recipeMenu(stateObj) {
  const st = stateObj && stateObj.state;
  const available = !!st && st !== "unavailable" && st !== "unknown";
  const a = (stateObj && stateObj.attributes) || {};
  const chosen = available && st !== "none" ? st : null;
  const modified = !!(chosen && a.modified);
  return {
    available,
    chosen,
    id: chosen ? a.recipe_id || null : null,
    modified,
    items: {
      save: !!chosen,
      save_new: available,
      discard: modified,
      rename: !!chosen,
      delete: !!chosen,
    },
  };
}

// A suggested name for "save as new recipe" (1.0.0b5, decision 2026-11-28):
// "<bean> <profile>" — the profile as shown (built-ins translated, own
// profiles by their label, both from the websocket's ``profile_name``),
// only the profile without a bean; numbered " (2)", " (3)" … while taken.
const RECIPE_NAME_MAX = 60; // the integration's limit (recipes.NAME_MAX)

// "<bean> <profile><suffix>" within RECIPE_NAME_MAX characters (code
// points, as the integration counts): the bean is shortened with "…", the
// profile stays whole (only a profile that alone does not fit is cut).
function fitRecipeName(bean, profile, suffix) {
  const len = (t) => Array.from(t).length;
  const cut = (t, n) => `${Array.from(t).slice(0, Math.max(0, n - 1)).join("").trimEnd()}…`;
  const full = [bean, profile].filter(Boolean).join(" ") + suffix;
  if (len(full) <= RECIPE_NAME_MAX) return full;
  if (bean && profile) {
    const room = RECIPE_NAME_MAX - len(profile) - len(suffix) - 1; // the space
    if (room >= 2) return `${cut(bean, room)} ${profile}${suffix}`;
  }
  const only = profile || bean;
  return cut(only, RECIPE_NAME_MAX - len(suffix)) + suffix;
}

function suggestRecipeName(current, taken) {
  const c = current || {};
  const [bean, profile] = [c.bean_name, c.profile_name || c.profile_label].map((v) => (v == null ? "" : String(v).trim()));
  if (!bean && !profile) return "";
  const lower = new Set((taken || []).map((n) => String(n).toLowerCase()));
  let candidate = fitRecipeName(bean, profile, "");
  for (let n = 2; lower.has(candidate.toLowerCase()); n++) candidate = fitRecipeName(bean, profile, ` (${n})`);
  return candidate;
}

// Tile feature (0.9.0): the recipe of the same scale in the pump profile
// tile, first row (decision 0055, variant A). Home Assistant's own
// select-options feature, pointed at the recipe select (like the bean
// select), with the "modified" badge and a ⋮ menu: save, save as new
// recipe…, discard changes, rename…, delete… (only delete asks). The
// controls a recipe differs in are marked by the profile preview (ratio,
// target time / pump power) and the bean select; the tile's own profile
// dropdown cannot be marked from a feature.
class DifluidRecipeSelect extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._context = null;
    this._inner = null;
    this._recipe = null; // the recipe select's entity id
    this._waiting = false;
    this._bar = null;
    this._barHtml = null;
    this._dlg = null;
    this._dialog = null; // {kind: "save_new" | "rename" | "delete", ...}
    this._menuOpen = false;
    this._entryId = null; // from the websocket list (services need it)
    this._busy = false;
    if (this.shadowRoot && this.shadowRoot.addEventListener) {
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
      this.shadowRoot.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" && ev.target && ev.target.localName === "input") {
          ev.preventDefault();
          this._submit(ev.target.value);
        }
      });
    }
  }

  static getStubConfig() {
    return { type: "custom:difluid-recipe-select" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  get hass() {
    return this._hass;
  }

  set context(context) {
    this._context = context;
    this._update();
  }

  // Before the context API (older Home Assistant): the entity's state.
  set stateObj(stateObj) {
    if (!this._context && stateObj) this._context = { entity_id: stateObj.entity_id };
    this._update();
  }

  connectedCallback() {
    if (this._featureHidden != null) setFeatureHidden(this, this._featureHidden, this._featureShown);
  }

  disconnectedCallback() {
    restoreFeatureWrapper(this);
    // Moved or removed (dashboard edit, view change): an open menu or
    // dialog is dropped, not shown again in place on reattaching.
    this._unwatchAnchor();
    this._menuOpen = false;
    this._barHtml = null;
    this._dialog = null;
    this._busy = false;
    if (this._dlg) this._dlg.innerHTML = "";
  }

  _t(key) {
    return STRINGS[lang(this._hass)][key] || STRINGS.en[key] || key;
  }

  _language() {
    const h = this._hass;
    return (h && ((h.locale && h.locale.language) || h.language)) || undefined;
  }

  _native() {
    if (this._inner) return this._inner;
    if (!customElements.get(NATIVE_SELECT)) {
      if (!this._waiting && customElements.whenDefined) {
        this._waiting = true;
        customElements.whenDefined(NATIVE_SELECT).then(() => this._update());
      }
      return null;
    }
    const el = document.createElement(NATIVE_SELECT);
    try {
      el._dropdownIconPath = ICON_RECIPE;
    } catch (_err) {
      // no icon
    }
    el.setConfig({ type: "select-options" });
    if (el.style) {
      el.style.display = "block";
      el.style.flex = "1 1 auto";
      el.style.minWidth = "0";
    }
    const bar = document.createElement("div");
    bar.className = "bar";
    const dlg = document.createElement("div");
    dlg.className = "dlg-host";
    // Touching the recipe dropdown sends a grind setting tapped in the
    // grind feature first (long before an option can be picked) and ends
    // that tap series: a recipe chosen after the taps wins (1.0.0b7: the
    // grind row is a feature of its own, see GrindController).
    if (el.addEventListener) {
      for (const type of ["pointerdown", "keydown", "focusin"]) {
        el.addEventListener(type, () => {
          for (const ctrl of this._stepperCtrls()) {
            ctrl.sendNow();
            ctrl.end();
          }
        });
      }
    }
    this.shadowRoot.appendChild(el);
    this.shadowRoot.appendChild(bar);
    this.shadowRoot.appendChild(dlg);
    this._inner = el;
    this._bar = bar;
    this._dlg = dlg;
    return el;
  }

  // The grind setting controller of this scale (shared with the grind
  // feature), or null without a grind number.
  _grindCtrl() {
    const id = this._hass ? findGrindNumber(this._hass, this._context) : null;
    return id ? grindController(id, this._hass) : null;
  }

  // The steppers of the grind feature (grind setting, 1.0.0b8 also the
  // dose) of this scale that exist.
  _stepperCtrls() {
    if (!this._hass) return [];
    const grind = this._grindCtrl();
    const id = findDoseNumber(this._hass, this._context);
    const dose = id ? grindController(id, this._hass) : null;
    return [grind, dose].filter(Boolean);
  }

  // Before an action: a waiting grind (or dose) tap is sent and open calls
  // awaited, then the tap series ends (any later value is from elsewhere).
  async _flushGrind() {
    const ctrls = this._stepperCtrls();
    await Promise.all(ctrls.map((c) => c.flush()));
    for (const ctrl of ctrls) ctrl.end();
  }

  _state() {
    return this._recipe && this._hass ? this._hass.states[this._recipe] || null : null;
  }

  _update() {
    if (!this._config || !this._hass) return;
    const recipe = findRecipeSelect(this._hass, this._context);
    const inner = recipe ? this._native() : null;
    setFeatureHidden(this, !inner, "flex");
    if (!inner) return;
    if (recipe !== this._recipe) {
      this._recipe = recipe;
      this._entryId = null;
      inner.context = { entity_id: recipe };
    }
    inner.hass = this._hass;
    this._renderBar();
  }

  _renderBar() {
    const menu = recipeMenu(this._state());
    const item = (action, icon, label, opts = {}) => {
      const off = !menu.items[action];
      return `<button class="item${opts.danger ? " danger" : ""}" role="menuitem" data-action="${action}"${off ? ' disabled aria-disabled="true"' : ""}>`
        + `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icon}"></path></svg>${escapeHtml(this._t(label))}</button>`;
    };
    const html = `<style>${DifluidRecipeSelect.styles}</style>`
      + (menu.modified
        ? `<span class="badge" data-role="modified" title="${escapeHtml(this._t("recipe_modified_hint"))}">${escapeHtml(this._t("recipe_modified"))}</span>`
        : "")
      + `<button class="more" data-action="menu" aria-haspopup="menu" aria-expanded="${this._menuOpen}" aria-label="${escapeHtml(this._t("recipe_actions"))}" title="${escapeHtml(this._t("recipe_actions"))}"${menu.available ? "" : " disabled"}>`
      + `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON_MORE}"></path></svg></button>`
      + this._menuHtml(item);
    if (html === this._barHtml) return;
    this._barHtml = html;
    this._bar.innerHTML = html;
    if (this._menuOpen) this._showMenu();
  }

  // The menu: a popover under the ⋮ button; without the Popover API a
  // small modal dialog (like the name dialog), never inside the tile where
  // the card would clip it.
  _menuHtml(item) {
    const items = item("save", ICON_SAVE, "recipe_save")
      + item("save_new", ICON_PLUS, "recipe_save_new")
      + item("discard", ICON_UNDO, "recipe_discard")
      + `<div class="sep" role="separator"></div>`
      + item("rename", ICON_RENAME, "recipe_rename")
      + item("delete", ICON_DELETE, "recipe_delete", { danger: true });
    const label = escapeHtml(this._t("recipe_actions"));
    const inner = `<div class="menu-items" role="menu" aria-label="${label}">${items}</div>`;
    if (popoverSupported()) return `<div class="menu" popover="auto">${inner}</div>`;
    // No padding on the dialog itself: a click on it is a backdrop click.
    return `<dialog class="menu menu-dialog">${inner}</dialog>`;
  }

  _q(root, sel) {
    return root && root.querySelector ? root.querySelector(sel) : null;
  }

  // The ⋮ button moves while the menu is open (the page or one of Home
  // Assistant's scroll areas scrolls, the layout changes): the menu closes
  // (it would no longer sit under the button). Checked once per frame
  // while open.
  _watchAnchor(btn) {
    this._unwatchAnchor();
    if (typeof requestAnimationFrame !== "function" || !btn || !btn.getBoundingClientRect) return;
    const start = btn.getBoundingClientRect();
    const check = () => {
      this._anchorFrame = null;
      if (!this._menuOpen) return;
      const r = btn.getBoundingClientRect();
      if (Math.abs(r.top - start.top) > 1 || Math.abs(r.left - start.left) > 1) {
        this._closeMenu();
        return;
      }
      this._anchorFrame = requestAnimationFrame(check);
    };
    this._anchorFrame = requestAnimationFrame(check);
  }

  _unwatchAnchor() {
    if (this._anchorFrame != null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(this._anchorFrame);
    }
    this._anchorFrame = null;
  }

  _showMenu() {
    const menu = this._q(this._bar, ".menu");
    const btn = this._q(this._bar, ".more");
    if (!menu) return;
    if (menu.localName === "dialog") {
      if (!menu._difluidClose) {
        menu._difluidClose = true;
        const closed = () => {
          if (!this._menuOpen) return;
          this._menuOpen = false;
          this._barHtml = null;
          this._renderBar();
        };
        menu.addEventListener("cancel", closed); // Escape
        // A click on the backdrop (outside the dialog's box) closes it.
        menu.addEventListener("click", (ev) => {
          const box = menu.querySelector && menu.querySelector(".menu-items");
          const r = box && box.getBoundingClientRect ? box.getBoundingClientRect() : null;
          const outside = r
            ? ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom
            : ev.target === menu;
          if (outside) {
            menu.close();
            closed();
          }
        });
      }
      if (typeof menu.showModal === "function" && !menu.open) {
        try {
          menu.showModal();
        } catch (_err) {
          menu.setAttribute("open", "");
        }
      }
      return;
    }
    if (typeof menu.showPopover === "function" && btn && btn.getBoundingClientRect) {
      this._watchAnchor(btn);
      // Top layer: not clipped by the card; placed under the ⋮ button.
      const r = btn.getBoundingClientRect();
      menu.style.position = "fixed";
      menu.style.top = `${Math.round(r.bottom + 4)}px`;
      menu.style.left = "auto";
      menu.style.bottom = "auto";
      menu.style.right = `${Math.max(8, Math.round((window.innerWidth || 0) - r.right))}px`;
      if (!menu._difluidToggle) {
        menu._difluidToggle = true;
        menu.addEventListener("toggle", (ev) => {
          if (ev.newState === "closed" && this._menuOpen) {
            // Light dismiss; a click on ⋮ right after it must not reopen.
            this._menuClosedAt = Date.now();
            this._menuOpen = false;
            this._barHtml = null;
            this._renderBar();
          }
        });
      }
      try {
        menu.showPopover();
      } catch (_err) {
        // already open
      }
    }
  }

  _onClick(ev) {
    const target = ev.target && ev.target.closest ? ev.target.closest("[data-action]") : null;
    if (!target || target.disabled) return;
    ev.stopPropagation();
    const action = target.dataset.action;
    if (action === "menu") {
      if (!this._menuOpen && this._menuClosedAt && Date.now() - this._menuClosedAt < 300) return;
      this._menuOpen = !this._menuOpen;
      if (!this._menuOpen) {
        this._menuOpen = true;
        this._closeMenu();
        return;
      }
      this._barHtml = null;
      this._renderBar();
      return;
    }
    if (action === "cancel") {
      this._closeDialog();
      return;
    }
    if (action === "ok") {
      const input = this._q(this._dlg, "input");
      this._submit(input ? input.value : undefined);
      return;
    }
    this._action(action);
  }

  _closeMenu() {
    this._unwatchAnchor();
    if (!this._menuOpen) return;
    this._menuOpen = false;
    const menu = this._q(this._bar, ".menu");
    try {
      if (menu && menu.localName === "dialog" && menu.open && typeof menu.close === "function") menu.close();
      else if (menu && typeof menu.hidePopover === "function") menu.hidePopover();
    } catch (_err) {
      // closed
    }
    this._barHtml = null;
    this._renderBar();
  }

  // The scale's recipes, the current settings and the config entry (the
  // services need it), from the websocket list.
  async _list() {
    const result = await this._hass.callWS({
      type: `${DOMAIN}/recipes`,
      entity_id: this._recipe,
      language: this._language(),
    });
    this._entryId = result && result.entry_id ? result.entry_id : null;
    return result;
  }

  async _call(service, data) {
    if (!this._entryId) await this._list();
    return this._hass.callService(DOMAIN, service, { ...data, config_entry_id: this._entryId });
  }

  _toast(message) {
    if (typeof this.dispatchEvent !== "function" || typeof CustomEvent === "undefined") return;
    this.dispatchEvent(new CustomEvent("hass-notification", {
      detail: { message }, bubbles: true, composed: true,
    }));
  }

  _errorText(err) {
    return (err && (err.message || (err.error && err.error.message))) || this._t("recipe_error");
  }

  // A menu entry. Save, discard: at once (no confirmation); save as new and
  // rename: a dialog with the name; delete: a confirmation.
  async _action(action) {
    const menu = recipeMenu(this._state());
    if (!menu.items[action]) return;
    this._closeMenu();
    await this._flushGrind(); // a grind tap first; the tap series ends
    if (action === "save") {
      try {
        await this._call("save_recipe", {});
      } catch (err) {
        this._toast(this._errorText(err));
      }
    } else if (action === "discard") {
      // Choosing the chosen recipe again applies it again.
      try {
        await this._hass.callService("select", "select_option", {
          entity_id: this._recipe, option: menu.chosen,
        });
      } catch (err) {
        this._toast(this._errorText(err));
      }
    } else if (action === "rename") {
      this._openDialog({ kind: "rename", recipe: menu.id || menu.chosen, name: menu.chosen });
    } else if (action === "delete") {
      this._openDialog({ kind: "delete", recipe: menu.id || menu.chosen, name: menu.chosen });
    } else if (action === "save_new") {
      this._openDialog({ kind: "save_new", loading: true, name: "" });
      let list = null;
      try {
        list = await this._list();
      } catch (err) {
        if (this._dialog && this._dialog.kind === "save_new") {
          this._dialog = { ...this._dialog, loading: false, error: this._errorText(err) };
          this._renderDialog();
        }
        return;
      }
      if (!this._dialog || this._dialog.kind !== "save_new") return;
      const current = list.current || {};
      this._dialog = {
        ...this._dialog,
        loading: false,
        current,
        paramEntities: list.param_entities || {},
        // 1.0.0: an own profile's adjustable values (phase and field).
        paramInfo: (list.param_info || {})[current.profile] || {},
        grindConfig: list.grind_config || null,
        doseConfig: list.dose_config || null,
        name: suggestRecipeName(current, (list.recipes || []).map((r) => r.name)),
      };
      this._renderDialog();
    }
  }

  _fmtNum(v) {
    const n = Number(v);
    const d = Number.isInteger(n) ? 0 : Number.isInteger(Math.round(n * 1000) / 100) ? 1 : 2;
    return n.toLocaleString(lang(this._hass), { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  _openDialog(dialog) {
    this._dialog = dialog;
    this._renderDialog();
  }

  _closeDialog() {
    const el = this._q(this._dlg, "dialog");
    if (el && typeof el.close === "function" && el.open) {
      try {
        el.close();
      } catch (_err) {
        // closed
      }
    }
    this._dialog = null;
    this._renderDialog();
  }

  // The values "save as new recipe" takes over: bean, profile, ratio, the
  // profile's parameters (units from their numbers).
  _valuesHtml(current, paramEntities, paramInfo = {}, grindConfig = null, doseConfig = null) {
    const row = (label, value) => `<div class="kv"><span class="k">${escapeHtml(label)}</span><span class="v">${escapeHtml(value)}</span></div>`;
    const rows = [
      row(this._t("recipe_bean"), current.bean_name || this._t("recipe_none")),
      row(this._t("recipe_profile"), current.profile_name || this._t("recipe_none")),
    ];
    // 1.0.0b3: no ratio for a profile that ends the shot by itself (null).
    if (current.ratio != null) {
      rows.push(row(this._t("recipe_ratio"), current.ratio > 0 ? `1 : ${this._fmtNum(current.ratio)}` : this._t("preview_off")));
    }
    // 1.0.0b5: the grind setting, when set (with the step's decimals).
    if (current.grind != null) {
      rows.push(row(this._t("recipe_grind"), formatGrind(current.grind, grindConfig && grindConfig.step, lang(this._hass))));
    }
    // 1.0.0b8: the dose, when set.
    if (current.dose != null) {
      rows.push(row(this._t("recipe_dose"), `${formatGrind(current.dose, (doseConfig && doseConfig.step) || 0.5, lang(this._hass))} g`));
    }
    for (const [key, value] of Object.entries(current.params || {})) {
      const info = paramInfo && paramInfo[key];
      if (info) {
        // An own profile's value (1.0.0): its phase and field.
        const { label, unit } = ownParamLabel(info, lang(this._hass));
        rows.push(row(label, `${this._fmtNum(value)}${unit ? ` ${unit}` : ""}`));
        continue;
      }
      const eid = paramEntities && paramEntities[key];
      const st = eid && this._hass && this._hass.states[eid];
      const unit = (st && st.attributes && st.attributes.unit_of_measurement) || PARAM_UNITS[key] || "";
      rows.push(row(this._t(`param_${key}`), `${this._fmtNum(value)}${unit ? ` ${unit}` : ""}`));
    }
    return `<div class="values" data-role="values">${rows.join("")}</div>`;
  }

  _renderDialog() {
    if (!this._dlg) return;
    const d = this._dialog;
    if (!d) {
      this._dlg.innerHTML = "";
      return;
    }
    const title = this._t(d.kind === "save_new" ? "recipe_save_new_title"
      : d.kind === "rename" ? "recipe_rename_title" : "recipe_delete_title");
    const ok = this._t(d.kind === "save_new" ? "recipe_ok_save"
      : d.kind === "rename" ? "recipe_ok_rename" : "recipe_ok_delete");
    let body = "";
    if (d.kind === "delete") {
      body = `<p class="text">${escapeHtml(this._t("recipe_delete_text").replace("{name}", d.name || ""))}</p>`;
    } else {
      body = `<label class="field"><span class="lbl">${escapeHtml(this._t("recipe_name"))}</span>`
        + `<input type="text" maxlength="60" autocomplete="off" value="${escapeHtml(d.name || "")}"${d.loading ? " disabled" : ""}></label>`;
      if (d.kind === "save_new" && d.current) {
        body += this._valuesHtml(d.current, d.paramEntities, d.paramInfo, d.grindConfig, d.doseConfig);
        // Only when a target shot time is taken over (profile Target time).
        const timeHint = d.current.params && d.current.params.target_shot_time != null
          ? ` ${this._t("recipe_target_time_hint")}` : "";
        body += `<p class="hint">${escapeHtml(this._t("recipe_values_hint") + timeHint)}</p>`;
      }
    }
    const error = d.error ? `<p class="error" role="alert">${escapeHtml(d.error)}</p>` : "";
    const busy = this._busy || d.loading;
    this._dlg.innerHTML = `<dialog class="dialog" aria-labelledby="difluid-recipe-title" data-kind="${d.kind}">`
      + `<h2 id="difluid-recipe-title">${escapeHtml(title)}</h2>${body}${error}`
      + `<div class="actions"><button class="text-btn" data-action="cancel">${escapeHtml(this._t("recipe_cancel"))}</button>`
      + `<button class="filled-btn${d.kind === "delete" ? " danger" : ""}" data-action="ok"${busy ? " disabled" : ""}>${escapeHtml(ok)}</button></div>`
      + `</dialog>`;
    const el = this._q(this._dlg, "dialog");
    if (el) {
      el.addEventListener("cancel", () => {
        this._dialog = null;
        this._renderDialog();
      });
      if (typeof el.showModal === "function") {
        try {
          el.showModal();
        } catch (_err) {
          el.setAttribute("open", "");
        }
      } else {
        el.setAttribute("open", "");
      }
      const input = this._q(el, "input");
      if (input && typeof input.focus === "function" && !d.loading) {
        input.focus();
        if (typeof input.select === "function") input.select();
      }
    }
  }

  // The dialog's main button (name: the text field's value).
  async _submit(name) {
    const d = this._dialog;
    if (!d || this._busy || d.loading) return;
    await this._flushGrind();
    const typed = String(name !== undefined ? name : d.name || "").trim();
    if ((d.kind === "save_new" || d.kind === "rename") && !typed) {
      // An empty name would mean "overwrite the chosen recipe" to the
      // service: refused here, the dialog says why.
      this._dialog = { ...d, name: name !== undefined ? name : d.name, error: this._t("recipe_name_required") };
      this._renderDialog();
      return;
    }
    this._busy = true;
    const submitted = { ...d, name: name !== undefined ? name : d.name, error: null };
    this._dialog = submitted;
    this._renderDialog();
    try {
      if (d.kind === "save_new") {
        await this._call("save_recipe", { name: (name ?? d.name ?? "").trim() });
      } else if (d.kind === "rename") {
        await this._call("rename_recipe", { recipe: d.recipe, name: (name ?? d.name ?? "").trim() });
      } else if (d.kind === "delete") {
        await this._call("delete_recipe", { recipe: d.recipe });
      }
      this._busy = false;
      // Cancelled (or another dialog opened) meanwhile: leave it alone.
      if (this._dialog === submitted) this._closeDialog();
    } catch (err) {
      this._busy = false;
      if (this._dialog !== submitted) return;
      // Stays open with the reason (e.g. a name that is taken).
      this._dialog = { ...submitted, error: this._errorText(err) };
      this._renderDialog();
    }
  }
}

// Theme tokens only: the badge and the marked controls in the warning
// colour, the dialog like Home Assistant's dialogs (surface, primary).
DifluidRecipeSelect.styles = `
  :host { position: relative; gap: 8px; align-items: center; width: 100%; }
  .bar { display: contents; }
  .badge { position: absolute; right: calc(var(--feature-height, 42px) + 8px + 36px); top: 50%; transform: translateY(-50%); pointer-events: none; padding: 2px 8px; border-radius: 10px; font-family: var(--ha-font-family-body, inherit); font-size: 11px; font-weight: var(--ha-font-weight-medium, 500); line-height: 1.4; color: var(--primary-text-color); background: color-mix(in srgb, var(--warning-color) 22%, transparent); border: 1px solid var(--warning-color); white-space: nowrap; }
  .more { position: relative; flex: none; width: var(--feature-height, 42px); height: var(--feature-height, 42px); padding: 0; border: none; border-radius: var(--feature-border-radius, 12px); color: var(--primary-text-color); background: none; cursor: pointer; display: flex; align-items: center; justify-content: center; }
  .more::before { content: ""; position: absolute; inset: 0; border-radius: inherit; background-color: var(--control-select-menu-background-color, var(--disabled-color)); opacity: var(--control-select-menu-background-opacity, 0.2); pointer-events: none; }
  .more[disabled] { opacity: 0.4; cursor: not-allowed; }
  .more svg, .item svg { position: relative; width: 20px; height: 20px; fill: currentColor; flex: none; }
  .more:focus-visible, .item:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .menu-items { display: flex; flex-direction: column; padding: 6px 0; }
  .menu { display: none; position: absolute; top: calc(100% + 4px); right: 0; z-index: 8; margin: 0; min-width: 220px; padding: 0; border: none; border-radius: var(--ha-card-border-radius, 12px); background: var(--card-background-color, var(--ha-card-background, var(--primary-background-color))); color: var(--primary-text-color); box-shadow: var(--ha-card-box-shadow, 0 4px 16px color-mix(in srgb, var(--primary-text-color) 25%, transparent)); box-sizing: border-box; }
  .menu:popover-open { display: flex; flex-direction: column; }
  .menu-dialog { position: fixed; inset: 0; margin: auto; height: fit-content; max-width: calc(100vw - 32px); }
  .menu-dialog[open] { display: flex; flex-direction: column; }
  .menu-dialog::backdrop { background: color-mix(in srgb, var(--primary-background-color) 40%, transparent); }
  .item { display: flex; align-items: center; gap: 12px; min-height: 44px; padding: 0 16px; border: none; background: none; color: inherit; font-family: var(--ha-font-family-body, inherit); font-size: 14px; text-align: left; cursor: pointer; }
  .item:hover:not([disabled]) { background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); }
  .item[disabled] { color: var(--disabled-text-color, var(--disabled-color)); cursor: not-allowed; }
  .item.danger:not([disabled]) { color: var(--error-color); }
  .sep { height: 1px; margin: 4px 0; background: var(--divider-color); }
  .dialog { width: min(440px, calc(100vw - 32px)); box-sizing: border-box; padding: 24px; border: none; border-radius: var(--ha-dialog-border-radius, 24px); /* opaque: the page colour under the theme's surface (which may be translucent) */ background-color: var(--primary-background-color); background-image: linear-gradient(var(--ha-dialog-surface-background, var(--card-background-color, var(--primary-background-color))), var(--ha-dialog-surface-background, var(--card-background-color, var(--primary-background-color)))); color: var(--primary-text-color); font-family: var(--ha-font-family-body, inherit); }
  .dialog::backdrop { background: color-mix(in srgb, var(--primary-background-color) 40%, transparent); backdrop-filter: var(--ha-dialog-scrim-backdrop-filter, brightness(0.6)); }
  .dialog h2 { margin: 0 0 18px; font-size: 22px; font-weight: 400; }
  .field { display: flex; flex-direction: column; gap: 6px; margin-bottom: 18px; }
  .lbl { font-size: 12px; color: var(--secondary-text-color); }
  .field input { height: 48px; box-sizing: border-box; padding: 0 14px; border: none; border-bottom: 2px solid var(--primary-color); border-radius: 8px 8px 0 0; background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); color: var(--primary-text-color); caret-color: var(--primary-color); outline: none; font: inherit; font-size: 16px; }
  .values { display: flex; flex-direction: column; padding: 4px 14px; border-radius: 12px; background: color-mix(in srgb, var(--primary-text-color) 5%, transparent); }
  .kv { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; font-size: 13px; border-bottom: 1px solid var(--divider-color); }
  .kv:last-child { border-bottom: none; }
  .k { color: var(--secondary-text-color); }
  .v { text-align: right; overflow-wrap: anywhere; }
  .hint, .text { margin: 18px 0 0; font-size: 12px; line-height: 1.5; color: var(--secondary-text-color); }
  .text { font-size: 14px; color: var(--primary-text-color); margin-top: 0; }
  .error { margin: 12px 0 0; font-size: 13px; color: var(--error-color); }
  .actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 24px; }
  .text-btn, .filled-btn { height: 40px; padding: 0 16px; border: none; border-radius: 20px; font: inherit; font-size: 14px; font-weight: var(--ha-font-weight-medium, 500); cursor: pointer; }
  .text-btn { background: none; color: var(--primary-color); }
  .filled-btn { padding: 0 20px; background: var(--primary-color); color: var(--text-primary-color); }
  .filled-btn.danger { background: var(--error-color); }
  .filled-btn[disabled] { opacity: 0.5; cursor: not-allowed; }
`;

// ------------------------------------------------- grind setting feature
//
// Tile feature "custom:difluid-grind-select" (1.0.0b7, decision
// 2026-11-28): the scale's grind setting number as a row "Grind setting"
// with − / value / +, meant as the last feature of the profile tile (under
// the profile preview). Until 1.0.0b6 it was part of the recipe feature.
//
// Coordination (1.0.0b7): the stepper's state lives in one GrindController
// per number entity in this module (grindController), not in a feature.
// The grind feature taps and renders through it; the recipe feature of the
// same scale finds the same controller (findGrindNumber) and, before any
// action (choosing a recipe, a menu entry, a dialog), sends a waiting tap
// and awaits open calls (flush), then ends the tap series (end). Two tiles
// of the same scale share it too. Without a grind number nothing is shown.

// The stepper of one grind number: a value tapped in and not sent yet
// ({value}), the values sent and not confirmed yet ([{value, sentAt,
// done}]), the values this tap series sent and not confirmed ([{value,
// at}]: their late confirmations are no outside change), the last value
// tapped and whether it was confirmed, the state object last seen.
// A number's state as a stepper value (1.0.0b8): a number, STEP_CLEAR for
// "not set" (unknown: what a clear_value call ends in), null otherwise
// (unavailable, nothing usable).
function stepperValue(st) {
  if (!st) return null;
  if (st.state === "unknown") return STEP_CLEAR;
  const v = Number(st.state);
  return st.state === "" || !Number.isFinite(v) ? null : v;
}

// Two stepper values are the same (STEP_CLEAR only equals itself).
function sameStep(a, b) {
  if (a === STEP_CLEAR || b === STEP_CLEAR) return a === b;
  return a != null && b != null && Math.abs(a - b) < 1e-9;
}

class GrindController {
  constructor(entity) {
    this.entity = entity;
    this.hass = null;
    this.pending = null;
    this.timer = null;
    this.sent = [];
    this.own = [];
    this.wanted = null;
    this.resent = false;
    this.wantedConfirmed = false;
    this.seen = null;
    this.listeners = new Set(); // (event, detail) => void
  }

  _emit(event, detail) {
    for (const fn of [...this.listeners]) {
      try {
        fn(event, detail);
      } catch (_err) {
        // a listener's error is its own
      }
    }
  }

  // A new state of the number (1.0.0b5, fix rounds 2 and 3). Its value is
  // - a value we sent and is not confirmed yet: confirmed (taken out, with
  //   the ones sent before it; from then on it is ours no more);
  // - a value this tap series sent and not confirmed (a confirmation that
  //   came late or out of order): ours too;
  // - anything else: an outside change (an automation, a recipe chosen
  //   elsewhere, "not set"): a tap not sent yet is dropped and the series
  //   ends, the row follows the new value. An attribute change alone is no
  //   change.
  // A late value of ours once nothing is pending or open: the last tapped
  // value is sent again (once) only if it was never confirmed.
  observe(st) {
    const prev = this.seen;
    this.seen = st;
    if (!prev || prev === st || prev.state === st.state) return;
    // 1.0.0b8: "not set" (unknown) is a value too: the confirmation of a
    // clear_value call.
    const v = stepperValue(st);
    const i = v != null ? this.sent.findIndex((e) => sameStep(e.value, v)) : -1;
    if (i >= 0) {
      this.sent.splice(0, i + 1);
      const j = this.own.findIndex((x) => sameStep(x.value, v));
      if (j >= 0) this.own.splice(0, j + 1);
      if (this.wanted != null && sameStep(v, this.wanted)) this.wantedConfirmed = true;
      return;
    }
    if (!(v != null && this.own.some((x) => sameStep(x.value, v)))) {
      this.reset();
      return;
    }
    if (this.pending || this.sent.length || this.wanted == null) return;
    if (sameStep(v, this.wanted) || this.resent || this.wantedConfirmed) return;
    this.resent = true;
    this.pending = { value: this.wanted };
    this.send();
  }

  // The tap series ends (open calls are still recognised when confirmed).
  end() {
    this.own = [];
    this.wanted = null;
    this.resent = false;
    this.wantedConfirmed = false;
  }

  // Everything dropped: the row shows the state.
  reset() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.pending = null;
    this.sent = [];
    this.end();
  }

  // Sent values without a confirmation for GRIND_CONFIRM_MS are given up
  // (e.g. a value the number already had: no state change comes); the
  // series' own values are remembered as long, then it is forgotten.
  expire() {
    const now = Date.now();
    const max = DifluidGrindSelect.GRIND_CONFIRM_MS;
    this.sent = this.sent.filter((e) => now - e.sentAt < max);
    this.own = this.own.filter((e) => now - e.at < max);
    if (!this.sent.length && !this.pending && !this.own.length) this.end();
  }

  // The value to show: the last tapped one while a tap waits or a sent
  // value is open, else the number's state (null: none, also "cleared").
  shown(st) {
    this.observe(st);
    this.expire();
    let v;
    if (this.pending) v = this.pending.value;
    else if (this.sent.length) v = this.wanted != null ? this.wanted : this.sent[this.sent.length - 1].value;
    else v = stepperValue(st);
    return v === STEP_CLEAR ? null : v;
  }

  // Where the number ends if nothing more is sent: the newest open value,
  // else its state (STEP_CLEAR: not set).
  reference(st) {
    if (this.sent.length) return this.sent[this.sent.length - 1].value;
    return stepperValue(st);
  }

  // − / + (dir): shown at once, sent once the taps pause
  // (GRIND_DEBOUNCE_MS); back to where the number ends anyway: nothing
  // sent.
  tap(dir) {
    const st = this.hass && this.hass.states[this.entity];
    if (!st || st.state === "unavailable") return;
    const a = st.attributes || {};
    const next = grindStep(this.shown(st), dir, Number(a.min), Number(a.max), Number(a.step) || 1, a.first_step);
    if (next === null) return;
    this.wanted = next;
    this.resent = false;
    this.wantedConfirmed = false;
    const ref = this.reference(st);
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    if (this.pending && ref != null && sameStep(next, ref)) {
      this.pending = null;
    } else {
      this.pending = { value: next };
      this.timer = setTimeout(() => this.send(), DifluidGrindSelect.GRIND_DEBOUNCE_MS);
    }
    this._emit("change");
  }

  // A waiting tap is sent now (not awaited).
  sendNow() {
    if (this.timer) this.send();
  }

  // Before another action: a waiting tap is sent and every open call is
  // awaited (at most GRIND_FLUSH_MAX_MS: a call that never answers does not
  // block it). Resolves also when a call fails (that shows a toast).
  async flush() {
    this.sendNow();
    const open = this.sent.map((e) => e.done).filter(Boolean);
    if (!open.length) return;
    let timer = null;
    await Promise.race([
      Promise.allSettled(open),
      new Promise((resolve) => {
        timer = setTimeout(resolve, DifluidGrindSelect.GRIND_FLUSH_MAX_MS);
      }),
    ]);
    clearTimeout(timer);
  }

  send() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const p = this.pending;
    if (!p || !this.hass) return;
    this.pending = null;
    const entry = { value: p.value, sentAt: Date.now(), done: null };
    this.sent.push(entry);
    this.own.push({ value: p.value, at: entry.sentAt });
    // 1.0.0b8: "no value" through the integration's service (set_value
    // knows none).
    const done = p.value === STEP_CLEAR
      ? this.hass.callService(DOMAIN, "clear_value", { entity_id: this.entity })
      : this.hass.callService("number", "set_value", { entity_id: this.entity, value: p.value });
    entry.done = done && typeof done.then === "function" ? done : null;
    // Shown again once a missing confirmation is given up.
    setTimeout(() => this._emit("change"), DifluidGrindSelect.GRIND_CONFIRM_MS + 50);
    if (done && typeof done.catch === "function") {
      done.catch((err) => {
        // Failed: given up; with nothing else open the row shows the
        // number's state again, and why.
        this.sent = this.sent.filter((e) => e !== entry);
        this.own = this.own.filter((e) => e.at !== entry.sentAt || e.value !== entry.value);
        if (!this.sent.length && !this.pending) this.end();
        this._emit("error", err);
        this._emit("change");
      });
    }
  }
}

const GRIND_CONTROLLERS = new Map();
// The controller of a grind number (one per entity in this module);
// ``hass`` (optional) becomes its current one.
function grindController(entity, hass) {
  let ctrl = GRIND_CONTROLLERS.get(entity);
  if (!ctrl) {
    ctrl = new GrindController(entity);
    GRIND_CONTROLLERS.set(entity, ctrl);
  }
  if (hass) ctrl.hass = hass;
  return ctrl;
}
// Forget all controllers (tests: a fresh module state per scenario).
grindController.clear = () => GRIND_CONTROLLERS.clear();

// The rows of the grind feature: the grind setting and (1.0.0b8) the dose,
// each a number of the scale with − / value / +. ``field``: its key in the
// recipe select's ``modified_fields``; ``unit``: shown after the value
// (the number's unit, the dose's default "g").
const STEPPER_ROWS = [
  { key: "grind", find: (hass, ctx) => findGrindNumber(hass, ctx), label: "recipe_grind", dec: "grind_dec", inc: "grind_inc", clear: "grind_clear", field: "grind", unit: false },
  { key: "dose", find: (hass, ctx) => findDoseNumber(hass, ctx), label: "recipe_dose", dec: "dose_dec", inc: "dose_inc", clear: "dose_clear", field: "dose", unit: true },
];

class DifluidGrindSelect extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._context = null;
    this._grindEl = null; // the rows' host
    this._grindHtml = null;
    this._grindEntity = null;
    this._ctrl = null; // the grind setting's controller
    this._doseEntity = null;
    this._doseCtrl = null; // the dose's controller (1.0.0b8)
    this._listener = (event, detail) => {
      if (event === "error") this._toast(this._errorText(detail));
      else {
        this._grindHtml = null;
        this._render();
      }
    };
    if (this.shadowRoot && this.shadowRoot.addEventListener) {
      this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
    }
  }

  static getStubConfig() {
    return { type: "custom:difluid-grind-select" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  get hass() {
    return this._hass;
  }

  set context(context) {
    this._context = context;
    this._render();
  }

  // Before the context API (older Home Assistant): the entity's state.
  set stateObj(stateObj) {
    if (!this._context && stateObj) this._context = { entity_id: stateObj.entity_id };
    this._render();
  }

  _ctrls() {
    return [this._ctrl, this._doseCtrl].filter(Boolean);
  }

  connectedCallback() {
    for (const ctrl of this._ctrls()) ctrl.listeners.add(this._listener);
    if (this._featureHidden != null) setFeatureHidden(this, this._featureHidden, this._featureShown);
  }

  disconnectedCallback() {
    restoreFeatureWrapper(this);
    // A tap waiting for the pause is sent now, not lost.
    for (const ctrl of this._ctrls()) {
      ctrl.sendNow();
      ctrl.listeners.delete(this._listener);
    }
  }

  _t(key) {
    return STRINGS[lang(this._hass)][key] || STRINGS.en[key] || key;
  }

  _toast(message) {
    if (typeof this.dispatchEvent !== "function" || typeof CustomEvent === "undefined") return;
    this.dispatchEvent(new CustomEvent("hass-notification", {
      detail: { message }, bubbles: true, composed: true,
    }));
  }

  _errorText(err) {
    return (err && (err.message || (err.error && err.error.message))) || this._t("recipe_error");
  }

  _host() {
    if (this._grindEl) return this._grindEl;
    const host = document.createElement("div");
    host.className = "grind";
    this.shadowRoot.appendChild(host);
    this._grindEl = host;
    return host;
  }

  // Follow the number of a row (another entity: another controller).
  _follow(entityProp, ctrlProp, id) {
    if (id === this[entityProp]) return;
    if (this[ctrlProp]) this[ctrlProp].listeners.delete(this._listener);
    this[entityProp] = id;
    this[ctrlProp] = id ? grindController(id, this._hass) : null;
    if (this[ctrlProp]) this[ctrlProp].listeners.add(this._listener);
    this._grindHtml = null;
  }

  // One row: label, − / value / +, "modified" against the chosen recipe,
  // values outside the range in the warning colour.
  _rowHtml(spec, st, ctrl, modifiedFields) {
    ctrl.hass = this._hass;
    const a = st.attributes || {};
    const lang_ = lang(this._hass);
    const off = st.state === "unavailable";
    const value = off ? null : ctrl.shown(st);
    const min = Number(a.min);
    const max = Number(a.max);
    const step = Number(a.step) || 1;
    const unit = spec.unit ? ` ${a.unit_of_measurement || "g"}` : "";
    const fmt = (v) => `${formatGrind(v, step, lang_)}${unit}`;
    const out = value != null && (value < min || value > max);
    const modified = modifiedFields.has(spec.field);
    const text = value == null ? "—" : fmt(value);
    const dis = (dir) => (off || grindStep(value, dir, min, max, step, a.first_step) === null ? ' disabled aria-disabled="true"' : "");
    // 1.0.0b8: − on the minimum clears the value: its own label.
    const clears = !off && grindStep(value, -1, min, max, step) === STEP_CLEAR;
    const icon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"></path></svg>`;
    const outTitle = out
      ? this._t("grind_out_of_range").replace("{min}", fmt(min)).replace("{max}", fmt(max))
      : value == null ? this._t("grind_unset") : "";
    const mark = modified ? ` data-modified="true" title="${escapeHtml(this._t("recipe_modified_hint"))}"` : "";
    const k = spec.key;
    return `<div class="row${modified ? " modified" : ""}" data-role="${k}-row"${mark}>`
      + `<span class="row-label">${escapeHtml(this._t(spec.label))}</span>`
      + `<div class="number compact${off ? " unavailable" : ""}" data-role="${k}">`
      + `<button class="button minus" data-action="${k}-dec" aria-label="${escapeHtml(this._t(clears ? spec.clear : spec.dec))}"${dis(-1)}>${icon(ICON_MINUS)}</button>`
      + `<span class="value${out ? " out" : ""}" data-role="${k}-value"${outTitle ? ` title="${escapeHtml(outTitle)}"` : ""}>${escapeHtml(text)}</span>`
      + `<button class="button plus" data-action="${k}-inc" aria-label="${escapeHtml(this._t(spec.inc))}"${dis(1)}>${icon(ICON_PLUS)}</button>`
      + `</div></div>`;
  }

  _render() {
    if (!this._config || !this._hass) return;
    const [grindSpec, doseSpec] = STEPPER_ROWS;
    const grindId = grindSpec.find(this._hass, this._context);
    const doseId = doseSpec.find(this._hass, this._context);
    this._follow("_grindEntity", "_ctrl", grindId);
    this._follow("_doseEntity", "_doseCtrl", doseId);
    const grindSt = grindId ? this._hass.states[grindId] : null;
    const doseSt = doseId ? this._hass.states[doseId] : null;
    // Without either number (an older integration): nothing, no height.
    setFeatureHidden(this, !grindSt && !doseSt, "block");
    if (!grindSt && !doseSt) {
      if (this._grindEl) this._grindEl.innerHTML = "";
      this._grindHtml = "";
      return;
    }
    const host = this._host();
    const modifiedFields = recipeModified(this._hass, this._context);
    let rows = "";
    if (grindSt) rows += this._rowHtml(grindSpec, grindSt, this._ctrl, modifiedFields);
    if (doseSt) rows += this._rowHtml(doseSpec, doseSt, this._doseCtrl, modifiedFields);
    const html = `<style>${DifluidGrindSelect.styles}</style>${rows}`;
    if (html === this._grindHtml) return;
    this._grindHtml = html;
    host.innerHTML = html;
  }

  _onClick(ev) {
    const target = ev.target && ev.target.closest ? ev.target.closest("[data-action]") : null;
    if (!target || target.disabled) return;
    ev.stopPropagation();
    const action = target.dataset.action;
    const m = /^(grind|dose)-(dec|inc)$/.exec(action || "");
    if (!m) return;
    const ctrl = m[1] === "grind" ? this._ctrl : this._doseCtrl;
    if (!ctrl) return;
    ctrl.hass = this._hass;
    ctrl.tap(m[2] === "inc" ? 1 : -1);
  }
}

// Theme tokens only (HA's number button tokens, the warning colour for
// "modified" and values outside the range).
DifluidGrindSelect.styles = `
  :host { display: block; width: 100%; }
  .grind { width: 100%; min-width: 0; display: flex; flex-direction: column; gap: 8px; }
  .grind .row { display: flex; align-items: center; justify-content: flex-end; gap: 10px; height: ${PREVIEW_ROW_H}px; min-width: 0; }
  .grind .row-label { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; font-family: var(--ha-font-family-body, inherit); font-size: 12px; color: var(--secondary-text-color); white-space: nowrap; }
  .grind .number { position: relative; display: flex; align-items: center; justify-content: space-between; width: ${PREVIEW_RATIO_W}px; height: ${PREVIEW_ROW_H}px; flex: none; border-radius: var(--feature-border-radius, 12px); overflow: hidden; color: var(--primary-text-color); font-family: var(--ha-font-family-body, inherit); font-size: 14px; font-weight: var(--ha-font-weight-medium, 500); }
  .grind .number::before { content: ""; position: absolute; inset: 0; background-color: var(--control-number-buttons-background-color, var(--disabled-color)); opacity: var(--control-number-buttons-background-opacity, 0.2); pointer-events: none; }
  .grind .number.unavailable { color: var(--disabled-text-color, var(--disabled-color)); }
  .grind .value { position: relative; flex: 1; text-align: center; font-variant-numeric: tabular-nums; }
  .grind .value.out { color: var(--warning-color); }
  .grind .button { position: relative; width: 35px; height: 100%; padding: 0; border: none; background: none; color: inherit; cursor: pointer; display: flex; align-items: center; justify-content: center; }
  .grind .button svg { width: 16px; height: 16px; fill: currentColor; }
  .grind .button[disabled] { opacity: 0.4; cursor: not-allowed; }
  .grind .button:focus-visible { outline: 2px solid var(--control-number-buttons-focus-color, var(--secondary-text-color)); outline-offset: -2px; border-radius: var(--feature-border-radius, 12px); }
  .grind .row.modified .row-label { color: var(--warning-color); }
  .grind .row.modified .row-label::after { content: " ●"; }
  .grind .row.modified .number { outline: 1px solid var(--warning-color); outline-offset: -1px; }
`;
DifluidGrindSelect.GRIND_DEBOUNCE_MS = 400;
// A sent value without a confirmation (state change) is given up after this.
DifluidGrindSelect.GRIND_CONFIRM_MS = 5000;
// Longest wait for open grind calls before another action goes ahead.
DifluidGrindSelect.GRIND_FLUSH_MAX_MS = 3000;

// --------------------------------------------------- profile editor card
//
// Card "custom:difluid-profile-editor" (1.0.0): pick a pump profile, see its
// curve, edit an own profile's phases (variant A "phase list": the preview
// on top, below it sortable phase cards, one expanded with the full form).
// Built-in profiles are read-only (duplicate to change one). The definition
// is the GaggiMate-subset JSON the integration validates; the card keeps
// fields it does not know (round trip). Websocket: difluid_scale/profile/
// list, get, validate, preview, save, duplicate, delete.

const EDITOR_DEBOUNCE_MS = 300; // draft change -> validate + preview
// 1.0.0b4: the chooser's value of a new, not yet saved profile ("New").
const EDITOR_NEW = "__new__";
const EDITOR_GRAPH_H = 96; // px, the preview's plot
const EDITOR_AXIS_W = 34; // px, the 100 % / 0 % labels left of the plot
const EDITOR_HIT_MIN = 44; // px, the narrowest tap area of a phase in the preview
const EDITOR_NARROW = 600; // px: below, the phone layout
const EDITOR_TRANSITIONS = ["instant", "linear", "ease-in", "ease-out", "ease-in-out"];
const EDITOR_TARGETS = ["volumetric", "flow", "ratio"];
const EDITOR_LIMITS = {
  label_max: 60, phases_max: 20, targets_max: 8, duration_max: 600,
  power_max: 100, flow_max: 10, weight_max: 500, ratio_max: 20,
};
const ICON_DRAG = "M9,3A2,2 0 0,1 11,5A2,2 0 0,1 9,7A2,2 0 0,1 7,5A2,2 0 0,1 9,3M15,3A2,2 0 0,1 17,5A2,2 0 0,1 15,7A2,2 0 0,1 13,5A2,2 0 0,1 15,3M9,10A2,2 0 0,1 11,12A2,2 0 0,1 9,14A2,2 0 0,1 7,12A2,2 0 0,1 9,10M15,10A2,2 0 0,1 17,12A2,2 0 0,1 15,14A2,2 0 0,1 13,12A2,2 0 0,1 15,10M9,17A2,2 0 0,1 11,19A2,2 0 0,1 9,21A2,2 0 0,1 7,19A2,2 0 0,1 9,17M15,17A2,2 0 0,1 17,19A2,2 0 0,1 15,21A2,2 0 0,1 13,19A2,2 0 0,1 15,17Z";
const ICON_UP = "M7.41,15.41L12,10.83L16.59,15.41L18,14L12,8L6,14L7.41,15.41Z";
const ICON_DOWN = "M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z";
const ICON_COLLAPSE = "M16.59,5.41L15.17,4L12,7.17L8.83,4L7.41,5.41L12,10M7.41,18.59L8.83,20L12,16.83L15.17,20L16.59,18.59L12,14L7.41,18.59Z"; // mdi:unfold-less-horizontal
const ICON_COPY = "M19,21H8V7H19M19,5H8A2,2 0 0,0 6,7V21A2,2 0 0,0 8,23H19A2,2 0 0,0 21,21V7A2,2 0 0,0 19,5M16,1H4A2,2 0 0,0 2,3V17H4V3H16V1Z";
const ICON_CLOSE = "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z";
const ICON_ALERT = "M13,13H11V7H13M13,17H11V15H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z";

const EDITOR_STRINGS = {
  en: {
    picker_name: "DiFluid profile editor",
    picker_desc: "Edit pump profiles: phases, pump, transitions and exits, with a live preview.",
    profile: "Profile",
    builtin: "built-in",
    own: "own",
    modified: "modified",
    save: "Save",
    saving: "Saving…",
    saved: "Saved",
    duplicate: "Duplicate",
    new: "New",
    new_label: "New profile",
    new_unsaved: "not saved yet",
    delete: "Delete profile",
    delete_title: "Delete profile",
    delete_text: "Delete the profile “{name}”? Beans that use it go back to Standard.",
    cancel: "Cancel",
    delete_ok: "Delete",
    name: "Name",
    builtin_hint: "Built-in profiles are read-only. Duplicate it to change it.",
    in_recipes: "Used by the recipes {names}: it cannot be deleted.",
    errors_one: "1 error – not saved",
    errors_many: "{n} errors – not saved",
    conflict: "This profile was changed elsewhere since it was loaded. Your changes were not saved.",
    reload: "Reload",
    failed: "Could not save the profile",
    load_failed: "Could not load the profiles",
    no_scale: "No DiFluid scale found",
    loading: "Loading…",
    phases: "Phases",
    of: "{n} of {max}",
    add_phase: "Add phase",
    phase_default: "Phase {n}",
    phase_name: "Phase name",
    move: "Move phase (arrow keys)",
    move_up: "Move phase up",
    move_down: "Move phase down",
    remove_phase: "Remove phase",
    expand: "Show phase",
    collapse: "Hide phase",
    pump: "Pump",
    power: "Power",
    flow: "Flow",
    pause: "Pause",
    target_weight: "Target weight",
    stop_target: "Target",
    or: "or",
    ends_shot: "Ends the shot. Without a target in the last phase the shot is stopped by hand.",
    manual_note: "Stopped by hand: the last phase has no target (Weight ≥ or Ratio ≥).",
    pump_min_hint: "0 % = pump minimum ({min} %)",
    pump_min_unmeasured: "Pump minimum not measured: 0 % = pump at 0 %; use Pause for a bloom",
    transition: "Transition",
    instant: "instant",
    linear: "linear",
    "ease-in": "ease-in",
    "ease-out": "ease-out",
    "ease-in-out": "ease-in-out",
    max_duration: "max. duration",
    exits: "Exit conditions – the first one met ends the phase",
    exits_short: "Exit conditions",
    no_exits: "no exits",
    add_exit: "Exit",
    add_exit_label: "Add exit condition",
    remove_exit: "Remove exit condition",
    weight: "Weight",
    ratio: "Ratio",
    gte: "at least",
    lte: "at most",
    recipe_switch: "adjustable in recipe",
    recipe_short: "Recipe",
    less: "less",
    more: "more",
    preview_label: "Preview: pump power over time",
    err_required: "Required",
    err_number: "Enter a number",
    err_range: "Must be {min}–{max}{unit}",
    err_range_open: "Must be > {min} and ≤ {max}{unit}",
    err_too_long: "At most {max} characters",
    err_too_many: "At most {max}",
    err_too_few: "At least one phase",
    err_reserved: "A built-in profile has this name",
    err_taken: "Another profile has this name",
    err_stage2: "Needs a pressure sensor (not supported)",
    err_param: "Not an adjustable value",
    err_invalid: "Invalid value",
    err_in_recipe: "Used by the recipes {names}: not deleted.",
    err_in_recipe_one: "Used by the recipe {names}: not deleted.",
    in_recipes_one: "Used by the recipe {names}: it cannot be deleted.",
    switch_title: "Unsaved changes",
    switch_text: "“{name}” has unsaved changes. Discard them and open the other profile?",
    switch_text_new: "“{name}” has unsaved changes. Discard them and start a new profile?",
    keep: "Keep editing",
    discard: "Discard",
    override_hint: "Recipe {recipe}: {value}",
    no_copy: "Target time cannot be duplicated: its adaptive throttle is not a phase course.",
    recipe_values: "Recipe values",
    valve: "Valve",
    moved: "{name} moved to position {n}",
    changed_elsewhere: "This profile was changed elsewhere. Reload to see it (unsaved changes are lost).",
  },
  de: {
    picker_name: "DiFluid Profil-Editor",
    picker_desc: "Pumpenprofile bearbeiten: Phasen, Pumpe, Übergänge und Ausstiege, mit Live-Vorschau.",
    profile: "Profil",
    builtin: "eingebaut",
    own: "eigenes",
    modified: "geändert",
    save: "Speichern",
    saving: "Speichert…",
    saved: "Gespeichert",
    duplicate: "Duplizieren",
    new: "Neu",
    new_label: "Neues Profil",
    new_unsaved: "noch nicht gespeichert",
    delete: "Profil löschen",
    delete_title: "Profil löschen",
    delete_text: "Das Profil „{name}“ löschen? Bohnen, die es nutzen, gehen auf Standard zurück.",
    cancel: "Abbrechen",
    delete_ok: "Löschen",
    name: "Name",
    builtin_hint: "Eingebaute Profile sind schreibgeschützt. Zum Ändern duplizieren.",
    in_recipes: "Verwendet von den Rezepten {names}: kann nicht gelöscht werden.",
    errors_one: "1 Fehler – nicht gespeichert",
    errors_many: "{n} Fehler – nicht gespeichert",
    conflict: "Das Profil wurde inzwischen anderswo geändert. Deine Änderungen wurden nicht gespeichert.",
    reload: "Neu laden",
    failed: "Profil konnte nicht gespeichert werden",
    load_failed: "Profile konnten nicht geladen werden",
    no_scale: "Keine DiFluid-Waage gefunden",
    loading: "Lädt…",
    phases: "Phasen",
    of: "{n} von {max}",
    add_phase: "Phase hinzufügen",
    phase_default: "Phase {n}",
    phase_name: "Phasenname",
    move: "Phase verschieben (Pfeiltasten)",
    move_up: "Phase nach oben",
    move_down: "Phase nach unten",
    remove_phase: "Phase entfernen",
    expand: "Phase zeigen",
    collapse: "Phase einklappen",
    pump: "Pumpe",
    power: "Leistung",
    flow: "Fluss",
    pause: "Pause",
    target_weight: "Zielgewicht",
    stop_target: "Ziel",
    or: "oder",
    ends_shot: "Beendet den Bezug. Ohne Ziel in der letzten Phase stoppt der Bezug von Hand.",
    manual_note: "Stopp von Hand: Die letzte Phase hat kein Ziel (Gewicht ≥ oder Ratio ≥).",
    pump_min_hint: "0 % = Fördergrenze ({min} %)",
    pump_min_unmeasured: "Fördergrenze nicht gemessen: 0 % = Pumpe auf 0 %; für ein Blooming Pause wählen",
    transition: "Übergang",
    instant: "sofort",
    linear: "linear",
    "ease-in": "ease-in",
    "ease-out": "ease-out",
    "ease-in-out": "ease-in-out",
    max_duration: "max. Dauer",
    exits: "Ausstiegsbedingungen – die erste erfüllte beendet die Phase",
    exits_short: "Ausstiegsbedingungen",
    no_exits: "keine Ausstiege",
    add_exit: "Ausstieg",
    add_exit_label: "Ausstiegsbedingung hinzufügen",
    remove_exit: "Ausstiegsbedingung entfernen",
    weight: "Gewicht",
    ratio: "Ratio",
    gte: "mindestens",
    lte: "höchstens",
    recipe_switch: "im Rezept einstellbar",
    recipe_short: "Rezept",
    less: "weniger",
    more: "mehr",
    preview_label: "Vorschau: Pumpenleistung über die Zeit",
    err_required: "Pflichtfeld",
    err_number: "Zahl eingeben",
    err_range: "Muss {min}–{max}{unit} sein",
    err_range_open: "Muss > {min} und ≤ {max}{unit} sein",
    err_too_long: "Höchstens {max} Zeichen",
    err_too_many: "Höchstens {max}",
    err_too_few: "Mindestens eine Phase",
    err_reserved: "So heißt ein eingebautes Profil",
    err_taken: "So heißt schon ein anderes Profil",
    err_stage2: "Braucht einen Drucksensor (nicht unterstützt)",
    err_param: "Kein einstellbarer Wert",
    err_invalid: "Ungültiger Wert",
    err_in_recipe: "Verwendet von den Rezepten {names}: nicht gelöscht.",
    err_in_recipe_one: "Verwendet vom Rezept {names}: nicht gelöscht.",
    in_recipes_one: "Verwendet vom Rezept {names}: kann nicht gelöscht werden.",
    switch_title: "Ungespeicherte Änderungen",
    switch_text: "„{name}“ hat ungespeicherte Änderungen. Verwerfen und das andere Profil öffnen?",
    switch_text_new: "„{name}“ hat ungespeicherte Änderungen. Verwerfen und ein neues Profil beginnen?",
    keep: "Weiter bearbeiten",
    discard: "Verwerfen",
    override_hint: "Rezept {recipe}: {value}",
    no_copy: "Zielzeit lässt sich nicht duplizieren: ihre adaptive Drossel ist kein Phasenverlauf.",
    recipe_values: "Rezept-Werte",
    valve: "Ventil",
    moved: "{name} an Position {n} verschoben",
    changed_elsewhere: "Dieses Profil wurde anderswo geändert. Neu laden zeigt es (ungespeicherte Änderungen gehen verloren).",
  },
};

// An own profile's adjustable value for people (recipe dialog, 1.0.0):
// "<phase> · <field>" and its unit. info: {phase, field, target_type}.
function ownParamLabel(info, language) {
  const s = EDITOR_STRINGS[language === "de" ? "de" : "en"];
  let what;
  let unit = "";
  if (info.field === "power") [what, unit] = [`${s.pump} ${s.power}`, "%"];
  else if (info.field === "flow") [what, unit] = [`${s.pump} ${s.flow}`, "g/s"];
  else if (info.field === "duration") [what, unit] = [s.max_duration, "s"];
  else {
    const type = info.target_type || "volumetric";
    what = `${s.add_exit} ${type === "volumetric" ? s.weight : type === "flow" ? s.flow : s.ratio}`;
    unit = type === "volumetric" ? "g" : type === "flow" ? "g/s" : "×";
  }
  return { label: `${info.phase} · ${what}`, unit };
}

let editorUid = 0;
const editorId = (prefix) => `${prefix}${++editorUid}`;

// Pump mode of a phase definition: "power" | "flow" | "pause". 1.0.0b2:
// a pause is ``{target: "pause"}``; a numeric 0 is 0 % power (the pump
// minimum). Drafts are in the current format (draftFromDefinition).
function editorPumpMode(raw) {
  const pump = raw && raw.pump;
  if (pump && typeof pump === "object") return pump.target === "pause" ? "pause" : "flow";
  return "power";
}

// The current profile format (1.0.0b2, ``x_format``): numeric 0 = 0 % (the
// pump minimum), a pause is ``{target: "pause"}``.
const PROFILE_FORMAT = 2;

// The editor's working copy of a definition. Phases and exits get ids
// (``uid``/``tuid``) so a reorder or a removal keeps what belongs to them:
// the "adjustable in recipe" switches (``x_params``: {key, phase index,
// field}) are held per phase id and field and turned back into indices
// when the draft is sent. Unknown fields stay in ``raw`` (round trip).
// 1.0.0b4 (profiles.manual_stop): the draft has phases and its last phase
// no "≥" weight or ratio exit, so an own profile of it is stopped by hand.
function editorManualStop(draft) {
  const phases = (draft && draft.phases) || [];
  const last = phases[phases.length - 1];
  if (!last) return false;
  return !last.targets.some((t) => (t.raw.type === "volumetric" || t.raw.type === "ratio") && (t.raw.operator || "gte") === "gte");
}

function draftFromDefinition(def) {
  const data = { ...(def || {}) };
  // A legacy definition (no format marker): its numeric 0 was a pause.
  const legacy = data.x_format !== PROFILE_FORMAT;
  data.x_format = PROFILE_FORMAT;
  const rawPhases = (Array.isArray(data.phases) ? data.phases : []).map((ph) => (
    legacy && ph && typeof ph === "object" && ph.pump === 0 ? { ...ph, pump: { target: "pause" } } : ph
  ));
  const rawParams = Array.isArray(data.x_params) ? data.x_params : null;
  delete data.phases;
  delete data.x_params;
  const phases = rawPhases.map((ph) => {
    const raw = { ...(ph || {}) };
    const targets = Array.isArray(raw.targets) ? raw.targets.map((t) => ({ tuid: editorId("t"), raw: { ...(t || {}) } })) : [];
    const hadTargets = Object.prototype.hasOwnProperty.call(raw, "targets");
    delete raw.targets;
    return { uid: editorId("p"), raw, targets, hadTargets };
  });
  const params = [];
  for (const p of rawParams || []) {
    if (!p || typeof p !== "object") continue;
    const ph = phases[p.phase];
    if (!ph) continue;
    const m = /^targets\[(\d)\]\.value$/.exec(p.field || "");
    if (m) {
      const t = ph.targets[Number(m[1])];
      if (t) params.push({ key: p.key || null, uid: ph.uid, field: "target", tuid: t.tuid });
    } else if (["power", "flow", "duration"].includes(p.field)) {
      params.push({ key: p.key || null, uid: ph.uid, field: p.field, tuid: null });
    }
  }
  return { data, phases, params, hadParams: rawParams !== null, keys: {} };
}

// Whether a draft parameter still names a value of its phase.
function editorParamFits(draft, param) {
  const ph = draft.phases.find((p) => p.uid === param.uid);
  if (!ph) return false;
  const mode = editorPumpMode(ph.raw);
  if (param.field === "power") return mode === "power";
  if (param.field === "flow") return mode === "flow";
  if (param.field === "duration") return true;
  return ph.targets.some((t) => t.tuid === param.tuid);
}

// The definition JSON of a draft (what the websocket gets).
function definitionFromDraft(draft) {
  const out = { ...draft.data, x_format: PROFILE_FORMAT };
  out.phases = draft.phases.map((ph) => {
    const raw = { ...ph.raw };
    if (ph.targets.length || ph.hadTargets) raw.targets = ph.targets.map((t) => ({ ...t.raw }));
    return raw;
  });
  const params = [];
  for (const p of draft.params) {
    if (!editorParamFits(draft, p)) continue;
    const i = draft.phases.findIndex((ph) => ph.uid === p.uid);
    const field = p.field === "target"
      ? `targets[${draft.phases[i].targets.findIndex((t) => t.tuid === p.tuid)}].value`
      : p.field;
    // A new switch has no key yet: the integration gives it one on save.
    params.push(p.key ? { key: p.key, phase: i, field } : { phase: i, field });
  }
  if (params.length || draft.hadParams) out.x_params = params;
  return out;
}

// Move an item of a list from index ``from`` to ``to`` (a copy).
function editorMove(list, from, to) {
  const out = list.slice();
  if (from < 0 || from >= out.length) return out;
  const [item] = out.splice(from, 1);
  out.splice(Math.max(0, Math.min(out.length, to)), 0, item);
  return out;
}

// Where a dragged row lands: rows are [{top, height}] in list order, the
// dragged one (index ``from``) moved by ``dy`` px; its new index is the
// number of other rows whose middle lies above its own middle.
function editorDropIndex(rows, from, dy) {
  const r = rows[from];
  if (!r) return from;
  const mid = r.top + r.height / 2 + dy;
  let index = 0;
  rows.forEach((o, i) => {
    if (i !== from && o.top + o.height / 2 < mid) index++;
  });
  return index;
}

// Tap areas of the phases in the preview: each phase's section [x0, x1],
// widened around its middle to at least ``min`` px (very short phases stay
// selectable) and kept inside [left, right]. Drawn widest first, so a
// narrow phase's area lies on top of its neighbours' (hits: [{index, x,
// width}] in drawing order).
function editorPhaseHits(sections, min, left, right) {
  const hits = sections.map((s, index) => {
    let x = s.x0;
    let width = Math.max(0, s.x1 - s.x0);
    if (width < min) {
      x = (s.x0 + s.x1) / 2 - min / 2;
      width = min;
    }
    x = Math.max(left, Math.min(x, right - width));
    return { index, x, width: Math.min(width, right - left), real: s.x1 - s.x0 };
  });
  return hits.sort((a, b) => b.real - a.real);
}

// The phase and exit ids of a draft by position (for values the server
// names by index): [{uid, targets: [tuid]}].
function draftUidsAt(draft) {
  return draft ? draft.phases.map((p) => ({ uid: p.uid, targets: p.targets.map((t) => t.tuid) })) : null;
}

class DifluidProfileEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._width = 0;
    this._list = null; // profile/list result
    this._selected = null; // profile id
    this._loaded = null; // profile/get result
    this._draft = null;
    this._baseline = "";
    this._open = null; // uid of the expanded phase
    this._errors = []; // validate errors of the current draft
    this._preview = null; // {profile, pump_min, auto_stop_target} of the last valid draft
    this._state = "idle"; // idle | loading | error | noscale
    this._busy = false;
    this._message = null; // {kind: "error"|"info"|"conflict", text}
    this._confirm = null; // {kind: "delete"} | {kind: "switch", to}
    this._timer = null;
    this._token = 0;
    this._previewUids = []; // the phases (ids) the preview was drawn for
    this._hints = []; // the chosen recipe's values over this profile's: [{uid, field, tuid, value}]
    this._announce = ""; // live region text (reorder)
    this._selectCache = null;
    this._debounceMs = EDITOR_DEBOUNCE_MS;
    this._drag = null;
    this._optionsKey = null;
    this._html = null;
    const root = this.shadowRoot;
    if (root && root.addEventListener) {
      root.addEventListener("click", (ev) => this._onEvent(ev, "click"));
      root.addEventListener("change", (ev) => this._onEvent(ev, "change"));
      root.addEventListener("input", (ev) => this._onEvent(ev, "input"));
      root.addEventListener("keydown", (ev) => this._onKey(ev));
      root.addEventListener("pointerdown", (ev) => this._onPointerDown(ev));
      // A redraw postponed while a text field had the focus: once the
      // focus is on no text field any more and no tap is under way (the
      // tapped button must still be there for its click).
      root.addEventListener("focusout", () => {
        if (!this._patched) return;
        clearTimeout(this._focusTimer);
        this._focusTimer = setTimeout(() => this._settle(), 0);
      });
      root.addEventListener("pointerdown", (ev) => this._pointerStart(ev), true);
    }
  }

  static getStubConfig() {
    return { type: "custom:difluid-profile-editor" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._start();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._start();
    else this._watchOptions();
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 10;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  connectedCallback() {
    if (!this._resize && typeof ResizeObserver !== "undefined") {
      this._resize = new ResizeObserver((entries) => {
        const w = Math.round(entries[0].contentRect.width);
        if (w && w !== this._width) {
          this._width = w;
          this._render();
        }
      });
      this._resize.observe(this);
    }
  }

  disconnectedCallback() {
    // A tap or drag under way ends (their window listeners go).
    this._endTap();
    clearTimeout(this._focusTimer);
    this._focusTimer = null;
    if (this._dragOff) this._dragOff();
    this._dragOff = null;
    this._drag = null;
    if (this._resize) this._resize.disconnect();
    this._resize = null;
    if (this._timer) clearTimeout(this._timer);
    this._timer = null;
  }

  // ------------------------------------------------------------ helpers

  _lang() {
    return lang(this._hass);
  }

  _t(key, vars) {
    const l = this._lang();
    let text = EDITOR_STRINGS[l][key] ?? EDITOR_STRINGS.en[key] ?? key;
    if (vars) for (const [k, v] of Object.entries(vars)) text = text.split(`{${k}}`).join(String(v));
    return text;
  }

  _language() {
    const h = this._hass;
    return (h && ((h.locale && h.locale.language) || h.language)) || undefined;
  }

  _num(v, maxDigits = 2) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "";
    return n.toLocaleString(this._lang(), { minimumFractionDigits: 0, maximumFractionDigits: maxDigits });
  }

  get _narrow() {
    return this._width > 0 && this._width < EDITOR_NARROW;
  }

  get _limits() {
    return { ...EDITOR_LIMITS, ...((this._loaded && this._loaded.limits) || {}) };
  }

  get _readOnly() {
    return !this._loaded || !!this._loaded.builtin;
  }

  get _dirty() {
    return !!this._draft && JSON.stringify(definitionFromDraft(this._draft)) !== this._baseline;
  }

  // 1.0.0b4: a new profile ("New"), not stored yet (no id).
  get _isNew() {
    return !!this._loaded && !this._loaded.builtin && this._loaded.id == null;
  }

  // Save is possible: changes (a new profile: at least one phase, the
  // server refuses none with "at least one phase").
  get _canSave() {
    if (this._readOnly || this._busy || !this._draft) return false;
    if (this._isNew) return this._draft.phases.length > 0;
    return this._dirty;
  }

  // A free name for a new profile: "New profile", "New profile 2", ...
  // (unique among the listed profiles, case-insensitive; the server checks
  // it again on save and names a taken one at the name field).
  _newLabel() {
    const base = this._t("new_label");
    const taken = new Set();
    for (const p of (this._list && this._list.profiles) || []) {
      for (const v of [p.label, p.name]) if (v) taken.add(String(v).trim().toLocaleLowerCase());
    }
    let n = 1;
    for (;;) {
      const label = n === 1 ? base : `${base} ${n}`;
      if (!taken.has(label.toLocaleLowerCase())) return label;
      n++;
    }
  }

  // The scale the card is for: the configured entity (any of the
  // integration's), else device or entry, else the only one.
  _target() {
    const c = this._config || {};
    const t = {};
    if (c.entity) t.entity_id = c.entity;
    if (c.device_id) t.device_id = c.device_id;
    if (c.entry_id) t.entry_id = c.entry_id;
    return t;
  }

  _ws(type, extra = {}) {
    return this._hass.callWS({ type: `${DOMAIN}/${type}`, ...this._target(), language: this._language(), ...extra });
  }

  // The scale's pump profile select and recipe select (from the registry;
  // cached per registry object): the configured entity, else the
  // configured device's, else the only scale's.
  _selects() {
    const h = this._hass;
    const ents = (h && h.entities) || null;
    if (!ents) return { profile: null, recipe: null };
    if (this._selectCache && this._selectCache.ents === ents) return this._selectCache;
    const c = this._config || {};
    const ours = (key) => Object.keys(ents).filter((id) => ents[id] && ents[id].platform === DOMAIN && ents[id].translation_key === key);
    let device = c.device_id || null;
    if (!device && c.entity && ents[c.entity]) device = ents[c.entity].device_id || null;
    const pick = (key) => {
      const ids = ours(key);
      if (device) return ids.find((id) => ents[id].device_id === device) || null;
      return ids.length === 1 ? ids[0] : null;
    };
    this._selectCache = { ents, profile: pick("pump_profile"), recipe: pick("recipe") };
    return this._selectCache;
  }

  // The profile list follows imports, renames and deletes elsewhere (the
  // profile select's options); the recipe hints follow the chosen recipe.
  _watchOptions() {
    const { profile, recipe } = this._selects();
    const states = (this._hass && this._hass.states) || {};
    const st = profile ? states[profile] : null;
    const key = st && st.attributes && Array.isArray(st.attributes.options) ? st.attributes.options.join("\u0001") : null;
    const rs = recipe ? states[recipe] : null;
    // The chosen recipe and the profile revision (it also changes with the
    // flow at 100 %), also without a recipe select.
    const rkey = rs || st ? [
      rs ? rs.state : "", (rs && rs.attributes && rs.attributes.recipe_id) || "",
      st && st.attributes ? st.attributes.profile_revision || "" : "",
    ].join("\u0001") : null;
    if (key !== this._optionsKey) {
      const had = this._optionsKey !== null;
      this._optionsKey = key;
      if (had && key !== null && this._list) this._loadList(false);
    }
    if (rkey !== this._recipeKey) {
      const had = this._recipeKey !== undefined && this._recipeKey !== null;
      this._recipeKey = rkey;
      if (had && this._loaded && !this._busy) this._refreshHints();
    }
  }

  // The chosen recipe changed: its values over this profile (hints) and
  // the recipes using it, without touching the draft.
  async _refreshHints() {
    if (this._isNew) return; // nothing stored yet
    const id = this._loaded.id;
    let res;
    try {
      res = await this._ws("profile/get", { profile: id });
    } catch (_err) {
      return;
    }
    if (!this._loaded || this._loaded.id !== id) return;
    // The measured flow at 100 % may have changed (the preview draws with it).
    this._fullFlow = res.full_flow ?? null;
    this._pumpMin = Number(res.pump_min) || 0;
    if (res.revision !== this._loaded.revision) {
      // Changed elsewhere: its hints would belong to another definition.
      this._message = { kind: "conflict", text: this._t("changed_elsewhere") };
      // In the message area: a field being typed in keeps its focus.
      this._render();
      return;
    }
    this._loaded = { ...this._loaded, recipes: res.recipes, recipe_overrides: res.recipe_overrides };
    this._hints = this._hintsFor(res.recipe_overrides, this._storedUids);
    this._render();
  }

  // Override values (phase index and field of the stored definition) on
  // the draft's phases and exits by their ids (they follow a reorder).
  _hintsFor(overrides, stored) {
    if (!overrides || !Array.isArray(overrides.values) || !stored) return [];
    const out = [];
    for (const v of overrides.values) {
      const ph = stored[v.phase];
      if (!ph) continue;
      const m = /^targets\[(\d)\]\.value$/.exec(v.field || "");
      if (m) {
        const tuid = ph.targets[Number(m[1])];
        if (tuid) out.push({ uid: ph.uid, field: "target", tuid, value: v.value, recipe: overrides.recipe });
      } else {
        out.push({ uid: ph.uid, field: v.field, tuid: null, value: v.value, recipe: overrides.recipe });
      }
    }
    return out;
  }

  // ------------------------------------------------------------ loading

  async _start() {
    if (!this._hass || !this._config || this._started) {
      this._render();
      return;
    }
    this._started = true;
    this._watchOptions();
    await this._loadList(true);
  }

  async _loadList(choose) {
    if (!this._list) this._state = "loading";
    this._render();
    let list;
    try {
      list = await this._ws("profile/list");
    } catch (err) {
      this._state = err && err.code === "not_found" ? "noscale" : "error";
      this._render();
      return;
    }
    this._list = list;
    this._state = "idle";
    const ids = (list.profiles || []).map((p) => p.id);
    // A new, unsaved profile (1.0.0b4) stays open.
    if (!choose && this._isNew) {
      this._render();
    } else if (choose || !ids.includes(this._selected)) {
      const wanted = this._config && this._config.profile;
      const byLabel = wanted && (list.profiles || []).find((p) => p.id === wanted || p.label === wanted);
      await this._load(byLabel ? byLabel.id : list.active || ids[0]);
    } else {
      this._render();
    }
  }

  async _load(id) {
    if (!id) return;
    this._selected = id;
    this._message = null;
    this._confirm = null;
    this._render();
    let res;
    try {
      res = await this._ws("profile/get", { profile: id });
    } catch (_err) {
      if (this._selected !== id) return;
      // The chooser goes back to the profile still shown.
      this._selected = this._loaded ? (this._isNew ? EDITOR_NEW : this._loaded.id) : null;
      this._message = { kind: "error", text: this._t("load_failed") };
      this._render();
      return;
    }
    if (this._selected !== id) return; // another profile was chosen meanwhile
    this._take(res);
  }

  // A profile as the server has it: the draft starts from its definition.
  _take(res, carry = null) {
    // Answers for the draft before (validate, preview) no longer apply.
    this._token++;
    if (this._timer) clearTimeout(this._timer);
    this._timer = null;
    this._loaded = res;
    this._selected = res.id;
    this._fullFlow = res.full_flow ?? null;
    this._pumpMin = Number(res.pump_min) || 0;
    this._draft = draftFromDefinition(res.draft);
    // Ids of the stored phases and exits by position (recipe hints).
    this._storedUids = draftUidsAt(this._draft);
    this._baseline = JSON.stringify(definitionFromDraft(this._draft));
    this._hints = carry ? [] : this._hintsFor(res.recipe_overrides, this._storedUids);
    if (carry) {
      // Unsaved changes carried over to a copy (duplicate while modified).
      this._draft = { ...carry, data: { ...carry.data, label: res.draft.label } };
    }
    this._errors = [];
    this._preview = res.preview ? { profile: res.preview, pump_min: res.pump_min, auto_stop_target: res.auto_stop_target, stop_switch: !!res.stop_switch } : null;
    // 1.0.0b3: a stop switch is configured (the last phase's weight/ratio
    // exits then end the shot: a note at them).
    this._stopSwitch = !!res.stop_switch;
    this._previewUids = carry ? [] : this._draft.phases.map((p) => p.uid);
    const first = this._draft.phases[0];
    this._open = first ? first.uid : null;
    this._render();
    if (carry) this._schedule();
  }

  // ------------------------------------------------- validate + preview

  _changed() {
    this._message = this._message && this._message.kind === "conflict" ? this._message : null;
    this._render();
    this._schedule();
  }

  _schedule() {
    // An answer still on its way is for an older draft.
    this._token++;
    if (this._timer) clearTimeout(this._timer);
    this._timer = setTimeout(() => {
      this._timer = null;
      this._refresh();
    }, this._debounceMs);
  }

  async _refresh() {
    if (!this._draft || !this._loaded) return;
    const token = ++this._token;
    const profile = definitionFromDraft(this._draft);
    const uids = this._draft.phases.map((p) => p.uid);
    const id = this._loaded.id;
    const own = !this._loaded.builtin;
    let preview = null;
    let errors = null;
    try {
      [preview, errors] = await Promise.all([
        // 1.0.0b4: the id tells a built-in's draft (stops at the Brew
        // Ratio) from an own one (by hand without a stop exit).
        this._ws("profile/preview", { profile, profile_id: id }),
        own ? this._ws("profile/validate", { profile, profile_id: id }) : Promise.resolve({ errors: [] }),
      ]);
    } catch (_err) {
      return; // connection lost: the next change tries again
    }
    if (token !== this._token) return;
    if (preview && preview.profile) {
      this._preview = { profile: preview.profile, pump_min: preview.pump_min, auto_stop_target: preview.auto_stop_target, stop_switch: !!preview.stop_switch };
      this._previewUids = uids;
      this._fullFlow = preview.full_flow ?? null;
      this._pumpMin = Number(preview.pump_min) || 0;
    }
    this._errors = (errors && errors.errors) || [];
    this._render();
  }

  // ------------------------------------------------------------ actions

  _phase(uid) {
    return this._draft ? this._draft.phases.find((p) => p.uid === uid) : null;
  }

  _phaseIndex(uid) {
    return this._draft ? this._draft.phases.findIndex((p) => p.uid === uid) : -1;
  }

  // Every user action goes through here (also from the tests).
  _act(action, d = {}, value = undefined) {
    const ro = this._readOnly;
    const ph = d.uid ? this._phase(d.uid) : null;
    switch (action) {
      case "choose":
        if (!value || value === this._selected || value === EDITOR_NEW) return;
        if (!ro && this._dirty) {
          // The one question besides delete: unsaved changes would go.
          this._confirm = { kind: "switch", to: value };
          this._render(true);
          return;
        }
        this._load(value);
        return;
      case "switch-keep":
        this._confirm = null;
        this._html = null; // the chooser shows the open profile again
        this._render();
        return;
      case "switch-discard": {
        const to = this._confirm && this._confirm.to;
        this._confirm = null;
        if (to === EDITOR_NEW) this._startNew();
        else if (to) this._load(to);
        return;
      }
      case "new":
        if (this._busy || !this._loaded) return;
        if (!ro && this._dirty) {
          // As a profile change: unsaved changes would go.
          this._confirm = { kind: "switch", to: EDITOR_NEW };
          this._render(true);
          return;
        }
        this._startNew();
        return;
      case "expand":
        this._open = this._open === d.uid ? null : d.uid;
        this._render();
        return;
      case "tap-phase": {
        // The preview's phases by identity: after a reorder the drawn
        // section still belongs to the phase it was drawn for.
        const uid = this._previewUids[Number(d.index)];
        const p = uid ? this._phase(uid) : null;
        if (!p) return;
        this._open = p.uid;
        this._render();
        this._scrollTo(p.uid);
        return;
      }
      case "save":
        this._save();
        return;
      case "duplicate":
        if (this._isNew) return;
        this._duplicate();
        return;
      case "delete":
        if (ro || this._isNew) return;
        this._confirm = { kind: "delete" };
        this._render(true);
        return;
      case "delete-cancel":
        this._confirm = null;
        this._render();
        return;
      case "delete-ok":
        this._delete();
        return;
      case "reload":
        this._load(this._selected);
        return;
      default:
        break;
    }
    // No edits while a save is on its way (they would be lost).
    if (ro || !this._draft || this._busy) return;
    const lim = this._limits;
    switch (action) {
      case "label":
        // Already taken over while typing: nothing to redraw.
        if (this._draft.data.label === String(value ?? "")) return;
        this._draft.data.label = String(value ?? "");
        break;
      case "phase-name":
        if (!ph || ph.raw.name === String(value ?? "")) return;
        ph.raw.name = String(value ?? "");
        break;
      case "pump-mode": {
        if (!ph) return;
        const mode = editorPumpMode(ph.raw);
        if (mode === d.value) return;
        if (mode === "power") ph.lastPower = ph.raw.pump;
        if (mode === "flow") ph.lastFlow = ph.raw.pump && ph.raw.pump.flow;
        if (d.value === "pause") ph.raw.pump = { target: "pause" };
        else if (d.value === "flow") ph.raw.pump = { target: "flow", flow: Number.isFinite(ph.lastFlow) ? ph.lastFlow : 2 };
        else ph.raw.pump = Number.isFinite(ph.lastPower) && ph.lastPower >= 0 ? ph.lastPower : 100;
        this._dropUnfit();
        break;
      }
      case "transition": {
        if (!ph) return;
        const tr = ph.raw.transition && typeof ph.raw.transition === "object" ? { ...ph.raw.transition } : {};
        tr.type = value ?? d.value;
        // From "instant" (0 s) to a curve: a curve needs a duration.
        if (tr.type !== "instant" && !(Number(tr.duration) > 0)) tr.duration = 2;
        if (tr.duration == null) tr.duration = 0;
        ph.raw.transition = tr;
        break;
      }
      case "op": {
        const t = ph && ph.targets.find((x) => x.tuid === d.tuid);
        if (!t) return;
        t.raw.operator = d.value;
        break;
      }
      case "target-type": {
        const t = ph && ph.targets.find((x) => x.tuid === d.tuid);
        if (!t || t.raw.type === d.value) return;
        t.raw.type = d.value;
        const v = Number(t.raw.value);
        const max = d.value === "volumetric" ? lim.weight_max : d.value === "flow" ? lim.flow_max : lim.ratio_max;
        if (!Number.isFinite(v) || v > max) t.raw.value = d.value === "volumetric" ? 36 : d.value === "flow" ? 1 : 2;
        break;
      }
      case "add-exit":
        if (!ph || ph.targets.length >= lim.targets_max) return;
        ph.targets.push({ tuid: editorId("t"), raw: { type: "volumetric", operator: "gte", value: 36 } });
        break;
      case "remove-exit":
        if (!ph) return;
        ph.targets = ph.targets.filter((t) => t.tuid !== d.tuid);
        this._dropUnfit();
        break;
      case "add-phase": {
        if (this._draft.phases.length >= lim.phases_max) return;
        const n = this._draft.phases.length + 1;
        const p = { uid: editorId("p"), raw: { name: this._t("phase_default", { n }), duration: 30, pump: 100 }, targets: [], hadTargets: false };
        this._draft.phases.push(p);
        this._open = p.uid;
        break;
      }
      case "remove-phase":
        if (!ph || this._draft.phases.length <= 1) return;
        this._draft.phases = this._draft.phases.filter((p) => p.uid !== d.uid);
        this._dropUnfit();
        if (this._open === d.uid) this._open = null;
        break;
      case "move-up":
      case "move-down": {
        const i = this._phaseIndex(d.uid);
        const j = action === "move-up" ? i - 1 : i + 1;
        if (i < 0 || j < 0 || j >= this._draft.phases.length) return;
        this._draft.phases = editorMove(this._draft.phases, i, j);
        this._announceMove(d.uid);
        break;
      }
      case "reorder": {
        const moved = this._draft.phases[Number(d.from)];
        this._draft.phases = editorMove(this._draft.phases, Number(d.from), Number(d.to));
        if (moved) this._announceMove(moved.uid);
        break;
      }
      case "step":
      case "set":
        if (!this._setNumber(ph, d, action === "step" ? Number(d.dir) : null, value)) return;
        break;
      case "param":
        if (!ph) return;
        this._toggleParam(d.uid, d.field, d.tuid || null);
        break;
      default:
        return;
    }
    this._changed();
  }

  // For screen readers: where a moved phase is now.
  _announceMove(uid) {
    const i = this._phaseIndex(uid);
    const ph = this._phase(uid);
    if (!ph) return;
    const name = ph.raw.name && String(ph.raw.name).trim() ? ph.raw.name : this._t("phase_default", { n: i + 1 });
    this._announce = this._t("moved", { name, n: i + 1 });
  }

  // Number fields: "power", "flow", "duration", "tduration", "target".
  _numberSpec(ph, d) {
    const lim = this._limits;
    if (d.field === "power") return { get: () => ph.raw.pump, set: (v) => { ph.raw.pump = v; }, step: 5, min: 0, max: lim.power_max, digits: 0 };
    if (d.field === "flow") {
      return { get: () => ph.raw.pump && ph.raw.pump.flow, set: (v) => { ph.raw.pump = { ...(ph.raw.pump || {}), target: "flow", flow: v }; }, step: 0.1, min: 0.1, max: lim.flow_max, digits: 1 };
    }
    // > 0 like the server: 0.5 s steps from 0.5 s.
    if (d.field === "duration") return { get: () => ph.raw.duration, set: (v) => { ph.raw.duration = v; }, step: 0.5, min: 0.5, max: lim.duration_max, digits: 1 };
    if (d.field === "tduration") {
      return {
        get: () => ph.raw.transition && ph.raw.transition.duration,
        set: (v) => { ph.raw.transition = { ...(ph.raw.transition || { type: "linear" }), duration: v }; },
        step: 0.5, min: 0, max: lim.duration_max, digits: 1,
      };
    }
    if (d.field === "target") {
      const t = ph.targets.find((x) => x.tuid === d.tuid);
      if (!t) return null;
      const type = t.raw.type;
      const spec = type === "flow" ? { step: 0.1, max: lim.flow_max, digits: 1 }
        : type === "ratio" ? { step: 0.1, max: lim.ratio_max, digits: 1 }
          : { step: 0.5, max: lim.weight_max, digits: 1 };
      return { get: () => t.raw.value, set: (v) => { t.raw.value = v; }, min: 0, ...spec };
    }
    return null;
  }

  // A stepper press (dir ±1) or a typed value: true if the draft changed.
  _setNumber(ph, d, dir, typed) {
    if (!ph) return false;
    const spec = this._numberSpec(ph, d);
    if (!spec) return false;
    let v;
    if (dir != null) {
      const base = Number(spec.get());
      const start = Number.isFinite(base) ? base : spec.min;
      v = Math.round((start + dir * spec.step) / spec.step) * spec.step;
      v = Math.min(spec.max, Math.max(spec.min, v));
      v = Number(v.toFixed(3));
    } else {
      const text = String(typed ?? "").trim().replace(",", ".");
      v = text === "" ? null : Number(text);
      if (v !== null && !Number.isFinite(v)) v = text; // shown as an error by the server
    }
    if (v === spec.get()) return false;
    spec.set(v);
    return true;
  }

  // "adjustable in recipe": on keeps (or brings back) the value's key.
  _toggleParam(uid, field, tuid) {
    const d = this._draft;
    const at = d.params.findIndex((p) => p.uid === uid && p.field === field && (p.tuid || null) === tuid);
    const memo = `${uid}|${field}|${tuid || ""}`;
    if (at >= 0) {
      if (d.params[at].key) d.keys[memo] = d.params[at].key;
      d.params.splice(at, 1);
    } else {
      d.params.push({ key: d.keys[memo] || null, uid, field, tuid });
    }
  }

  // Parameters whose field is gone (pump mode changed, exit or phase
  // removed) are dropped.
  _dropUnfit() {
    const d = this._draft;
    d.params = d.params.filter((p) => editorParamFits(d, p));
  }

  _hasParam(uid, field, tuid = null) {
    return !!this._draft && this._draft.params.some((p) => p.uid === uid && p.field === field && (p.tuid || null) === tuid);
  }

  // ------------------------------------------------- save / copy / delete

  async _save() {
    if (!this._canSave) return;
    this._busy = true;
    this._message = { kind: "info", text: this._t("saving") };
    this._render();
    let res;
    try {
      // A new profile (1.0.0b4): no id, stored as a new one.
      res = await this._ws("profile/save", {
        profile_id: this._loaded.id ?? null,
        revision: this._loaded.revision ?? null,
        profile: definitionFromDraft(this._draft),
      });
    } catch (err) {
      this._busy = false;
      this._message = err && err.code === "revision_conflict"
        ? { kind: "conflict", text: this._t("conflict") }
        : { kind: "error", text: `${this._t("failed")}${err && err.message ? `: ${err.message}` : ""}` };
      this._render();
      return;
    }
    this._busy = false;
    if (!res.saved) {
      this._errors = res.errors || [];
      this._message = null;
      this._render();
      return;
    }
    const open = this._phaseIndex(this._open);
    this._take(res);
    const reopened = this._draft.phases[open];
    if (reopened) this._open = reopened.uid;
    this._message = { kind: "info", text: this._t("saved") };
    this._render();
    this._loadList(false);
  }

  // 1.0.0b4 "New": an own profile from scratch, empty (no phase), with a
  // free name; stored by Save (profile/save without an id) once it has a
  // phase. Nothing is sent to the server before.
  _startNew() {
    if (this._busy || !this._loaded) return;
    const res = {
      id: null,
      label: null,
      builtin: false,
      revision: null,
      copyable: false,
      recipes: [],
      recipe_overrides: null,
      draft: { label: this._newLabel(), phases: [], x_format: PROFILE_FORMAT },
      preview: null,
      pump_min: this._pumpMin,
      full_flow: this._fullFlow,
      auto_stop_target: false,
      stop_switch: this._stopSwitch,
      limits: this._loaded.limits,
    };
    this._selected = EDITOR_NEW;
    this._message = null;
    this._take(res);
    this._selected = EDITOR_NEW;
    this._schedule(); // the validation names the missing phase
    this._render();
  }

  async _duplicate() {
    if (this._busy || !this._loaded || this._loaded.copyable === false) return;
    this._busy = true;
    this._render();
    const carry = !this._readOnly && this._dirty ? this._draft : null;
    let res;
    try {
      res = await this._ws("profile/duplicate", { profile: this._loaded.id });
    } catch (err) {
      this._busy = false;
      this._message = { kind: "error", text: `${this._t("failed")}${err && err.message ? `: ${err.message}` : ""}` };
      this._render();
      return;
    }
    this._busy = false;
    this._take(res, carry);
    await this._loadList(false);
  }

  async _delete() {
    if (this._readOnly || this._busy) return;
    this._busy = true;
    this._render();
    try {
      await this._ws("profile/delete", { profile: this._loaded.id });
    } catch (err) {
      this._busy = false;
      this._confirm = false;
      const names = (this._loaded.recipes || []).length ? this._loaded.recipes : String((err && err.message) || "").split(", ");
      this._message = err && err.code === "profile_in_recipe"
        ? { kind: "error", text: this._t(names.length === 1 ? "err_in_recipe_one" : "err_in_recipe", { names: names.join(", ") }) }
        : { kind: "error", text: `${this._t("failed")}${err && err.message ? `: ${err.message}` : ""}` };
      this._render();
      return;
    }
    this._busy = false;
    this._confirm = false;
    this._selected = null;
    await this._loadList(true);
  }

  // ---------------------------------------------------------- events

  _onEvent(ev, kind) {
    const el = ev.target && ev.target.closest ? ev.target.closest("[data-action]") : null;
    if (!el) return;
    const action = el.dataset.action;
    const text = ["label", "phase-name"].includes(action);
    const field = action === "set" || action === "choose" || (action === "transition" && el.localName === "select");
    if (kind === "input") {
      // Typing: the draft follows without a redraw (the field keeps its
      // focus and caret); validation and preview after a pause.
      if (!text || this._readOnly || !this._draft || this._busy) return;
      if (action === "label") this._draft.data.label = el.value;
      else {
        const ph = this._phase(el.dataset.uid);
        if (ph) ph.raw.name = el.value;
      }
      // The header (Save, "modified") follows at once; the field itself
      // is not rebuilt while it has the focus (``_render`` patches).
      this._render();
      this._schedule();
      return;
    }
    if (kind === "change") {
      if (text || field) this._act(action, { ...el.dataset }, el.value);
      return;
    }
    if (text || field || action === "drag") return;
    ev.stopPropagation();
    this._act(action, { ...el.dataset });
  }

  _onKey(ev) {
    const el = ev.target && ev.target.closest ? ev.target.closest('[data-action="drag"]') : null;
    if (!el || (ev.key !== "ArrowUp" && ev.key !== "ArrowDown")) return;
    ev.preventDefault();
    this._act(ev.key === "ArrowUp" ? "move-up" : "move-down", { uid: el.dataset.uid });
    this._focusHandle(el.dataset.uid);
  }

  _focusHandle(uid) {
    const h = this.shadowRoot.querySelector && this.shadowRoot.querySelector(`[data-action="drag"][data-uid="${uid}"]`);
    if (h && h.focus) h.focus();
  }

  // Drag a phase by its handle: the row follows the pointer; on release it
  // lands where its middle is (editorDropIndex).
  _onPointerDown(ev) {
    const handle = ev.target && ev.target.closest ? ev.target.closest('[data-action="drag"]') : null;
    if (!handle || this._readOnly) return;
    const rowsEls = Array.from(this.shadowRoot.querySelectorAll(".phase"));
    const rows = rowsEls.map((r) => { const b = r.getBoundingClientRect(); return { top: b.top, height: b.height }; });
    const from = this._phaseIndex(handle.dataset.uid);
    if (from < 0) return;
    ev.preventDefault();
    this._dragStart(from, ev.clientY, rows, rowsEls[from]);
    // On the window: the drag survives anything happening to the handle.
    const move = (e) => this._dragMove(e.clientY);
    const off = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      this._dragOff = null;
    };
    const up = () => {
      off();
      this._dragEnd();
    };
    this._dragOff = off;
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }

  _dragStart(from, y, rows, el = null) {
    this._drag = { from, y0: y, rows, dy: 0, el };
    if (el && el.classList) el.classList.add("dragging");
  }

  _dragMove(y) {
    const g = this._drag;
    if (!g) return;
    g.dy = y - g.y0;
    if (g.el && g.el.style) g.el.style.transform = `translateY(${g.dy}px)`;
  }

  _dragEnd() {
    const g = this._drag;
    this._drag = null;
    // The drag was the press: the new order is drawn at once.
    this._endTap();
    if (!g) return;
    if (g.el && g.el.style) g.el.style.transform = "";
    if (g.el && g.el.classList) g.el.classList.remove("dragging");
    const to = editorDropIndex(g.rows, g.from, g.dy);
    if (to !== g.from) this._act("reorder", { from: g.from, to });
    // Redraws held back during the drag (an answer arrived) happen now.
    this._render();
  }

  _scrollTo(uid) {
    const el = this.shadowRoot.querySelector && this.shadowRoot.querySelector(`.phase[data-uid="${uid}"]`);
    if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
  }

  // ---------------------------------------------------------- errors

  // Errors of the draft at a path (exact) or under it (prefix + "." / "[").
  _errorAt(path, under = false) {
    return this._errors.find((e) => e.path === path || (under && (e.path.startsWith(`${path}.`) || e.path.startsWith(`${path}[`))));
  }

  _errorText(err, unit = "") {
    if (!err) return "";
    const p = err.params || {};
    const u = unit ? ` ${unit}` : "";
    switch (err.code) {
      case "required": return this._t("err_required");
      case "number": return this._t("err_number");
      case "range":
        return this._t(p.min_open ? "err_range_open" : "err_range", { min: this._num(p.min), max: this._num(p.max), unit: u });
      case "too_long": return this._t("err_too_long", { max: p.max });
      case "too_many": return this._t("err_too_many", { max: p.max });
      case "too_few": return this._t("err_too_few");
      case "reserved": return this._t("err_reserved");
      case "taken": return this._t("err_taken");
      case "stage2": return this._t("err_stage2");
      case "param": return this._t("err_param");
      default: return this._t("err_invalid");
    }
  }

  // A field's error, in a slot that stays in place (patched while typing).
  _errHtml(err, unit = "", slot = "") {
    const inner = err
      ? `<span class="err" role="alert" data-role="error" data-path="${escapeHtml(err.path)}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON_ALERT}"></path></svg>${escapeHtml(this._errorText(err, unit))}</span>`
      : "";
    return `<span class="slot" data-patch="err-${escapeHtml(slot)}">${inner}</span>`;
  }

  // The chosen recipe's value for a field, under it (the field keeps the
  // profile's stored value).
  _hintHtml(uid, field, tuid, unit) {
    const h = this._hints.find((x) => x.uid === uid && x.field === field && (x.tuid || null) === (tuid || null));
    if (!h) return "";
    const value = `${this._num(h.value, 2)}${unit ? ` ${unit}` : ""}`;
    return `<span class="hint ov" data-role="override">${escapeHtml(this._t("override_hint", { recipe: h.recipe, value }))}</span>`;
  }

  // Where an error belongs, for people (errors without a field of their own).
  _pathLabel(path) {
    const m = /^phases\[(\d+)\]/.exec(path);
    if (m) {
      const ph = this._draft && this._draft.phases[Number(m[1])];
      const name = ph && ph.raw.name && String(ph.raw.name).trim() ? ph.raw.name : this._t("phase_default", { n: Number(m[1]) + 1 });
      return path.includes(".valve") ? `${name} · ${this._t("valve")}` : name;
    }
    if (path.startsWith("x_params")) return this._t("recipe_values");
    if (path === "label") return this._t("name");
    return path || this._t("profile");
  }

  // ---------------------------------------------------------- render

  // A text field of the card has the focus (typing).
  _textFocused() {
    const a = this.shadowRoot && this.shadowRoot.activeElement;
    return !!a && a.localName === "input" && a.type === "text";
  }

  // A tap starts: until its click is through, the card is not rebuilt.
  _pointerStart(ev) {
    // What the finger is on: never replaced before its click. A second
    // finger while a tap is under way changes nothing (the first counts).
    if (this._tap) return;
    this._pointerDown = true;
    this._pointerTarget = ev && ev.target ? ev.target : null;
    const tap = { timer: null };
    const finish = () => {
      this._endTap();
      // After the click's own handlers (one frame later).
      requestAnimationFrame(() => this._settle());
    };
    // However long the press: the click follows the pointerup; without
    // one (a drag, a scroll) shortly after the pointerup.
    const up = () => {
      clearTimeout(tap.timer);
      tap.timer = setTimeout(finish, 300);
    };
    tap.off = () => {
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("click", finish, true);
      window.removeEventListener("pointercancel", finish, true);
      clearTimeout(tap.timer);
    };
    this._tap = tap;
    window.addEventListener("pointerup", up, true);
    window.addEventListener("click", finish, true);
    window.addEventListener("pointercancel", finish, true);
  }

  // The tap is over (click, cancel, drag end, page left).
  _endTap() {
    if (this._tap) this._tap.off();
    this._tap = null;
    this._pointerDown = false;
    this._pointerTarget = null;
  }

  // The full redraw held back while typing, once nothing is in the way:
  // no text field focused, no tap under way, no open dropdown.
  _settle() {
    if (!this._patched || this._pointerDown || this._textFocused()) return;
    const a = this.shadowRoot && this.shadowRoot.activeElement;
    if (a && a.localName === "select") return; // its change redraws
    this._render();
  }

  _render(force = false) {
    const root = this.shadowRoot;
    if (!root) return;
    // While a phase is dragged the rows stay as they are (redrawn at the end).
    if (this._drag && !force) return;
    const html = `<style>${DifluidProfileEditor.styles}</style><ha-card>${this._bodyHtml()}</ha-card>`;
    if (html === this._html) return;
    // ``force``: a confirmation must show even while a field has the focus.
    // A tap under way (a field's change fires as the finger goes down):
    // patch around the element under the finger, rebuild after its click.
    if (!force && (this._textFocused() || this._pointerDown) && typeof document.createElement === "function") {
      // Typing: rebuilding the card would take the field away (on phones
      // the keyboard closes). Only the parts that show results (badges,
      // messages, errors, preview, closed rows) are replaced; the rest is
      // redrawn once the focus has left the text fields.
      this._patch(html);
      return;
    }
    this._patched = false;
    this._html = html;
    // Keep the focus (and caret) of a field across the redraw.
    const active = root.activeElement;
    const key = active && active.dataset ? active.dataset.focus : null;
    const sel = key && active.selectionStart != null ? [active.selectionStart, active.selectionEnd] : null;
    root.innerHTML = html;
    if (key && root.querySelector) {
      const el = root.querySelector(`[data-focus="${key}"]`);
      if (el && el.focus) {
        el.focus();
        if (sel && el.setSelectionRange) {
          try { el.setSelectionRange(sel[0], sel[1]); } catch (_e) { /* not a text field */ }
        }
      }
    }
  }

  _patch(html) {
    this._patched = true;
    this._html = null;
    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    const fresh = tpl.content || tpl;
    if (!fresh.querySelectorAll) return;
    const root = this.shadowRoot;
    const active = root.activeElement;
    const pressed = this._pointerTarget;
    for (const el of fresh.querySelectorAll("[data-patch]")) {
      const old = root.querySelector(`[data-patch="${el.dataset.patch}"]`);
      if (!old || old.contains(active) || (pressed && old.contains(pressed))) continue;
      if (old.outerHTML !== el.outerHTML) old.replaceWith(el.cloneNode(true));
    }
    this._patched = true;
    this._html = null;
  }

  _bodyHtml() {
    if (!this._hass || !this._config) return "";
    if (this._state === "noscale") return `<div class="state">${escapeHtml(this._t("no_scale"))}</div>`;
    if (this._state === "error") return `<div class="state">${escapeHtml(this._t("load_failed"))}</div>`;
    if (!this._list || !this._loaded || !this._draft) return `<div class="state">${escapeHtml(this._t("loading"))}</div>`;
    return [
      this._headHtml(),
      this._nameHtml(),
      this._graphHtml(),
      this._phasesHtml(),
      this._confirm ? this._confirmHtml() : "",
    ].join("");
  }

  _icon(path) {
    return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"></path></svg>`;
  }

  _headHtml() {
    const ro = this._readOnly;
    const profiles = this._list.profiles || [];
    const opt = (p) => `<option value="${escapeHtml(p.id)}"${p.id === this._selected ? " selected" : ""}>${escapeHtml(p.name)}</option>`;
    const builtins = profiles.filter((p) => p.builtin).map(opt).join("");
    // 1.0.0b4: a new profile shows in the chooser until it is saved.
    const fresh = this._isNew
      ? `<option value="${EDITOR_NEW}" selected>${escapeHtml(`${this._draft.data.label || this._t("new_label")} (${this._t("new_unsaved")})`)}</option>`
      : "";
    const own = profiles.filter((p) => !p.builtin).map(opt).join("") + fresh;
    const groups = `<optgroup label="${escapeHtml(this._t("builtin"))}">${builtins}</optgroup>`
      + (own ? `<optgroup label="${escapeHtml(this._t("own"))}">${own}</optgroup>` : "");
    const badges = `<span class="badge" data-role="kind">${escapeHtml(this._t(ro ? "builtin" : "own"))}</span>`
      + (this._dirty ? `<span class="badge mod" data-role="modified">${escapeHtml(this._t("modified"))}</span>` : "");
    const narrow = this._narrow;
    const busy = this._busy ? " disabled" : "";
    const save = ro ? "" : `<button class="btn primary" data-action="save"${this._canSave ? "" : " disabled"}>${this._icon(ICON_SAVE)}<span>${escapeHtml(this._t("save"))}</span></button>`;
    const noCopy = this._loaded.copyable === false;
    const isNew = this._isNew;
    // 1.0.0b4: an own profile from scratch.
    const add = `<button class="btn" data-action="new" aria-label="${escapeHtml(this._t("new"))}"${busy}>${this._icon(ICON_PLUS)}${narrow ? "" : `<span>${escapeHtml(this._t("new"))}</span>`}</button>`;
    const dup = isNew ? "" : `<button class="btn" data-action="duplicate" aria-label="${escapeHtml(this._t("duplicate"))}"${noCopy ? ` disabled title="${escapeHtml(this._t("no_copy"))}"` : busy}>${this._icon(ICON_COPY)}${narrow ? "" : `<span>${escapeHtml(this._t("duplicate"))}</span>`}</button>`;
    const used = !ro && (this._loaded.recipes || []).length > 0;
    const del = ro || isNew ? "" : `<button class="btn icon danger" data-action="delete" aria-label="${escapeHtml(this._t("delete"))}"${busy || (used ? " disabled" : "")}>${this._icon(ICON_DELETE)}</button>`;
    return `
      <div class="head${narrow ? " narrow" : ""}" data-patch="head">
        <label class="chooser"><span class="lbl">${escapeHtml(this._t("profile"))}</span>
          <select data-action="choose" data-focus="choose" aria-label="${escapeHtml(this._t("profile"))}">${groups}</select>
        </label>
        <div class="badges">${badges}</div>
        <div class="actions">${save}${add}${dup}${del}</div>
      </div>`;
  }

  _nameHtml() {
    const ro = this._readOnly;
    const lim = this._limits;
    const parts = [];
    if (ro) {
      parts.push(`<p class="hint" data-role="readonly">${escapeHtml(this._t("builtin_hint"))}</p>`);
    } else {
      const err = this._errorAt("label");
      parts.push(`<label class="name"><span class="lbl">${escapeHtml(this._t("name"))}</span>`
        + `<input type="text" class="text${err ? " invalid" : ""}" data-action="label" data-focus="label" maxlength="${lim.label_max}" autocomplete="off" value="${escapeHtml(this._draft.data.label ?? "")}"${err ? ' aria-invalid="true"' : ""}></label>`
        + this._errHtml(err, "", "label"));
    }
    const status = [];
    if (this._loaded.copyable === false && !this._isNew) {
      status.push(`<p class="hint" data-role="no-copy">${escapeHtml(this._t("no_copy"))}</p>`);
    }
    // 1.0.0b4: an own profile without a target in its last phase is
    // stopped by hand (no auto-stop target, no Brew Ratio).
    if (!ro && editorManualStop(this._draft)) {
      status.push(`<p class="hint" data-role="manual-stop">${escapeHtml(this._t("manual_note"))}</p>`);
    }
    const recipes = this._loaded.recipes || [];
    if (!ro && recipes.length) {
      status.push(`<p class="hint" data-role="in-recipes">${escapeHtml(this._t(recipes.length === 1 ? "in_recipes_one" : "in_recipes", { names: recipes.join(", ") }))}</p>`);
    }
    const n = this._errors.length;
    if (!ro && n && this._dirty) {
      status.push(`<p class="status bad" data-role="error-count">${this._icon(ICON_ALERT)}${escapeHtml(n === 1 ? this._t("errors_one") : this._t("errors_many", { n }))}</p>`);
    }
    // Errors that belong to no field shown here (e.g. a whole x_params entry).
    const shown = new Set(this._fieldPaths());
    const loose = this._errors.filter((e) => !shown.has(e.path) && e.path !== "label");
    if (loose.length) {
      status.push(`<ul class="loose" data-role="loose">${loose.map((e) => `<li class="status bad" data-role="error" data-path="${escapeHtml(e.path)}">${escapeHtml(`${this._pathLabel(e.path)}: ${e.code === "invalid" || e.code === "type" ? e.message : this._errorText(e)}`)}</li>`).join("")}</ul>`);
    }
    const m = this._message;
    if (m) {
      const reload = m.kind === "conflict" ? `<button class="btn" data-action="reload">${escapeHtml(this._t("reload"))}</button>` : "";
      status.push(`<p class="status ${m.kind === "info" ? "" : "bad"}" data-role="message" role="${m.kind === "info" ? "status" : "alert"}">${escapeHtml(m.text)}${reload}</p>`);
    }
    parts.push(`<div class="statuses" data-patch="status">${status.join("")}</div>`);
    return `<div class="namebox">${parts.join("")}</div>`;
  }

  // The paths the phase forms show at their fields.
  _fieldPaths() {
    const out = ["phases"];
    (this._draft ? this._draft.phases : []).forEach((ph, i) => {
      const b = `phases[${i}]`;
      out.push(`${b}.name`, `${b}.phase`, `${b}.valve`, `${b}.duration`, `${b}.pump`, `${b}.pump.flow`,
        `${b}.transition`, `${b}.transition.type`, `${b}.transition.target`, `${b}.transition.duration`, `${b}.targets`);
      ph.targets.forEach((_t, j) => out.push(`${b}.targets[${j}]`, `${b}.targets[${j}].type`, `${b}.targets[${j}].operator`, `${b}.targets[${j}].value`));
    });
    return out;
  }

  // What ends a phase, as the profile preview's chips word it.
  // The tile's wording (1.0.0b2: one style for both previews).
  _criteria(ph) {
    return previewCriteria(ph, (v) => this._num(v));
  }

  // The preview: the pump course of the last valid draft (profilePreview,
  // the profile preview's rules), the expanded phase's section marked; a
  // tap on a section expands that phase.
  _graphHtml() {
    const pv = this._preview;
    const preview = pv && pv.profile ? profilePreview(pv.profile, this._fullFlow) : null;
    if (!preview) return `<div class="graph empty" data-role="preview" data-patch="graph"></div>`;
    if (preview.kind === "target") {
      return `<div class="graph note" data-role="preview" data-patch="graph">${escapeHtml(this._lang() === "de" ? "Zielzeit: die Leistung regelt die Drossel live." : "Target time: the throttle sets the power live.")}</div>`;
    }
    const W = Math.max(200, this._width ? this._width - 32 : 600);
    const H = EDITOR_GRAPH_H;
    const left = EDITOR_AXIS_W;
    const right = W - 4;
    const top = 4;
    const bottom = H - 2;
    const x = (t) => left + (t / preview.tMax) * (right - left);
    const y = (p) => bottom - (Math.max(0, Math.min(100, p)) / 100) * (bottom - top);
    // The open phase's section in the preview as drawn (by identity).
    const openIndex = this._previewUids.indexOf(this._open);
    const sections = preview.phases.map((ph) => ({ x0: x(ph.t0), x1: x(ph.t1) }));
    const band = openIndex >= 0 && sections[openIndex]
      ? `<rect class="band" data-role="selected" x="${sections[openIndex].x0.toFixed(1)}" y="${top}" width="${Math.max(1, sections[openIndex].x1 - sections[openIndex].x0).toFixed(1)}" height="${bottom - top}"></rect>`
      : "";
    const art = previewArt(preview, { x, y, top, bottom, H, num: (v) => this._num(v), color: EDITOR_PUMP });
    const ticks = preview.phases
      .filter((ph) => ph.t1 < preview.tMax - 1e-9)
      .map((ph) => `<line x1="${x(ph.t1).toFixed(1)}" x2="${x(ph.t1).toFixed(1)}" y1="${top}" y2="${H}" class="tick"></line>`)
      .join("");
    const hits = editorPhaseHits(sections, EDITOR_HIT_MIN, left, right)
      .map((h) => `<rect class="hit" data-action="tap-phase" data-index="${h.index}" x="${h.x.toFixed(1)}" y="0" width="${h.width.toFixed(1)}" height="${H}" role="button" tabindex="-1" aria-label="${escapeHtml(preview.phases[h.index].name)}"></rect>`)
      .join("");
    // As the tile (1.0.0b2): the open last phase's exits at the end of the
    // drawing, with the target weight when the auto-stop has a target;
    // 1.0.0b3: the profile's own target when its last phase ends the shot
    // (with a stop switch).
    const stop = pv.stop_switch ? stopExits(pv.profile) : [];
    const chipItems = previewChipItems(preview, x, {
      criteria: (ph) => this._criteria(ph),
      target: !(pv.profile && pv.profile.manual_stop) && (!!pv.auto_stop_target || stop.length > 0),
      stop,
      targetWeight: this._t("target_weight"),
      stopText: (st) => `${this._t("stop_target")} ${stopTargetText(st, (v) => this._num(v), this._t("or"))}`,
    });
    const chips = layoutChips(
      chipItems,
      W,
    ).map((c) => `<span class="chip" style="left: ${c.left.toFixed(1)}px; width: ${c.width.toFixed(1)}px">${escapeHtml(c.text)}</span>`).join("");
    const names = preview.phases.map((ph, i) => {
      const l = x(ph.t0) + 2;
      const w = x(ph.t1) - x(ph.t0) - 4;
      if (w < PREVIEW_LABEL_MIN) return "";
      return `<span class="pname${i === openIndex ? " on" : ""}" style="left: ${l.toFixed(1)}px; width: ${w.toFixed(1)}px">${escapeHtml(ph.name)}</span>`;
    }).join("");
    return `
      <div class="graph" data-role="preview" data-patch="graph">
        <div class="chips">${chips}</div>
        <svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(this._t("preview_label"))}">
          <text x="${left - 6}" y="${top + 8}" text-anchor="end" class="axis">100 %</text>
          <text x="${left - 6}" y="${bottom}" text-anchor="end" class="axis">0 %</text>
          <line x1="${left}" x2="${right}" y1="${bottom}" y2="${bottom}" class="base"></line>
          ${art.defs}
          ${band}${ticks}${art.marks}${hits}
        </svg>
        <div class="names">${names}</div>
      </div>`;
  }

  _phasesHtml() {
    const ro = this._readOnly;
    const lim = this._limits;
    const phases = this._draft.phases;
    const err = this._errorAt("phases");
    const rows = phases.map((ph, i) => (ph.uid === this._open ? this._openHtml(ph, i) : this._rowHtml(ph, i))).join("");
    const add = ro ? "" : `<button class="btn wide" data-action="add-phase"${phases.length >= lim.phases_max ? " disabled" : ""}>${this._icon(ICON_PLUS)}<span>${escapeHtml(this._t("add_phase"))}</span></button>`;
    return `
      <div class="phases-head" data-patch="phases-head"><span class="title">${escapeHtml(this._t("phases"))}</span><span class="lbl">${escapeHtml(this._t("of", { n: phases.length, max: lim.phases_max }))}</span></div>
      ${this._errHtml(err, "", "phases")}
      <div class="phases" data-role="phases">${rows}</div>
      <div class="sr" aria-live="polite" data-role="announce" data-patch="announce">${escapeHtml(this._announce)}</div>
      ${add}`;
  }

  _pumpText(raw) {
    const mode = editorPumpMode(raw);
    if (mode === "pause") return this._t("pause");
    if (mode === "flow") return `${this._num(raw.pump && raw.pump.flow, 1)} g/s`;
    return raw.pump == null ? "–" : `${this._num(raw.pump, 0)} %`;
  }

  _exitText(t) {
    const type = t.raw.type;
    const name = type === "flow" ? this._t("flow") : type === "ratio" ? this._t("ratio") : this._t("weight");
    const unit = type === "flow" ? "g/s" : type === "ratio" ? "×" : "g";
    return `${name} ${t.raw.operator === "lte" ? "≤" : "≥"} ${this._num(t.raw.value, 1)} ${unit}`;
  }

  _summary(ph) {
    const exits = ph.targets.length ? ph.targets.map((t) => this._exitText(t)).join(", ") : this._t("no_exits");
    const dur = ph.raw.duration == null ? "–" : `${this._num(ph.raw.duration, 1)} s`;
    return `${this._t("pump")} ${this._pumpText(ph.raw)} · max. ${dur} · ${exits}`;
  }

  _handleHtml(ph) {
    if (this._readOnly) return "";
    return `<button class="handle" data-action="drag" data-uid="${ph.uid}" data-focus="drag-${ph.uid}" aria-label="${escapeHtml(this._t("move"))}">${this._icon(ICON_DRAG)}</button>`;
  }

  _rowHtml(ph, i) {
    const bad = this._errorAt(`phases[${i}]`, true);
    const name = ph.raw.name && String(ph.raw.name).trim() ? ph.raw.name : this._t("phase_default", { n: i + 1 });
    return `
      <div class="phase${bad ? " bad" : ""}" data-uid="${ph.uid}" data-role="phase" data-patch="row-${ph.uid}">
        ${this._handleHtml(ph)}
        <button class="sum" data-action="expand" data-uid="${ph.uid}" aria-expanded="false" aria-label="${escapeHtml(`${this._t("expand")}: ${name}`)}">
          <span class="num">${i + 1}</span>
          <span class="txt"><span class="pn">${escapeHtml(name)}</span><span class="line" data-role="summary">${escapeHtml(this._summary(ph))}</span></span>
          ${bad ? `<span class="dot" aria-hidden="true">${this._icon(ICON_ALERT)}</span>` : ""}
          <span class="chev">${this._icon(ICON_DOWN)}</span>
        </button>
      </div>`;
  }

  _seg(action, options, current, extra, disabled) {
    return `<div class="seg" role="group">${options.map(([value, label]) => {
      const on = value === current;
      return `<button data-action="${action}" data-value="${escapeHtml(value)}"${extra} aria-pressed="${on}" class="${on ? "on" : ""}"${disabled ? " disabled" : ""}>${escapeHtml(label)}</button>`;
    }).join("")}</div>`;
  }

  _stepper(ph, field, value, unit, opts = {}) {
    const ro = this._readOnly;
    const tuid = opts.tuid ? ` data-tuid="${opts.tuid}"` : "";
    const dis = ro ? " disabled" : "";
    const shown = value == null || value === "" ? "" : typeof value === "number" ? this._num(value, opts.digits ?? 2) : String(value);
    const key = `${field}-${ph.uid}${opts.tuid ? `-${opts.tuid}` : ""}`;
    return `<div class="step${opts.invalid ? " invalid" : ""}" data-role="step-${field}">
      <button data-action="step" data-dir="-1" data-field="${field}" data-uid="${ph.uid}"${tuid} aria-label="${escapeHtml(this._t("less"))}"${dis}>${this._icon(ICON_MINUS)}</button>
      <input type="text" inputmode="decimal" data-action="set" data-field="${field}" data-uid="${ph.uid}"${tuid} data-focus="${key}" value="${escapeHtml(shown)}" aria-label="${escapeHtml(opts.label || field)}"${opts.invalid ? ' aria-invalid="true"' : ""}${dis}>
      <span class="unit">${escapeHtml(unit)}</span>
      <button data-action="step" data-dir="1" data-field="${field}" data-uid="${ph.uid}"${tuid} aria-label="${escapeHtml(this._t("more"))}"${dis}>${this._icon(ICON_PLUS)}</button>
    </div>`;
  }

  _switch(ph, field, tuid = null, short = false) {
    if (this._readOnly) return "";
    const on = this._hasParam(ph.uid, field, tuid);
    const label = short || this._narrow ? this._t("recipe_short") : this._t("recipe_switch");
    return `<button class="sw${on ? " on" : ""}" data-action="param" data-uid="${ph.uid}" data-field="${field}"${tuid ? ` data-tuid="${tuid}"` : ""} role="switch" aria-checked="${on}" aria-label="${escapeHtml(this._t("recipe_switch"))}"><i><b></b></i><span>${escapeHtml(label)}</span></button>`;
  }

  _openHtml(ph, i) {
    const ro = this._readOnly;
    const lim = this._limits;
    const b = `phases[${i}]`;
    const raw = ph.raw;
    const mode = editorPumpMode(raw);
    const dis = ro ? " disabled" : "";
    const uid = ` data-uid="${ph.uid}"`;
    const nameErr = this._errorAt(`${b}.name`);
    const name = `<label class="pname-field"><span class="lbl">${escapeHtml(this._t("phase_name"))}</span>`
      + `<input type="text" class="text" data-action="phase-name"${uid} data-focus="name-${ph.uid}" maxlength="40" value="${escapeHtml(raw.name ?? "")}"${dis}></label>`;
    const tools = ro ? "" : `
        <button class="btn icon" data-action="move-up"${uid} aria-label="${escapeHtml(this._t("move_up"))}"${i === 0 ? " disabled" : ""}>${this._icon(ICON_UP)}</button>
        <button class="btn icon" data-action="move-down"${uid} aria-label="${escapeHtml(this._t("move_down"))}"${i === this._draft.phases.length - 1 ? " disabled" : ""}>${this._icon(ICON_DOWN)}</button>
        <button class="btn icon" data-action="remove-phase"${uid} aria-label="${escapeHtml(this._t("remove_phase"))}"${this._draft.phases.length <= 1 ? " disabled" : ""}>${this._icon(ICON_DELETE)}</button>`;
    const pumpErr = this._errorAt(`${b}.pump`) || this._errorAt(`${b}.pump.flow`);
    const pumpSeg = this._seg("pump-mode", [["power", this._t("power")], ["flow", this._t("flow")], ["pause", this._t("pause")]], mode, uid, ro);
    let pumpValue = "";
    if (mode === "power") {
      pumpValue = this._stepper(ph, "power", raw.pump, "%", { digits: 0, invalid: !!pumpErr, label: this._t("power") }) + this._switch(ph, "power");
      // 1.0.0b2: profile % above the measured pump minimum.
      const fmin = Number(this._pumpMin) || 0;
      const hint = fmin > 0 ? this._t("pump_min_hint", { min: this._num(fmin, 0) }) : this._t("pump_min_unmeasured");
      pumpValue += `<span class="hint pmin" data-role="pump-min-hint">${escapeHtml(hint)}</span>`;
    }
    else if (mode === "flow") pumpValue = this._stepper(ph, "flow", raw.pump && raw.pump.flow, "g/s", { digits: 1, invalid: !!pumpErr, label: this._t("flow") }) + this._switch(ph, "flow");
    const tr = raw.transition && typeof raw.transition === "object" ? raw.transition : { type: "instant", duration: 0 };
    const trType = tr.type || "instant";
    const trErr = this._errorAt(`${b}.transition`, true);
    const trChoice = this._narrow
      ? `<select data-action="transition"${uid} data-focus="tr-${ph.uid}" aria-label="${escapeHtml(this._t("transition"))}"${dis}>${EDITOR_TRANSITIONS.map((t) => `<option value="${t}"${t === trType ? " selected" : ""}>${escapeHtml(this._t(t))}</option>`).join("")}</select>`
      : this._seg("transition", EDITOR_TRANSITIONS.map((t) => [t, this._t(t)]), trType, uid, ro);
    const trDur = trType === "instant" ? "" : this._stepper(ph, "tduration", tr.duration, "s", { digits: 1, invalid: !!this._errorAt(`${b}.transition.duration`), label: this._t("transition") });
    const durErr = this._errorAt(`${b}.duration`);
    const exitsErr = this._errorAt(`${b}.targets`);
    const lastPhase = !!this._draft && i === this._draft.phases.length - 1;
    const exits = ph.targets.map((t, j) => {
      const tb = `${b}.targets[${j}]`;
      const tErr = this._errorAt(tb, true);
      const tu = ` data-uid="${ph.uid}" data-tuid="${t.tuid}"`;
      const unit = t.raw.type === "flow" ? "g/s" : t.raw.type === "ratio" ? "×" : "g";
      const typeSeg = this._seg("target-type", EDITOR_TARGETS.map((k) => [k, this._t(k === "volumetric" ? "weight" : k)]), t.raw.type, tu, ro);
      const opSeg = `<div class="seg op" role="group">${["gte", "lte"].map((op) => {
        const on = (t.raw.operator || "gte") === op;
        return `<button data-action="op" data-value="${op}"${tu} aria-pressed="${on}" aria-label="${escapeHtml(this._t(op))}" class="${on ? "on" : ""}"${dis}>${op === "gte" ? "≥" : "≤"}</button>`;
      }).join("")}</div>`;
      const remove = ro ? "" : `<button class="btn icon" data-action="remove-exit"${tu} aria-label="${escapeHtml(this._t("remove_exit"))}">${this._icon(ICON_CLOSE)}</button>`;
      return `<div class="exit" data-role="exit">
          ${typeSeg}${opSeg}
          ${this._stepper(ph, "target", t.raw.value, unit, { tuid: t.tuid, digits: 1, invalid: !!tErr, label: this._t("add_exit") })}
          ${this._switch(ph, "target", t.tuid, true)}${remove}
          ${this._hintHtml(ph.uid, "target", t.tuid, unit)}
          ${lastPhase && this._stopSwitch && (t.raw.type === "volumetric" || t.raw.type === "ratio") && (t.raw.operator || "gte") === "gte"
            ? `<span class="hint ov" data-role="ends-shot">${escapeHtml(this._t("ends_shot"))}</span>` : ""}
          ${this._errHtml(tErr, unit, `${ph.uid}-t-${t.tuid}`)}
        </div>`;
    }).join("");
    const addExit = ro ? "" : `<button class="btn" data-action="add-exit"${uid} aria-label="${escapeHtml(this._t("add_exit_label"))}"${ph.targets.length >= lim.targets_max ? " disabled" : ""}>${this._icon(ICON_PLUS)}<span>${escapeHtml(this._t("add_exit"))}</span></button>`;
    return `
      <div class="phase open" data-uid="${ph.uid}" data-role="phase">
        <div class="ohead${this._narrow ? " narrow" : ""}">
          ${this._handleHtml(ph)}
          <span class="num">${i + 1}</span>
          ${name}
          ${tools}
          <button class="btn icon" data-action="expand"${uid} aria-expanded="true" aria-label="${escapeHtml(this._t("collapse"))}">${this._icon(ICON_COLLAPSE)}</button>
        </div>
        ${this._errHtml(nameErr, "", `${ph.uid}-name`)}
        <div class="form${this._narrow ? " narrow" : ""}">
          <span class="lbl">${escapeHtml(this._t("pump"))}</span>
          <div class="ctl">${pumpSeg}${pumpValue}${this._hintHtml(ph.uid, mode, null, mode === "flow" ? "g/s" : "%")}${this._errHtml(pumpErr, mode === "flow" ? "g/s" : "%", `${ph.uid}-pump`)}${this._errHtml(this._errorAt(`${b}.valve`), "", `${ph.uid}-valve`)}</div>
          <span class="lbl">${escapeHtml(this._t("transition"))}</span>
          <div class="ctl">${trChoice}${trDur}${this._errHtml(trErr, "s", `${ph.uid}-tr`)}</div>
          <span class="lbl">${escapeHtml(this._t("max_duration"))}</span>
          <div class="ctl">${this._stepper(ph, "duration", raw.duration, "s", { digits: 1, invalid: !!durErr, label: this._t("max_duration") })}${this._switch(ph, "duration")}${this._hintHtml(ph.uid, "duration", null, "s")}${this._errHtml(durErr, "s", `${ph.uid}-dur`)}</div>
        </div>
        <div class="exits">
          <div class="exits-head"><span class="lbl">${escapeHtml(this._narrow ? this._t("exits_short") : this._t("exits"))}</span><span class="lbl">${escapeHtml(this._t("of", { n: ph.targets.length, max: lim.targets_max }))}</span></div>
          ${this._errHtml(exitsErr, "", `${ph.uid}-exits`)}
          ${exits}
          ${addExit}
        </div>
      </div>`;
  }

  _confirmHtml() {
    const c = this._confirm;
    const name = (this._loaded && this._loaded.label) || (this._draft && this._draft.data.label) || "";
    const sw = c.kind === "switch";
    const title = this._t(sw ? "switch_title" : "delete_title");
    const text = sw ? this._t(c.to === EDITOR_NEW ? "switch_text_new" : "switch_text", { name: (this._draft && this._draft.data.label) || name }) : this._t("delete_text", { name });
    const cancel = sw ? `<button class="btn" data-action="switch-keep">${escapeHtml(this._t("keep"))}</button>`
      : `<button class="btn" data-action="delete-cancel">${escapeHtml(this._t("cancel"))}</button>`;
    const ok = sw ? `<button class="btn danger-fill" data-action="switch-discard">${escapeHtml(this._t("discard"))}</button>`
      : `<button class="btn danger-fill" data-action="delete-ok"${this._busy ? " disabled" : ""}>${escapeHtml(this._t("delete_ok"))}</button>`;
    return `
      <div class="confirm" role="dialog" aria-modal="true" aria-label="${escapeHtml(title)}" data-role="confirm" data-kind="${c.kind}">
        <div class="box">
          <p class="title">${escapeHtml(title)}</p>
          <p>${escapeHtml(text)}</p>
          <div class="row">${cancel}${ok}</div>
        </div>
      </div>`;
  }
}

// The pump colour of the profile preview, without a fixed fallback colour
// (theme tokens only).
const EDITOR_PUMP = "var(--difluid-pump-color, var(--yellow-color, var(--primary-color)))";

// Theme tokens only: fields and surfaces from the text and card colours
// (color-mix), never the input fill tokens (unset in themes without modes).
DifluidProfileEditor.styles = `
  :host { display: block; }
  ha-card { position: relative; display: flex; flex-direction: column; gap: 12px; padding: 16px; box-sizing: border-box; color: var(--primary-text-color); font-family: var(--ha-font-family-body, inherit); }
  svg { fill: currentColor; }
  button svg { width: 20px; height: 20px; flex: none; }
  .state { padding: 8px 0; color: var(--secondary-text-color); }
  .lbl { font-size: 12px; color: var(--secondary-text-color); letter-spacing: 0.2px; }
  .head { display: flex; align-items: flex-end; gap: 10px; flex-wrap: wrap; }
  .chooser { display: flex; flex-direction: column; gap: 4px; flex: 1 1 220px; min-width: 0; }
  select, input.text { height: 44px; box-sizing: border-box; border: 1px solid color-mix(in srgb, var(--primary-text-color) 18%, transparent); border-radius: 12px; padding: 0 12px; background: color-mix(in srgb, var(--primary-text-color) 7%, var(--card-background-color, transparent)); color: var(--primary-text-color); font: inherit; font-size: 16px; min-width: 0; width: 100%; }
  select option, select optgroup { background: var(--card-background-color); color: var(--primary-text-color); }
  input.text.invalid { border-color: var(--error-color); }
  input:focus-visible, select:focus-visible, button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
  .badges { display: flex; gap: 6px; align-items: center; min-height: 44px; }
  .badge { padding: 2px 8px; border-radius: 10px; font-size: 11px; line-height: 1.5; color: var(--secondary-text-color); background: color-mix(in srgb, var(--primary-text-color) 9%, transparent); white-space: nowrap; }
  .badge.mod { color: var(--primary-text-color); background: color-mix(in srgb, var(--warning-color) 22%, transparent); border: 1px solid var(--warning-color); }
  .actions { display: flex; gap: 8px; margin-left: auto; }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-width: 44px; height: 44px; padding: 0 14px; border: none; border-radius: 12px; background: color-mix(in srgb, var(--primary-text-color) 10%, transparent); color: var(--primary-text-color); font: inherit; font-size: 14px; cursor: pointer; box-sizing: border-box; }
  .btn.icon { width: 44px; padding: 0; }
  .btn.primary { background: var(--primary-color); color: var(--text-primary-color); }
  .btn.danger { color: var(--error-color); }
  .btn.danger-fill { background: var(--error-color); color: var(--text-primary-color); }
  .btn.wide, .exits > .btn { align-self: flex-start; }
  .btn[disabled], .seg button[disabled], .step button[disabled] { opacity: 0.45; cursor: not-allowed; }
  .namebox { display: flex; flex-direction: column; gap: 6px; }
  .name { display: flex; flex-direction: column; gap: 4px; max-width: 420px; }
  .hint { margin: 0; font-size: 13px; color: var(--secondary-text-color); }
  .status { margin: 0; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 13px; color: var(--secondary-text-color); }
  .status.bad, .err { color: var(--error-color); }
  .status svg, .err svg { width: 16px; height: 16px; }
  .err { display: flex; align-items: center; gap: 6px; font-size: 12px; flex-basis: 100%; }
  .graph { position: relative; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  .slot { display: contents; }
  .statuses { display: flex; flex-direction: column; gap: 6px; }
  .statuses:empty { display: none; }
  .loose { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 4px; }
  .hint.ov { flex-basis: 100%; font-size: 12px; color: var(--secondary-text-color); }
  .hint.pmin { flex-basis: 100%; font-size: 12px; color: var(--secondary-text-color); }
  .graph.empty { height: ${EDITOR_GRAPH_H + 34}px; }
  .graph.note { padding: 8px 0; color: var(--secondary-text-color); font-size: 13px; }
  .graph svg { display: block; width: 100%; }
  .graph .axis { font-size: 10px; fill: var(--secondary-text-color); }
  .graph svg text[data-role="flow-target"] { font-size: 10px; fill: var(--primary-text-color); paint-order: stroke; stroke: var(--card-background-color); stroke-width: 4px; stroke-linejoin: round; }
  .graph .base, .graph .tick { stroke: var(--divider-color); stroke-width: 1; }
  .graph .band { fill: color-mix(in srgb, var(--primary-color) 16%, transparent); }
  .graph svg { -webkit-tap-highlight-color: transparent; }
  .graph .hit { fill: transparent; cursor: pointer; outline: none; -webkit-tap-highlight-color: transparent; }
  .graph .hit:focus, .graph .hit:focus-visible { outline: none; }
  .chips, .names { position: relative; height: 16px; }
  .chip { position: absolute; top: 0; box-sizing: border-box; height: 14px; padding: 0 6px; border-radius: 7px; background: color-mix(in srgb, var(--primary-text-color) 9%, transparent); color: var(--secondary-text-color); font-size: 10px; line-height: 14px; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pname { position: absolute; top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: center; font-size: 11px; color: var(--secondary-text-color); }
  .pname.on { color: var(--primary-text-color); font-weight: var(--ha-font-weight-medium, 500); }
  .phases-head { display: flex; justify-content: space-between; align-items: baseline; }
  .phases-head .title { font-weight: var(--ha-font-weight-medium, 500); }
  .phases { display: flex; flex-direction: column; gap: 8px; }
  .phase { display: flex; align-items: center; gap: 4px; border-radius: 12px; background: color-mix(in srgb, var(--primary-text-color) 5%, var(--card-background-color, transparent)); border: 1px solid color-mix(in srgb, var(--primary-text-color) 10%, transparent); }
  .phase.bad { border-color: var(--error-color); }
  .phase.dragging { position: relative; z-index: 2; box-shadow: 0 4px 12px color-mix(in srgb, var(--primary-text-color) 30%, transparent); }
  .phase.open { flex-direction: column; align-items: stretch; gap: 12px; padding: 8px 12px 12px; }
  .handle { width: 44px; height: 44px; flex: none; border: none; background: none; color: var(--secondary-text-color); cursor: grab; touch-action: none; display: flex; align-items: center; justify-content: center; }
  .sum { flex: 1; min-width: 0; min-height: 56px; display: flex; align-items: center; gap: 10px; border: none; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; padding: 6px 8px 6px 0; }
  .num { min-width: 20px; font-variant-numeric: tabular-nums; color: var(--secondary-text-color); font-size: 13px; }
  .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .pn { font-size: 14px; font-weight: var(--ha-font-weight-medium, 500); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .line { font-size: 12px; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { color: var(--error-color); display: flex; }
  .chev { color: var(--secondary-text-color); display: flex; }
  .ohead { display: flex; align-items: flex-end; gap: 6px; flex-wrap: wrap; }
  .pname-field { flex: 1 1 160px; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .form { display: grid; grid-template-columns: max-content 1fr; align-items: center; gap: 10px 14px; }
  .ctl { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
  .seg { display: flex; border-radius: 12px; overflow: hidden; background: color-mix(in srgb, var(--primary-text-color) 7%, var(--card-background-color, transparent)); min-width: 0; }
  .seg button { flex: 1 1 auto; height: 44px; min-width: 44px; padding: 0 12px; border: none; background: transparent; color: var(--secondary-text-color); font: inherit; font-size: 13px; cursor: pointer; white-space: nowrap; }
  .seg button.on { color: var(--primary-text-color); background: color-mix(in srgb, var(--primary-color) 24%, transparent); box-shadow: inset 0 0 0 1px var(--primary-color); border-radius: 12px; }
  .step { display: flex; align-items: center; height: 44px; border-radius: 12px; background: color-mix(in srgb, var(--primary-text-color) 7%, var(--card-background-color, transparent)); box-sizing: border-box; }
  .step.invalid { box-shadow: inset 0 0 0 1px var(--error-color); }
  .step button { width: 44px; height: 44px; border: none; background: none; color: var(--primary-text-color); cursor: pointer; display: flex; align-items: center; justify-content: center; }
  .step input { width: 56px; height: 44px; box-sizing: border-box; border: none; background: transparent; color: var(--primary-text-color); font: inherit; font-size: 16px; font-weight: var(--ha-font-weight-medium, 500); text-align: right; font-variant-numeric: tabular-nums; }
  .step .unit { min-width: 24px; padding-left: 4px; font-size: 13px; color: var(--secondary-text-color); }
  .sw { height: 44px; border: none; background: none; color: var(--secondary-text-color); display: flex; align-items: center; gap: 8px; font: inherit; font-size: 12px; padding: 0 4px; cursor: pointer; white-space: nowrap; }
  .sw i { display: block; width: 34px; height: 20px; border-radius: 10px; background: color-mix(in srgb, var(--primary-text-color) 25%, transparent); position: relative; }
  .sw i b { position: absolute; top: 3px; left: 3px; width: 14px; height: 14px; border-radius: 7px; background: var(--card-background-color); }
  .sw.on { color: var(--primary-text-color); }
  .sw.on i { background: var(--primary-color); }
  .sw.on i b { left: 17px; }
  .exits { display: flex; flex-direction: column; gap: 8px; }
  .exits-head { display: flex; justify-content: space-between; gap: 8px; }
  .exit { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px; border-radius: 12px; background: color-mix(in srgb, var(--primary-text-color) 4%, transparent); }
  .seg.op button { min-width: 44px; padding: 0; font-size: 16px; }
  .ohead.narrow { align-items: center; }
  .ohead.narrow .pname-field { order: 10; flex-basis: 100%; }
  .ohead.narrow .num { flex: 1; }
  .head.narrow .actions { margin-left: 0; width: 100%; justify-content: flex-end; }
  .confirm { position: absolute; inset: 0; z-index: 5; display: grid; place-items: center; padding: 16px; border-radius: inherit; background: color-mix(in srgb, var(--card-background-color) 85%, transparent); }
  .confirm .box { max-width: 360px; padding: 16px; border-radius: 12px; background: var(--card-background-color); box-shadow: 0 4px 16px color-mix(in srgb, var(--primary-text-color) 25%, transparent); }
  .confirm .title { font-weight: var(--ha-font-weight-medium, 500); margin-top: 0; }
  .confirm .row { display: flex; justify-content: flex-end; gap: 8px; }
  .form.narrow { grid-template-columns: 1fr; gap: 6px; }
`;

DifluidProfileEditor.math = { draftFromDefinition, definitionFromDraft, editorMove, editorDropIndex, editorPhaseHits, editorPumpMode, ownParamLabel };

// Pure helpers, for tests (tests/card_flow_test.mjs).
DifluidBrewCard.math = { observedOnly, monotone, smoothedFlow, displayProfile, parseFlowSmoothing, despike, isotonic, trendFlow, throttleView, powerSteps, stepAt, hasPump, escapeHtml, profilePreview, previewFlowLevel, previewArt, isProfileSelect, findBeanSelect, beanNoneOnly, setFeatureHidden, layoutChips, profileName, BUILTIN_PROFILES, findRecipeSelect, findGrindNumber, findDoseNumber, grindStep, STEP_CLEAR, formatGrind, grindController, recipeModified, recipeMenu, suggestRecipeName, stopExits, isStopExit, stopTargetText, previewChipItems };

if (!customElements.get("difluid-brew-card")) {
  customElements.define("difluid-brew-card", DifluidBrewCard);
}
if (!customElements.get("difluid-brew-card-editor")) {
  customElements.define("difluid-brew-card-editor", DifluidBrewCardEditor);
}
if (!customElements.get("difluid-profile-preview")) {
  customElements.define("difluid-profile-preview", DifluidProfilePreview);
}

if (!customElements.get("difluid-bean-select")) {
  customElements.define("difluid-bean-select", DifluidBeanSelect);
}
if (!customElements.get("difluid-recipe-select")) {
  customElements.define("difluid-recipe-select", DifluidRecipeSelect);
}
if (!customElements.get("difluid-profile-editor")) {
  customElements.define("difluid-profile-editor", DifluidProfileEditor);
}
// Tile feature (1.0.0b7): the grind setting, last in the profile tile.
if (!customElements.get("difluid-grind-select")) {
  customElements.define("difluid-grind-select", DifluidGrindSelect);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "difluid-brew-card")) {
  const l = (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  window.customCards.push({
    type: "difluid-brew-card",
    name: STRINGS[l].picker_name,
    description: STRINGS[l].picker_desc,
    preview: false,
    documentationURL: "https://github.com/radecke/ha-difluid-microbalance",
  });
}

// Card (1.0.0): the profile editor.
if (!window.customCards.some((c) => c.type === "difluid-profile-editor")) {
  const l = (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  window.customCards.push({
    type: "difluid-profile-editor",
    name: EDITOR_STRINGS[l].picker_name,
    description: EDITOR_STRINGS[l].picker_desc,
    preview: false,
    documentationURL: "https://github.com/radecke/ha-difluid-microbalance",
  });
}

// Tile feature: under the profile select's select-options feature.
window.customCardFeatures = window.customCardFeatures || [];
if (!window.customCardFeatures.some((f) => f.type === "difluid-profile-preview")) {
  const l = (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  window.customCardFeatures.push({
    type: "difluid-profile-preview",
    name: STRINGS[l].preview_name,
    configurable: false,
    isSupported: (hass, context) => isProfileSelect(hass, context),
  });
}
// Tile feature: the bean, first in the profile select's tile.
if (!window.customCardFeatures.some((f) => f.type === "difluid-bean-select")) {
  const l = (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  window.customCardFeatures.push({
    type: "difluid-bean-select",
    name: STRINGS[l].bean_select_name,
    configurable: false,
    isSupported: (hass, context) => isProfileSelect(hass, context),
  });
}

// Tile feature (0.9.0): the recipe, first row in the profile select's tile.
if (!window.customCardFeatures.some((f) => f.type === "difluid-recipe-select")) {
  const l = (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  window.customCardFeatures.push({
    type: "difluid-recipe-select",
    name: STRINGS[l].recipe_select_name,
    configurable: false,
    isSupported: (hass, context) => isProfileSelect(hass, context),
  });
}

// Tile feature (1.0.0b7): the grind setting, last row in the profile tile.
if (!window.customCardFeatures.some((f) => f.type === "difluid-grind-select")) {
  const l = (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  window.customCardFeatures.push({
    type: "difluid-grind-select",
    name: STRINGS[l].grind_select_name,
    configurable: false,
    isSupported: (hass, context) => isProfileSelect(hass, context),
  });
}

console.info(`%c DIFLUID-BREW-CARD %c ${CARD_VERSION} `, "font-weight:600", "");
