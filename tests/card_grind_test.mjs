// Node-only test of the grind setting in the recipe tile feature and the
// brew card (1.0.0b5, decision 0055 addendum 2026-11-28 (2)): stepping
// (grid, edges, unset start, outside the range), the row under the recipe
// (only with the grind number), the startup sequence (unavailable ->
// unknown -> a value), fast taps (optimistic, debounced, no jump back), a
// failed call, the "modified" mark, the dialog's row, the brew card's
// plain-text grind setting, German, theme tokens only.
// Run: node tests/card_grind_test.mjs (also run by test_card.py)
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
    return null; // the test drives the element's methods directly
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

// Stand-in for Home Assistant's hui-select-options-card-feature.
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
// The recipe dropdown's events (the grind row flushes on them).
FakeSelectOptions.prototype.addEventListener = function (type, fn) {
  ((this.listeners ||= {})[type] ||= []).push(fn);
};

const here = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.join(here, "../custom_components/difluid_scale/www/difluid-brew-card.js");
await import(CARD);
const Card = customElements.get("difluid-brew-card");
const Feature = customElements.get("difluid-recipe-select");
const Grind = customElements.get("difluid-grind-select");
const Preview = customElements.get("difluid-profile-preview");
const BeanSelect = customElements.get("difluid-bean-select");
const { findGrindNumber, grindStep, formatGrind, suggestRecipeName, STEP_CLEAR } = Card.math;
let scenarios = 0;
const flush = () => new Promise((r) => setTimeout(r, 0));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
Grind.GRIND_DEBOUNCE_MS = 20;

const PROFILE = "select.kitchen_scale_pump_profile";
const RECIPE = "select.kitchen_scale_recipe";
const GRIND = "number.kitchen_scale_grind_setting";
const PROFILE_B = "select.office_pump_profile";

function grindState(state, attrs = {}) {
  return {
    entity_id: GRIND, state,
    attributes: state === "unavailable" ? {} : { min: 0, max: 100, step: 1, mode: "box", in_range: state === "unknown" ? null : true, ...attrs },
  };
}

