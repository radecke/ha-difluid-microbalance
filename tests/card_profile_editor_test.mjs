// Node-only test of the profile editor card (1.0.0, decision 0055 plan 3,
// variant A "phase list"): registration, loading (list -> get), built-ins
// read-only (only duplicate), editing an own profile (name, kind, pump
// mode and value, transition, duration, exits), the "modified" marker,
// validate + preview after a pause, errors at their fields, reordering
// (move up/down, keyboard, drag) with the "adjustable in recipe" switches
// staying with their phase, save (revision, conflict, field errors),
// duplicate (also carrying unsaved changes), delete (only it asks;
// refused while recipes use it), tapping a phase in the preview, the
// 390 px layout, German, theme tokens only.
// Run: node tests/card_profile_editor_test.mjs (also run by test_card.py)
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import path from "node:path";

class FakeHTMLElement {
  constructor() {
    this.style = {};
    this.events = [];
  }
  attachShadow() {
    const scrolled = [];
    const listeners = [];
    let html = "";
    this.shadowRoot = {
      scrolled,
      listeners,
      writes: 0, // innerHTML assignments (full rebuilds)
      activeElement: null,
      get innerHTML() { return html; },
      set innerHTML(v) { html = v; this.writes++; },
      addEventListener: (type, fn, capture) => listeners.push({ type, fn, capture: !!capture }),
      querySelectorAll: () => [],
      // Dispatch on the root: capture listeners first, then the others.
      fire: (type, ev) => {
        for (const l of listeners.filter((x) => x.type === type && x.capture)) l.fn(ev);
        for (const l of listeners.filter((x) => x.type === type && !x.capture)) l.fn(ev);
      },
      // Enough for scrollIntoView after a tap in the preview.
      querySelector: (sel) => {
        const m = /\.phase\[data-uid="([^"]+)"\]/.exec(sel);
        if (m && this.shadowRoot.innerHTML.includes(`data-uid="${m[1]}" data-role="phase"`)) {
          return { scrollIntoView: (opts) => scrolled.push([m[1], opts]) };
        }
        return null;
      },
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
globalThis.document = { createElement: () => ({ style: {} }) };
globalThis.window = globalThis;
// Window listeners (drag, the end of a tap).
const winListeners = [];
globalThis.addEventListener = (type, fn) => winListeners.push({ type, fn });
globalThis.removeEventListener = (type, fn) => {
  const i = winListeners.findIndex((l) => l.type === type && l.fn === fn);
  if (i >= 0) winListeners.splice(i, 1);
};
const fireWindow = (type, ev = {}) => {
  for (const l of winListeners.filter((x) => x.type === type)) l.fn(ev);
};
globalThis.navigator ??= { language: "en" };
globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
globalThis.cancelAnimationFrame = () => {};
console.info = () => {};

const here = path.dirname(fileURLToPath(import.meta.url));
const CARD = path.join(here, "../custom_components/difluid_scale/www/difluid-brew-card.js");
await import(CARD);
const Editor = customElements.get("difluid-profile-editor");
const M = Editor.math;
let scenarios = 0;
const flush = () => new Promise((r) => setTimeout(r, 5));

// ---------------------------------------------------------------- backend
// What the integration sends (tests/test_profile_editor.py checks the same
// shapes against Home Assistant).
const LIMITS = { label_max: 60, phases_max: 20, targets_max: 8, duration_max: 600, power_max: 100, flow_max: 10, weight_max: 500, ratio_max: 20 };
// As the integration stores and sends them since 1.0.0b2: the current
// format (``x_format: 2``, a pause as ``{target: "pause"}``).
const MINE = {
  label: "Low Contact",
  type: "pro",
  temperature: 93, // unknown to the editor: kept
  x_format: 2,
  phases: [
    { name: "Füllen", phase: "preinfusion", valve: 1, duration: 8, pump: 100, targets: [{ type: "volumetric", operator: "gte", value: 1.5 }] },
    { name: "Pause", phase: "preinfusion", duration: 3, pump: { target: "pause" } },
    { name: "Bezug", phase: "brew", duration: 40, pump: { target: "flow", flow: 2 }, transition: { type: "linear", duration: 2 }, targets: [{ type: "ratio", operator: "gte", value: 3 }] },
  ],
  x_params: [
    { key: "p_fullen_power", phase: 0, field: "power" },
    { key: "p_bezug_exit1", phase: 2, field: "targets[0].value" },
  ],
};
const BLOOMING = {
  label: "Blooming", type: "pro", x_format: 2,
  phases: [
    { name: "Fill", phase: "preinfusion", valve: 1, duration: 12, pump: 100, targets: [{ type: "volumetric", operator: "gte", value: 1.5 }] },
    { name: "Bloom", phase: "preinfusion", valve: 1, duration: 30, pump: { target: "pause" } },
    { name: "Flow", phase: "brew", valve: 1, duration: 120, pump: { target: "flow", flow: 2.2 }, transition: { type: "linear", duration: 5 } },
  ],
};

// The preview definition (websocket.profile_definition) of a draft.
function definition(def) {
  return {
    label: def.label, name: def.label, revision: "x", builtin: false, standard: false, throttle: null,
    phases: def.phases.map((p) => ({
      name: p.name, key: p.name, duration: p.duration,
      power: typeof p.pump === "number" ? p.pump : p.pump && p.pump.target === "pause" ? 0 : null,
      pause: !!(p.pump && p.pump.target === "pause"),
      flow: p.pump && typeof p.pump === "object" && p.pump.target !== "pause" ? p.pump.flow : null,
      transition: (p.transition && p.transition.type) || "instant",
      transition_duration: (p.transition && p.transition.duration) || 0,
      targets: (p.targets || []).map((t) => ({ type: t.type, operator: t.operator || "gte", value: t.value })),
    })),
  };
}

function makeBackend() {
  const store = {
    blooming: { id: "blooming", label: "blooming", name: "Blooming", builtin: true, revision: "rb", draft: BLOOMING, recipes: [] },
    u1: { id: "u1", label: "Low Contact", name: "Low Contact", builtin: false, revision: "r1", draft: MINE, recipes: [] },
  };
  const calls = [];
  const be = {
    calls,
    store,
    validateErrors: [],
    saveError: null,
    deleteError: null,
    active: "u1",
    async callWS(msg) {
      calls.push(JSON.parse(JSON.stringify(msg)));
      const type = msg.type.replace("difluid_scale/", "");
      const get = (p) => ({ copyable: true, recipe_overrides: null, ...p, draft: JSON.parse(JSON.stringify(p.draft)), preview: definition(p.draft), pump_min: 40, auto_stop_target: true, limits: LIMITS });
      if (type === "profile/list") {
        return { profiles: Object.values(store).map(({ id, label, name, builtin, revision }) => ({ id, label, name, builtin, revision })), active: be.active };
      }
      if (type === "profile/get") {
        const p = store[msg.profile];
        if (!p) throw { code: "profile_unknown", message: "Unknown profile" };
        return get(p);
      }
      if (type === "profile/validate") {
        // As the server (1.0.0b4 "New"): a profile without a phase.
        if (!(msg.profile.phases || []).length) return { valid: false, errors: [{ path: "phases", code: "too_few", message: "phases must be a non-empty list", min: 1 }] };
        return { valid: !be.validateErrors.length, errors: be.validateErrors };
      }
      if (type === "profile/preview") return { valid: true, errors: [], profile: definition(msg.profile), pump_min: 40, auto_stop_target: true, full_flow: (store.u1 && store.u1.full_flow) ?? null };
      if (type === "profile/save") {
        if (be.saveError) throw be.saveError;
        if (be.validateErrors.length) return { saved: false, errors: be.validateErrors };
        if (msg.profile_id == null) {
          // 1.0.0b4: a new profile (the editor's "New").
          if (!(msg.profile.phases || []).length) {
            return { saved: false, errors: [{ path: "phases", code: "too_few", message: "phases must be a non-empty list", min: 1 }] };
          }
          const id = `new${Object.keys(store).length}`;
          store[id] = { id, label: msg.profile.label, name: msg.profile.label, builtin: false, revision: "rn", draft: msg.profile, recipes: [] };
          return { saved: true, ...get(store[id]) };
        }
        const p = store[msg.profile_id];
        if (p.revision !== msg.revision) throw { code: "revision_conflict", message: "changed" };
        const params = (msg.profile.x_params || []).map((x, i) => ({ key: x.key || `p_new_${i}`, ...x }));
        const draft = { ...msg.profile, ...(msg.profile.x_params ? { x_params: params } : {}) };
        store[msg.profile_id] = { ...p, label: draft.label, name: draft.label, revision: `${p.revision}+`, draft };
        return { saved: true, ...get(store[msg.profile_id]) };
      }
      if (type === "profile/duplicate") {
        const src = store[msg.profile];
        const id = `copy${Object.keys(store).length}`;
        store[id] = { id, label: `${src.name} (copy)`, name: `${src.name} (copy)`, builtin: false, revision: "rc", draft: { ...JSON.parse(JSON.stringify(src.draft)), label: `${src.name} (copy)` }, recipes: [] };
        return get(store[id]);
      }
      if (type === "profile/delete") {
        if (be.deleteError) throw be.deleteError;
        delete store[msg.profile];
        be.active = "blooming";
        return { deleted: msg.profile, active: "blooming" };
      }
      throw { code: "unknown_command" };
    },
  };
  return be;
}

function makeHass(be, language = "en") {
  return {
    language,
    locale: { language },
    states: {},
    entities: {},
    callWS: (msg) => be.callWS(msg),
  };
}

async function makeEditor({ language = "en", width = 900, profile } = {}) {
  const be = makeBackend();
  const el = new Editor();
  el._debounceMs = 0;
  el._width = width;
  el.setConfig({ type: "custom:difluid-profile-editor", ...(profile ? { profile } : {}) });
  el.hass = makeHass(be, language);
  await flush();
  await flush();
  return { el, be, html: () => el.shadowRoot.innerHTML };
}

const types = (be) => be.calls.map((c) => c.type.replace("difluid_scale/", ""));
const lastOf = (be, type) => [...be.calls].reverse().find((c) => c.type === `difluid_scale/${type}`);

// 1. Registration and the card picker.
{
  assert.ok(Editor, "difluid-profile-editor is defined");
  assert.ok(window.customCards.some((c) => c.type === "difluid-profile-editor"));
  assert.deepEqual(Editor.getStubConfig(), { type: "custom:difluid-profile-editor" });
  scenarios++;
}

// 2. Loading: the list, then the active profile; first phase expanded;
// own profile with its name, the kind badge, no "modified".
{
  const { el, be, html } = await makeEditor();
  assert.deepEqual(types(be), ["profile/list", "profile/get"]);
  assert.equal(lastOf(be, "profile/get").profile, "u1");
  const h = html();
  assert.match(h, /<option value="blooming">Blooming<\/option>/);
  assert.match(h, /<option value="u1" selected>Low Contact<\/option>/);
  assert.match(h, /data-role="kind">own</);
  assert.doesNotMatch(h, /data-role="modified"/);
  assert.match(h, /data-action="label"[^>]*value="Low Contact"/);
  assert.match(h, /data-action="save" disabled/); // nothing to save yet
  assert.equal((h.match(/data-role="phase"/g) || []).length, 3);
  assert.equal(el._open, el._draft.phases[0].uid);
  // Collapsed rows: one-line summary (pump, max. duration, exits; 1.0.0b8
  // without the phase kind).
  assert.match(h, /data-role="summary">Pump Pause · max. 3 s · no exits</);
  assert.match(h, /data-role="summary">Pump 2 g\/s · max. 40 s · Ratio ≥ 3 ×</);
  assert.doesNotMatch(h, /Preinfusion|data-action="kind"/);
  // Recipe switches as stored: phase 1's power on, its duration off.
  assert.match(h, /data-action="param" data-uid="[^"]+" data-field="power" role="switch" aria-checked="true"/);
  assert.match(h, /data-action="param" data-uid="[^"]+" data-field="duration" role="switch" aria-checked="false"/);
  // Preview drawn from the loaded definition; phase 1 marked.
  assert.match(h, /data-role="selected"/);
  scenarios++;
}

// 3. Built-ins are read-only: no save, no delete, no handles or add
// buttons, disabled controls, the hint; duplicate works.
{
  const { el, be, html } = await makeEditor({ profile: "blooming" });
  const h = html();
  assert.match(h, /data-role="kind">built-in</);
  assert.match(h, /data-role="readonly"/);
  assert.doesNotMatch(h, /data-action="save"/);
  assert.doesNotMatch(h, /data-action="delete"/);
  assert.doesNotMatch(h, /data-action="drag"/);
  assert.doesNotMatch(h, /data-action="add-phase"/);
  assert.doesNotMatch(h, /data-action="param"/);
  assert.match(h, /data-action="step" data-dir="1" data-field="power"[^>]*disabled/);
  // Edits are ignored.
  const before = JSON.stringify(M.definitionFromDraft(el._draft));
  el._act("step", { uid: el._draft.phases[0].uid, field: "duration", dir: 1 });
  el._act("add-phase");
  el._act("delete");
  assert.equal(JSON.stringify(M.definitionFromDraft(el._draft)), before);
  assert.equal(el._confirm, null);
  // Duplicate: a new own profile, loaded.
  el._act("duplicate");
  await flush();
  await flush();
  assert.ok(types(be).includes("profile/duplicate"));
  assert.equal(el._loaded.builtin, false);
  assert.match(html(), /value="Blooming \(copy\)"/);
  assert.doesNotMatch(html(), /data-role="modified"/);
  scenarios++;
}

// 4. Editing: the pump value, the marker, then validate + preview with
// the draft; unknown fields kept; the preview redrawn from the answer.
{
  const { el, be, html } = await makeEditor();
  const p0 = el._draft.phases[0];
  el._act("step", { uid: p0.uid, field: "power", dir: -1 });
  assert.equal(p0.raw.pump, 95);
  assert.match(html(), /data-role="modified">modified</);
  assert.doesNotMatch(html(), /data-action="save" disabled/);
  await flush();
  const v = lastOf(be, "profile/validate");
  const p = lastOf(be, "profile/preview");
  assert.equal(v.profile_id, "u1");
  assert.equal(v.profile.phases[0].pump, 95);
  assert.equal(v.profile.temperature, 93);
  assert.equal(v.profile.phases[0].valve, 1);
  assert.deepEqual(p.profile, v.profile);
  assert.equal(el._preview.profile.phases[0].power, 95);
  // Typed values (comma decimals), transition, exits (1.0.0b8: no kind).
  el._act("set", { uid: p0.uid, field: "duration" }, "9,5");
  assert.equal(p0.raw.duration, 9.5);
  assert.doesNotMatch(html(), /data-action="kind"|>Kind</);
  el._act("transition", { uid: p0.uid, value: "ease-in" });
  assert.deepEqual(p0.raw.transition, { type: "ease-in", duration: 2 });
  el._act("op", { uid: p0.uid, tuid: p0.targets[0].tuid, value: "lte" });
  el._act("target-type", { uid: p0.uid, tuid: p0.targets[0].tuid, value: "flow" });
  assert.deepEqual(p0.targets[0].raw, { type: "flow", operator: "lte", value: 1.5 });
  el._act("add-exit", { uid: p0.uid });
  assert.equal(p0.targets.length, 2);
  // Pump mode: flow keeps the last power for a switch back.
  el._act("pump-mode", { uid: p0.uid, value: "flow" });
  assert.deepEqual(p0.raw.pump, { target: "flow", flow: 2 });
  el._act("pump-mode", { uid: p0.uid, value: "power" });
  assert.equal(p0.raw.pump, 95);
  // Undo to the loaded values: no longer modified.
  el._act("pump-mode", { uid: p0.uid, value: "pause" });
  assert.deepEqual(p0.raw.pump, { target: "pause" }); // 1.0.0b2: the pause object
  // Add / remove phases (1-20).
  el._act("add-phase");
  assert.equal(el._draft.phases.length, 4);
  assert.equal(el._open, el._draft.phases[3].uid);
  assert.equal(el._draft.phases[3].raw.name, "Phase 4");
  el._act("remove-phase", { uid: el._draft.phases[3].uid });
  assert.equal(el._draft.phases.length, 3);
  scenarios++;
}

// 5. Errors at their fields: the duration error in the open phase, the
// row of a collapsed phase marked, the count next to the name.
{
  const { el, be, html } = await makeEditor();
  be.validateErrors = [
    { path: "phases[0].duration", code: "range", message: "phase 1 (Füllen): duration must be > 0 and <= 600 s", params: { min: 0, max: 600, min_open: true } },
    { path: "phases[2].targets[0].value", code: "range", message: "…", params: { min: 0, max: 20 } },
    { path: "label", code: "taken", message: "label 'x' is taken", params: {} },
  ];
  el._act("set", { uid: el._draft.phases[0].uid, field: "duration" }, "640");
  await flush();
  const h = html();
  assert.match(h, /data-path="phases\[0\]\.duration">.*Must be &gt; 0 and ≤ 600 s</);
  assert.match(h, /data-role="step-duration"[^]*?aria-invalid="true"/);
  assert.match(h, /class="phase bad" data-uid="[^"]+" data-role="phase"/);
  assert.match(h, /data-path="label">.*Another profile has this name</);
  assert.match(h, /data-role="error-count">.*3 errors – not saved/);
  // Saving with errors: the server's errors, nothing stored.
  el._act("save");
  await flush();
  assert.equal(be.store.u1.revision, "r1");
  assert.equal(el._errors.length, 3);
  scenarios++;
}

// 6. Reorder: move down/up, keyboard (arrow keys on the handle), drag; the
// recipe switches stay with their phase (keys kept, indices follow).
{
  const { el, html } = await makeEditor();
  const [a, b, c] = el._draft.phases.map((p) => p.uid);
  el._act("move-down", { uid: a });
  assert.deepEqual(el._draft.phases.map((p) => p.uid), [b, a, c]);
  let def = M.definitionFromDraft(el._draft);
  assert.deepEqual(def.x_params, [
    { key: "p_fullen_power", phase: 1, field: "power" },
    { key: "p_bezug_exit1", phase: 2, field: "targets[0].value" },
  ]);
  el._act("move-up", { uid: c });
  assert.deepEqual(el._draft.phases.map((p) => p.uid), [b, c, a]);
  def = M.definitionFromDraft(el._draft);
  assert.deepEqual(def.x_params.map((x) => [x.key, x.phase]), [["p_fullen_power", 2], ["p_bezug_exit1", 1]]);
  // Keyboard on the handle.
  el._onKey({ key: "ArrowUp", preventDefault() {}, target: { closest: () => ({ dataset: { uid: a } }) } });
  assert.deepEqual(el._draft.phases.map((p) => p.uid), [b, a, c]);
  // Drag: rows of 60 px; phase 3 dragged up by 140 px lands first.
  const rows = [{ top: 0, height: 56 }, { top: 64, height: 56 }, { top: 128, height: 56 }];
  assert.equal(M.editorDropIndex(rows, 2, -140), 0);
  assert.equal(M.editorDropIndex(rows, 2, -100), 1);
  assert.equal(M.editorDropIndex(rows, 0, 70), 1);
  assert.equal(M.editorDropIndex(rows, 0, 10), 0);
  el._dragStart(2, 300, rows);
  el._dragMove(160);
  el._dragEnd();
  assert.deepEqual(el._draft.phases.map((p) => p.uid), [c, b, a]);
  // Removing a phase drops its switches only.
  el._act("remove-phase", { uid: a });
  def = M.definitionFromDraft(el._draft);
  assert.deepEqual(def.x_params, [{ key: "p_bezug_exit1", phase: 0, field: "targets[0].value" }]);
  assert.match(html(), /data-role="modified"/);
  scenarios++;
}

// 7. "Adjustable in recipe": a new switch has no key (the integration
// gives one); off and on again keeps the key; a pump mode change or a
// removed exit drops the switch.
{
  const { el } = await makeEditor();
  const [p0, , p2] = el._draft.phases;
  el._act("param", { uid: p2.uid, field: "flow" });
  let def = M.definitionFromDraft(el._draft);
  assert.deepEqual(def.x_params[2], { phase: 2, field: "flow" });
  el._act("param", { uid: p0.uid, field: "power" }); // off
  el._act("param", { uid: p0.uid, field: "power" }); // on again: same key
  def = M.definitionFromDraft(el._draft);
  assert.ok(def.x_params.some((x) => x.key === "p_fullen_power" && x.phase === 0 && x.field === "power"));
  el._act("pump-mode", { uid: p2.uid, value: "power" });
  def = M.definitionFromDraft(el._draft);
  assert.ok(!def.x_params.some((x) => x.field === "flow"));
  el._act("remove-exit", { uid: p2.uid, tuid: p2.targets[0].tuid });
  def = M.definitionFromDraft(el._draft);
  assert.deepEqual(def.x_params, [{ key: "p_fullen_power", phase: 0, field: "power" }]);
  // Without switches before and after: no x_params at all.
  const plain = M.draftFromDefinition({ label: "x", phases: [{ duration: 5, pump: 50 }] });
  assert.equal("x_params" in M.definitionFromDraft(plain), false);
  scenarios++;
}

// 8. Save: with the id and the revision it was loaded at; afterwards the
// stored profile (keys given by the integration) and not modified; a
// conflict keeps the draft and offers a reload.
{
  const { el, be, html } = await makeEditor();
  el._act("label", {}, "Low Contact 2");
  el._act("param", { uid: el._draft.phases[2].uid, field: "duration" });
  el._act("save");
  await flush();
  const s = lastOf(be, "profile/save");
  assert.equal(s.profile_id, "u1");
  assert.equal(s.revision, "r1");
  assert.equal(s.profile.label, "Low Contact 2");
  assert.deepEqual(s.profile.x_params[2], { phase: 2, field: "duration" });
  assert.equal(el._loaded.revision, "r1+");
  assert.doesNotMatch(html(), /data-role="modified"/);
  assert.match(html(), /data-role="message"[^>]*>Saved/);
  assert.equal(el._draft.params.find((p) => p.field === "duration").key, "p_new_2");
  // Changed elsewhere meanwhile: refused, the draft stays, reload offered.
  be.store.u1.revision = "other";
  el._act("step", { uid: el._draft.phases[0].uid, field: "duration", dir: 1 });
  el._act("save");
  await flush();
  assert.match(html(), /data-role="message" role="alert">This profile was changed elsewhere/);
  assert.match(html(), /data-action="reload"/);
  assert.match(html(), /data-role="modified"/);
  el._act("reload");
  await flush();
  assert.equal(el._loaded.revision, "other");
  assert.doesNotMatch(html(), /data-role="modified"/);
  scenarios++;
}

// 9. Delete: the only confirmation; cancel keeps it; refused while
// recipes use it (their names); confirmed: gone, the active one loaded.
{
  const { el, be, html } = await makeEditor();
  el._act("delete");
  assert.match(html(), /data-role="confirm"/);
  assert.match(html(), /Delete the profile “Low Contact”\?/);
  el._act("delete-cancel");
  assert.doesNotMatch(html(), /data-role="confirm"/);
  assert.ok(!types(be).includes("profile/delete"));
  be.deleteError = { code: "profile_in_recipe", message: "Morgen, Abend" };
  el._act("delete");
  el._act("delete-ok");
  await flush();
  assert.match(html(), /Used by the recipes Morgen, Abend: not deleted\./);
  assert.ok(be.store.u1);
  be.deleteError = null;
  el._act("delete");
  el._act("delete-ok");
  await flush();
  await flush();
  assert.ok(!be.store.u1);
  assert.equal(el._loaded.id, "blooming");
  // A profile used by recipes: delete disabled with the names.
  be.store.u2 = { id: "u2", label: "Used", name: "Used", builtin: false, revision: "r", draft: MINE, recipes: ["Morgen"] };
  el._act("choose", {}, "u2");
  await flush();
  // One recipe: singular.
  assert.match(html(), /data-role="in-recipes">Used by the recipe Morgen: it cannot be deleted/);
  assert.match(html(), /data-action="delete" aria-label="Delete profile" disabled/);
  be.store.u2.recipes = ["Morgen", "Abend"];
  el._load("u2");
  await flush();
  assert.match(html(), /data-role="in-recipes">Used by the recipes Morgen, Abend/);
  scenarios++;
}

// 10. Duplicate while modified: the copy opens with the unsaved changes
// (still to be saved), the original stays as stored.
{
  const { el, be, html } = await makeEditor();
  el._act("step", { uid: el._draft.phases[1].uid, field: "duration", dir: 1 });
  el._act("duplicate");
  await flush();
  await flush();
  assert.equal(lastOf(be, "profile/duplicate").profile, "u1");
  assert.notEqual(el._loaded.id, "u1");
  assert.equal(el._draft.phases[1].raw.duration, 3.5);
  assert.equal(el._draft.data.label, "Low Contact (copy)");
  assert.match(html(), /data-role="modified"/);
  assert.equal(be.store.u1.draft.phases[1].duration, 3);
  scenarios++;
}

// 11. Tapping a phase in the preview expands it (the open one closes),
// marks its section and scrolls it into view; tap areas are at least
// 44 px wide, a very short phase stays selectable (on top).
{
  const { el, html } = await makeEditor();
  const hits = (h) => [...h.matchAll(/data-action="tap-phase" data-index="(\d)" x="([\d.]+)" y="0" width="([\d.]+)"/g)]
    .map((m) => ({ index: Number(m[1]), x: Number(m[2]), width: Number(m[3]) }));
  const hs = hits(html());
  assert.equal(hs.length, 3);
  for (const h of hs) assert.ok(h.width >= 44, `hit ${h.index} is ${h.width} px`);
  // The 3 s pause is narrow: drawn last (on top of its neighbours).
  assert.equal(hs[hs.length - 1].index, 1);
  el._act("tap-phase", { index: "2" });
  assert.equal(el._open, el._draft.phases[2].uid);
  assert.deepEqual(el.shadowRoot.scrolled.map((s) => s[0]), [el._draft.phases[2].uid]);
  assert.equal(el.shadowRoot.scrolled[0][1].block, "nearest");
  const h = html();
  assert.equal((h.match(/class="phase open"/g) || []).length, 1);
  assert.match(h, /<span class="pname on"[^>]*>Bezug</);
  const band = /data-role="selected" x="([\d.]+)"/.exec(h);
  const hit2 = hits(h).find((x) => x.index === 2);
  assert.ok(Math.abs(Number(band[1]) - hit2.x) < 0.2);
  // Pure: widening, inside the plot, widest first.
  const out = M.editorPhaseHits([{ x0: 34, x1: 300 }, { x0: 300, x1: 302 }, { x0: 302, x1: 596 }], 44, 34, 596);
  assert.deepEqual(out.map((o) => o.index), [2, 0, 1]);
  assert.deepEqual(out[2], { index: 1, x: 279, width: 44, real: 2 });
  const edge = M.editorPhaseHits([{ x0: 34, x1: 36 }], 44, 34, 596);
  assert.equal(edge[0].x, 34);
  scenarios++;
}

// 12. 390 px: transition as a dropdown, short switch labels, one-column
// form, duplicate as an icon, the actions on their own row.
{
  const { el, html } = await makeEditor({ width: 390 });
  el._act("tap-phase", { index: "2" });
  const h = html();
  assert.match(h, /<select data-action="transition"/);
  assert.doesNotMatch(h, /data-action="transition" data-value=/);
  assert.match(h, /class="form narrow"/);
  assert.match(h, /class="head narrow"/);
  assert.match(h, /data-action="duplicate" aria-label="Duplicate">(<svg[^]*?<\/svg>)<\/button>/);
  assert.match(h, /<span>Recipe<\/span>/);
  assert.doesNotMatch(h, /<span>adjustable in recipe<\/span>/);
  assert.match(h, /Exit conditions<\/span>/);
  // Wide: segmented transition, long labels.
  el._width = 900;
  el._render();
  assert.match(html(), /data-action="transition" data-value="ease-in-out"/);
  assert.match(html(), /<span>adjustable in recipe<\/span>/);
  // Every button and field is at least 44 px (CSS).
  const css = Editor.styles;
  for (const sel of [".btn {", ".seg button {", ".step button {", ".handle {", ".sw {"]) {
    const rule = css.slice(css.indexOf(sel), css.indexOf("}", css.indexOf(sel)));
    assert.match(rule, /height: 44px/, sel);
  }
  scenarios++;
}

// 13. German.
{
  const { el, html } = await makeEditor({ language: "de" });
  const h = html();
  assert.match(h, /data-role="kind">eigenes</);
  assert.match(h, />Speichern</);
  assert.match(h, />Duplizieren</);
  assert.match(h, /im Rezept einstellbar/);
  assert.match(h, /data-role="summary">Pumpe Pause · max. 3 s · keine Ausstiege</);
  assert.match(h, /data-role="summary">Pumpe 2 g\/s · max. 40 s · Ratio ≥ 3 ×</);
  el._act("step", { uid: el._draft.phases[0].uid, field: "duration", dir: 1 });
  assert.match(html(), /data-role="modified">geändert</);
  el._act("delete");
  assert.match(html(), /Das Profil „Low Contact“ löschen\?/);
  assert.equal(M.ownParamLabel({ phase: "Bezug", field: "target", target_type: "ratio" }, "de").label, "Bezug · Ausstieg Ratio");
  assert.deepEqual(M.ownParamLabel({ phase: "Füllen", field: "power" }, "en"), { label: "Füllen · Pump Power", unit: "%" });
  scenarios++;
}

// 14. Round trip: a definition through the draft unchanged (unknown
// fields, valve, missing targets, x_params).
{
  const def = JSON.parse(JSON.stringify(MINE));
  assert.deepEqual(M.definitionFromDraft(M.draftFromDefinition(def)), def);
  // A definition without the marker is legacy (1.0.0b2): its numeric 0
  // was a pause; the editor writes the current format.
  const bare = { label: "b", phases: [{ duration: 5, pump: 50 }, { duration: 2, pump: 0 }] };
  assert.deepEqual(M.definitionFromDraft(M.draftFromDefinition(bare)), {
    label: "b", x_format: 2, phases: [{ duration: 5, pump: 50 }, { duration: 2, pump: { target: "pause" } }],
  });
  // In the current format 0 is 0 % (the pump minimum), not a pause.
  const cur = { label: "c", x_format: 2, phases: [{ duration: 2, pump: 0 }] };
  assert.deepEqual(M.definitionFromDraft(M.draftFromDefinition(cur)), cur);
  assert.deepEqual(M.editorMove([1, 2, 3], 0, 2), [2, 3, 1]);
  assert.equal(M.editorPumpMode({ pump: 0 }), "power");
  assert.equal(M.editorPumpMode({ pump: { target: "pause" } }), "pause");
  assert.equal(M.editorPumpMode({ pump: { flow: 2 } }), "flow");
  scenarios++;
}

// 15. Theme tokens only: no fixed colours, no input fill tokens.
{
  const css = Editor.styles;
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/);
  assert.doesNotMatch(css, /rgba?\(/);
  assert.doesNotMatch(css, /--input-fill-color|--mdc-text-field-fill-color/);
  const { html } = await makeEditor();
  assert.doesNotMatch(html(), /#[0-9a-fA-F]{6}\b/);
  scenarios++;
}

// 16. Switching profiles with unsaved changes asks once: keep (the
// changes and the chooser stay) or discard (the other profile opens);
// without changes it does not ask.
{
  const { el, be, html } = await makeEditor();
  el._act("choose", {}, "blooming");
  await flush();
  assert.equal(el._confirm, null);
  assert.equal(el._loaded.id, "blooming");
  el._act("choose", {}, "u1");
  await flush();
  el._act("step", { uid: el._draft.phases[0].uid, field: "duration", dir: 1 });
  const gets = be.calls.filter((c) => c.type.endsWith("profile/get")).length;
  el._act("choose", {}, "blooming");
  assert.deepEqual(el._confirm, { kind: "switch", to: "blooming" });
  assert.match(html(), /data-kind="switch"/);
  assert.match(html(), /“Low Contact” has unsaved changes/);
  assert.match(html(), /<option value="u1" selected>/);
  el._act("switch-keep");
  assert.equal(el._confirm, null);
  assert.equal(el._draft.phases[0].raw.duration, 8.5);
  assert.equal(be.calls.filter((c) => c.type.endsWith("profile/get")).length, gets);
  el._act("choose", {}, "blooming");
  el._act("switch-discard");
  await flush();
  assert.equal(el._loaded.id, "blooming");
  assert.equal(el._confirm, null);
  scenarios++;
}

// 17. Stale answers: a validate/preview answer for the draft before a
// profile switch or a reorder is not applied (D1).
{
  const { el, be } = await makeEditor();
  el._debounceMs = 0;
  let release;
  const gate = new Promise((r) => { release = r; });
  const orig = be.callWS;
  be.callWS = async (msg) => {
    if (msg.type.endsWith("profile/validate")) {
      await gate;
      return { valid: false, errors: [{ path: "phases[0].duration", code: "range", params: { min: 0, max: 600 } }] };
    }
    return orig(msg);
  };
  el._act("step", { uid: el._draft.phases[0].uid, field: "duration", dir: 1 });
  await flush(); // the refresh waits for validate
  el._debounceMs = 60; // the newer draft's check is still waiting
  el._act("move-down", { uid: el._draft.phases[0].uid }); // a newer draft
  be.callWS = orig;
  release();
  await flush();
  assert.deepEqual(el._errors, []); // the old answer was dropped
  el._debounceMs = 0;
  // The same after a profile switch.
  be.callWS = async (msg) => {
    if (msg.type.endsWith("profile/validate")) {
      await new Promise((r) => setTimeout(r, 20));
      return { valid: false, errors: [{ path: "label", code: "taken", params: {} }] };
    }
    return orig(msg);
  };
  el._act("step", { uid: el._draft.phases[0].uid, field: "duration", dir: 1 });
  await flush();
  el._act("switch-discard"); // nothing pending: no-op
  el._confirm = { kind: "switch", to: "blooming" };
  el._act("switch-discard");
  await new Promise((r) => setTimeout(r, 40));
  assert.equal(el._loaded.id, "blooming");
  assert.deepEqual(el._errors, []);
  be.callWS = orig;
  scenarios++;
}

// 18. The chosen recipe's values over this profile: a hint under each
// field ("Recipe Morning: 70 %"), the field keeps the stored value; the
// hints stay with their phase after a reorder.
{
  const be0 = makeBackend();
  be0.store.u1.recipe_overrides = {
    recipe: "Morning",
    values: [
      { key: "p_fullen_power", phase: 0, field: "power", value: 70 },
      { key: "p_bezug_exit1", phase: 2, field: "targets[0].value", value: 2.5 },
    ],
  };
  const el = new Editor();
  el._debounceMs = 0;
  el._width = 900;
  el.setConfig({ type: "custom:difluid-profile-editor" });
  el.hass = makeHass(be0);
  await flush();
  await flush();
  let h = el.shadowRoot.innerHTML;
  assert.match(h, /data-role="override">Recipe Morning: 70 %</);
  assert.match(h, /data-action="set" data-field="power"[^>]*value="100"/);
  el._act("move-down", { uid: el._draft.phases[0].uid });
  el._act("tap-phase", { index: "2" }); // drawn before the move: Bezug
  assert.equal(el._phase(el._open).raw.name, "Bezug");
  h = el.shadowRoot.innerHTML;
  assert.match(h, /data-role="override">Recipe Morning: 2.5 ×</);
  el._open = el._draft.phases[1].uid; // Füllen, now second
  el._render();
  assert.match(el.shadowRoot.innerHTML, /data-role="override">Recipe Morning: 70 %</);
  // German.
  el._hass = makeHass(be0, "de");
  el._html = null;
  el._render();
  assert.match(el.shadowRoot.innerHTML, /data-role="override">Rezept Morning: 70 %</);
  scenarios++;
}

// 19. Target time cannot be duplicated (with the reason); transition from
// instant gets 2 s; the duration stepper keeps > 0; no edits while saving;
// a failed load keeps the chooser on the profile shown; a reorder is
// announced; errors without a field of their own are listed with where.
{
  const { el, be, html } = await makeEditor();
  be.store.target_time = { id: "target_time", label: "target_time", name: "Target time", builtin: true, revision: "t", draft: { label: "Target time", phases: [{ name: "Brew", duration: 120, pump: 100 }] }, recipes: [], copyable: false };
  el._load("target_time");
  await flush();
  assert.match(html(), /data-action="duplicate" aria-label="Duplicate" disabled title="Target time cannot be duplicated/);
  assert.match(html(), /data-role="no-copy"/);
  const before = be.calls.length;
  el._act("duplicate");
  await flush();
  assert.equal(be.calls.length, before);
  el._load("u1");
  await flush();
  const p0 = el._draft.phases[0];
  el._act("transition", { uid: p0.uid, value: "linear" });
  assert.deepEqual(p0.raw.transition, { type: "linear", duration: 2 });
  p0.raw.duration = 0.5;
  el._act("step", { uid: p0.uid, field: "duration", dir: -1 });
  assert.equal(p0.raw.duration, 0.5);
  el._busy = true;
  el._act("step", { uid: p0.uid, field: "duration", dir: 1 });
  assert.equal(p0.raw.duration, 0.5);
  el._busy = false;
  // Load failure.
  const orig = be.callWS;
  be.callWS = async (msg) => { if (msg.type.endsWith("profile/get")) throw { code: "x" }; return orig(msg); };
  el._baseline = JSON.stringify(M.definitionFromDraft(el._draft)); // nothing unsaved
  el._act("choose", {}, "blooming");
  await flush();
  assert.equal(el._selected, "u1");
  assert.match(html(), /<option value="u1" selected>/);
  be.callWS = orig;
  el._act("move-down", { uid: p0.uid });
  assert.match(html(), /data-role="announce" data-patch="announce">Füllen moved to position 2</);
  el._errors = [
    { path: "x_params[0].field", code: "param", params: {} },
    { path: "phases[1].valve", code: "choice", params: {} },
  ];
  el._render();
  assert.match(html(), /data-path="x_params\[0\]\.field">Recipe values: Not an adjustable value</);
  // The valve error shows at the (open) phase's pump (1.0.0b8: no kind row).
  assert.equal(el._open, p0.uid);
  assert.match(html(), /data-patch="err-[^"]+-valve"><span class="err" role="alert" data-role="error" data-path="phases\[1\]\.valve"/);
  scenarios++;
}

// 20. The scale's selects: the configured device's among two scales, cached.
{
  const be = makeBackend();
  const el = new Editor();
  el.setConfig({ type: "custom:difluid-profile-editor", device_id: "devB" });
  const ents = {
    "select.a_pump_profile": { platform: "difluid_scale", translation_key: "pump_profile", device_id: "devA" },
    "select.b_pump_profile": { platform: "difluid_scale", translation_key: "pump_profile", device_id: "devB" },
    "select.b_recipe": { platform: "difluid_scale", translation_key: "recipe", device_id: "devB" },
  };
  el._hass = { ...makeHass(be), entities: ents };
  const first = el._selects();
  assert.deepEqual([first.profile, first.recipe], ["select.b_pump_profile", "select.b_recipe"]);
  assert.equal(el._selects(), first); // cached for the same registry
  el._config = { entity: "select.a_pump_profile" };
  el._selectCache = null;
  assert.equal(el._selects().profile, "select.a_pump_profile");
  el._config = {};
  el._selectCache = null;
  assert.equal(el._selects().profile, null); // two scales, none chosen
  scenarios++;
}

// 21. NEW-1: after typing, the first tap goes through: the card is not
// rebuilt between the pointerdown and the click (Save, a stepper, the
// profile dropdown); afterwards it is.
{
  const { el, be } = await makeEditor();
  const root = el.shadowRoot;
  el._debounceMs = 0;
  const nameInput = { localName: "input", type: "text", value: "Low Contact X", dataset: { action: "label" } };
  const target = (node) => ({
    closest: (sel) => (sel === "[data-action]" || sel.includes(`"${node.dataset.action}"`) ? node : null),
  });
  let typed = 0;
  const type = async () => {
    nameInput.value = `Low Contact X${typed++ ? typed : ""}`;
    root.activeElement = nameInput;
    root.fire("input", { target: target(nameInput) });
    await flush(); // validate + preview answer: patched, not rebuilt
    assert.equal(el._patched, true);
  };
  const tap = async (node, finish, onBlur = null) => {
    const writes = root.writes;
    root.fire("pointerdown", { target: target(node) });
    // The field's change event fires as the finger goes down (blur).
    if (onBlur) onBlur();
    root.activeElement = node.localName === "select" ? node : null; // Safari: no focus on buttons
    root.fire("focusout", {});
    await flush(); // the focusout's timer ran
    assert.equal(root.writes, writes, "rebuilt between pointerdown and click");
    finish();
    await flush();
  };
  // Save.
  await type();
  const save = { localName: "button", dataset: { action: "save" } };
  await tap(save, () => {
    fireWindow("click"); // window capture first, then the card's handler
    root.fire("click", { target: target(save), stopPropagation() {} });
  }, () => root.fire("change", { target: target(nameInput) }));
  await flush();
  assert.equal(be.calls.filter((c) => c.type.endsWith("profile/save")).length, 1);
  assert.equal(el._loaded.label, "Low Contact X");
  // A stepper.
  await type();
  const plus = { localName: "button", dataset: { action: "step", dir: "1", field: "duration", uid: el._draft.phases[0].uid } };
  const before = el._draft.phases[0].raw.duration;
  // A typed number whose change (a real change) fires on the way to "+".
  const field = { localName: "input", type: "text", value: "12", dataset: { action: "set", field: "duration", uid: el._draft.phases[0].uid } };
  await tap(plus, () => {
    fireWindow("click");
    root.fire("click", { target: target(plus), stopPropagation() {} });
  }, () => root.fire("change", { target: target(field) }));
  assert.equal(el._draft.phases[0].raw.duration, 12.5);
  assert.ok(before !== 12.5);
  // The dropdown: open while the select has the focus, then a change.
  await type();
  const select = { localName: "select", value: "blooming", dataset: { action: "choose" } };
  await tap(select, () => fireWindow("click"));
  await flush();
  assert.equal(el._patched, true); // not rebuilt while the dropdown is open
  root.fire("change", { target: target(select) });
  assert.deepEqual(el._confirm, { kind: "switch", to: "blooming" });
  // (c) the confirmation shows although the card is in the typing state.
  assert.match(root.innerHTML, /data-kind="switch"/);
  // Once nothing is in the way the held-back rebuild happens.
  el._act("switch-keep");
  root.activeElement = nameInput; // typing again
  el._act("label", {}, "Low Contact Y");
  assert.equal(el._patched, true);
  root.activeElement = null;
  const w = root.writes;
  root.fire("focusout", {});
  await flush();
  assert.ok(root.writes > w);
  assert.equal(el._patched, false);
  scenarios++;
}

// 22. NEW-2/NEW-3: a definition changed elsewhere shows the conflict
// instead of new hints; leaving the page ends a drag.
{
  const { el, be, html } = await makeEditor();
  be.store.u1 = { ...be.store.u1, revision: "elsewhere", recipe_overrides: { recipe: "X", values: [{ phase: 0, field: "power", value: 50 }] } };
  await el._refreshHints();
  assert.equal(el._hints.length, 0);
  assert.match(html(), /This profile was changed elsewhere/);
  assert.match(html(), /data-action="reload"/);
  const count = winListeners.length;
  el._onPointerDown({
    target: { closest: () => ({ dataset: { uid: el._draft.phases[0].uid } }) },
    preventDefault() {}, clientY: 10, pointerId: 1,
  });
  assert.ok(el._drag && winListeners.length > count);
  el.disconnectedCallback();
  assert.equal(el._drag, null);
  assert.equal(winListeners.filter((l) => l.type.startsWith("pointer")).length, 0);
  scenarios++;
}

// 23. Flow at 100 %: with it a flow phase is drawn at flow / it, and the
// transitions into and out of it as curves; without it full height.
{
  const be = makeBackend();
  be.store.u1.full_flow = 4;
  const el = new Editor();
  el._width = 900;
  el.setConfig({ type: "custom:difluid-profile-editor" });
  el.hass = makeHass(be);
  await flush();
  await flush();
  assert.equal(el._fullFlow, 4);
  // 2 g/s of 4: 50 % (profile %, no pump minimum term, 1.0.0b2 U1).
  assert.match(el.shadowRoot.innerHTML, /data-role="open" data-level="50.0"/);
  assert.match(el.shadowRoot.innerHTML, /data-role="flow-level"/);
  el._fullFlow = null;
  el._html = null;
  el._render();
  assert.doesNotMatch(el.shadowRoot.innerHTML, /data-level=/);
  scenarios++;
}

// 24. Final pass: a long press after typing keeps its click (R3-1), a
// second finger changes nothing; a drag shows the new order at once
// (R3-2); "changed elsewhere" while typing does not rebuild (R3-3); a
// changed profile revision without a recipe select refreshes (flow at
// 100 %); tapping the open phase twice draws no focus ring.
{
  const { el, be } = await makeEditor();
  const root = el.shadowRoot;
  const nameInput = { localName: "input", type: "text", value: "Long press", dataset: { action: "label" } };
  const target = (node) => ({
    closest: (sel) => (sel === "[data-action]" || sel.includes(`"${node.dataset.action}"`) ? node : null),
  });
  root.activeElement = nameInput;
  root.fire("input", { target: target(nameInput) });
  await flush();
  const save = { localName: "button", dataset: { action: "save" } };
  const writes = root.writes;
  root.fire("pointerdown", { target: target(save) });
  root.fire("pointerdown", { target: target({ localName: "button", dataset: { action: "duplicate" } }) }); // a second finger
  root.activeElement = null;
  root.fire("focusout", {});
  await new Promise((r) => setTimeout(r, 750)); // held longer than the old 600 ms
  assert.equal(root.writes, writes, "rebuilt during a long press");
  assert.equal(el._pointerTarget.closest("[data-action]"), save);
  fireWindow("pointerup");
  fireWindow("click");
  root.fire("click", { target: target(save), stopPropagation() {} });
  await flush();
  assert.equal(be.calls.filter((c) => c.type.endsWith("profile/save")).length, 1);
  assert.equal(winListeners.filter((l) => ["pointerup", "click", "pointercancel"].includes(l.type)).length, 0);
  // Drag: the end draws the new order at once, also while a tap is open.
  const rows = [{ top: 0, height: 56 }, { top: 64, height: 56 }, { top: 128, height: 56 }];
  const order = el._draft.phases.map((p) => p.uid);
  root.fire("pointerdown", { target: target({ localName: "button", dataset: { action: "drag" } }) });
  el._dragStart(2, 300, rows);
  el._dragMove(150);
  const w2 = root.writes;
  el._dragEnd();
  assert.ok(root.writes > w2);
  assert.equal(el._pointerDown, false);
  assert.ok(root.innerHTML.indexOf(`data-uid="${order[2]}"`) < root.innerHTML.indexOf(`data-uid="${order[0]}"`));
  // Changed elsewhere while typing: the message, no rebuild of the field.
  root.activeElement = nameInput;
  el._patched = false;
  be.store.u1 = { ...be.store.u1, revision: "other" };
  const w3 = root.writes;
  await el._refreshHints();
  assert.equal(root.writes, w3);
  assert.equal(el._message.kind, "conflict");
  root.activeElement = null;
  // The profile revision alone (no recipe select) triggers a refresh.
  be.store.u1 = { ...be.store.u1, revision: el._loaded.revision, full_flow: 5 };
  el._hass = { ...el._hass, entities: { "select.p": { platform: "difluid_scale", translation_key: "pump_profile" } }, states: { "select.p": { state: "u1", attributes: { options: ["u1"], profile_revision: "a" } } } };
  el._selectCache = null;
  el._watchOptions();
  el._hass = { ...el._hass, states: { "select.p": { state: "u1", attributes: { options: ["u1"], profile_revision: "a-f5" } } } };
  el._watchOptions();
  await flush();
  assert.equal(el._fullFlow, 5);
  // Tapping the open phase again changes nothing and shows no focus ring.
  const open = el._open;
  el._act("tap-phase", { index: String(el._previewUids.indexOf(open)) });
  el._act("tap-phase", { index: String(el._previewUids.indexOf(open)) });
  assert.equal(el._open, open);
  assert.match(Editor.styles, /\.graph \.hit \{[^}]*outline: none;[^}]*-webkit-tap-highlight-color: transparent;/);
  assert.match(Editor.styles, /\.graph \.hit:focus, \.graph \.hit:focus-visible \{ outline: none; \}/);
  scenarios++;
}

// 24. 1.0.0b2: the power stepper goes down to 0 % (the pump minimum); a
// hint names the measured pump minimum; pause writes the pause object.
{
  const { el } = await makeEditor();
  const p0 = el._draft.phases[0];
  el._open = p0.uid;
  el._html = null;
  el._render();
  const html = el.shadowRoot.innerHTML;
  assert.match(html, /data-role="pump-min-hint">0 % = pump minimum \(40 %\)</);
  el._pumpMin = 0;
  el._html = null;
  el._render();
  // Not measured: says what 0 % means then and points to Pause.
  assert.match(el.shadowRoot.innerHTML, /data-role="pump-min-hint">Pump minimum not measured: 0 % = pump at 0 %; use Pause for a bloom</);
  const out = M.definitionFromDraft(el._draft);
  assert.equal(out.x_format, 2);
  assert.deepEqual(out.phases[1].pump, { target: "pause" });
  scenarios++;
}

// 25. 1.0.0b2: an open last phase's exits are shown at the end of the
// drawing, with the target weight only when the auto-stop has a target.
{
  const be = makeBackend();
  be.store.u1.draft = JSON.parse(JSON.stringify(MINE));
  be.store.u1.draft.phases[2].duration = 120; // open last phase, exit ratio >= 3
  const el = new Editor();
  el._width = 900;
  el.setConfig({ type: "custom:difluid-profile-editor" });
  el.hass = makeHass(be);
  await flush();
  await flush();
  const chips = () => [...el.shadowRoot.innerHTML.matchAll(/<span class="chip"[^>]*>([^<]*)<\/span>/g)].map((m) => m[1]);
  assert.ok(el._preview && el._preview.auto_stop_target === true);
  let c = chips();
  // The tile's wording (1 : x).
  assert.ok(c.some((t) => t.includes("1 : 3") && t.includes("Target weight")), c.join(" | "));
  el._preview = { ...el._preview, auto_stop_target: false };
  el._html = null;
  el._render();
  c = chips();
  assert.ok(c.some((t) => t.includes("1 : 3")), c.join(" | "));
  assert.ok(!c.some((t) => t.includes("Target weight")), c.join(" | "));
  scenarios++;
}

// 26. 1.0.0b3: with a stop switch the last phase's ≥ weight/ratio exit
// ends the shot: a note at that exit (not at an lte/flow exit or in an
// earlier phase) and the end chip shows the profile's own target instead
// of the generic target weight. Without a stop switch neither.
{
  const be = makeBackend();
  be.store.u1.draft = JSON.parse(JSON.stringify(MINE));
  be.store.u1.draft.phases[2].duration = 120;
  be.store.u1.draft.phases[2].targets.push({ type: "flow", operator: "lte", value: 1 });
  be.store.u1.draft.phases[0].targets = [{ type: "volumetric", operator: "gte", value: 2 }];
  const orig = be.callWS.bind(be);
  be.stopSwitch = true;
  be.callWS = async (msg) => {
    const res = await orig(msg);
    return res && typeof res === "object" && "auto_stop_target" in res ? { ...res, stop_switch: be.stopSwitch } : res;
  };
  const el = new Editor();
  el._width = 900;
  el.setConfig({ type: "custom:difluid-profile-editor" });
  el.hass = makeHass(be);
  await flush();
  await flush();
  const notes = () => {
    const out = [];
    for (const ph of el._draft.phases) {
      el._open = ph.uid;
      el._html = null;
      el._render();
      out.push((el.shadowRoot.innerHTML.match(/data-role="ends-shot"/g) || []).length);
    }
    return out;
  };
  const chips = () => [...el.shadowRoot.innerHTML.matchAll(/<span class="chip"[^>]*>([^<]*)<\/span>/g)].map((m) => m[1]);
  assert.deepEqual(notes(), [0, 0, 1]);
  assert.match(el.shadowRoot.innerHTML, /data-role="ends-shot">Ends the shot. Without a target in the last phase the shot is stopped by hand.</);
  let c = chips();
  assert.ok(c.some((t) => t.includes("Target 1 : 3")), c.join(" | "));
  assert.ok(!c.some((t) => t.includes("Target weight")), c.join(" | "));
  assert.ok(c.some((t) => t.includes("≤ 1 g/s")), c.join(" | ")); // the lte flow exit stays a phase exit
  // Without a stop switch: no note, the exit is a phase exit again.
  be.stopSwitch = false;
  el._stopSwitch = false;
  el._preview = { ...el._preview, stop_switch: false };
  assert.deepEqual(notes(), [0, 0, 0]);
  c = chips();
  assert.ok(!c.some((t) => t.includes("Target 1 : 3")), c.join(" | "));
  scenarios++;
}

// 27. 1.0.0b4: an own profile without a stop exit is stopped by hand: the
// preview (server: manual_stop) draws no "Target weight" even while the
// auto-stop has a target; the preview request names the loaded profile
// (a built-in's draft keeps the built-in's stop at the Brew Ratio).
{
  const be = makeBackend();
  be.store.u1.draft = JSON.parse(JSON.stringify(MINE));
  be.store.u1.draft.phases[2].targets = [];
  be.store.u1.draft.phases[2].duration = 120;
  be.store.u1.draft.x_params = [{ key: "p_fullen_power", phase: 0, field: "power" }];
  const orig = be.callWS.bind(be);
  be.callWS = async (msg) => {
    const res = await orig(msg);
    if (res && typeof res === "object" && res.preview && typeof res.preview === "object" && !res.preview.phases) return res;
    if (res && typeof res === "object" && "auto_stop_target" in res) {
      const def = res.preview || res.profile;
      const own = msg.type.endsWith("/profile/get") ? !res.builtin : msg.profile_id !== "blooming";
      if (def) def.manual_stop = own && !def.phases[def.phases.length - 1].targets.some((t) => t.operator === "gte" && t.type !== "flow");
    }
    return res;
  };
  const el = new Editor();
  el._debounceMs = 0;
  el._width = 900;
  el.setConfig({ type: "custom:difluid-profile-editor" });
  el.hass = makeHass(be);
  await flush();
  await flush();
  const chips = () => [...el.shadowRoot.innerHTML.matchAll(/<span class="chip"[^>]*>([^<]*)<\/span>/g)].map((m) => m[1]);
  assert.ok(el._preview.auto_stop_target === true && el._preview.profile.manual_stop === true);
  // A visible line says it is stopped by hand.
  assert.match(el.shadowRoot.innerHTML, /<p class="hint" data-role="manual-stop">Stopped by hand: the last phase has no target \(Weight ≥ or Ratio ≥\).<\/p>/);
  assert.ok(!chips().some((t) => t.includes("Target weight")), chips().join(" | "));
  // An edit fetches the preview with the profile's id.
  el._act("set", { uid: el._draft.phases[0].uid, field: "duration" }, 9);
  await flush();
  await flush();
  assert.equal(lastOf(be, "profile/preview").profile_id, "u1");
  assert.ok(!chips().some((t) => t.includes("Target weight")), chips().join(" | "));
  // The built-in Blooming (same open last phase without exits): it stops
  // at the Brew Ratio, "Target weight" stays.
  // A Weight ≥ exit in the last phase: the line goes.
  el._act("add-exit", { uid: el._draft.phases[2].uid });
  await flush();
  assert.equal(el._draft.phases[2].targets[0].raw.type, "volumetric");
  assert.doesNotMatch(el.shadowRoot.innerHTML, /data-role="manual-stop"/);
  // Built-in (read-only): no such line.
  el._act("choose", {}, "blooming");
  el._act("switch-discard"); // the duration edit
  await flush();
  await flush();
  assert.equal(el._loaded.id, "blooming");
  assert.ok(chips().some((t) => t.includes("Target weight")), chips().join(" | "));
  assert.doesNotMatch(el.shadowRoot.innerHTML, /data-role="manual-stop"/);
  scenarios++;
}

// 28. 1.0.0b4 "New": an own profile from scratch. Empty (no phase), a free
// name ("New profile", numbered against the list), shown in the chooser
// as not saved; Save is disabled until it has a phase and the validation
// names the missing phase at the phase list; Save stores it with
// profile/save without an id; unsaved changes ask first as a profile
// change does. Icon only in the phone layout.
{
  const { el, be, html } = await makeEditor();
  be.store.np = { id: "np", label: "New profile", name: "New profile", builtin: false, revision: "rp", draft: { label: "New profile", x_format: 2, phases: [{ name: "a", duration: 5, pump: 100 }] }, recipes: [] };
  await el._loadList(false);
  assert.match(html(), /data-action="new"[^>]*>[\s\S]*?<span>New<\/span>/);
  const n = be.calls.length;
  el._act("new");
  await flush();
  await flush();
  assert.ok(!be.calls.slice(n).some((c) => /profile\/(save|duplicate)/.test(c.type)), "nothing stored yet");
  assert.equal(el._draft.phases.length, 0);
  assert.equal(el._draft.data.label, "New profile 2", "free name");
  assert.match(html(), /<option value="__new__" selected>New profile 2 \(not saved yet\)<\/option>/);
  assert.match(html(), /<button class="btn primary" data-action="save" disabled>/);
  assert.doesNotMatch(html(), /data-action="duplicate"|data-action="delete"/);
  assert.match(html(), /At least one phase/);
  el._act("save");
  await flush();
  assert.ok(!be.calls.slice(n).some((c) => c.type.endsWith("/profile/save")), "no save without a phase");
  // A phase: Save is possible and stores a new profile.
  el._act("add-phase");
  await flush();
  await flush();
  assert.match(html(), /<button class="btn primary" data-action="save">/);
  el._act("save");
  await flush();
  await flush();
  const saved = lastOf(be, "profile/save");
  assert.equal(saved.profile_id, null);
  assert.equal(saved.profile.label, "New profile 2");
  assert.equal(saved.profile.phases.length, 1);
  assert.ok(el._loaded.id && el._loaded.id.startsWith("new"));
  assert.match(html(), new RegExp(`<option value="${el._loaded.id}" selected>New profile 2</option>`));
  // Unsaved changes: "New" asks first (the profile change's question).
  el._act("label", {}, "Changed");
  el._act("new");
  assert.match(html(), /data-kind="switch"/);
  assert.match(html(), /Discard them and start a new profile\?/);
  el._act("switch-keep");
  assert.equal(el._draft.data.label, "Changed");
  el._act("new");
  el._act("switch-discard");
  await flush();
  assert.equal(el._draft.phases.length, 0);
  // A new, untouched profile: choosing another one asks nothing.
  el._act("choose", {}, "u1");
  await flush();
  await flush();
  assert.equal(el._loaded.id, "u1");
  // German; phone layout: icon only.
  const de = await makeEditor({ language: "de", width: 390 });
  assert.match(de.html(), /data-action="new" aria-label="Neu"/);
  assert.doesNotMatch(de.html(), /<span>Neu<\/span>/);
  de.el._act("new");
  await flush();
  assert.equal(de.el._draft.data.label, "Neues Profil");
  assert.match(de.html(), /Mindestens eine Phase/);
  assert.doesNotMatch(de.html(), /data-role="manual-stop"/, "no phase yet: no line");
  de.el._act("add-phase");
  await flush();
  assert.match(de.html(), /data-role="manual-stop">Stopp von Hand: Die letzte Phase hat kein Ziel \(Gewicht ≥ oder Ratio ≥\).</);
  // Theme tokens only (no literal colours) in the editor's styles.
  const css = (Editor.styles || "");
  assert.doesNotMatch(css, /#[0-9a-f]{3,6}\b|rgba?\(/i);
  scenarios++;
}

console.log(`card profile editor: ${scenarios} scenarios OK`);
