// Node-only test of the recipe select tile feature (0.9.0, decision 0055,
// variant A): registration, the recipe select of the same scale (two
// scales, none), Home Assistant's select-options feature hosted for it, the
// startup sequence (unknown -> a recipe -> modified -> unavailable), the
// "modified" badge, the ⋮ menu (save, save as new recipe…, discard, rename…,
// delete… - only delete asks), the "save as new recipe" dialog with the
// values taken over, errors kept in the dialog, the marked controls in the
// profile preview and the bean select, the brew card's recipe chip, German.
// Run: node tests/card_recipe_select_test.mjs (also run by test_card.py)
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

const here = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.join(here, "../custom_components/difluid_scale/www/difluid-brew-card.js");
await import(CARD);
const Card = customElements.get("difluid-brew-card");
const Feature = customElements.get("difluid-recipe-select");
const Preview = customElements.get("difluid-profile-preview");
const BeanSelect = customElements.get("difluid-bean-select");
const { findRecipeSelect, recipeModified, recipeMenu, suggestRecipeName } = Card.math;
let scenarios = 0;
const flush = () => new Promise((r) => setTimeout(r, 0));

const PROFILE_A = "select.kitchen_scale_pump_profile";
const RECIPE_A = "select.kitchen_scale_recipe";
const BEAN_A = "select.kitchen_scale_bean";
const RATIO_A = "number.kitchen_scale_target_ratio";
const TIME_A = "number.kitchen_scale_target_shot_time";
const PROFILE_B = "select.office_scale_pump_profile";
const RECIPE_B = "select.office_recipe";
const ENTRY_A = "entryA";

function recipeState(state, attrs = {}) {
  return {
    entity_id: RECIPE_A,
    state,
    attributes: state === "unavailable" || state === "unknown"
      ? {}
      : { options: ["none", "Morgen-Espresso", "Allongé"], modified: false, modified_fields: [], recipe_id: state === "none" ? null : "R1", ...attrs },
  };
}

// The websocket list as ``difluid_scale/recipes`` sends it (test_recipes.py).
const LIST = {
  entry_id: ENTRY_A,
  recipes: [{ id: "R1", name: "Morgen-Espresso" }, { id: "R2", name: "Allongé" }],
  active: "R1",
  modified_fields: ["ratio"],
  current: {
    bean: "01KBEAN1", bean_name: "Pacandé Caicedonia", profile: "target_time",
    profile_label: "target_time", profile_name: "Target time", ratio: 2.6,
    params: { target_shot_time: 30 },
  },
  // 1.0.0b2: the pump minimum is no recipe parameter any more.
  param_entities: { target_shot_time: TIME_A, standard_pump_power: null, allonge_flow: null },
};

