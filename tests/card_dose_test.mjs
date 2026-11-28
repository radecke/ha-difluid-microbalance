// Node-only test of the dose in the grind tile feature and the brew card
// (1.0.0b8, decision 0055 addendum 2026-11-28 (3)): a second row "Dose"
// under the grind setting in the same feature (no new feature element),
// step 0.5 g with the unit, "—" while not set, the first + or − sets the
// range's minimum, the startup sequence (unavailable -> unknown -> a
// value), outside the range, the "modified" mark, a recipe without a dose
// clearing it, the dialog's row, a waiting tap sent before an action, and
// the brew card NOT marking a set (unweighed) dose.
// Run: node tests/card_dose_test.mjs (also run by test_card.py)
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import path from "node:path";

class FakeNode {
  constructor(tag) {
    this.localName = tag;
    this.style = {};
    this.innerHTML = "";
    this.className = "";
    this.listeners = {};
  }
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  querySelector() {
    return null;
  }
}

class FakeHTMLElement {
  constructor() {
    this.style = {};
    this.events = [];
  }
  attachShadow() {
    const children = [];
    this.shadowRoot = {
      children,
      appendChild: (c) => children.push(c),
      addEventListener: () => {},
    };
    return this.shadowRoot;
  }
  dispatchEvent(ev) {
    this.events.push(ev);
    return true;
  }
}
const registry = new Map();
globalThis.HTMLElement = FakeHTMLElement;
globalThis.customElements = {
  get: (n) => registry.get(n),
  define: (n, c) => registry.set(n, c),
  whenDefined: (n) => Promise.resolve(registry.get(n)),
};
globalThis.document = {
  createElement: (n) => (registry.has(n) ? new (registry.get(n))() : new FakeNode(n)),
};
globalThis.CustomEvent ??= class CustomEvent {
  constructor(type, init) {
    this.type = type;
    this.detail = init && init.detail;
  }
};
globalThis.window = globalThis;
globalThis.navigator ??= { language: "en" };
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {};
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {};
console.info = () => {};

class FakeSelectOptions {
  constructor() {
    this.style = {};
    this.context = null;
    this.hass = null;
  }
  setConfig(config) {
    this.config = config;
  }
}
registry.set("hui-select-options-card-feature", FakeSelectOptions);
FakeSelectOptions.prototype.addEventListener = function (type, fn) {
  ((this.listeners ||= {})[type] ||= []).push(fn);
};

const here = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.join(here, "../custom_components/difluid_scale/www/difluid-brew-card.js");
await import(CARD);
const Card = customElements.get("difluid-brew-card");
const Feature = customElements.get("difluid-recipe-select");
const Grind = customElements.get("difluid-grind-select");
const { findDoseNumber, findGrindNumber } = Card.math;
let scenarios = 0;
const flush = () => new Promise((r) => setTimeout(r, 0));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
Grind.GRIND_DEBOUNCE_MS = 20;

const PROFILE = "select.kitchen_scale_pump_profile";
const RECIPE = "select.kitchen_scale_recipe";
const GRIND = "number.kitchen_scale_grind_setting";
const DOSE = "number.kitchen_scale_dose";
const PROFILE_B = "select.office_pump_profile";

function doseState(state, attrs = {}) {
  return {
    entity_id: DOSE, state,
    attributes: state === "unavailable" ? {} : {
      min: 12, max: 25, step: 0.5, mode: "box", unit_of_measurement: "g", device_class: "weight",
      in_range: state === "unknown" ? null : true, ...attrs,
    },
  };
}

function grindState(state) {
  return { entity_id: GRIND, state, attributes: { min: 0, max: 100, step: 1, mode: "box", in_range: state === "unknown" ? null : true } };
}

