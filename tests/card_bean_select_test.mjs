// Node-only test of the bean select tile feature (0.8.0b1): the bean select
// of the same scale found by device and translation key (two scales, an
// explicit entity, none found), Home Assistant's select-options feature
// hosted for it (context = the bean, coffee icon, follows hass), the
// selection calling select.select_option on the bean, unavailable, waiting
// for the native element. Run: node tests/card_bean_select_test.mjs
// (also run by test_card.py)
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import path from "node:path";

class FakeHTMLElement {
  constructor() {
    this.style = {};
  }
  attachShadow() {
    const children = [];
    this.shadowRoot = { children, appendChild: (c) => children.push(c) };
    return this.shadowRoot;
  }
}
const registry = new Map();
const waiting = new Map();
globalThis.HTMLElement = FakeHTMLElement;
globalThis.customElements = {
  get: (n) => registry.get(n),
  define: (n, c) => {
    registry.set(n, c);
    for (const resolve of waiting.get(n) || []) resolve(c);
    waiting.delete(n);
  },
  whenDefined: (n) => registry.has(n)
    ? Promise.resolve(registry.get(n))
    : new Promise((resolve) => waiting.set(n, [...(waiting.get(n) || []), resolve])),
};
globalThis.document = { createElement: (n) => new (registry.get(n))() };
globalThis.window = globalThis;
globalThis.navigator ??= { language: "en" };
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {};
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {};
console.info = () => {};

const here = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.join(here, "../custom_components/difluid_scale/www/difluid-brew-card.js");
await import(CARD);
const Card = customElements.get("difluid-brew-card");
const Feature = customElements.get("difluid-bean-select");
const Preview = customElements.get("difluid-profile-preview");
const { findBeanSelect, beanNoneOnly, setFeatureHidden } = Card.math;
let scenarios = 0;

const flush = () => new Promise((r) => setTimeout(r, 0));

// Stand-in for Home Assistant's hui-select-options-card-feature (until
// 2026.10 it reads hass.states[context.entity_id] and calls
// hass.callService; from 2026.11 the same through Lit contexts): renders
// a dropdown of the entity's options, disabled while unavailable.
class FakeSelectOptions {
  constructor() {
    this.config = null;
    this.hass = null;
    this.context = null;
    this._dropdownIconPath = undefined;
    this.style = {};
    FakeSelectOptions.made++;
  }
  setConfig(config) {
    this.config = config;
  }
  view() {
    const st = this.hass && this.context && this.hass.states[this.context.entity_id];
    if (!st) return null;
    return {
      value: st.state, options: st.attributes.options || [],
      disabled: st.state === "unavailable", icon: this._dropdownIconPath,
    };
  }
  select(option) {
    const st = this.hass.states[this.context.entity_id];
    if (option === st.state || !st.attributes.options.includes(option)) return;
    this.hass.callService("select", "select_option", { entity_id: this.context.entity_id, option });
  }
}
FakeSelectOptions.made = 0;

// Two scales (two devices); entity ids as the user named them.
const PROFILE_A = "select.kitchen_scale_pump_profile";
const BEAN_A = "select.kitchen_scale_bean";
const PROFILE_B = "select.office_scale_pump_profile";
const BEAN_B = "select.office_bean";
const BEANS_A = ["Ethiopia", "Brazil"];
const BEANS_B = ["Kenya"];