function makeHass({ recipe = recipeState("Morgen-Espresso"), withRecipeA = true, language = "en" } = {}) {
  const calls = [];
  const ws = [];
  const hass = {
    language,
    entities: {
      [PROFILE_A]: { entity_id: PROFILE_A, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devA" },
      [BEAN_A]: { entity_id: BEAN_A, platform: "difluid_scale", translation_key: "bean", device_id: "devA" },
      [PROFILE_B]: { entity_id: PROFILE_B, platform: "difluid_scale", translation_key: "pump_profile", device_id: "devB" },
      [RECIPE_B]: { entity_id: RECIPE_B, platform: "difluid_scale", translation_key: "recipe", device_id: "devB" },
      "select.other_recipe": { platform: "other", translation_key: "recipe", device_id: "devA" },
      ...(withRecipeA ? { [RECIPE_A]: { entity_id: RECIPE_A, platform: "difluid_scale", translation_key: "recipe", device_id: "devA" } } : {}),
    },
    states: {
      [PROFILE_A]: { entity_id: PROFILE_A, state: "target_time", attributes: { options: ["standard", "target_time"], first_drop_deadline: null } },
      [BEAN_A]: { entity_id: BEAN_A, state: "Pacandé Caicedonia", attributes: { options: ["Pacandé Caicedonia", "Kenya"] } },
      [PROFILE_B]: { entity_id: PROFILE_B, state: "standard", attributes: { options: ["standard"] } },
      [RECIPE_B]: { entity_id: RECIPE_B, state: "none", attributes: { options: ["none"] } },
      "select.other_recipe": { state: "x", attributes: {} },
      [TIME_A]: { entity_id: TIME_A, state: "30.0", attributes: { unit_of_measurement: "s", min: 10, max: 90, step: 1 } },
      [RATIO_A]: { entity_id: RATIO_A, state: "2.6", attributes: { min: 0, max: 5, step: 0.1 } },
    },
    calls,
    ws,
    fail: null,
    callService(domain, service, data) {
      calls.push([domain, service, data]);
      if (hass.fail) return Promise.reject(new Error(hass.fail));
      return Promise.resolve();
    },
    callWS: async (msg) => {
      ws.push(msg);
      return LIST;
    },
  };
  if (withRecipeA) hass.states[RECIPE_A] = recipe;
  return hass;
}

function mount(hass, context = { entity_id: PROFILE_A }) {
  const el = new Feature();
  el.setConfig(Feature.getStubConfig());
  el.hass = hass;
  el.context = context;
  return el;
}
const native = (el) => el.shadowRoot.children[0];
const bar = (el) => el._bar.innerHTML;
const dialog = (el) => el._dlg.innerHTML;

// 1. Registration: for this integration's profile select only, translated
//    name, no editor.
{
  const reg = window.customCardFeatures.find((f) => f.type === "difluid-recipe-select");
  assert.ok(reg, "registered");
  assert.equal(reg.name, "DiFluid recipe");
  assert.equal(reg.configurable, false);
  const hass = makeHass();
  assert.equal(reg.isSupported(hass, { entity_id: PROFILE_A }), true);
  assert.equal(reg.isSupported(hass, { entity_id: BEAN_A }), false);
  assert.equal(reg.isSupported(hass, { entity_id: RECIPE_A }), false);
  assert.equal(Feature.getStubConfig().type, "custom:difluid-recipe-select");
  scenarios++;
}

// 2. The recipe select of the same scale (device), never another scale's
//    or another integration's; none: hidden, no row of its own.
{
  const hass = makeHass();
  assert.equal(findRecipeSelect(hass, { entity_id: PROFILE_A }), RECIPE_A);
  assert.equal(findRecipeSelect(hass, { entity_id: PROFILE_B }), RECIPE_B);
  const el = mount(hass);
  assert.equal(el.style.display, "flex");
  assert.equal(native(el).context.entity_id, RECIPE_A);
  assert.equal(native(el).hass, hass);
  assert.deepEqual(native(el).config, { type: "select-options" });
  assert.ok(native(el)._dropdownIconPath, "recipe icon");
  const elB = mount(hass, { entity_id: PROFILE_B });
  assert.equal(native(elB).context.entity_id, RECIPE_B);
  const none = mount(makeHass({ withRecipeA: false }));
  assert.equal(none.style.display, "none");
  assert.equal(none.shadowRoot.children.length, 0);
  scenarios++;
}

// 3. Startup sequence: unknown (HA starting) -> the recipe -> modified ->
//    unavailable. Badge only when modified; ⋮ disabled while there is no
//    state to act on.
{
  const hass = makeHass({ recipe: recipeState("unknown") });
  const el = mount(hass);
  assert.doesNotMatch(bar(el), /data-role="modified"/);
  assert.match(bar(el), /class="more"[^>]* disabled/);
  hass.states[RECIPE_A] = recipeState("Morgen-Espresso");
  el.hass = { ...hass };
  assert.doesNotMatch(bar(el), /data-role="modified"/);
  assert.doesNotMatch(bar(el), /class="more"[^>]* disabled/);
  hass.states[RECIPE_A] = recipeState("Morgen-Espresso", { modified: true, modified_fields: ["ratio"] });
  el.hass = { ...hass };
  assert.match(bar(el), /<span class="badge" data-role="modified"[^>]*>modified<\/span>/);
  hass.states[RECIPE_A] = recipeState("unavailable");
  el.hass = { ...hass };
  assert.doesNotMatch(bar(el), /data-role="modified"/);
  assert.match(bar(el), /class="more"[^>]* disabled/);
  // The same state again: no new markup.
  const before = el._bar.innerHTML;
  el._bar.innerHTML = "sentinel";
  el.hass = { ...hass };
  assert.equal(el._bar.innerHTML, "sentinel");
  el._bar.innerHTML = before;
  scenarios++;
}

// 4. Menu entries per state: without a recipe only "save as new"; discard
//    only when modified; delete is the danger entry.
{
  assert.deepEqual(recipeMenu(recipeState("none")).items, {
    save: false, save_new: true, discard: false, rename: false, delete: false,
  });
  assert.deepEqual(recipeMenu(recipeState("Morgen-Espresso")).items, {
    save: true, save_new: true, discard: false, rename: true, delete: true,
  });
  const mod = recipeMenu(recipeState("Morgen-Espresso", { modified: true }));
  assert.equal(mod.items.discard, true);
  assert.equal(mod.id, "R1");
  assert.equal(recipeMenu(recipeState("unavailable")).items.save_new, false);
  assert.equal(recipeMenu(null).available, false);
  const el = mount(makeHass({ recipe: recipeState("none") }));
  el._menuOpen = true;
  el._barHtml = null;
  el._renderBar();
  const html = bar(el);
  // Without the Popover API (Node here, Safari < 17): a modal dialog.
  assert.match(html, /<dialog class="menu menu-dialog"><div class="menu-items" role="menu"/);
  assert.doesNotMatch(html, /popover=/);
  assert.match(html, /data-action="save" disabled/);
  assert.doesNotMatch(html, /data-action="save_new" disabled/);
  assert.match(html, /class="item danger"[^>]*data-action="delete" disabled/);
  for (const label of ["Save", "Save as new recipe…", "Discard changes", "Rename…", "Delete…"]) {
    assert.ok(html.includes(`</svg>${label}</button>`), label);
  }
  scenarios++;
}

// 5. Save and discard act at once (no confirmation): save_recipe with the
//    scale's config entry (from the websocket list), discard = choosing
//    the chosen recipe again. Disabled entries call nothing.
{
  const hass = makeHass({ recipe: recipeState("Morgen-Espresso", { modified: true, modified_fields: ["ratio"] }) });
  const el = mount(hass);
  await el._action("save");
  assert.deepEqual(hass.ws[0], { type: "difluid_scale/recipes", entity_id: RECIPE_A, language: "en" });
  assert.deepEqual(hass.calls.at(-1), ["difluid_scale", "save_recipe", { config_entry_id: ENTRY_A }]);
  assert.equal(el._dialog, null);
  await el._action("discard");
  assert.deepEqual(hass.calls.at(-1), ["select", "select_option", { entity_id: RECIPE_A, option: "Morgen-Espresso" }]);
  // A failed save: a toast, no dialog.
  hass.fail = "Boom";
  await el._action("save");
  assert.equal(el.events.at(-1).type, "hass-notification");
  assert.equal(el.events.at(-1).detail.message, "Boom");
  hass.fail = null;
  const n = hass.calls.length;
  const plain = mount(makeHass({ recipe: recipeState("none") }));
  await plain._action("save");
  await plain._action("discard");
  await plain._action("delete");
  assert.equal(plain._dialog, null);
  assert.equal(hass.calls.length, n);
  scenarios++;
}

// 6. "Save as new recipe": a dialog with the name (suggested) and the
//    values taken over - bean, profile, ratio, the profile's parameters
//    with their units; saving calls save_recipe with the name; an error
//    keeps the dialog open with the reason.
{
  const hass = makeHass({ recipe: recipeState("Morgen-Espresso", { modified: true }) });
  const el = mount(hass);
  await el._action("save_new");
  assert.equal(el._dialog.kind, "save_new");
  const html = dialog(el);
  assert.match(html, /<dialog class="dialog"/);
  assert.match(html, /<h2[^>]*>Save as new recipe<\/h2>/);
  // 1.0.0b5: "<bean> <profile>" (was: the chosen recipe's name + ratio).
  assert.match(html, /value="Pacandé Caicedonia Target time"/);
  const kv = [...html.matchAll(/<span class="k">([^<]*)<\/span><span class="v">([^<]*)<\/span>/g)].map((m) => [m[1], m[2]]);
  assert.deepEqual(kv, [
    ["Bean", "Pacandé Caicedonia"],
    ["Pump profile", "Target time"],
    ["Brew Ratio", "1 : 2.6"],
    ["Target time", "30 s"],
  ]);
  assert.doesNotMatch(html, /Floor|Pump minimum/);
  assert.match(html, /The card(&#39;|')s current settings are taken over/);
  assert.match(html, /The target time is also set as the Target shot time setting/);
  hass.fail = "A recipe “Morgen-Espresso 2.6” already exists.";
  await el._submit("Morgen-Espresso 2.6");
  assert.deepEqual(hass.calls.at(-1), ["difluid_scale", "save_recipe", { name: "Morgen-Espresso 2.6", config_entry_id: ENTRY_A }]);
  assert.equal(el._dialog.kind, "save_new");
  assert.match(dialog(el), /<p class="error" role="alert">A recipe “Morgen-Espresso 2.6” already exists.<\/p>/);
  assert.match(dialog(el), /value="Morgen-Espresso 2.6"/); // what was typed stays
  hass.fail = null;
  await el._submit("  Abend  ");
  assert.deepEqual(hass.calls.at(-1), ["difluid_scale", "save_recipe", { name: "Abend", config_entry_id: ENTRY_A }]);
  assert.equal(el._dialog, null);
  assert.equal(dialog(el), "");
  // Name suggestions (1.0.0b5): bean and profile as shown, numbered
  // " (2)" while taken (case-insensitive); without a bean only the
  // profile; an own profile by its label.
  assert.equal(suggestRecipeName(LIST.current, []), "Pacandé Caicedonia Target time");
  assert.equal(suggestRecipeName(LIST.current, ["pacandé caicedonia target time"]), "Pacandé Caicedonia Target time (2)");
  assert.equal(suggestRecipeName(LIST.current, ["Pacandé Caicedonia Target time", "Pacandé Caicedonia Target time (2)"]), "Pacandé Caicedonia Target time (3)");
  assert.equal(suggestRecipeName({ ...LIST.current, bean_name: null, ratio: 0 }, []), "Target time");
  assert.equal(suggestRecipeName({ ...LIST.current, profile_name: "Zielzeit" }, []), "Pacandé Caicedonia Zielzeit");
  assert.equal(suggestRecipeName({ bean_name: null, profile_name: null }, []), "");
  // 1.0.0b3: a profile that ends the shot by itself has no ratio (null):
  // no Brew Ratio row; its exit is listed as a parameter; the suggested
  // name has no ratio.
  const stopCurrent = {
    ...LIST.current, profile: "u1", profile_name: "Blooming Ratio", ratio: null,
    params: { p_flow_exit1: 2.7 },
  };
  const info = { p_flow_exit1: { phase: "Flow", field: "target", type: "ratio" } };
  const vals = [...el._valuesHtml(stopCurrent, {}, info).matchAll(/<span class="k">([^<]*)<\/span><span class="v">([^<]*)<\/span>/g)].map((m) => m[1]);
  assert.equal(vals.length, 3, vals.join(" | "));
  assert.ok(!vals.includes("Brew Ratio"), vals.join(" | "));
  assert.equal(suggestRecipeName(stopCurrent, []), "Pacandé Caicedonia Blooming Ratio");
  scenarios++;
}

// 7. Rename: the name prefilled, rename_recipe by id. Delete: the only
//    entry that asks; cancel calls nothing.
{
  const hass = makeHass();
  const el = mount(hass);
  await el._action("rename");
  assert.match(dialog(el), /Rename recipe/);
  assert.match(dialog(el), /value="Morgen-Espresso"/);
  await el._submit("Weekend");
  assert.deepEqual(hass.calls.at(-1), ["difluid_scale", "rename_recipe", { recipe: "R1", name: "Weekend", config_entry_id: ENTRY_A }]);
  const n = hass.calls.length;
  await el._action("delete");
  assert.equal(el._dialog.kind, "delete");
  assert.match(dialog(el), /Delete the recipe “Morgen-Espresso”\?/);
  assert.match(dialog(el), /class="filled-btn danger" data-action="ok"/);
  el._closeDialog();
  assert.equal(hass.calls.length, n);
  await el._action("delete");
  await el._submit(undefined);
  assert.deepEqual(hass.calls.at(-1), ["difluid_scale", "delete_recipe", { recipe: "R1", config_entry_id: ENTRY_A }]);
  scenarios++;
}

// 8. Marked controls: the profile preview's rows (ratio, target time) and
//    the bean select, from the recipe select's modified_fields; nothing
//    without a recipe select.
{
  const hass = makeHass({ recipe: recipeState("Morgen-Espresso", { modified: true, modified_fields: ["bean", "ratio"] }) });
  assert.deepEqual([...recipeModified(hass, { entity_id: PROFILE_A })], ["bean", "ratio"]);
  assert.deepEqual([...recipeModified(hass, { entity_id: PROFILE_B })], []);
  const p = new Preview();
  p.setConfig({ type: "custom:difluid-profile-preview" });
  p._hass = hass;
  p._context = { entity_id: PROFILE_A };
  p._def = {
    profile: { label: "target_time", throttle: "target_time", phases: [{ duration: 120, power: 100, targets: [] }] },
    pump_min: 0, target_time_entity: TIME_A, ratio_entity: RATIO_A,
  };
  p._render();
  let html = p.shadowRoot.innerHTML;
  assert.match(html, /class="row modified" data-role="ratio-row"/);
  assert.match(html, /class="row" data-role="main-row"/);
  hass.states[RECIPE_A] = recipeState("Morgen-Espresso", { modified: true, modified_fields: ["target_shot_time"] });
  p._render();
  html = p.shadowRoot.innerHTML;
  assert.match(html, /class="row modified" data-role="main-row"/);
  assert.match(html, /class="row" data-role="ratio-row"/);
  assert.match(html, /\.row\.modified \.number \{ outline: 1px solid var\(--warning-color\)/);
  // The bean select: outlined while the bean differs.
  hass.states[RECIPE_A] = recipeState("Morgen-Espresso", { modified: true, modified_fields: ["bean"] });
  const b = new BeanSelect();
  b.setConfig(BeanSelect.getStubConfig());
  b.hass = hass;
  b.context = { entity_id: PROFILE_A };
  const inner = b.shadowRoot.children[0];
  assert.equal(inner.style.outline, "1px solid var(--warning-color)");
  hass.states[RECIPE_A] = recipeState("Morgen-Espresso");
  b.hass = { ...hass };
  assert.equal(inner.style.outline, "");
  scenarios++;
}

// 9. Brew card: a stored brew's recipe as a chip next to the title; none
//    for brews without one.
{
  const card = new Card();
  const cls = () => {
    const set = new Set(["hidden"]);
    return { add: (c) => set.add(c), remove: (c) => set.delete(c), toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c) };
  };
  card._hass = { language: "en" };
  card._els = { recipeChip: { classList: cls(), title: "" }, recipeChipText: { textContent: "" } };
  card._renderRecipeChip({ recipe: "Morgen-Espresso" });
  assert.equal(card._els.recipeChip.classList.contains("hidden"), false);
  assert.equal(card._els.recipeChipText.textContent, "Morgen-Espresso");
  assert.equal(card._els.recipeChip.title, "Recipe of this brew: Morgen-Espresso");
  card._renderRecipeChip({ recipe: "Morgen-Espresso", recipe_modified: true });
  assert.match(card._els.recipeChip.title, /changed from the recipe/);
  card._renderRecipeChip({ recipe: null });
  assert.equal(card._els.recipeChip.classList.contains("hidden"), true);
  card._renderRecipeChip({});
  assert.equal(card._els.recipeChip.classList.contains("hidden"), true);
  scenarios++;
}

// 10. German.
{
  const hass = makeHass({ language: "de", recipe: recipeState("Morgen-Espresso", { modified: true }) });
  const el = mount(hass);
  assert.match(bar(el), />geändert<\/span>/);
  el._menuOpen = true;
  el._barHtml = null;
  el._renderBar();
  for (const label of ["Speichern", "Als neues Rezept …", "Änderungen verwerfen", "Umbenennen …", "Löschen …"]) {
    assert.ok(bar(el).includes(`</svg>${label}</button>`), label);
  }
  await el._action("save_new");
  const html = dialog(el);
  assert.match(html, /Als neues Rezept speichern/);
  assert.match(html, /<span class="k">Bohne<\/span>/);
  assert.match(html, /<span class="k">Zielzeit<\/span><span class="v">30 s<\/span>/);
  assert.doesNotMatch(html, /Untergrenze|Fördergrenze/);
  assert.match(html, /Übernommen wird der aktuelle Stand der Karte/);
  assert.match(html, /Die Zielzeit wird auch als Einstellung Zielzeit gesetzt/);
  assert.deepEqual(hass.ws.at(-1).language, "de");
  scenarios++;
}

// 10b. The target time note only when a target shot time is taken over.
{
  const hass = makeHass();
  hass.callWS = async (msg) => ({
    ...LIST,
    current: { ...LIST.current, profile: "standard", profile_name: "Standard", params: { standard_pump_power: 100 } },
  });
  const el = mount(hass);
  await el._action("save_new");
  assert.match(dialog(el), /The card(&#39;|')s current settings are taken over/);
  assert.doesNotMatch(dialog(el), /Target shot time setting/);
  scenarios++;
}

// 10c. Device finding (0.9.0b2): the name input's fill comes from the
//      text colour (contrast in any theme), never from --input-fill-color
//      (HA's light default where a dark theme does not set it); the dialog
//      surface is opaque.
{
  const css = Feature.styles;
  const input = css.match(/\.field input \{([^}]*)\}/)[1];
  assert.doesNotMatch(input, /--input-fill-color|--mdc-text-field/);
  assert.match(input, /background: color-mix\(in srgb, var\(--primary-text-color\) 8%, transparent\)/);
  assert.match(input, /color: var\(--primary-text-color\)/);
  const dlg = css.match(/\.dialog \{([^}]*)\}/)[1];
  assert.match(dlg, /background-color: var\(--primary-background-color\)/);
  const src = await import("node:fs").then((fs) => fs.readFileSync(CARD, "utf8"));
  assert.doesNotMatch(src, /--input-fill-color/);
  scenarios++;
}

// 11. F4: a dialog cancelled while its call runs stays closed (no stray
//     dialog when the call fails or succeeds later); another dialog opened
//     meanwhile is left alone.
{
  const hass = makeHass();
  let reject;
  hass.callService = (domain, service, data) => {
    hass.calls.push([domain, service, data]);
    return new Promise((_res, rej) => { reject = rej; });
  };
  const el = mount(hass);
  await el._action("delete");
  const pending = el._submit(undefined);
  await flush();
  el._closeDialog();
  assert.equal(el._dialog, null);
  reject(new Error("Boom"));
  await pending;
  assert.equal(el._dialog, null);
  assert.equal(dialog(el), "");
  // Success after cancel + a new dialog: the new one stays.
  let resolve;
  hass.callService = () => new Promise((res) => { resolve = res; });
  await el._action("delete");
  const p2 = el._submit(undefined);
  await flush();
  el._closeDialog();
  await el._action("rename");
  resolve();
  await p2;
  assert.equal(el._dialog.kind, "rename");
  scenarios++;
}

// 12. F5: detached with an open menu and dialog: both are gone when it is
//     attached again.
{
  const el = mount(makeHass({ recipe: recipeState("Morgen-Espresso", { modified: true }) }));
  el._menuOpen = true;
  el._barHtml = null;
  el._renderBar();
  await el._action("rename");
  el.disconnectedCallback();
  assert.equal(el._menuOpen, false);
  assert.equal(el._dialog, null);
  assert.equal(dialog(el), "");
  el.connectedCallback();
  el.hass = makeHass({ recipe: recipeState("Morgen-Espresso", { modified: true }) });
  assert.doesNotMatch(bar(el), /<dialog class="menu[^>]* open/);
  assert.match(bar(el), /aria-expanded="false"/);
  scenarios++;
}

// 13. F6: with the Popover API a popover (not a dialog); a page scroll
//     closes an open menu.
{
  HTMLElement.prototype.showPopover = function showPopover() {};
  try {
    const el = mount(makeHass());
    el._menuOpen = true;
    el._barHtml = null;
    el._renderBar();
    assert.match(bar(el), /<div class="menu" popover="auto"><div class="menu-items" role="menu"/);
    assert.doesNotMatch(bar(el), /<dialog class="menu/);
    // The ⋮ button moves (any scroll area scrolled): the menu closes on
    // the next frame; while it stays, the check goes on.
    const frames = [];
    globalThis.requestAnimationFrame = (fn) => frames.push(fn);
    const pos = { top: 10, left: 400, bottom: 52, right: 442 };
    const btn = { getBoundingClientRect: () => ({ ...pos }) };
    el._watchAnchor(btn);
    assert.equal(frames.length, 1);
    frames.shift()();
    assert.equal(el._menuOpen, true);
    assert.equal(frames.length, 1);
    pos.top = 60;
    frames.shift()();
    assert.equal(el._menuOpen, false);
    assert.equal(frames.length, 0);
    assert.doesNotMatch(bar(el), /aria-expanded="true"/);
  } finally {
    delete HTMLElement.prototype.showPopover;
    globalThis.requestAnimationFrame = () => 1;
  }
  scenarios++;
}

// 14. N1: an empty name is refused in the card (it would mean "overwrite
//     the chosen recipe" to the service), for save as new and rename.
{
  const hass = makeHass();
  const el = mount(hass);
  for (const action of ["save_new", "rename"]) {
    await el._action(action);
    const n = hass.calls.length;
    await el._submit("   ");
    assert.equal(hass.calls.length, n, action);
    assert.equal(el._dialog.kind, action);
    assert.match(dialog(el), /<p class="error" role="alert">Enter a name<\/p>/);
    el._closeDialog();
  }
  const de = mount(makeHass({ language: "de" }));
  await de._action("rename");
  await de._submit("");
  assert.match(dialog(de), />Namen eingeben</);
  scenarios++;
}

// 15. Fallback menu dialog: a click inside the items' box is no backdrop
//     click (also on their padding); outside it closes the menu.
{
  const el = mount(makeHass());
  el._menuOpen = true;
  const listeners = {};
  const box = { getBoundingClientRect: () => ({ left: 100, right: 300, top: 100, bottom: 400 }) };
  const menu = {
    localName: "dialog", open: false,
    addEventListener: (t, fn) => { listeners[t] = fn; },
    querySelector: () => box,
    showModal() { this.open = true; },
    close() { this.open = false; },
  };
  el._q = (_root, sel) => (sel === ".menu" ? menu : null);
  el._showMenu();
  assert.equal(menu.open, true);
  listeners.click({ target: menu, clientX: 103, clientY: 102 }); // padding area
  assert.equal(menu.open, true);
  assert.equal(el._menuOpen, true);
  listeners.click({ target: menu, clientX: 20, clientY: 20 }); // backdrop
  assert.equal(menu.open, false);
  assert.equal(el._menuOpen, false);
  scenarios++;
}

await flush();
console.log(`card recipe select: ${scenarios} scenarios OK`);