function makeHass({ dose = doseState("unknown"), withDose = true, withGrind = true, modified = [], language = "en" } = {}) {
  const calls = [];
  const hass = {
    language,
    entities: {
      [PROFILE]: { entity_id: PROFILE, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devA" },
      [RECIPE]: { entity_id: RECIPE, platform: "difluid_scale", translation_key: "recipe", device_id: "devA" },
      [PROFILE_B]: { entity_id: PROFILE_B, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devB" },
      // Another integration's number with the same key: never taken.
      "number.other_dose": { platform: "other", translation_key: "fallback_dose", device_id: "devA" },
      ...(withGrind ? { [GRIND]: { entity_id: GRIND, platform: "difluid_scale", translation_key: "grind_setting", device_id: "devA" } } : {}),
      ...(withDose ? { [DOSE]: { entity_id: DOSE, platform: "difluid_scale", translation_key: "fallback_dose", device_id: "devA" } } : {}),
    },
    states: {
      [PROFILE]: { entity_id: PROFILE, state: "standard", attributes: { options: ["standard"] } },
      [RECIPE]: { entity_id: RECIPE, state: "Morgen", attributes: { options: ["none", "Morgen"], modified: modified.length > 0, modified_fields: modified, recipe_id: "R1" } },
      [PROFILE_B]: { entity_id: PROFILE_B, state: "standard", attributes: { options: ["standard"] } },
      "number.other_dose": { state: "3", attributes: {} },
    },
    calls,
    fail: null,
    callService(domain, service, data) {
      calls.push([domain, service, data]);
      if (hass.fail) return Promise.reject(new Error(hass.fail));
      return Promise.resolve();
    },
    callWS: async (msg) => {
      calls.push(["ws", msg.type, {}]);
      const d = hass.states[DOSE];
      const v = d && Number(d.state);
      return {
        entry_id: "e1", recipes: [],
        current: { bean_name: "Kenya", profile_name: "Standard", grind: 14, dose: Number.isFinite(v) ? v : null },
        grind_config: { min: 0, max: 100, step: 1 },
        dose_config: { min: 12, max: 25, step: 0.5 },
      };
    },
  };
  if (withGrind) hass.states[GRIND] = grindState("14");
  if (withDose) hass.states[DOSE] = dose;
  return hass;
}

function mount(hass, context = { entity_id: PROFILE }) {
  Card.math.grindController.clear();
  const recipe = new Feature();
  recipe.setConfig(Feature.getStubConfig());
  recipe.hass = hass;
  recipe.context = context;
  const el = new Grind();
  el.recipe = recipe;
  el.setConfig(Grind.getStubConfig());
  el.hass = hass;
  el.context = context;
  return el;
}
const html = (el) => (el._grindEl ? el._grindEl.innerHTML.replace(/<style>[\s\S]*?<\/style>/, "") : "");
const doseRow = (el) => (/<div class="row[^"]*" data-role="dose-row"[\s\S]*?<\/div><\/div>/.exec(html(el)) || [""])[0];
const shown = (el) => (/data-role="dose-value"[^>]*>([^<]*)</.exec(html(el)) || [])[1];
const tap = (el, action) => el._onClick({ target: { closest: () => ({ dataset: { action }, disabled: false }) }, stopPropagation() {} });
const setState = (el, hass, st) => {
  hass.states[DOSE] = st;
  el.hass = { ...hass };
};
const doseCalls = (hass) => hass.calls.filter((c) => c[0] === "number" && c[2].entity_id === DOSE).map((c) => c[2].value);

// 1. The row: in the grind feature, under the grind setting, only with
//    this scale's dose number; "—" while not set; the feature's type and
//    registration stay (no dashboard change).
{
  assert.equal(findDoseNumber(makeHass(), { entity_id: PROFILE }), DOSE);
  assert.equal(findDoseNumber(makeHass(), { entity_id: PROFILE_B }), null);
  const el = mount(makeHass());
  const rows = [...html(el).matchAll(/data-role="(grind|dose)-row"/g)].map((m) => m[1]);
  assert.deepEqual(rows, ["grind", "dose"]); // dose under the grind setting
  assert.match(doseRow(el), /<span class="row-label">Dose<\/span>/);
  assert.equal(shown(el), "—");
  assert.match(doseRow(el), /title="Not set"/);
  // From "—" only + starts the value (fix round 2).
  assert.match(doseRow(el), /data-action="dose-dec"[^>]* disabled/);
  assert.doesNotMatch(doseRow(el), /data-action="dose-inc"[^>]* disabled/);
  assert.equal(el.style.display, "block");
  assert.equal(el.shadowRoot.children.length, 1); // one host, two rows
  assert.equal(Grind.getStubConfig().type, "custom:difluid-grind-select");
  assert.equal(customElements.get("difluid-dose-select"), undefined); // no new feature
  // Only the dose number (no grind number): only its row.
  const onlyDose = mount(makeHass({ withGrind: false }));
  assert.equal(findGrindNumber(onlyDose.hass, { entity_id: PROFILE }), null);
  assert.doesNotMatch(html(onlyDose), /grind-row/);
  assert.match(html(onlyDose), /dose-row/);
  // Without the dose number (an older integration): the grind row alone.
  const noDose = mount(makeHass({ withDose: false }));
  assert.doesNotMatch(html(noDose), /dose-row/);
  assert.match(html(noDose), /grind-row/);
  // Neither: hidden.
  const none = mount(makeHass({ withDose: false, withGrind: false }));
  assert.equal(none.style.display, "none");
  // Rows stacked in a column with a gap (theme tokens only, no colour).
  assert.match(Grind.styles, /\.grind \{[^}]*flex-direction: column/);
  assert.doesNotMatch(Grind.styles, /#[0-9a-fA-F]{3,8}\b|rgba?\(/);
  scenarios++;
}

// 2. Startup sequence: unavailable -> unknown -> a value; the first + from
//    "—" sets the range's minimum, step 0.5 g with the unit.
{
  const hass = makeHass({ dose: doseState("unavailable") });
  const el = mount(hass);
  assert.equal(shown(el), "—");
  assert.match(doseRow(el), /data-action="dose-dec"[^>]* disabled/);
  assert.match(doseRow(el), /data-action="dose-inc"[^>]* disabled/);
  tap(el, "dose-inc");
  assert.deepEqual(doseCalls(hass), []);
  setState(el, hass, doseState("unknown"));
  assert.equal(shown(el), "—");
  tap(el, "dose-inc");
  assert.equal(shown(el), "12.0 g");
  await sleep(40);
  assert.deepEqual(doseCalls(hass), [12]);
  setState(el, hass, doseState("12.0"));
  assert.equal(shown(el), "12.0 g");
  tap(el, "dose-inc");
  assert.equal(shown(el), "12.5 g");
  await sleep(40);
  assert.deepEqual(doseCalls(hass), [12, 12.5]);
  // The grind setting's controller is untouched.
  assert.equal(hass.calls.filter((c) => c[0] === "number" && c[2].entity_id === GRIND).length, 0);
  // − from "—" does nothing (fix round 2).
  const h2 = makeHass({ dose: doseState("unknown", { min: 14 }) });
  const el2 = mount(h2);
  tap(el2, "dose-dec");
  assert.equal(shown(el2), "—");
  await sleep(40);
  assert.deepEqual(doseCalls(h2), []);
  scenarios++;
}

// 3. Edges and outside the range: + disabled at the maximum; a value
//    outside (dose limits narrowed) shown as it is, in the warning colour
//    with the range in g; − goes to the edge. German.
{
  const hass = makeHass({ dose: doseState("25.0") });
  const el = mount(hass);
  assert.match(doseRow(el), /data-action="dose-inc"[^>]* disabled/);
  tap(el, "dose-inc");
  await sleep(40);
  assert.deepEqual(doseCalls(hass), []);
  setState(el, hass, doseState("30.0", { in_range: false }));
  assert.match(doseRow(el), /class="value out"[^>]*title="Outside the range 12.0 g–25.0 g"/);
  tap(el, "dose-dec");
  assert.equal(shown(el), "25.0 g");
  const de = mount(makeHass({ dose: doseState("18.5"), language: "de" }));
  assert.match(doseRow(de), /<span class="row-label">Dosis<\/span>/);
  assert.equal(shown(de), "18,5 g");
  assert.match(doseRow(de), /aria-label="Dosis verringern"/);
  assert.match(doseRow(de), /aria-label="Dosis erhöhen"/);
  scenarios++;
}

// 4. "modified": only the dose row when the recipe differs in the dose.
{
  const el = mount(makeHass({ dose: doseState("18.0"), modified: ["dose"] }));
  assert.match(html(el), /<div class="row modified" data-role="dose-row" data-modified="true"/);
  assert.match(html(el), /<div class="row" data-role="grind-row"/);
  const g = mount(makeHass({ dose: doseState("18.0"), modified: ["grind"] }));
  assert.match(html(g), /<div class="row" data-role="dose-row"/);
  assert.match(html(g), /<div class="row modified" data-role="grind-row"/);
  scenarios++;
}

// 5. A recipe without a dose clears it (state unknown): "—", a waiting
//    tap is dropped; the first + sets the minimum again; with "dose"
//    modified the row is marked.
{
  const hass = makeHass({ dose: doseState("18.0") });
  const el = mount(hass);
  tap(el, "dose-inc"); // 18.5 waiting
  setState(el, hass, doseState("unknown"));
  assert.equal(shown(el), "—");
  await sleep(40);
  assert.deepEqual(doseCalls(hass), []);
  tap(el, "dose-inc");
  assert.equal(shown(el), "12.0 g");
  await sleep(40);
  assert.deepEqual(doseCalls(hass), [12]);
  hass.states[RECIPE].attributes = { ...hass.states[RECIPE].attributes, modified: true, modified_fields: ["dose"] };
  setState(el, hass, doseState("12.0"));
  assert.match(doseRow(el), /<div class="row modified" data-role="dose-row"/);
  scenarios++;
}

// 6. Before an action of the recipe feature a waiting dose tap is sent
//    and awaited (set_value before save_recipe); "Save as new recipe"
//    lists the dose with g; touching the recipe dropdown sends it at once.
{
  const hass = makeHass({ dose: doseState("18.0") });
  hass.states[RECIPE].attributes.modified = true;
  const plain = hass.callService.bind(hass);
  hass.callService = (domain, service, data) => {
    if (domain === "number" && data.entity_id === DOSE) hass.states[DOSE] = doseState(String(data.value));
    return plain(domain, service, data);
  };
  const el = mount(hass);
  tap(el, "dose-inc");
  await el.recipe._action("save");
  const order = hass.calls.map((c) => `${c[0]}.${c[1]}`).filter((c) => c !== "ws.difluid_scale/recipes");
  assert.deepEqual(order, ["number.set_value", "difluid_scale.save_recipe"]);
  assert.deepEqual(doseCalls(hass), [18.5]);
  tap(el, "dose-inc");
  await el.recipe._action("save_new");
  assert.deepEqual(doseCalls(hass), [18.5, 19]);
  assert.match(el.recipe._dlg.innerHTML, /<span class="k">Dose<\/span><span class="v">19.0 g<\/span>/);
  assert.match(el.recipe._dlg.innerHTML, /<span class="k">Grind setting<\/span><span class="v">14<\/span>/);
  el.recipe._closeDialog();
  tap(el, "dose-inc");
  const n = hass.calls.length;
  el.recipe.shadowRoot.children[0].listeners.pointerdown[0]();
  assert.equal(hass.calls.length, n + 1);
  assert.equal(hass.calls.at(-1)[2].value, 19.5);
  // The dialog row only when set.
  const kv = (h) => [...h.matchAll(/<span class="k">([^<]*)<\/span><span class="v">([^<]*)<\/span>/g)].map((m) => [m[1], m[2]]);
  const current = { bean_name: "Kenya", profile_name: "Standard", ratio: 2.5, params: {} };
  assert.equal(kv(el.recipe._valuesHtml({ ...current, dose: null }, {}, {}, null, null)).some((r) => r[0] === "Dose"), false);
  assert.deepEqual(kv(el.recipe._valuesHtml({ ...current, dose: 18 }, {}, {}, null, { step: 0.5 })).find((r) => r[0] === "Dose"), ["Dose", "18.0 g"]);
  // Moved away before the pause ends: sent at once, not lost.
  const h2 = makeHass({ dose: doseState("18.0") });
  const e2 = mount(h2);
  tap(e2, "dose-dec");
  e2.disconnectedCallback();
  assert.deepEqual(doseCalls(h2), [17.5]);
  // A failed call: back to the state, a toast.
  const h3 = makeHass({ dose: doseState("18.0") });
  const e3 = mount(h3);
  h3.fail = "Nope";
  tap(e3, "dose-inc");
  await sleep(40);
  await flush();
  assert.equal(shown(e3), "18.0 g");
  assert.equal(e3.events.at(-1).detail.message, "Nope");
  scenarios++;
}

// 7. Brew card: a dose set (not weighed, ``dose_source: "set"``) is shown
//    exactly like a weighed one: no note, no mark; only a manual
//    correction says "corrected".
{
  const cls = () => ({ toggle() {}, add() {}, remove() {} });
  const elm = () => ({ classList: cls(), setAttribute() {}, style: {}, textContent: "", innerHTML: "", title: "" });
  const card = new Card();
  card._built = true;
  card._els = Object.fromEntries(
    ["title", "badge", "badgeText", "note", "when", "detail", "nav", "prev", "replay",
     "replayIcon", "next", "pos", "message", "stats", "legend", "del", "confirm",
     "confirmText", "confirmError", "confirmCancel", "confirmOk"].map((k) => [k, elm()])
  );
  card._chartBox = elm();
  card._renderChart = () => {};
  card._renderLegend = () => {};
  card._load = () => {};
  card.setConfig({});
  const brew = (source) => ({
    id: "b1", start: "2026-11-28T08:00:00+00:00", dose: 18.0, dose_source: source,
    yield: 40.0, ratio: 2.22, duration: 28.0, target: 40.0, target_source: "ratio", bean: "Kenya",
  });
  const render = (source) => {
    card._brews = [brew(source)];
    card._index = 0;
    card._render();
    return { stats: card._els.stats.innerHTML, detail: card._els.detail.innerHTML + card._els.detail.textContent, note: card._els.note.textContent };
  };
  const set = render("set");
  const auto = render("auto");
  assert.equal(set.stats, auto.stats);
  assert.equal(set.detail, auto.detail);
  assert.equal(set.note, auto.note);
  assert.match(set.stats, /class="value">18\.0<span class="unit">g<\/span>/);
  assert.match(set.stats, /1:2\.22/);
  assert.doesNotMatch(set.stats, /corrected|set|unweighed|estimated/i);
  assert.match(render("manual").stats, /corrected/);
  // The live and ready views show the dose the integration sends (the
  // weighed one, else the set one) without any mark either.
  card._onLive({ type: "live_start", start_ts: 0, dose: 18, points: [], weight: 5, flow: 1.5, elapsed: 4, phase: "brewing", target: 36, target_source: "ratio" });
  card._render();
  const live = card._els.stats.innerHTML;
  assert.deepEqual([...live.matchAll(/class="value">([^<]*)/g)].map((m) => m[1]).slice(-1), ["18.0"]);
  scenarios++;
}

// 8. 1.0.0b8 fix rounds 1 and 2: − on the minimum clears the dose ("—",
//    service clear_value, confirmed by the state unknown; quick taps are
//    debounced like any value; the button then says "Clear dose"); from
//    "—" only + starts, at the number's ``first_step`` (the last brew's
//    dose), without one at the minimum; − is disabled at "—", also right
//    after a local clear; a failed clear goes back.
{
  const hass = makeHass({ dose: doseState("12.5") });
  const el = mount(hass);
  assert.match(doseRow(el), /data-action="dose-dec" aria-label="Lower dose"/);
  tap(el, "dose-dec");
  assert.equal(shown(el), "12.0 g");
  assert.match(doseRow(el), /data-action="dose-dec" aria-label="Clear dose"/);
  tap(el, "dose-dec"); // on the minimum: cleared
  assert.equal(shown(el), "—");
  // Within the series, after the local clear: − disabled, does nothing.
  assert.match(doseRow(el), /data-action="dose-dec"[^>]* disabled/);
  tap(el, "dose-dec");
  assert.equal(shown(el), "—");
  await sleep(40);
  assert.deepEqual(hass.calls.filter((c) => c[0] !== "ws"), [["difluid_scale", "clear_value", { entity_id: DOSE }]]);
  setState(el, hass, doseState("12.5", { other: 1 })); // an unrelated update: stays "—"
  assert.equal(shown(el), "—");
  setState(el, hass, doseState("unknown", { first_step: 18 }));
  assert.equal(shown(el), "—");
  assert.equal(el._doseCtrl.sent.length, 0);
  assert.match(doseRow(el), /data-action="dose-dec"[^>]* disabled/);
  assert.doesNotMatch(doseRow(el), /data-action="dose-inc"[^>]* disabled/);
  // From "—": + gives the first step (18 g).
  tap(el, "dose-inc");
  assert.equal(shown(el), "18.0 g");
  await sleep(40);
  assert.deepEqual(doseCalls(hass), [18]);
  const h2 = makeHass({ dose: doseState("unknown", { first_step: 16.5 }) });
  const e2 = mount(h2);
  tap(e2, "dose-dec");
  assert.equal(shown(e2), "—");
  tap(e2, "dose-inc");
  assert.equal(shown(e2), "16.5 g");
  // No first step: the minimum.
  const e3 = mount(makeHass({ dose: doseState("unknown", { min: 13 }) }));
  tap(e3, "dose-inc");
  assert.equal(shown(e3), "13.0 g");
  // − then + within the pause on the minimum: the first step, one call.
  const h4 = makeHass({ dose: doseState("12.0", { first_step: 18 }) });
  const e4 = mount(h4);
  tap(e4, "dose-dec");
  assert.equal(shown(e4), "—");
  tap(e4, "dose-inc"); // from "—": the first step
  assert.equal(shown(e4), "18.0 g");
  await sleep(40);
  assert.deepEqual(h4.calls.filter((c) => c[0] !== "ws").map((c) => c[1]), ["set_value"]);
  // A failed clear: back to the state, a toast.
  const h5 = makeHass({ dose: doseState("12.0") });
  const e5 = mount(h5);
  h5.fail = "Nope";
  tap(e5, "dose-dec");
  assert.equal(shown(e5), "—");
  await sleep(40);
  await flush();
  assert.equal(shown(e5), "12.0 g");
  assert.equal(e5.events.at(-1).detail.message, "Nope");
  // The grind row clears the same way (its own controller and label).
  const h6 = makeHass({ dose: doseState("18.0") });
  h6.states[GRIND] = grindState("0");
  const e6 = mount(h6);
  assert.match(html(e6), /data-action="grind-dec" aria-label="Clear grind setting"/);
  tap(e6, "grind-dec");
  await sleep(40);
  assert.deepEqual(h6.calls.filter((c) => c[0] !== "ws"), [["difluid_scale", "clear_value", { entity_id: GRIND }]]);
  assert.equal(shown(e6), "18.0 g");
  // German labels.
  const de = mount(makeHass({ dose: doseState("12.0"), language: "de" }));
  assert.match(doseRow(de), /aria-label="Dosis leeren"/);
  scenarios++;
}

// 9. 1.0.0b9 (decision 0057): a stop switch but no target (no dose for
//    the ratio, no weight exit; ``target_source: "none"``) shows "no
//    target" under the yield (stored brew), the weight (live) and in the
//    ready view; a brew without the auto-stop (no source) shows nothing.
{
  const cls = () => ({ toggle() {}, add() {}, remove() {} });
  const elm = () => ({ classList: cls(), setAttribute() {}, style: {}, textContent: "", innerHTML: "", title: "" });
  const card = new Card();
  card._built = true;
  card._els = Object.fromEntries(
    ["title", "badge", "badgeText", "note", "when", "detail", "nav", "prev", "replay",
     "replayIcon", "next", "pos", "message", "stats", "legend", "del", "confirm",
     "confirmText", "confirmError", "confirmCancel", "confirmOk"].map((k) => [k, elm()])
  );
  card._chartBox = elm();
  card._renderChart = () => {};
  card._renderLegend = () => {};
  card._load = () => {};
  card.setConfig({});
  const stored = (target, source) => {
    card._brews = [{
      id: "b1", start: "2026-11-28T08:00:00+00:00", dose: null, dose_source: null,
      yield: 52.0, ratio: null, duration: 31.0, target, target_source: source, bean: null,
    }];
    card._index = 0;
    card._render();
    return card._els.stats.innerHTML;
  };
  assert.match(stored(null, "none"), /stat-note">no target</);
  assert.doesNotMatch(stored(null, null), /no target/);
  assert.match(stored(36, "ratio"), /target 36\.0 g/);
  // Ready view: the next brew has no target.
  card._brews = [];
  card._onLive({ type: "live_ready", ready: true, dose: null, target: null, target_source: "none" });
  assert.equal(card._readyTargetSource, "none");
  assert.equal(card._targetText(card._readyTarget, card._readyTargetSource), "no target");
  // Live: the source comes with the values; a target found later replaces it.
  card._onLive({ type: "live_start", start_ts: 0, dose: null, points: [], weight: 5, flow: 1.5, elapsed: 4, phase: "brewing", target: null, target_source: "none" });
  assert.equal(card._live.targetSource, "none");
  card._onLive({ type: "live_points", points: [], weight: 6, flow: 1.5, elapsed: 5, phase: "brewing", target: 40, target_source: "profile" });
  assert.equal(card._live.targetSource, "profile");
  assert.equal(card._targetText(card._live.target, card._live.targetSource), "target 40.0 g (profile)");
  // German.
  card._hass = { language: "de" };
  assert.equal(card._targetText(null, "none").length > 0, true);
  scenarios++;
}

console.log(`card dose: ${scenarios} scenarios OK`);