function makeHass({ beanA = "Ethiopia", beanAState, withBeanA = true, entities } = {}) {
  const calls = [];
  const hass = {
    language: "en",
    entities: entities || {
      [PROFILE_A]: { entity_id: PROFILE_A, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devA" },
      [PROFILE_B]: { entity_id: PROFILE_B, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devB" },
      [BEAN_B]: { entity_id: BEAN_B, platform: "difluid_scale", translation_key: "bean", device_id: "devB" },
      "select.kitchen_scale_weight_unit": { platform: "difluid_scale", translation_key: "weight_unit", device_id: "devA" },
      "select.other_bean": { platform: "other", translation_key: "bean", device_id: "devA" },
      "sensor.kitchen_scale_bean": { platform: "difluid_scale", translation_key: "bean", device_id: "devA" },
      ...(withBeanA ? { [BEAN_A]: { entity_id: BEAN_A, platform: "difluid_scale", translation_key: "bean", device_id: "devA" } } : {}),
    },
    states: {
      [PROFILE_A]: { entity_id: PROFILE_A, state: "standard", attributes: { options: ["standard", "blooming"], first_drop_deadline: null } },
      [PROFILE_B]: { entity_id: PROFILE_B, state: "standard", attributes: { options: ["standard"], first_drop_deadline: null } },
      [BEAN_B]: { entity_id: BEAN_B, state: "Kenya", attributes: { options: BEANS_B } },
      "select.kitchen_scale_weight_unit": { state: "gram", attributes: { options: ["gram"] } },
      "select.other_bean": { state: "x", attributes: { options: ["x"] } },
      "sensor.kitchen_scale_bean": { state: "x", attributes: {} },
    },
    callService: (domain, service, data) => calls.push([domain, service, data]),
    calls,
  };
  if (withBeanA) {
    hass.states[BEAN_A] = {
      entity_id: BEAN_A, state: beanAState ?? beanA,
      attributes: beanAState === "unavailable" ? {} : { options: BEANS_A },
    };
  }
  return hass;
}

function mount(hass, context = { entity_id: PROFILE_A }, config = Feature.getStubConfig()) {
  const el = new Feature();
  el.setConfig(config);
  el.hass = hass;
  el.context = context;
  return el;
}
const inner = (el) => el.shadowRoot.children[0];

// 1. Registration: a tile feature for this integration's profile select
//    only, translated name, no editor.
{
  const reg = window.customCardFeatures.find((f) => f.type === "difluid-bean-select");
  assert.ok(reg, "registered");
  assert.equal(reg.name, "DiFluid bean");
  assert.equal(reg.configurable, false);
  assert.equal(Feature.getStubConfig().type, "custom:difluid-bean-select");
  const hass = makeHass();
  assert.equal(reg.isSupported(hass, { entity_id: PROFILE_A }), true);
  assert.equal(reg.isSupported(hass, { entity_id: BEAN_A }), false);
  assert.equal(reg.isSupported(hass, { entity_id: "select.kitchen_scale_weight_unit" }), false);
  assert.equal(reg.isSupported(hass, {}), false);
  scenarios++;
}

// 2. The bean of the same device, by platform and translation key - not
//    another scale's, another integration's or another domain's.
{
  const hass = makeHass();
  assert.equal(findBeanSelect(hass, { entity_id: PROFILE_A }, {}), BEAN_A);
  assert.equal(findBeanSelect(hass, { entity_id: PROFILE_B }, {}), BEAN_B);
  // The scale without a bean entity: none (not the other scale's).
  const noBean = makeHass({ withBeanA: false });
  assert.equal(findBeanSelect(noBean, { entity_id: PROFILE_A }, {}), null);
  // No device on the context entity, unknown entity, no hass.
  const noDevice = makeHass();
  noDevice.entities[PROFILE_A] = { ...noDevice.entities[PROFILE_A], device_id: null };
  assert.equal(findBeanSelect(noDevice, { entity_id: PROFILE_A }, {}), null);
  assert.equal(findBeanSelect(hass, { entity_id: "select.unknown" }, {}), null);
  assert.equal(findBeanSelect(null, { entity_id: PROFILE_A }, {}), null);
  // In the registry but without a state (not yet loaded): none.
  const noState = makeHass();
  delete noState.states[BEAN_A];
  assert.equal(findBeanSelect(noState, { entity_id: PROFILE_A }, {}), null);
  scenarios++;
}

// 3. An explicit entity in the config wins (also another scale's); one
//    without a state shows nothing.
{
  const hass = makeHass();
  assert.equal(findBeanSelect(hass, { entity_id: PROFILE_A }, { entity: BEAN_B }), BEAN_B);
  assert.equal(findBeanSelect(hass, { entity_id: PROFILE_A }, { entity: "select.gone" }), null);
  // Only a select or input_select: another domain shows nothing.
  assert.equal(findBeanSelect(hass, { entity_id: PROFILE_A }, { entity: "sensor.kitchen_scale_bean" }), null);
  const withInput = { ...hass, states: { ...hass.states, "input_select.beans": { state: "a", attributes: { options: ["a"] } } } };
  assert.equal(findBeanSelect(withInput, { entity_id: PROFILE_A }, { entity: "input_select.beans" }), "input_select.beans");
  scenarios++;
}

// 4. Before HA's select-options element is defined: nothing shown (no
//    height), then it is hosted as soon as it is.
{
  const hass = makeHass();
  const el = mount(hass);
  assert.equal(el.style.display, "none");
  assert.equal(el.shadowRoot.children.length, 0);
  // Still missing after the wait: one warning, also with a second element.
  const warns = [];
  const warn = console.warn;
  console.warn = (...a) => warns.push(a.join(" "));
  const el2 = new Feature();
  Feature.WAIT_WARN_MS = 1;
  el2.setConfig(Feature.getStubConfig());
  el2.hass = hass;
  el2.context = { entity_id: PROFILE_A };
  await new Promise((r) => setTimeout(r, 20));
  console.warn = warn;
  assert.equal(warns.length, 1);
  assert.match(warns[0], /hui-select-options-card-feature/);
  customElements.define("hui-select-options-card-feature", FakeSelectOptions);
  await flush();
  assert.equal(inner(el2) instanceof FakeSelectOptions, true);
  assert.equal(el.style.display, "block");
  assert.equal(el.shadowRoot.children.length, 1);
  assert.ok(inner(el) instanceof FakeSelectOptions);
  scenarios++;
}

// 5. Hosted for the bean: select-options config, context = the bean (not
//    the profile of its tile), the coffee icon, the bean's options with
//    the active one selected.
{
  const hass = makeHass();
  const el = mount(hass);
  const sel = inner(el);
  assert.deepEqual(sel.config, { type: "select-options" });
  assert.deepEqual(sel.context, { entity_id: BEAN_A });
  assert.equal(sel.hass, hass);
  assert.match(sel._dropdownIconPath, /^M2,21V19H20V21H2/, "mdi:coffee-outline");
  assert.deepEqual(sel.style, { display: "block", width: "100%" });
  assert.deepEqual(sel.view(), { value: "Ethiopia", options: BEANS_A, disabled: false, icon: sel._dropdownIconPath });
  scenarios++;
}

// 6. Choosing a bean calls select.select_option on the bean entity; the
//    current one again calls nothing. A new hass (the bean changed, the
//    integration loaded the bean's profile) reaches the element; one
//    element for the feature's lifetime.
{
  const hass = makeHass();
  const el = mount(hass);
  const sel = inner(el);
  const made = FakeSelectOptions.made;
  sel.select("Brazil");
  sel.select("Ethiopia");
  assert.deepEqual(hass.calls, [["select", "select_option", { entity_id: BEAN_A, option: "Brazil" }]]);
  const next = makeHass({ beanA: "Brazil" });
  next.states[PROFILE_A] = { ...next.states[PROFILE_A], state: "blooming" };
  el.hass = next;
  assert.equal(inner(el), sel);
  assert.equal(FakeSelectOptions.made, made);
  assert.equal(sel.hass, next);
  assert.equal(sel.view().value, "Brazil");
  assert.deepEqual(sel.context, { entity_id: BEAN_A });
  scenarios++;
}

// 7. Unavailable bean: shown, but disabled (the native element's handling).
{
  const el = mount(makeHass({ beanAState: "unavailable" }));
  assert.equal(el.style.display, "block");
  assert.equal(inner(el).view().disabled, true);
  scenarios++;
}

// 8. No bean found: nothing shown, no element, no error; the bean
//    appearing later (integration loaded) shows it.
{
  const el = mount(makeHass({ withBeanA: false }));
  assert.equal(el.style.display, "none");
  assert.equal(el.shadowRoot.children.length, 0);
  el.hass = makeHass();
  assert.equal(el.style.display, "block");
  assert.deepEqual(inner(el).context, { entity_id: BEAN_A });
  // ... and gone again: hidden.
  el.hass = makeHass({ withBeanA: false });
  assert.equal(el.style.display, "none");
  scenarios++;
}

// 9. Explicit entity in the feature config; the second scale's tile finds
//    its own bean; the context set before the config or via stateObj
//    (older Home Assistant) works as well.
{
  const hass = makeHass();
  const el = mount(hass, { entity_id: PROFILE_A }, { type: "custom:difluid-bean-select", entity: BEAN_B });
  assert.deepEqual(inner(el).context, { entity_id: BEAN_B });
  const b = mount(hass, { entity_id: PROFILE_B });
  assert.deepEqual(inner(b).context, { entity_id: BEAN_B });
  const old = new Feature();
  old.hass = hass;
  old.stateObj = hass.states[PROFILE_A];
  assert.equal(old.shadowRoot.children.length, 0, "nothing before the config");
  old.setConfig(Feature.getStubConfig());
  assert.deepEqual(inner(old).context, { entity_id: BEAN_A });
  scenarios++;
}

// 10. No bean profiles yet: the select offers only "none" - hidden; it
//     shows as soon as there is a real bean. Unavailable (no options) is
//     not "none only".
{
  const none = makeHass();
  none.states[BEAN_A] = { entity_id: BEAN_A, state: "none", attributes: { options: ["none"] } };
  assert.equal(beanNoneOnly(none.states[BEAN_A]), true);
  assert.equal(beanNoneOnly({ state: "unavailable", attributes: {} }), false);
  assert.equal(beanNoneOnly({ state: "x", attributes: { options: ["none", "x"] } }), false);
  const el = mount(none);
  assert.equal(el.style.display, "none");
  assert.equal(el.shadowRoot.children.length, 0);
  const one = makeHass();
  one.entities = none.entities; // same registry: only the state changed
  one.states[BEAN_A] = { entity_id: BEAN_A, state: "Ethiopia", attributes: { options: ["Ethiopia"] } };
  el.hass = one;
  assert.equal(el.style.display, "block");
  assert.deepEqual(inner(el).view().options, ["Ethiopia"]);
  scenarios++;
}

// 11. The bean entity changes on the same element (A, gone: hidden, then
//     another id on the same device): the same native element, its
//     context follows.
{
  const el = mount(makeHass());
  const sel = inner(el);
  assert.deepEqual(sel.context, { entity_id: BEAN_A });
  el.hass = makeHass({ withBeanA: false });
  assert.equal(el.style.display, "none");
  const renamed = makeHass({ withBeanA: false });
  const NEW = "select.kitchen_scale_bean_2";
  renamed.entities[NEW] = { entity_id: NEW, platform: "difluid_scale", translation_key: "bean", device_id: "devA" };
  renamed.states[NEW] = { entity_id: NEW, state: "Brazil", attributes: { options: BEANS_A } };
  el.hass = renamed;
  assert.equal(el.style.display, "block");
  assert.equal(inner(el), sel);
  assert.deepEqual(sel.context, { entity_id: NEW });
  assert.equal(sel.view().value, "Brazil");
  scenarios++;
}

// 12. Wrong domain as explicit entity: hidden, no element.
{
  const el = mount(makeHass(), { entity_id: PROFILE_A }, { type: "custom:difluid-bean-select", entity: "sensor.kitchen_scale_bean" });
  assert.equal(el.style.display, "none");
  assert.equal(el.shadowRoot.children.length, 0);
  scenarios++;
}

// 13. Registry lookup cached: a new hass with the same entity registry
//     (state changes) looks up nothing again, but its states still count
//     (the bean going "none only" hides it); a new registry, another tile
//     entity or another config look up again.
{
  const hass = makeHass();
  const el = mount(hass);
  const n = Feature.lookups;
  const st = { ...hass, states: { ...hass.states, [BEAN_A]: { ...hass.states[BEAN_A], state: "Brazil" } } };
  el.hass = st;
  assert.equal(Feature.lookups, n);
  assert.equal(inner(el).view().value, "Brazil");
  el.hass = { ...st, states: { ...st.states, [BEAN_A]: { entity_id: BEAN_A, state: "none", attributes: { options: ["none"] } } } };
  assert.equal(Feature.lookups, n);
  assert.equal(el.style.display, "none");
  el.hass = { ...hass, entities: { ...hass.entities } };
  assert.equal(Feature.lookups, n + 1);
  assert.equal(el.style.display, "block");
  el.context = { entity_id: PROFILE_B };
  assert.equal(Feature.lookups, n + 2);
  assert.deepEqual(inner(el).context, { entity_id: BEAN_B });
  el.setConfig({ type: "custom:difluid-bean-select", entity: BEAN_A });
  assert.equal(Feature.lookups, n + 3);
  assert.deepEqual(inner(el).context, { entity_id: BEAN_A });
  scenarios++;
}

// 14. Hidden leaves no row: the hui-card-feature wrapper is hidden too and
//     gets its display back on showing again or leaving; without a wrapper
//     (or another parent) only the element itself. The profile preview
//     does the same.
{
  const wrap = { localName: "hui-card-feature", style: { display: "flex" } };
  const el = new Feature();
  el.getRootNode = () => ({ host: wrap });
  el.setConfig(Feature.getStubConfig());
  el.hass = makeHass({ withBeanA: false });
  el.context = { entity_id: PROFILE_A };
  assert.equal(el.style.display, "none");
  assert.equal(wrap.style.display, "none");
  el.hass = makeHass();
  assert.equal(el.style.display, "block");
  assert.equal(wrap.style.display, "flex", "restored");
  el.hass = makeHass({ withBeanA: false });
  assert.equal(wrap.style.display, "none");
  el.disconnectedCallback();
  assert.equal(wrap.style.display, "flex", "restored on leaving");
  el.connectedCallback();
  assert.equal(wrap.style.display, "none", "hidden again when back");
  // Hidden before it was attached: the wrapper follows on connect.
  const late = new Feature();
  const wrap2 = { localName: "hui-card-feature", style: { display: "" } };
  late.setConfig(Feature.getStubConfig());
  late.hass = makeHass({ withBeanA: false });
  late.context = { entity_id: PROFILE_A };
  late.getRootNode = () => ({ host: wrap2 });
  late.connectedCallback();
  assert.equal(wrap2.style.display, "none");
  // Another parent: untouched.
  const other = { localName: "div", style: { display: "block" } };
  const x = { style: {}, getRootNode: () => ({ host: other }) };
  setFeatureHidden(x, true);
  assert.equal(x.style.display, "none");
  assert.equal(other.style.display, "block");
  setFeatureHidden({ style: {} }, true); // no getRootNode: no error
  // Profile preview without anything to show.
  const wrap3 = { localName: "hui-card-feature", style: { display: "" } };
  const pv = new Preview();
  pv.getRootNode = () => ({ host: wrap3 });
  pv.setConfig(Preview.getStubConfig());
  pv.hass = { language: "en", entities: {}, states: {}, callWS: async () => ({}) };
  pv.context = { entity_id: "select.none" };
  pv._render();
  assert.equal(pv.style.display, "none");
  assert.equal(wrap3.style.display, "none");
  scenarios++;
}

console.log(`card bean select: ${scenarios} scenarios OK`);