function makeHass({ grind = grindState("unknown"), withGrind = true, modified = [], language = "en" } = {}) {
  const calls = [];
  const hass = {
    language,
    entities: {
      [PROFILE]: { entity_id: PROFILE, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devA" },
      [RECIPE]: { entity_id: RECIPE, platform: "difluid_scale", translation_key: "recipe", device_id: "devA" },
      [PROFILE_B]: { entity_id: PROFILE_B, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devB" },
      "select.office_recipe": { platform: "difluid_scale", translation_key: "recipe", device_id: "devB" },
      // Another integration's number with the same key: never taken.
      "number.other_grind_setting": { platform: "other", translation_key: "grind_setting", device_id: "devA" },
      ...(withGrind ? { [GRIND]: { entity_id: GRIND, platform: "difluid_scale", translation_key: "grind_setting", device_id: "devA" } } : {}),
    },
    states: {
      [PROFILE]: { entity_id: PROFILE, state: "standard", attributes: { options: ["standard"] } },
      [RECIPE]: { entity_id: RECIPE, state: "Morgen", attributes: { options: ["none", "Morgen"], modified: modified.length > 0, modified_fields: modified, recipe_id: "R1" } },
      [PROFILE_B]: { entity_id: PROFILE_B, state: "standard", attributes: { options: ["standard"] } },
      "select.office_recipe": { state: "none", attributes: { options: ["none"] } },
      "number.other_grind_setting": { state: "3", attributes: {} },
    },
    calls,
    fail: null,
    callService(domain, service, data) {
      calls.push([domain, service, data]);
      if (hass.fail) return Promise.reject(new Error(hass.fail));
      return Promise.resolve();
    },
    callWS: async (msg) => {
      calls.push(["ws", msg.type, { grind: hass.states[GRIND] && hass.states[GRIND].state }]);
      return { entry_id: "e1", recipes: [], current: { bean_name: "Kenya", profile_name: "Standard", grind: Number(hass.states[GRIND].state) }, grind_config: { min: 0, max: 100, step: 1 } };
    },
  };
  if (withGrind) hass.states[GRIND] = grind;
  return hass;
}

// 1.0.0b7: the grind row is a feature of its own; each mount gives the
// grind feature (``el``) and the recipe feature of the same tile
// (``el.recipe``), sharing the scale's grind controller (fresh per mount).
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
const row = (el) => (el._grindEl ? el._grindEl.innerHTML.replace(/<style>[\s\S]*?<\/style>/, "") : "");
const shown = (el) => (/data-role="grind-value"[^>]*>([^<]*)</.exec(row(el)) || [])[1];
const tap = (el, action) => el._onClick({ target: { closest: () => ({ dataset: { action }, disabled: false }) }, stopPropagation() {} });
const setState = (el, hass, st) => {
  hass.states[GRIND] = st;
  el.hass = { ...hass };
};

// 1. Pure stepping: one step on the grid, stopped at the edges; unset:
//    the range's minimum (either button); outside the range: the first
//    tap towards it lands on its edge; an off-grid value: the neighbour.
{
  assert.equal(grindStep(14, 1, 0, 100, 1), 15);
  assert.equal(grindStep(14, -1, 0, 100, 1), 13);
  assert.equal(grindStep(100, 1, 0, 100, 1), null);
  // 1.0.0b8: − on the minimum clears the value ("—").
  assert.equal(grindStep(0, -1, 0, 100, 1), STEP_CLEAR);
  assert.equal(grindStep(5, -1, 5, 40, 0.5), STEP_CLEAR);
  assert.equal(grindStep(null, 1, 5, 40, 0.5, 18), 18); // a start (the dose)
  assert.equal(grindStep(null, -1, 5, 40, 0.5, 18), null); // fix round 2: − does nothing from "—"
  assert.equal(grindStep(null, 1, 5, 40, 0.5, 99), 40); // clamped into the range
  assert.equal(grindStep(null, 1, 0, 100, 1), 0);
  assert.equal(grindStep(null, -1, 0, 100, 1), null);
  assert.equal(grindStep(null, 1, 5, 40, 0.5), 5);
  assert.equal(grindStep(null, -1, 1, 2, 0.1), null);
  assert.equal(grindStep(14.5, 1, 0, 40, 0.5), 15);
  assert.equal(grindStep(0.3, 1, 0, 1, 0.1), 0.4); // no float residue
  assert.equal(grindStep(39.5, 1, 0, 40, 0.5), 40);
  assert.equal(grindStep(60, -1, 0, 40, 0.5), 40);
  assert.equal(grindStep(60, 1, 0, 40, 0.5), null);
  assert.equal(grindStep(-3, 1, 0, 40, 1), 0);
  assert.equal(grindStep(-3, -1, 0, 40, 1), null);
  assert.equal(grindStep(14.3, 1, 0, 100, 1), 15);
  assert.equal(grindStep(14.3, -1, 0, 100, 1), 14);
  assert.equal(formatGrind(14, 1, "en"), "14");
  assert.equal(formatGrind(14, 0.5, "en"), "14.0");
  assert.equal(formatGrind(14.5, 0.5, "de"), "14,5");
  assert.equal(formatGrind(14.5, 1, "en"), "14.5"); // a stored decimal is never hidden
  assert.equal(formatGrind(2.25, 0.25, "en"), "2.25");
  scenarios++;
}

// 2. The row: under the recipe, only with this scale's grind number (an
//    older integration: no row, no height); "—" while not set.
{
  assert.equal(findGrindNumber(makeHass(), { entity_id: PROFILE }), GRIND);
  assert.equal(findGrindNumber(makeHass(), { entity_id: PROFILE_B }), null);
  const el = mount(makeHass());
  // 1.0.0b7: a feature of its own; the recipe feature has no grind row.
  assert.equal(el.shadowRoot.children.at(-1), el._grindEl);
  assert.equal(el._grindEl.className, "grind");
  assert.equal(el.recipe.shadowRoot.children.length, 3); // dropdown, bar, dialog host
  assert.equal(el.style.display, "block");
  assert.match(row(el), /data-role="grind-row"/);
  assert.match(row(el), /<span class="row-label">Grind setting<\/span>/);
  assert.equal(shown(el), "—");
  assert.match(row(el), /title="Not set"/);
  // Fix round 2 (decision 2026-11-28): from "—" only + starts the value.
  assert.match(row(el), /data-action="grind-dec"[^>]* disabled/);
  assert.doesNotMatch(row(el), /data-action="grind-inc"[^>]* disabled/);
  const old = mount(makeHass({ withGrind: false }));
  assert.equal(old._grindEl, null);
  assert.equal(old.style.display, "none");
  // The recipe feature is one row again (as before 1.0.0b5).
  assert.equal(el.recipe.shadowRoot.children[0].style.flex, "1 1 auto");
  assert.doesNotMatch(Feature.styles, /flex-wrap|\.grind/);
  assert.match(Feature.styles, /\.badge \{[^}]*top: 50%/);
  // Registered for the profile select, like the recipe feature.
  const reg = window.customCardFeatures.find((f) => f.type === "difluid-grind-select");
  assert.ok(reg);
  assert.equal(reg.name, "DiFluid grind setting");
  assert.equal(reg.configurable, false);
  assert.equal(reg.isSupported(makeHass(), { entity_id: PROFILE }), true);
  assert.equal(reg.isSupported(makeHass(), { entity_id: RECIPE }), false);
  assert.equal(Grind.getStubConfig().type, "custom:difluid-grind-select");
  scenarios++;
}

// 3. Startup sequence: unavailable -> unknown (not set) -> a value; the
//    first + (or −) from "—" sets the range's minimum (10 for 10-100).
{
  const hass = makeHass({ grind: grindState("unavailable") });
  const el = mount(hass);
  assert.equal(shown(el), "—");
  assert.match(row(el), /data-action="grind-dec"[^>]* disabled/);
  assert.match(row(el), /data-action="grind-inc"[^>]* disabled/);
  assert.match(row(el), /class="number compact unavailable"/);
  tap(el, "grind-inc");
  assert.equal(hass.calls.length, 0);
  setState(el, hass, grindState("unknown", { min: 10 }));
  assert.equal(shown(el), "—");
  tap(el, "grind-inc");
  assert.equal(shown(el), "10");
  await sleep(40);
  assert.deepEqual(hass.calls, [["number", "set_value", { entity_id: GRIND, value: 10 }]]);
  setState(el, hass, grindState("10", { min: 10 }));
  assert.equal(shown(el), "10");
  // − from "—" does nothing (fix round 2).
  const h2 = makeHass({ grind: grindState("unknown", { min: 10 }) });
  const el2 = mount(h2);
  tap(el2, "grind-dec");
  assert.equal(shown(el2), "—");
  await sleep(40);
  assert.equal(h2.calls.length, 0);
  assert.equal(el._ctrl.pending, null);
  scenarios++;
}

// 4. Fast taps: shown at once, sent once with the last value; a state of
//    an earlier value arriving meanwhile does not make it jump back.
{
  const hass = makeHass({ grind: grindState("14") });
  const el = mount(hass);
  assert.equal(shown(el), "14");
  for (let i = 0; i < 5; i++) tap(el, "grind-inc");
  assert.equal(shown(el), "19");
  assert.equal(hass.calls.length, 0);
  setState(el, hass, grindState("14", { in_range: true, other: 1 })); // unrelated update
  assert.equal(shown(el), "19");
  await sleep(40);
  assert.deepEqual(hass.calls, [["number", "set_value", { entity_id: GRIND, value: 19 }]]);
  setState(el, hass, grindState("14", { other: 2 })); // still the old value
  assert.equal(shown(el), "19");
  setState(el, hass, grindState("19"));
  assert.equal(shown(el), "19");
  assert.equal(el._ctrl.pending, null);
  // Two bursts with a pause: two calls.
  tap(el, "grind-dec");
  await sleep(40);
  tap(el, "grind-dec");
  await sleep(40);
  assert.deepEqual(hass.calls.slice(1).map((c) => c[2].value), [18, 17]);
  // A failed call: back to the state, a toast.
  setState(el, hass, grindState("17"));
  hass.fail = "Nope";
  tap(el, "grind-inc");
  assert.equal(shown(el), "18");
  await sleep(40);
  await flush();
  assert.equal(shown(el), "17");
  assert.equal(el.events.at(-1).type, "hass-notification");
  assert.equal(el.events.at(-1).detail.message, "Nope");
  hass.fail = null;
  // Moved away before the pause ends: sent at once, not lost.
  tap(el, "grind-inc");
  const n = hass.calls.length;
  el.disconnectedCallback();
  assert.equal(hass.calls.length, n + 1);
  assert.equal(hass.calls.at(-1)[2].value, 18);
  scenarios++;
}

// 5. The edges: + stops at the maximum (button disabled, a tap sends
//    nothing); 1.0.0b8: − on the minimum clears the value (service
//    clear_value), the row shows "—", the state unknown confirms it.
{
  const hass = makeHass({ grind: grindState("100") });
  const el = mount(hass);
  assert.match(row(el), /data-action="grind-inc"[^>]* disabled/);
  assert.doesNotMatch(row(el), /data-action="grind-dec"[^>]* disabled/);
  tap(el, "grind-inc");
  await sleep(40);
  assert.equal(hass.calls.length, 0);
  setState(el, hass, grindState("0"));
  assert.doesNotMatch(row(el), /data-action="grind-dec"[^>]* disabled/);
  tap(el, "grind-dec");
  assert.equal(shown(el), "—");
  await sleep(40);
  assert.deepEqual(hass.calls, [["difluid_scale", "clear_value", { entity_id: GRIND }]]);
  setState(el, hass, grindState("unknown"));
  assert.equal(shown(el), "—");
  assert.equal(el._ctrl.sent.length, 0);
  // From "—" the first tap starts at the minimum again.
  tap(el, "grind-inc");
  assert.equal(shown(el), "0");
  scenarios++;
}

// 6. Outside the range (options narrowed after it was stored): shown as
//    it is, in the warning colour with the range as title; − goes to the
//    edge, + is disabled. Step 0.5: one decimal.
{
  const hass = makeHass({ grind: grindState("60", { max: 40, step: 0.5, in_range: false }) });
  const el = mount(hass);
  assert.equal(shown(el), "60.0");
  assert.match(row(el), /class="value out"[^>]*title="Outside the range 0.0–40.0"/);
  assert.match(row(el), /data-action="grind-inc"[^>]* disabled/);
  tap(el, "grind-dec");
  assert.equal(shown(el), "40.0");
  await sleep(40);
  assert.equal(hass.calls.at(-1)[2].value, 40);
  setState(el, hass, grindState("40.0", { max: 40, step: 0.5 }));
  assert.doesNotMatch(row(el), /value out/);
  tap(el, "grind-dec");
  assert.equal(shown(el), "39.5");
  scenarios++;
}

// 7. Marked like the other recipe values when the chosen recipe differs
//    in it (modified_fields "grind"); German.
{
  const el = mount(makeHass({ grind: grindState("15"), modified: ["grind"] }));
  assert.match(row(el), /<div class="row modified" data-role="grind-row" data-modified="true" title="[^"]+">/);
  assert.match(Grind.styles, /\.grind \.row\.modified \.row-label \{ color: var\(--warning-color\); \}/);
  assert.match(Grind.styles, /\.grind \.row\.modified \.number \{ outline: 1px solid var\(--warning-color\)/);
  const plain = mount(makeHass({ grind: grindState("15"), modified: ["ratio"] }));
  assert.doesNotMatch(row(plain), /modified/);
  const de = mount(makeHass({ grind: grindState("14.5", { step: 0.5 }), language: "de" }));
  assert.match(row(de), /<span class="row-label">Mahlgrad<\/span>/);
  assert.equal(shown(de), "14,5");
  assert.match(row(de), /aria-label="Mahlgrad verringern"/);
  scenarios++;
}

// 8. Theme tokens only: no colour literal in either feature's styles.
{
  assert.doesNotMatch(Feature.styles, /#[0-9a-fA-F]{3,8}\b|rgba?\(/);
  assert.doesNotMatch(Grind.styles, /#[0-9a-fA-F]{3,8}\b|rgba?\(/);
  scenarios++;
}

// 9. The "save as new recipe" dialog lists the grind setting (with the
//    step's decimals), only when it is set.
{
  const el = mount(makeHass());
  const kv = (html) => [...html.matchAll(/<span class="k">([^<]*)<\/span><span class="v">([^<]*)<\/span>/g)].map((m) => [m[1], m[2]]);
  const current = { bean_name: "Kenya", profile_name: "Standard", ratio: 2.5, params: {}, grind: 14 };
  assert.deepEqual(kv(el.recipe._valuesHtml(current, {}, {}, { min: 0, max: 100, step: 1 })).find((r) => r[0] === "Grind setting"), ["Grind setting", "14"]);
  assert.deepEqual(kv(el.recipe._valuesHtml({ ...current, grind: 14 }, {}, {}, { step: 0.5 })).find((r) => r[0] === "Grind setting"), ["Grind setting", "14.0"]);
  assert.equal(kv(el.recipe._valuesHtml({ ...current, grind: null }, {}, {}, null)).some((r) => r[0] === "Grind setting"), false);
  scenarios++;
}

// 10. Brew card: the brew's grind setting as plain text right after the
//     bean (no chip); without one nothing.
{
  const card = new Card();
  card._hass = { language: "en" };
  const brew = { bean: "Kenya Kiambu", grind: 14, throttle: { profile: "standard" }, metrics: { first_drop: 8.8 } };
  const html = card._detailHtml(brew);
  assert.match(html, /^Kenya Kiambu · Grind setting 14 · <span class="brew-profile"[^>]*>Standard<\/span> · first drop 8.8 s$/);
  assert.doesNotMatch(html, /chip/);
  assert.equal(card._detailHtml({ grind: 14.5 }), "Grind setting 14.5");
  assert.equal(card._detailHtml({ bean: "Kenya Kiambu", grind: null }), "Kenya Kiambu");
  assert.equal(card._detailHtml({ bean: "Kenya Kiambu" }), "Kenya Kiambu");
  card._hass = { language: "de" };
  assert.equal(card._detailHtml({ bean: "Kenya", grind: 2.5 }), "Kenya · Mahlgrad 2,5");
  scenarios++;
}

// 11. Fix round 1: an outside change of the value (an automation, a
//     recipe chosen elsewhere) before the pending tap is sent drops the
//     tap; the row follows the new state (repro case A). Taps that end on
//     the current value (+ then −) send nothing and leave nothing pending
//     (case B).
{
  const hass = makeHass({ grind: grindState("14") });
  const el = mount(hass);
  tap(el, "grind-inc");
  assert.equal(shown(el), "15");
  setState(el, hass, grindState("20")); // a recipe applied its 20
  assert.equal(shown(el), "20");
  await sleep(40);
  assert.equal(hass.calls.filter((c) => c[0] === "number").length, 0);
  assert.equal(el._ctrl.pending, null);
  // B: + then − within the pause.
  tap(el, "grind-inc");
  tap(el, "grind-dec");
  assert.equal(shown(el), "20");
  assert.equal(el._ctrl.pending, null);
  await sleep(40);
  assert.equal(hass.calls.filter((c) => c[0] === "number").length, 0);
  setState(el, hass, grindState("23"));
  assert.equal(shown(el), "23"); // not stuck on an old value
  scenarios++;
}

// 12. Fix round 1: before any other action of the feature the waiting
//     value is sent and awaited: "Save" stores it (set_value before
//     save_recipe), "Save as new recipe" lists it; touching the recipe
//     dropdown sends it at once.
{
  const hass = makeHass({ grind: grindState("14") });
  hass.states[RECIPE].attributes.modified = true;
  // HA answers a service call after the state is written.
  const plain = hass.callService.bind(hass);
  hass.callService = (domain, service, data) => {
    if (domain === "number") hass.states[GRIND] = grindState(String(data.value));
    return plain(domain, service, data);
  };
  const el = mount(hass);
  tap(el, "grind-inc");
  tap(el, "grind-inc");
  await el.recipe._action("save");
  const order = hass.calls.map((c) => `${c[0]}.${c[1]}`);
  assert.deepEqual(order.filter((c) => c !== "ws.difluid_scale/recipes"), ["number.set_value", "difluid_scale.save_recipe"]);
  assert.equal(hass.calls[0][2].value, 16);
  // Save as new: the dialog shows the tapped value.
  tap(el, "grind-inc");
  await el.recipe._action("save_new");
  assert.equal(hass.calls.filter((c) => c[0] === "number").at(-1)[2].value, 17);
  assert.match(el.recipe._dlg.innerHTML, /<span class="k">Grind setting<\/span><span class="v">17<\/span>/);
  el.recipe._closeDialog();
  // Touching the dropdown: sent at once.
  tap(el, "grind-inc");
  const n = hass.calls.length;
  el.recipe.shadowRoot.children[0].listeners.pointerdown[0]();
  assert.equal(hass.calls.length, n + 1);
  assert.equal(hass.calls.at(-1)[2].value, 18);
  scenarios++;
}

// 13. Fix round 1: the brew card shows the step stored with the brew
//     (grind_step), else the value's own decimals; the name suggestion
//     fits 60 characters: the bean is shortened with "…", the profile and
//     the number stay whole.
{
  const card = new Card();
  card._hass = { language: "de" };
  assert.equal(card._detailHtml({ grind: 14, grind_step: 0.5 }), "Mahlgrad 14,0");
  assert.equal(card._detailHtml({ grind: 14, grind_step: 1 }), "Mahlgrad 14");
  assert.equal(card._detailHtml({ grind: 14.25 }), "Mahlgrad 14,25");
  const long = { bean_name: "Finca El Paraíso Lychee Double Anaerobic Thermal Shock Castillo", profile_name: "Blooming" };
  const name = suggestRecipeName(long, []);
  assert.equal(Array.from(name).length, 60);
  assert.ok(name.endsWith("… Blooming"), name);
  const second = suggestRecipeName(long, [name]);
  assert.equal(Array.from(second).length, 60);
  assert.ok(second.endsWith("… Blooming (2)"), second);
  assert.notEqual(second, name);
  assert.equal(suggestRecipeName({ bean_name: "Kenya", profile_name: "Blooming" }, []), "Kenya Blooming");
  const hugeProfile = "P".repeat(60);
  const first = suggestRecipeName({ bean_name: "Kenya", profile_name: hugeProfile }, []);
  assert.equal(Array.from(first).length, 60);
  const onlyProfile = suggestRecipeName({ bean_name: "Kenya", profile_name: hugeProfile }, [first]);
  assert.ok(Array.from(onlyProfile).length <= 60 && onlyProfile.endsWith("… (2)"), onlyProfile);
  scenarios++;
}

// 14. Fix round 2: taps during the round trip of an earlier value. The
//     confirmation of our own value is no outside change: ++ across the
//     round trip ends at 16 (sent and shown, case E); + then − across it
//     sends 14 back; a value of ours arriving after a newer one was
//     confirmed is HA's real value (no resend).
{
  const hass = makeHass({ grind: grindState("14") });
  const el = mount(hass);
  const values = () => hass.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(el, "grind-inc");
  await sleep(40);
  assert.deepEqual(values(), [15]); // state still 14
  tap(el, "grind-inc");
  assert.equal(shown(el), "16");
  setState(el, hass, grindState("15")); // confirmation of 15
  assert.equal(shown(el), "16");
  await sleep(40);
  assert.deepEqual(values(), [15, 16]);
  setState(el, hass, grindState("16"));
  assert.equal(shown(el), "16");
  assert.equal(el._ctrl.sent.length, 0);
  // + then − across the round trip: 14 is sent back.
  const h2 = makeHass({ grind: grindState("14") });
  const e2 = mount(h2);
  const v2 = () => h2.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(e2, "grind-inc");
  await sleep(40);
  tap(e2, "grind-dec");
  assert.equal(shown(e2), "14");
  setState(e2, h2, grindState("15")); // confirmation of 15 arrives
  assert.equal(shown(e2), "14");
  await sleep(40);
  assert.deepEqual(v2(), [15, 14]);
  setState(e2, h2, grindState("14"));
  assert.equal(shown(e2), "14");
  // Back to the open value within the pause: nothing more sent.
  tap(e2, "grind-inc");
  await sleep(40); // 15 sent
  tap(e2, "grind-inc");
  tap(e2, "grind-dec"); // 15 again = the open value
  await sleep(40);
  assert.deepEqual(v2(), [15, 14, 15]);
  setState(e2, h2, grindState("15"));
  assert.equal(shown(e2), "15");
  // Out of order: 16 then 17 sent, HA reports 17 then (late) 16. 17 was
  // confirmed, so 16 is HA's real value now and counts as from elsewhere
  // (fix round 3): shown, nothing sent again.
  const h3 = makeHass({ grind: grindState("15") });
  const e3 = mount(h3);
  const v3 = () => h3.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(e3, "grind-inc");
  await sleep(40);
  tap(e3, "grind-inc");
  await sleep(40);
  assert.deepEqual(v3(), [16, 17]);
  setState(e3, h3, grindState("17"));
  assert.equal(shown(e3), "17");
  setState(e3, h3, grindState("16"));
  assert.equal(shown(e3), "16");
  await sleep(40);
  assert.deepEqual(v3(), [16, 17]);
  assert.equal(e3._ctrl.sent.length, 0);
  scenarios++;
}

// 15. Fix round 2: an outside value while a call is open wins (the tap
//     waiting is dropped too); a confirmation that never comes is given
//     up after GRIND_CONFIRM_MS (the row shows the state); a call that
//     never answers does not block another action for long.
{
  const hass = makeHass({ grind: grindState("14") });
  const el = mount(hass);
  const values = () => hass.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(el, "grind-inc");
  await sleep(40); // 15 open
  tap(el, "grind-inc"); // 16 waiting
  setState(el, hass, grindState("30")); // an automation
  assert.equal(shown(el), "30");
  await sleep(40);
  assert.deepEqual(values(), [15]);
  // A late confirmation of 15 after the outside value: outside again? No:
  // the series ended, 15 now counts as a change from elsewhere: shown.
  setState(el, hass, grindState("15"));
  assert.equal(shown(el), "15");
  // Missing confirmation.
  Grind.GRIND_CONFIRM_MS = 60;
  tap(el, "grind-inc");
  await sleep(40); // 16 sent, no state comes
  assert.equal(shown(el), "16");
  await sleep(120);
  assert.equal(shown(el), "15");
  assert.equal(el._ctrl.sent.length, 0);
  Grind.GRIND_CONFIRM_MS = 5000;
  // A call that never answers: the flush gives up after GRIND_FLUSH_MAX_MS.
  const h2 = makeHass({ grind: grindState("14") });
  h2.callService = (d, s, data) => {
    h2.calls.push([d, s, data]);
    return new Promise(() => {});
  };
  const e2 = mount(h2);
  Grind.GRIND_FLUSH_MAX_MS = 30;
  tap(e2, "grind-inc");
  const r = await Promise.race([e2.recipe._flushGrind().then(() => "done"), sleep(300).then(() => "hangs")]);
  assert.equal(r, "done");
  Grind.GRIND_FLUSH_MAX_MS = 3000;
  scenarios++;
}

// 16. Fix round 3: a confirmed value is ours no more. 14 → + (15 sent,
//     confirmed) → + (16 sent, confirmed) → someone sets 15 within 5 s
//     (a recipe, "discard changes", an automation): 15 stays, nothing is
//     sent again (case H). Choosing a recipe in the dropdown after two
//     sends ends the series: the recipe's value stands.
{
  const hass = makeHass({ grind: grindState("14") });
  const el = mount(hass);
  const values = () => hass.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(el, "grind-inc");
  await sleep(40);
  setState(el, hass, grindState("15"));
  tap(el, "grind-inc");
  await sleep(40);
  setState(el, hass, grindState("16"));
  assert.equal(shown(el), "16");
  setState(el, hass, grindState("15")); // from elsewhere
  assert.equal(shown(el), "15");
  await sleep(40);
  assert.deepEqual(values(), [15, 16]);
  // Recipe chosen in the dropdown after two sends (one still open): the
  // waiting tap is sent first, then the series ends.
  const h2 = makeHass({ grind: grindState("14") });
  const e2 = mount(h2);
  const v2 = () => h2.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(e2, "grind-inc");
  await sleep(40); // 15 sent
  tap(e2, "grind-inc"); // 16 waiting
  e2.recipe.shadowRoot.children[0].listeners.pointerdown[0]();
  assert.deepEqual(v2(), [15, 16]);
  assert.equal(e2._ctrl.own.length, 0);
  assert.equal(e2._ctrl.wanted, null);
  setState(e2, h2, grindState("15")); // late confirmation of 15
  setState(e2, h2, grindState("16")); // confirmation of 16
  setState(e2, h2, grindState("12")); // the recipe's value
  assert.equal(shown(e2), "12");
  await sleep(40);
  assert.deepEqual(v2(), [15, 16]);
  // A menu action ends the series too.
  tap(e2, "grind-inc");
  await e2.recipe._action("save_new");
  assert.equal(e2._ctrl.wanted, null);
  assert.equal(e2._ctrl.own.length, 0);
  scenarios++;
}

// 17. 1.0.0b6: a recipe without a grind setting clears it (state
//     unknown): the row shows "—", a waiting tap is dropped like after an
//     outside value, the first + sets the minimum and the row is marked
//     once the recipe select reports "grind" as modified.
{
  const hass = makeHass({ grind: grindState("15") });
  const el = mount(hass);
  const values = () => hass.calls.filter((c) => c[0] === "number").map((c) => c[2].value);
  tap(el, "grind-inc"); // 16 waiting
  setState(el, hass, grindState("unknown")); // the recipe cleared it
  assert.equal(shown(el), "—");
  await sleep(40);
  assert.deepEqual(values(), []);
  tap(el, "grind-inc");
  assert.equal(shown(el), "0");
  await sleep(40);
  assert.deepEqual(values(), [0]);
  // Sent and not confirmed yet, then the recipe clears it: dropped, "—".
  setState(el, hass, grindState("0")); // 0 confirmed
  tap(el, "grind-inc");
  await sleep(40);
  assert.deepEqual(values(), [0, 1]);
  assert.equal(shown(el), "1");
  setState(el, hass, grindState("unknown"));
  assert.equal(shown(el), "—");
  assert.equal(el._ctrl.sent.length, 0);
  await sleep(40);
  assert.deepEqual(values(), [0, 1]);
  hass.states[RECIPE].attributes = { ...hass.states[RECIPE].attributes, modified: true, modified_fields: ["grind"] };
  setState(el, hass, grindState("0"));
  assert.match(row(el), /<div class="row modified" data-role="grind-row"/);
  scenarios++;
}

console.log(`card grind: ${scenarios} scenarios OK`);
