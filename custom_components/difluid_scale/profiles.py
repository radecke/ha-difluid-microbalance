"""Pump profiles (0.7.0): a GaggiMate profile subset, built-ins, executor.

Pure maths and validation, no HA imports (like ``throttle_model``).

Format: a SUBSET of the GaggiMate profile JSON
(https://docs.gaggimate.eu/docs/profiles/, fields as parsed by
``src/display/models/profile.h``). Stage 1 has no pressure sensor: the only
control variable is the pump power (% of the pump entity's maximum, see
``PowerGrid``), the only feedback the scale (cup weight, scale flow g/s,
which lags the pump by ~1-1.5 s plus its 2 s flow window).

Profile: ``label`` (required, the name; unique, case-insensitive),
``type`` ("standard" | "pro", default "pro"), ``description``,
``temperature`` (accepted, ignored: no temperature control), ``phases``
(required, 1-PHASES_MAX). Phase: ``name``, ``valve`` (must be 1 or absent: the machine's
three-way valve is not controllable; 0 is rejected), ``duration``
(required, the phase's maximum in s), ``temperature`` (ignored), ``pump``
(required), ``transition`` ``{type: instant|linear|ease-in|ease-out|
ease-in-out, duration, target: "time"}``, ``targets`` ``[{type, operator:
gte|lte (default gte), value}]``.

``pump`` as a number = power in PROFILE % (0-100, scaled onto the pump's
usable range, see Power below). As an object ``{"target": "flow", "flow":
g/s}`` = closed loop on the SCALE flow (slow controller, below);
``{"target": "pause"}`` (1.0.0b2) = a pause: pump off, the valve stays
closed (the pressure stays in the puck; a GO's valve follows the brew
switch, not the pump). ``{"target": "pressure"}``, target types ``pressure`` and
``pumped`` and transitions on ``volumetric``/``pumped`` are rejected with a
clear error (they need a pressure sensor or a pumped-volume measurement;
reserved for stage 2). Target types: ``volumetric`` (cup weight, g, net as
the scale shows it), ``flow`` (scale flow, g/s), ``ratio`` (x the brew's
dose, converted to a weight when the dose is known, else that target is
ignored and reported; GaggiMate's parser has it too: ``TARGET_TYPE_RATIO``).
Weight and flow targets count only when met for TARGET_HOLD (1 s) on end:
pump vibration moves an empty cup by 0.1-1.0 g. Flow targets count only
after the first drops (DROP_GRAMS held DROP_HOLD, the first-drop rule of
the brew metrics): before them the scale flow is ~0. Unknown fields are
kept on export (round trip) but ignored. Custom extensions start with
``x_``; ``x_throttle`` is reserved for the built-in "Zielzeit" (the 0.6.0
throttle, decision 0052).

Execution (``ProfileRun``): t = shot time (s since the pump relay went on,
monotonic). A phase ends when its duration has elapsed OR the first of its
targets is met (targets that need the scale are skipped without scale
data). After the last phase the pump goes back to 100 %: profiles only
shape a shot, the shot is ended by the auto-stop (or by hand).

Stop exits (1.0.0b3, ``stop_exits``): the ``gte`` weight and ratio exits
of the LAST phase are the shot's target, not a phase end: the auto-stop
stops the shot there (predictively, with its learned overshoot) instead
of at the global target ratio; with both, the first reached (the
smallest weight for the brew's dose) wins (``stop_target``). A ratio exit
needs the dose; without one there is no target (1.0.0b9: no fixed target
yield any more; the auto-stop reports ``no_target``). While a stop
switch is configured (``ProfileRun(stop_exits_end_shot=True)``) these
exits do not end the last phase: the phase keeps its power until the
auto-stop cuts (or its duration ends it). Without a stop switch nothing
stops the shot, and they end the phase as before (then 100 %). ``lte``
exits and flow exits of the last phase end only the phase, as any exit.
Up to 1.0.0b2 a weight/ratio exit of the last phase only ended the phase:
the pump went on at 100 % to the global Brew Ratio.

Stop by hand (1.0.0b4, ``manual_stop``): an OWN profile whose last phase
has no stop exit is stopped by hand. The auto-stop has no target for its
shots (the Brew Ratio does not apply), the global Brew
Ratio (and a bean's or recipe's ratio) does not apply to it, and the
previews draw no target weight. The pump does what the profile says; after
the last phase's maximum duration it goes back to 100 % as for any profile
and nothing ends the shot but the user (or the pump switch's own limits).
Built-in profiles have no stop exits and keep stopping at the Brew Ratio. A duplicated built-in gets a stop exit (``with_stop_exit``,
ratio >= the target ratio; none while the ratio is off) so the copy stops
as the original did. A GaggiMate top-level ``ratio`` target of an own
profile (up to 1.0.0b3 only the starting value of a bean's ratio) becomes
such an exit of its last phase, adjustable in the recipe
(``lift_top_ratio``, on import and when a stored profile loads; an exit the
phase already has wins). The import refuses a value outside 0.5-5 or a full
last phase; a stored profile keeps such an entry (warned, stopped by hand).

Format marker (1.0.0b2, ``x_format``): definitions with ``x_format: 2``
are in the current format, where a numeric 0 means 0 % of the usable range
(the pump minimum, below) and a pause is only ``{"target": "pause"}``.
Definitions without the marker (or ``x_format: 1``) are LEGACY: GaggiMate
exports and profiles stored or exported before 1.0.0b2; their numeric
``pump: 0`` was a pump-off bloom and is read as a pause. ``parse_profile``
converts a legacy definition (0 -> pause object) and stamps ``x_format:
2``, so the stored and exported JSON carries the marker; the profile
editor always sends the current format.

Power (1.0.0b2, decision 0056): a profile power p (0-100 %) is put on the
pump as ``F + p / 100 x (100 - F)`` (``pump_power``), F = the *pump
minimum* setting (physical % of the pump entity's maximum, measured: the
lowest power at which the pump still delivers; 0 = not measured, then
profiles act 1:1). So 0 % is F, never below it; only a pause turns the
pump off. The power stays clamped to [F, 100] physical. A transition
interpolates in profile % from the power commanded at the phase start to
the phase's power (``linear``/``ease-*`` over ``transition.duration``;
``instant``/0 s: at once) and then maps it (the map is affine, so this is
the same as interpolating the mapped values); a transition into a pause
runs to 0 % (F) and turns the pump off at its end, one out of a pause
starts at 0 % (F).

Flow phases: the start power is the learned pump model's prediction for
the target flow (``model_power``: the model in PROFILE %, flow ~ 0 at
0 % = F, the result mapped with ``pump_power``; only
once the model has learned at least one step and the scale shows a flow),
else the power commanded before (after a pause: 100 %). The
transition runs to that start power; then the controller corrects at most
once per FLOW_WAIT (the scale's flow window must hold only frames from
after the last power change plus the pump/puck lag, the same principle as
the throttle, decision 0052), by a partial relative step through the
pump model, bounded by FLOW_STEP_MAX profile % points and clamped to
0-100 % (= [F, 100] physical). At F = 0 a flow phase may go down to 0
physical (the pump stalls briefly before the controller raises it). Gains
are UNTUNED starting values, chosen in the simulation only
(``tests/throttle_sim.py``), never on a machine. Before the first drops
(DROP_GRAMS held DROP_HOLD, the first-drop rule) the start power is held.

``Profile.first_drop_deadline``: shot time (s) after which "no coffee" is
plausible, for "no coffee -> abort" automations (see the property).
"""

from __future__ import annotations

import copy
import logging
import dataclasses
from dataclasses import dataclass, field
import hashlib
import json
import math
import re
from typing import Any
import unicodedata

from .brew import FIRST_DROP_GRAMS, FIRST_DROP_SUSTAIN
from .stop_model import FLOW_WINDOW
from .throttle_model import (  # noqa: F401 - pump_power/profile_percent re-exported
    POWER_MAX,
    PowerGrid,
    ThrottleModel,
    model_power,
    profile_percent,
    pump_power,
)

# ------------------------------------------------------------------ format

TYPE_STANDARD = "standard"
TYPE_PRO = "pro"
PROFILE_TYPES = (TYPE_STANDARD, TYPE_PRO)
TRANSITION_INSTANT = "instant"
TRANSITION_LINEAR = "linear"
TRANSITION_EASE_IN = "ease-in"
TRANSITION_EASE_OUT = "ease-out"
TRANSITION_EASE_IN_OUT = "ease-in-out"
TRANSITIONS = (
    TRANSITION_INSTANT,
    TRANSITION_LINEAR,
    TRANSITION_EASE_IN,
    TRANSITION_EASE_OUT,
    TRANSITION_EASE_IN_OUT,
)
_LOGGER = logging.getLogger(__name__)

TARGET_VOLUMETRIC = "volumetric"
TARGET_FLOW = "flow"
TARGET_RATIO = "ratio"
TARGET_TYPES = (TARGET_VOLUMETRIC, TARGET_FLOW, TARGET_RATIO)
# Need a pressure sensor / a pumped-volume measurement: stage 2.
TARGET_TYPES_STAGE2 = ("pressure", "pumped")
OPERATOR_GTE = "gte"
OPERATOR_LTE = "lte"
OPERATORS = (OPERATOR_GTE, OPERATOR_LTE)
PUMP_TARGET_FLOW = "flow"
# A pause (1.0.0b2): pump off, the valve stays closed.
PUMP_TARGET_PAUSE = "pause"
# Format marker (1.0.0b2, module doc): 2 = numeric 0 is 0 % of the usable
# range (the pump minimum); absent/1 = legacy, numeric 0 is a pause.
X_FORMAT = "x_format"
FORMAT_LEGACY = 1
FORMAT_CURRENT = 2

X_THROTTLE = "x_throttle"
# An imported profile's stable id in the library's store (0.9.0).
X_ID = "x_id"
THROTTLE_TARGET_TIME = "target_time"

LABEL_MAX = 60
PHASES_MAX = 20
TARGETS_MAX = 8
DURATION_MAX = 600.0  # s
FLOW_TARGET_MAX = 10.0  # g/s, no espresso pours more
WEIGHT_TARGET_MAX = 500.0  # g
RATIO_TARGET_MAX = 20.0
# Not allowed as a label: states a select or a template yields otherwise.
# x_params of own profiles (1.0.0): the adjustable values a recipe stores.
X_PARAMS = "x_params"
OWN_PARAMS_MAX = 64
OWN_PARAM_RE = re.compile(r"^p_[a-z0-9_]{1,48}$")
PARAM_FIELD_POWER = "power"
PARAM_FIELD_FLOW = "flow"
PARAM_FIELD_DURATION = "duration"
_TARGET_FIELD_RE = re.compile(r"^targets\[(\d)\]\.value$")
TARGET_MAX: dict[str, float] = {
    TARGET_VOLUMETRIC: WEIGHT_TARGET_MAX,
    TARGET_FLOW: FLOW_TARGET_MAX,
    TARGET_RATIO: RATIO_TARGET_MAX,
}

# Error codes of the field checks (``ProfileError.code``): the editor
# words them in the user's language, with ``ProfileError.params``.
CODE_INVALID = "invalid"
CODE_REQUIRED = "required"
CODE_NUMBER = "number"
CODE_RANGE = "range"
CODE_CHOICE = "choice"
CODE_TYPE = "type"
CODE_TOO_LONG = "too_long"
CODE_TOO_MANY = "too_many"
CODE_TOO_FEW = "too_few"
CODE_RESERVED = "reserved"
CODE_TAKEN = "taken"
CODE_STAGE2 = "stage2"
CODE_PARAM = "param"

RESERVED_LABELS = frozenset({"", "none", "unknown", "unavailable"})

# Built-in profile ids (0.7.0b5; the select options, translated through
# the select's state translations; stored and exported as these).
PROFILE_STANDARD = "standard"
PROFILE_SOFT_PI = "soft_preinfusion"
PROFILE_BLOOMING = "blooming"
PROFILE_ALLONGE = "allonge"
PROFILE_LEVER = "lever"
PROFILE_TARGET_TIME = "target_time"

# Their German labels up to 0.7.0b4: still accepted wherever a profile is
# named (services, stored data, bean profiles), reserved for imports.
LEGACY_LABELS: dict[str, str] = {
    "Standard": PROFILE_STANDARD,
    "Sanfte Vorbrühung": PROFILE_SOFT_PI,
    "Blooming": PROFILE_BLOOMING,
    "Allongé": PROFILE_ALLONGE,
    "Hebel-Annäherung": PROFILE_LEVER,
    "Zielzeit": PROFILE_TARGET_TIME,
}

# Display names (en/de) of the built-in profiles; the same as the select's
# state translations in strings.json / translations (a test keeps them
# equal) and the brew card's table.
BUILTIN_NAMES: dict[str, dict[str, str]] = {
    PROFILE_STANDARD: {"en": "Standard", "de": "Standard"},
    PROFILE_SOFT_PI: {"en": "Soft preinfusion", "de": "Sanfte Vorbrühung"},
    PROFILE_BLOOMING: {"en": "Blooming", "de": "Blooming"},
    PROFILE_ALLONGE: {"en": "Allongé", "de": "Allongé"},
    PROFILE_LEVER: {"en": "Lever approximation", "de": "Hebel-Annäherung"},
    PROFILE_TARGET_TIME: {"en": "Target time", "de": "Zielzeit"},
}

# Phase names of the built-in profiles: stable keys in the definition (the
# phase name in records, live data and the ``running_phase`` attribute),
# shown translated.
PHASE_NAMES: dict[str, dict[str, str]] = {
    "brew": {"en": "Brew", "de": "Bezug"},
    "preinfusion": {"en": "Preinfusion", "de": "Vorbrühung"},
    "fill": {"en": "Fill", "de": "Füllen"},
    "bloom": {"en": "Bloom", "de": "Blooming"},
    "flow": {"en": "Flow", "de": "Fluss"},
    "peak": {"en": "Peak", "de": "Spitze"},
    "decline": {"en": "Decline", "de": "Abfall"},
}


def language_of(language: str | None) -> str:
    """"de" for German, else "en" (the languages the names exist in)."""
    return "de" if str(language or "").lower().startswith("de") else "en"


def builtin_id(label: str | None) -> str | None:
    """The built-in profile id for an id or a pre-0.7.0b5 German label
    (case-insensitive), else None."""
    if label is None:
        return None
    key = label_key(label)
    if key in BUILTIN_NAMES:
        return key
    return next((v for k, v in LEGACY_LABELS.items() if label_key(k) == key), None)


def reserved_label(label: str) -> bool:
    """Not allowed for an imported profile (case-insensitive): a built-in's
    id, its pre-0.7.0b5 German label or its name in a shipped language
    (en, de) — an import may not look like a built-in in the select."""
    key = label_key(label)
    if builtin_id(label) is not None:
        return True
    return any(label_key(n) == key for names in BUILTIN_NAMES.values() for n in names.values())


def display_name(label: str, language: str | None) -> str:
    """A profile's name in ``language``: built-ins translated (also by
    their old label), imported ones as they are."""
    pid = builtin_id(label)
    return BUILTIN_NAMES[pid][language_of(language)] if pid else label


def phase_display_name(profile: Profile, name: str, language: str | None) -> str:
    """A phase name in ``language``: built-in phase keys translated,
    imported names as they are."""
    if profile.builtin and name in PHASE_NAMES:
        return PHASE_NAMES[name][language_of(language)]
    return name

# -------------------------------------------------------- flow controller
#
# All UNTUNED (simulation only, see the module docstring).
#
# A power change reaches the cup after the pump's and the puck's lag (~1 to
# 1.5 s at this machine class, not measured on the target machine) and the
# scale's flow is a Theil-Sen slope over FLOW_WINDOW (2 s): only from
# FLOW_WINDOW + FLOW_LAG after a change does the flow window hold nothing
# from before it. A correction earlier would act on a flow that does not
# show the last change yet (the loop would overshoot).
FLOW_LAG = 1.5  # s
FLOW_WAIT = FLOW_WINDOW + FLOW_LAG
# Share of the relative error corrected per step (1 = all at once).
FLOW_GAIN = 0.7
# Largest change per correction (% points).
FLOW_STEP_MAX = 15.0
# The scale flow's noise (2 s Theil-Sen on 0.1 g steps): smaller errors are
# not corrected (a tolerance, not a delay).
FLOW_TOLERANCE = 0.1  # g/s
# Below this flow no relative correction is possible: raise by a step.
FLOW_MIN = 0.2  # g/s
# First drops (the brew metrics' rule): the cup weight at least DROP_GRAMS
# for DROP_HOLD s. Before, the flow controller holds and flow exits wait.
DROP_GRAMS = FIRST_DROP_GRAMS  # 1.5 g
DROP_HOLD = FIRST_DROP_SUSTAIN  # 1 s
# A weight or flow target counts when met on every update for this long:
# pump vibration moves an empty cup by 0.1-1.0 g (a noise filter, the same
# 1 s the first-drop rule holds; not a delay of the profile's own choice).
TARGET_HOLD = 1.0  # s
X_FIRST_DROP_DEADLINE = "x_first_drop_deadline"
# Added to the first drop deadline: scale delay (~0.5 s), the 1 s hold of
# the first-drop rule and BLE frame gaps.
DEADLINE_BUFFER = 3.0  # s

EXIT_DURATION = "duration"
EXIT_END = "end"


class ProfileError(ValueError):
    """An invalid profile; ``str(err)`` is the English reason, ``path``
    the field (e.g. ``phases[2].duration``, "" for the whole profile),
    ``code`` its kind (``CODE_*``) with ``params`` (e.g. min/max)."""

    def __init__(
        self,
        message: str,
        path: str = "",
        code: str = CODE_INVALID,
        params: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.path = path
        self.code = code
        self.params = params or {}

    def as_dict(self) -> dict[str, Any]:
        """For the websocket (the editor)."""
        return {"path": self.path, "code": self.code, "message": str(self), "params": self.params}


# ------------------------------------------------------------------ model


@dataclass(frozen=True)
class Target:
    """A phase exit condition."""

    type: str
    operator: str
    value: float

    def met(self, value: float) -> bool:
        """The measured ``value`` meets it."""
        if self.operator == OPERATOR_LTE:
            return value <= self.value
        return value >= self.value


@dataclass(frozen=True)
class Phase:
    """One phase: a power (``power``) or a flow target (``flow``)."""

    name: str
    duration: float
    power: float | None
    flow: float | None
    transition: str
    transition_duration: float
    targets: tuple[Target, ...]
    # A pause (1.0.0b2, ``{"target": "pause"}``): pump off. ``power`` is
    # 0.0 then, but only this flag means "off" (a power of 0 % is the pump
    # minimum).
    pause: bool = False


def legacy_format(data: Any) -> bool:
    """A definition without the current format marker (module doc)."""
    return not (isinstance(data, dict) and data.get(X_FORMAT) == FORMAT_CURRENT)


def to_current_format(data: Any) -> Any:
    """A legacy definition in the current format (module doc): numeric
    ``pump: 0`` -> ``{"target": "pause"}`` (an ``x_params`` entry for that
    phase's power is dropped: a pause has none), ``x_format: 2`` stamped.
    Anything that is not a legacy definition object comes back as it is
    (an invalid marker is left for the validation to report)."""
    if not isinstance(data, dict) or X_FORMAT in data and data[X_FORMAT] not in (
        FORMAT_LEGACY,
    ):
        return data
    out = dict(data)
    phases = out.get("phases")
    paused: set[int] = set()
    if isinstance(phases, list):
        converted = []
        for i, ph in enumerate(phases):
            if (
                isinstance(ph, dict)
                and not isinstance(ph.get("pump"), bool)
                and isinstance(ph.get("pump"), (int, float))
                and ph["pump"] == 0
            ):
                ph = {**ph, "pump": {"target": PUMP_TARGET_PAUSE}}
                paused.add(i)
            converted.append(ph)
        out["phases"] = converted
    params = out.get(X_PARAMS)
    if paused and isinstance(params, list):
        # A pause has no power: only its "power" parameters go, the
        # profile's other adjustable values stay.
        out[X_PARAMS] = [
            p for p in params
            if not (
                isinstance(p, dict) and p.get("field") == PARAM_FIELD_POWER
                and p.get("phase") in paused and not isinstance(p.get("phase"), bool)
            )
        ]
    out[X_FORMAT] = FORMAT_CURRENT
    return out


@dataclass(frozen=True)
class OwnParam:
    """An adjustable value of an own profile (``x_params``, 1.0.0): the
    recipe stores a value under ``key`` for ``field`` of phase ``phase``
    (its index)."""

    key: str
    phase: int
    field: str


@dataclass(frozen=True)
class Profile:
    """A validated profile; ``raw`` is the JSON it came from (round trip)."""

    label: str
    type: str
    description: str
    phases: tuple[Phase, ...]
    throttle: str | None = None
    builtin: bool = False
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)
    deadline_override: float | None = None
    # Stable identity (0.9.0): a built-in's id; an imported profile's id is
    # given by the library (``ProfileLibrary.add``) and kept when a profile
    # of the same label is imported over it. References (bean memory,
    # recipes) use it, not the label.
    id: str = field(default="", compare=False)
    # The settings this profile is shaped by and a recipe stores for it
    # (0.9.0, ``BUILTIN_PARAMS``): keys of ``PARAMS``; for own profiles
    # (1.0.0) the keys of ``own_params``.
    # Own profiles (1.0.0): their ``x_params`` entries (keys in
    # ``x_params``); built-ins have none (theirs are global settings).
    x_params: tuple[str, ...] = field(default=(), compare=False)
    own_params: tuple[OwnParam, ...] = field(default=(), compare=False)

    @property
    def has_bloom(self) -> bool:
        """A pause phase (pump off, 1.0.0b2: ``{"target": "pause"}``)."""
        return any(p.pause for p in self.phases)

    @property
    def first_drop_deadline(self) -> float | None:
        """Shot time (s) after which "no coffee" is plausible (module doc).

        The first phase with a weight exit (``gte``): its maximum end, plus
        the next phase's transition, plus any 0 % phases right after it
        (pause phases, drops may come during a pause) and the transition
        out of them,
        plus DEADLINE_BUFFER (scale lag and the 1 s hold). None if no phase
        has a weight exit, or if up to it everything runs at 100 % and no
        pause follows: then the profile does not delay the first drops
        compared to a shot without profile (consumers keep their default).
        ``x_first_drop_deadline`` overrides it. The last phase's stop exits
        (1.0.0b3, ``stop_exits``) end the shot, not the wait for the first
        drops: they never count here."""
        if self.deadline_override is not None:
            return self.deadline_override
        phases = self.phases
        i = next(
            (
                k
                for k, p in enumerate(phases[:-1])
                if any(
                    t.type in (TARGET_VOLUMETRIC, TARGET_RATIO) and t.operator == OPERATOR_GTE
                    for t in p.targets
                )
            ),
            None,
        )
        if i is None:
            return None
        start = sum(p.duration for p in phases[:i])
        end = start + phases[i].duration
        j = i + 1
        paused = False
        while j < len(phases) and phases[j].pause:
            end += _transition_time(phases[j]) + phases[j].duration
            paused = True
            j += 1
        if j < len(phases):
            end += _transition_time(phases[j])
        full = all(p.power is not None and p.power >= POWER_MAX for p in phases[: i + 1])
        if full and not paused:
            return None
        return round(end + DEADLINE_BUFFER, 1)

    @property
    def key(self) -> str:
        """Case-insensitive identity."""
        return label_key(self.label)

    def to_json(self) -> dict[str, Any]:
        """The profile as GaggiMate-style JSON (unknown fields kept)."""
        return copy.deepcopy(self.raw)

    @property
    def revision(self) -> str:
        """Short hash of the definition: changes when a profile of the same
        label is imported over it (the profile preview refetches on it)."""
        text = json.dumps(self.raw, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def stop_exits(profile: Profile | None) -> tuple[Target, ...]:
    """The exits that end the shot (module doc, 1.0.0b3): the ``gte``
    weight and ratio exits of the last phase, in their order; () for none."""
    if profile is None or not profile.phases:
        return ()
    return tuple(
        t
        for t in profile.phases[-1].targets
        if t.type in (TARGET_VOLUMETRIC, TARGET_RATIO) and t.operator == OPERATOR_GTE
    )


def manual_stop(profile: Profile | None) -> bool:
    """The profile is stopped by hand (module doc, 1.0.0b4): an own
    profile without stop exits. False for a built-in and for None."""
    return profile is not None and not profile.builtin and not stop_exits(profile)


def with_stop_exit(data: dict[str, Any], ratio: float) -> dict[str, Any]:
    """A copy of definition ``data`` (a duplicated built-in, 1.0.0b4) whose
    last phase ends the shot as the built-in did: a ``ratio gte <ratio>``
    exit, marked adjustable in the recipe (an ``x_params`` entry with a new
    key). With the target ratio off (``ratio`` <= 0) nothing is added: the
    copy is stopped by hand (user decision 2026-11-28). Nothing is added
    either when the last phase already has a stop exit or no room for
    another exit (TARGETS_MAX)."""
    out = copy.deepcopy(data)
    phases = out.get("phases")
    if ratio is None or ratio <= 0:
        return out
    if not isinstance(phases, list) or not phases or not isinstance(phases[-1], dict):
        return out
    last = phases[-1]
    targets = last.get("targets")
    targets = list(targets) if isinstance(targets, list) else []
    if _has_stop_exit(targets) or len(targets) >= TARGETS_MAX:
        return out
    value = min(RATIO_TARGET_MAX, float(ratio))
    targets.append({"type": TARGET_RATIO, "operator": OPERATOR_GTE, "value": round(value, 2)})
    last["targets"] = targets
    params = out.get(X_PARAMS)
    params = list(params) if isinstance(params, list) else []
    params.append(
        {"phase": len(phases) - 1, "field": f"targets[{len(targets) - 1}].value"}
    )
    out[X_PARAMS] = params
    return assign_param_keys(out)


def _has_stop_exit(targets: list[Any]) -> bool:
    """Raw exits (JSON) contain a ``gte`` weight or ratio exit."""
    return any(
        isinstance(t, dict)
        and t.get("type") in (TARGET_VOLUMETRIC, TARGET_RATIO)
        and t.get("operator", OPERATOR_GTE) == OPERATOR_GTE
        for t in targets
    )


# The range a top-level ratio had as the bean ratio's starting value up to
# 1.0.0b3 (``beans._ratio_ok``, the target ratio number's 0.5-5).
TOP_RATIO_MIN = 0.5
TOP_RATIO_MAX = 5.0

# ``lift_top_ratio`` outcomes besides a lifted one.
TOP_RATIO_NONE = "none"  # no top-level gte ratio entry
TOP_RATIO_LIFTED = "lifted"  # now the last phase's exit (adjustable)
TOP_RATIO_PHASE_WINS = "phase_wins"  # the last phase had a stop exit
TOP_RATIO_INVALID = "invalid"  # not a number in TOP_RATIO_MIN-MAX: kept
TOP_RATIO_FULL = "full"  # last phase has TARGETS_MAX exits: kept
TOP_RATIO_PARAMS_FULL = "params_full"  # OWN_PARAMS_MAX x_params: kept


def _is_top_ratio(t: Any) -> bool:
    return (
        isinstance(t, dict)
        and t.get("type") == TARGET_RATIO
        and t.get("operator", OPERATOR_GTE) == OPERATOR_GTE
    )


def has_top_ratio(data: Any) -> bool:
    """The definition has a ``gte`` ratio target at the top level (a
    GaggiMate whole-profile target, ``lift_top_ratio``)."""
    if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
        return False
    return any(_is_top_ratio(t) for t in data["targets"])


def lift_top_ratio(data: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """A GaggiMate definition's top-level ratio target as a stop exit of
    its last phase (1.0.0b4, user decisions 2026-11-28). Up to 1.0.0b3 it
    was only the starting value of a bean's ratio for the profile.

    Returns (definition, outcome):
    - ``lifted``: ``ratio gte x`` appended to the last phase and marked
      adjustable in the recipe (an ``x_params`` entry with a new key); the
      top-level gte ratio entries are removed.
    - ``phase_wins``: the last phase already has a gte weight/ratio exit;
      that exit stays the target, the top-level ratio entries are removed.
    - ``invalid`` (the first such entry is no number in 0.5-5), ``full``
      (the last phase has TARGETS_MAX exits) or ``params_full`` (the
      profile has OWN_PARAMS_MAX recipe parameters: none of them is
      dropped for the new one): unchanged, nothing removed.
    - ``none``: no such entry, unchanged (the same object).
    Other top-level entries always stay (kept for the round trip, not
    evaluated). The import refuses ``invalid``/``full`` (``parse_profile(
    strict_top=True)``); a stored profile keeps them (stopped by hand)."""
    if not has_top_ratio(data):
        return data, TOP_RATIO_NONE
    first = next(t for t in data["targets"] if _is_top_ratio(t))
    value = first.get("value")
    phases = data.get("phases")
    last = phases[-1] if isinstance(phases, list) and phases else None
    targets = last.get("targets") if isinstance(last, dict) else None
    targets = list(targets) if isinstance(targets, list) else []
    rest = [t for t in data["targets"] if not _is_top_ratio(t)]

    def stripped() -> dict[str, Any]:
        out = copy.deepcopy(data)
        if rest:
            out["targets"] = copy.deepcopy(rest)
        else:
            out.pop("targets", None)
        return out

    if isinstance(last, dict) and _has_stop_exit(targets):
        return stripped(), TOP_RATIO_PHASE_WINS
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not TOP_RATIO_MIN <= value <= TOP_RATIO_MAX
        or not isinstance(last, dict)
    ):
        return data, TOP_RATIO_INVALID
    if len(targets) >= TARGETS_MAX:
        return data, TOP_RATIO_FULL
    params_in = data.get(X_PARAMS)
    if isinstance(params_in, list) and len(params_in) >= OWN_PARAMS_MAX:
        return data, TOP_RATIO_PARAMS_FULL
    out = stripped()
    last_out = out["phases"][-1]
    new_targets = list(last_out.get("targets") or [])
    new_targets.append({"type": TARGET_RATIO, "operator": OPERATOR_GTE, "value": round(float(value), 2)})
    last_out["targets"] = new_targets
    params = out.get(X_PARAMS)
    params = list(params) if isinstance(params, list) else []
    params.append({"phase": len(out["phases"]) - 1, "field": f"targets[{len(new_targets) - 1}].value"})
    out[X_PARAMS] = params
    return assign_param_keys(out), TOP_RATIO_LIFTED


def stop_param_keys(profile: Profile | None) -> list[str]:
    """The keys of an own profile's parameters (``x_params``) that hold the
    value of one of its stop exits (1.0.0b3): a recipe that changes them
    changes the shot's target."""
    exits = stop_exits(profile)
    if not exits or profile is None:
        return []
    last = len(profile.phases) - 1
    keys = []
    for param in profile.own_params:
        match = _TARGET_FIELD_RE.match(param.field)
        if param.phase != last or not match:
            continue
        n = int(match.group(1))
        if n < len(profile.phases[last].targets) and profile.phases[last].targets[n] in exits:
            keys.append(param.key)
    return keys


def stop_target(profile: Profile | None, dose: float | None) -> tuple[float, str] | None:
    """The cup weight (g) at which ``profile`` ends the shot for ``dose``
    and the exit type that gives it (``volumetric`` or ``ratio``): the
    smallest of its stop exits (a ratio exit x the dose). None: no stop
    exit, or only ratio exits and no dose (``dose`` None or <= 0)."""
    best: tuple[float, str] | None = None
    for target in stop_exits(profile):
        if target.type == TARGET_RATIO:
            if dose is None or dose <= 0:
                continue
            grams = target.value * dose
        else:
            grams = target.value
        if best is None or grams < best[0]:
            best = (grams, target.type)
    return best


def _transition_time(phase: Phase) -> float:
    if phase.transition == TRANSITION_INSTANT:
        return 0.0
    return phase.transition_duration


def label_key(label: str) -> str:
    """The case-insensitive identity of a label."""
    return str(label).strip().casefold()


def _num(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProfileError(f"{what} must be a number")
    value = float(value)
    if not math.isfinite(value):
        raise ProfileError(f"{what} must be a finite number")
    return value


class _Check:
    """Where parse errors go: raised at the first (``parse_profile``) or
    collected, each with its field path (``validate_profile``, the profile
    editor). The checks run in the same order either way, so the first
    collected error is the one ``parse_profile`` raises."""

    def __init__(self, collect: bool) -> None:
        self.collect = collect
        self.errors: list[ProfileError] = []

    def fail(self, path: str, message: str, code: str = CODE_INVALID, **params: Any) -> None:
        err = ProfileError(message, path=path, code=code, params=params)
        if not self.collect:
            raise err
        self.errors.append(err)

    def number(self, value: Any, what: str, path: str) -> float | None:
        """``value`` as a finite number, else an error (None)."""
        try:
            return _num(value, what)
        except ProfileError as err:
            self.fail(path, str(err), CODE_REQUIRED if value is None else CODE_NUMBER)
            return None


def _parse_target(raw: Any, where: str, path: str, chk: _Check) -> Target | None:
    if not isinstance(raw, dict):
        chk.fail(path, f"{where}: a target must be an object", CODE_TYPE)
        return None
    ok = True
    kind = raw.get("type")
    if kind in TARGET_TYPES_STAGE2:
        chk.fail(
            f"{path}.type",
            f"{where}: target type '{kind}' needs a pressure sensor "
            "(reserved for stage 2)",
            CODE_STAGE2,
        )
        ok = False
    elif kind not in TARGET_TYPES:
        chk.fail(
            f"{path}.type",
            f"{where}: unknown target type {kind!r} "
            f"(supported: {', '.join(TARGET_TYPES)})",
            CODE_CHOICE,
        )
        ok = False
    operator = raw.get("operator", OPERATOR_GTE)
    if operator not in OPERATORS:
        chk.fail(f"{path}.operator", f"{where}: operator must be 'gte' or 'lte'", CODE_CHOICE)
        ok = False
    value = chk.number(raw.get("value"), f"{where}: target value", f"{path}.value")
    if value is None:
        return None
    if not ok:
        return None
    high = TARGET_MAX[kind]
    if not 0.0 <= value <= high:
        chk.fail(
            f"{path}.value", f"{where}: {kind} target must be 0-{high:g}",
            CODE_RANGE, min=0.0, max=high,
        )
        return None
    return Target(kind, operator, value)


def _parse_phase(raw: Any, index: int, chk: _Check) -> Phase | None:
    base = f"phases[{index}]"
    where = f"phase {index + 1}"
    if not isinstance(raw, dict):
        chk.fail(base, f"{where} must be an object", CODE_TYPE)
        return None
    ok = True
    name = raw.get("name", f"Phase {index + 1}")
    if not isinstance(name, str):
        chk.fail(f"{base}.name", f"{where}: name must be a string", CODE_TYPE)
        name = ""
        ok = False
    name = name.strip() or f"Phase {index + 1}"
    where = f"phase {index + 1} ({name})"
    if "valve" in raw:
        valve = raw["valve"]
        if valve in (0, False):
            chk.fail(
                f"{base}.valve",
                f"{where}: valve 0 is not supported: the machine's valve is "
                "not controllable, only its normal brewing position (1)",
                CODE_CHOICE,
            )
            ok = False
        elif valve not in (1, True):
            chk.fail(f"{base}.valve", f"{where}: valve must be 1", CODE_CHOICE)
            ok = False
    duration = chk.number(raw.get("duration"), f"{where}: duration", f"{base}.duration")
    if duration is None:
        ok = False
    elif not 0.0 < duration <= DURATION_MAX:
        chk.fail(
            f"{base}.duration", f"{where}: duration must be > 0 and <= {DURATION_MAX:g} s",
            CODE_RANGE, min=0.0, max=DURATION_MAX, min_open=True,
        )
        ok = False
    pump = raw.get("pump")
    power: float | None = None
    flow: float | None = None
    pause = False
    if isinstance(pump, dict):
        target = pump.get("target", PUMP_TARGET_FLOW if "flow" in pump else None)
        if target == PUMP_TARGET_PAUSE:
            pause = True
            power = 0.0
        elif target == "pressure":
            chk.fail(
                f"{base}.pump",
                f"{where}: pump target 'pressure' needs a pressure sensor "
                "(reserved for stage 2)",
                CODE_STAGE2,
            )
            ok = False
        elif target != PUMP_TARGET_FLOW:
            chk.fail(
                f"{base}.pump", f"{where}: pump target must be 'flow' or 'pause'", CODE_CHOICE
            )
            ok = False
        else:
            flow = chk.number(pump.get("flow"), f"{where}: pump flow", f"{base}.pump.flow")
            if flow is None:
                ok = False
            elif not 0.0 < flow <= FLOW_TARGET_MAX:
                chk.fail(
                    f"{base}.pump.flow",
                    f"{where}: pump flow must be > 0 and <= {FLOW_TARGET_MAX:g} g/s",
                    CODE_RANGE, min=0.0, max=FLOW_TARGET_MAX, min_open=True,
                )
                ok = False
    elif pump is None:
        chk.fail(
            f"{base}.pump",
            f"{where}: pump is required (power %, a flow target or a pause)",
            CODE_REQUIRED,
        )
        ok = False
    else:
        power = chk.number(pump, f"{where}: pump", f"{base}.pump")
        if power is None:
            ok = False
        elif not 0.0 <= power <= POWER_MAX:
            chk.fail(
                f"{base}.pump", f"{where}: pump power must be 0-100 %",
                CODE_RANGE, min=0.0, max=POWER_MAX,
            )
            ok = False
    transition = TRANSITION_INSTANT
    transition_duration = 0.0
    trans = raw.get("transition")
    if trans is not None:
        if not isinstance(trans, dict):
            chk.fail(f"{base}.transition", f"{where}: transition must be an object", CODE_TYPE)
            ok = False
        else:
            transition = trans.get("type", TRANSITION_INSTANT)
            if transition not in TRANSITIONS:
                chk.fail(
                    f"{base}.transition.type",
                    f"{where}: transition type must be one of {', '.join(TRANSITIONS)}",
                    CODE_CHOICE,
                )
                ok = False
            on = trans.get("target", "time")
            if on in ("volumetric", "pumped"):
                chk.fail(
                    f"{base}.transition.target",
                    f"{where}: transitions over '{on}' are not supported "
                    "(time only; pumped volume needs stage 2)",
                    CODE_STAGE2,
                )
                ok = False
            elif on != "time":
                chk.fail(
                    f"{base}.transition.target",
                    f"{where}: transition target must be 'time'", CODE_CHOICE,
                )
                ok = False
            td = chk.number(
                trans.get("duration", 0.0), f"{where}: transition duration",
                f"{base}.transition.duration",
            )
            if td is None:
                ok = False
            elif not 0.0 <= td <= DURATION_MAX:
                chk.fail(
                    f"{base}.transition.duration",
                    f"{where}: transition duration must be 0-{DURATION_MAX:g} s",
                    CODE_RANGE, min=0.0, max=DURATION_MAX,
                )
                ok = False
            else:
                transition_duration = td
    raw_targets = raw.get("targets", [])
    if raw_targets is None:
        raw_targets = []
    targets: list[Target] = []
    if not isinstance(raw_targets, list):
        chk.fail(f"{base}.targets", f"{where}: targets must be a list", CODE_TYPE)
        ok = False
    elif len(raw_targets) > TARGETS_MAX:
        chk.fail(
            f"{base}.targets", f"{where}: at most {TARGETS_MAX} targets",
            CODE_TOO_MANY, max=TARGETS_MAX,
        )
        ok = False
    else:
        for i, t in enumerate(raw_targets):
            parsed = _parse_target(t, where, f"{base}.targets[{i}]", chk)
            if parsed is None:
                ok = False
            else:
                targets.append(parsed)
    if not ok:
        return None
    return Phase(
        name=name,
        duration=duration,
        power=power,
        flow=flow,
        transition=transition,
        transition_duration=transition_duration,
        targets=tuple(targets),
        pause=pause,
    )


def _parse_own_params(
    raw: Any, phases: tuple[Phase | None, ...], chk: _Check
) -> tuple[OwnParam, ...]:
    """An own profile's ``x_params`` (1.0.0): the values a recipe stores,
    ``[{key, phase, field}]``. ``phase``: the phase's index; ``field``:
    "power" (a power phase's pump %), "flow" (a flow phase's target g/s),
    "duration" (max. s) or "targets[N].value" (an exit's value). ``key``:
    stable (``OWN_PARAM_RE``, unique in the profile), what recipes store the
    value under; a missing key is an error here (``assign_param_keys`` gives
    one when the editor saves)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        chk.fail(X_PARAMS, f"{X_PARAMS} must be a list", CODE_TYPE)
        return ()
    if len(raw) > OWN_PARAMS_MAX:
        chk.fail(X_PARAMS, f"at most {OWN_PARAMS_MAX} {X_PARAMS}", CODE_TOO_MANY, max=OWN_PARAMS_MAX)
        return ()
    out: list[OwnParam] = []
    keys: set[str] = set()
    places: set[tuple[int, str]] = set()
    for i, item in enumerate(raw):
        path = f"{X_PARAMS}[{i}]"
        if not isinstance(item, dict):
            chk.fail(path, f"{path} must be an object", CODE_TYPE)
            continue
        index = item.get("phase")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(phases):
            chk.fail(f"{path}.phase", f"{path}: phase must be a phase index", CODE_INVALID)
            continue
        fld = item.get("field")
        if not isinstance(fld, str) or not (
            fld in (PARAM_FIELD_POWER, PARAM_FIELD_FLOW, PARAM_FIELD_DURATION)
            or _TARGET_FIELD_RE.match(fld)
        ):
            chk.fail(
                f"{path}.field",
                f"{path}: field {fld!r} is not an adjustable value of phase {index + 1}",
                CODE_PARAM,
            )
            continue
        key = item.get("key")
        if not isinstance(key, str) or not OWN_PARAM_RE.match(key):
            chk.fail(
                f"{path}.key",
                f"{path}: key must match {OWN_PARAM_RE.pattern}",
                CODE_REQUIRED if key is None else CODE_INVALID,
            )
            continue
        if key in keys:
            chk.fail(f"{path}.key", f"{path}: key '{key}' is used twice", CODE_TAKEN)
            continue
        fld = item.get("field")
        phase = phases[index]
        if phase is None:
            continue  # the phase has errors of its own
        if not isinstance(fld, str) or not param_field_fits(phase, fld):
            chk.fail(
                f"{path}.field",
                f"{path}: field {fld!r} is not an adjustable value of phase {index + 1}",
                CODE_PARAM,
            )
            continue
        if (index, fld) in places:
            chk.fail(f"{path}.field", f"{path}: phase {index + 1} {fld} is listed twice", CODE_TAKEN)
            continue
        keys.add(key)
        places.add((index, fld))
        out.append(OwnParam(key, index, fld))
    return tuple(out)


def _parse(
    data: Any, builtin: bool, chk: _Check, strict_top: bool = False
) -> Profile | None:
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError as err:
            chk.fail("", f"not valid JSON: {err}", CODE_TYPE)
            return None
    if not isinstance(data, dict):
        chk.fail("", "a profile must be a JSON object", CODE_TYPE)
        return None
    # The library's stored id (0.9.0) is not part of a definition.
    data = {k: v for k, v in data.items() if k != X_ID}
    ok = True
    fmt = data.get(X_FORMAT, FORMAT_LEGACY)
    if isinstance(fmt, bool) or fmt not in (FORMAT_LEGACY, FORMAT_CURRENT):
        chk.fail(
            X_FORMAT,
            f"{X_FORMAT} must be {FORMAT_LEGACY} or {FORMAT_CURRENT} "
            "(a profile from a newer version?)",
            CODE_CHOICE,
        )
        ok = False
    else:
        # Legacy (no marker): numeric 0 was a pause (module doc).
        data = to_current_format(data)
    if not builtin and isinstance(data, dict):
        # 1.0.0b4: a top-level ratio target becomes the last phase's stop
        # exit (``lift_top_ratio``), on import, in the editor and when a
        # profile stored before is loaded. The import refuses one it
        # cannot take over (strict); elsewhere it stays as it is.
        data, outcome = lift_top_ratio(data)
        if strict_top and outcome == TOP_RATIO_INVALID:
            chk.fail(
                "targets",
                "the top-level ratio target must be a number from "
                f"{TOP_RATIO_MIN:g} to {TOP_RATIO_MAX:g} (it becomes a 'ratio >=' "
                "exit of the last phase)",
                CODE_RANGE, min=TOP_RATIO_MIN, max=TOP_RATIO_MAX,
            )
            ok = False
        elif strict_top and outcome == TOP_RATIO_PARAMS_FULL:
            chk.fail(
                "targets",
                "the top-level ratio target cannot become an exit of the last "
                f"phase adjustable in recipes: the profile already has "
                f"{OWN_PARAMS_MAX} adjustable values ({X_PARAMS})",
                CODE_TOO_MANY, max=OWN_PARAMS_MAX,
            )
            ok = False
        elif strict_top and outcome == TOP_RATIO_FULL:
            chk.fail(
                "targets",
                "the top-level ratio target cannot become an exit of the last "
                f"phase: it already has {TARGETS_MAX} exits",
                CODE_TOO_MANY, max=TARGETS_MAX,
            )
            ok = False
    label = data.get("label")
    if not isinstance(label, str) or not label.strip():
        chk.fail("label", "label is required", CODE_REQUIRED)
        label = ""
        ok = False
    label = label.strip()
    if len(label) > LABEL_MAX:
        chk.fail("label", f"label must be at most {LABEL_MAX} characters", CODE_TOO_LONG, max=LABEL_MAX)
        ok = False
    elif label and label_key(label) in RESERVED_LABELS:
        chk.fail("label", f"label '{label}' is reserved", CODE_RESERVED)
        ok = False
    kind = data.get("type", TYPE_PRO)
    if kind not in PROFILE_TYPES:
        chk.fail("type", "type must be 'standard' or 'pro'", CODE_CHOICE)
        ok = False
    description = data.get("description") or ""
    if not isinstance(description, str):
        chk.fail("description", "description must be a string", CODE_TYPE)
        description = ""
        ok = False
    throttle = data.get(X_THROTTLE)
    if throttle is not None:
        if not builtin:
            chk.fail(X_THROTTLE, f"{X_THROTTLE} is reserved for the built-in profile", CODE_RESERVED)
            ok = False
        elif throttle != THROTTLE_TARGET_TIME:
            chk.fail(X_THROTTLE, f"{X_THROTTLE} must be '{THROTTLE_TARGET_TIME}'", CODE_CHOICE)
            ok = False
    deadline = data.get(X_FIRST_DROP_DEADLINE)
    if deadline is not None:
        deadline = chk.number(deadline, X_FIRST_DROP_DEADLINE, X_FIRST_DROP_DEADLINE)
        if deadline is None:
            ok = False
        elif not 0.0 < deadline <= DURATION_MAX:
            chk.fail(
                X_FIRST_DROP_DEADLINE,
                f"{X_FIRST_DROP_DEADLINE} must be > 0 and <= {DURATION_MAX:g} s",
                CODE_RANGE, min=0.0, max=DURATION_MAX, min_open=True,
            )
            ok = False
    phases = data.get("phases")
    parsed: tuple[Phase | None, ...] = ()
    if not isinstance(phases, list) or not phases:
        chk.fail("phases", "phases must be a non-empty list", CODE_TOO_FEW, min=1)
        ok = False
    elif len(phases) > PHASES_MAX:
        chk.fail("phases", f"at most {PHASES_MAX} phases", CODE_TOO_MANY, max=PHASES_MAX)
        ok = False
    else:
        parsed = tuple(_parse_phase(p, i, chk) for i, p in enumerate(phases))
        if any(p is None for p in parsed):
            ok = False
    # Built-ins declare theirs in BUILTIN_PARAMS (global settings).
    own = () if builtin else _parse_own_params(data.get(X_PARAMS), parsed, chk)
    if not ok or len(chk.errors):
        return None
    return Profile(
        label=label,
        type=kind,
        description=description,
        phases=tuple(p for p in parsed if p is not None),
        throttle=throttle,
        builtin=builtin,
        raw=copy.deepcopy(data),
        deadline_override=deadline,
        x_params=tuple(p.key for p in own),
        own_params=own,
    )


def parse_profile(data: Any, *, builtin: bool = False, strict_top: bool = False) -> Profile:
    """Validate GaggiMate-subset JSON (an object or its JSON text).

    Raises ``ProfileError`` (the first problem) with an English reason and
    the field's ``path``. ``x_throttle`` is only allowed for built-ins (the
    Zielzeit profile); ``x_params`` (1.0.0) only counts for own profiles.
    ``strict_top`` (the import, 1.0.0b4): a top-level ratio target that
    cannot become the last phase's exit is an error (``lift_top_ratio``)."""
    profile = _parse(data, builtin, _Check(collect=False), strict_top)
    assert profile is not None  # strict: any problem raised
    return profile


def validate_profile(
    data: Any, *, builtin: bool = False
) -> tuple[Profile | None, list[ProfileError]]:
    """Like ``parse_profile`` but every problem, each with its field path
    (e.g. ``phases[2].duration``): the profile editor shows them at their
    fields. (profile, []) when valid, (None, errors) otherwise."""
    chk = _Check(collect=True)
    profile = _parse(data, builtin, chk)
    return (profile, []) if not chk.errors else (None, chk.errors)


def param_field_fits(phase: Phase, fld: str) -> bool:
    """Whether ``fld`` names an adjustable value of ``phase``: "power" of a
    power phase (not a pause), "flow" of a flow phase, "duration",
    "targets[N].value" of one of its exits."""
    if fld == PARAM_FIELD_POWER:
        return phase.power is not None and not phase.pause
    if fld == PARAM_FIELD_FLOW:
        return phase.flow is not None
    if fld == PARAM_FIELD_DURATION:
        return True
    match = _TARGET_FIELD_RE.match(fld)
    return bool(match) and int(match.group(1)) < len(phase.targets)


def own_param_value(profile: Profile, param: OwnParam) -> float | None:
    """An own parameter's value in ``profile``'s definition (None when the
    field is gone)."""
    if param.phase >= len(profile.phases):
        return None
    phase = profile.phases[param.phase]
    if not param_field_fits(phase, param.field):
        return None
    if param.field == PARAM_FIELD_POWER:
        return phase.power
    if param.field == PARAM_FIELD_FLOW:
        return phase.flow
    if param.field == PARAM_FIELD_DURATION:
        return phase.duration
    match = _TARGET_FIELD_RE.match(param.field)
    assert match is not None
    return phase.targets[int(match.group(1))].value


def own_param_values(profile: Profile) -> dict[str, float]:
    """The definition's values of an own profile's parameters."""
    out: dict[str, float] = {}
    for param in profile.own_params:
        value = own_param_value(profile, param)
        if value is not None:
            out[param.key] = value
    return out


def own_param_range(profile: Profile, param: OwnParam) -> tuple[float, float]:
    """The range a value of ``param`` is clamped to when it is applied."""
    if param.field == PARAM_FIELD_POWER:
        return (0.0, POWER_MAX)  # profile %: 0 = the pump minimum
    if param.field == PARAM_FIELD_FLOW:
        return (0.1, FLOW_TARGET_MAX)
    if param.field == PARAM_FIELD_DURATION:
        return (0.1, DURATION_MAX)
    match = _TARGET_FIELD_RE.match(param.field)
    phase = profile.phases[param.phase]
    target = phase.targets[int(match.group(1))] if match else None
    return (0.0, TARGET_MAX[target.type] if target else 0.0)


def _apply_own(profile: Profile, values: dict[str, float]) -> Profile:
    """``profile`` with its own parameters at ``values`` (clamped to their
    ranges); parameters without a value keep the definition's."""
    phases = list(profile.phases)
    changed = False
    for param in profile.own_params:
        value = values.get(param.key)
        if value is None or own_param_value(profile, param) is None:
            continue
        low, high = own_param_range(profile, param)
        value = min(high, max(low, float(value)))
        phase = phases[param.phase]
        if param.field == PARAM_FIELD_POWER:
            phase = dataclasses.replace(phase, power=value)
        elif param.field == PARAM_FIELD_FLOW:
            phase = dataclasses.replace(phase, flow=value)
        elif param.field == PARAM_FIELD_DURATION:
            phase = dataclasses.replace(phase, duration=value)
        else:
            match = _TARGET_FIELD_RE.match(param.field)
            assert match is not None
            n = int(match.group(1))
            targets = list(phase.targets)
            targets[n] = dataclasses.replace(targets[n], value=value)
            phase = dataclasses.replace(phase, targets=tuple(targets))
        if phase != phases[param.phase]:
            phases[param.phase] = phase
            changed = True
    return dataclasses.replace(profile, phases=tuple(phases)) if changed else profile


def _slug(text: str) -> str:
    out = []
    for ch in unicodedata.normalize("NFKD", text.casefold()):
        if ch.isascii() and ch.isalnum():
            out.append(ch)
        elif ch in " -_./" and out and out[-1] != "_":
            out.append("_")
    return "".join(out).strip("_")[:24] or "phase"


def param_key_for(phase_name: str, fld: str, taken: set[str]) -> str:
    """A new own parameter's key: from the phase name and the field when
    it is made (``p_<phase>_<field>``), numbered when taken; kept from then
    on (renaming or moving the phase does not change it)."""
    match = _TARGET_FIELD_RE.match(fld)
    what = f"exit{int(match.group(1)) + 1}" if match else fld
    base = f"p_{_slug(phase_name)}_{what}"
    key = base
    n = 1
    while key in taken:
        n += 1
        key = f"{base}_{n}"
    return key


def assign_param_keys(data: dict[str, Any]) -> dict[str, Any]:
    """A draft with a key for every ``x_params`` entry that has none (the
    editor's new "adjustable in recipe" switches); others keep theirs."""
    raw = data.get(X_PARAMS)
    if not isinstance(raw, list):
        return data
    phases = data.get("phases") if isinstance(data.get("phases"), list) else []
    taken = {
        p["key"] for p in raw
        if isinstance(p, dict) and isinstance(p.get("key"), str) and p["key"]
    }
    out = []
    for item in raw:
        index = item.get("phase") if isinstance(item, dict) else None
        fld = item.get("field") if isinstance(item, dict) else None
        valid_index = (
            isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(phases)
        )
        # Only well-formed entries get a key; anything else is left as it
        # is and reported by the validation at its field.
        valid_field = isinstance(fld, str) and (
            fld in (PARAM_FIELD_POWER, PARAM_FIELD_FLOW, PARAM_FIELD_DURATION)
            or bool(_TARGET_FIELD_RE.match(fld))
        )
        if isinstance(item, dict) and not item.get("key") and valid_index and valid_field:
            phase = phases[index]
            name = phase.get("name") if isinstance(phase, dict) else None
            key = param_key_for(
                name if isinstance(name, str) and name.strip() else f"phase{index + 1}",
                fld,
                taken,
            )
            taken.add(key)
            item = {**item, "key": key}
        out.append(item)
    return {**data, X_PARAMS: out}

# --------------------------------------------------------------- built-ins
#
# UNTUNED starting values. No measurement on the target machine exists yet
# (the pump's stall threshold is unknown): they are derived from published
# Decent/Rao profiles. Since 1.0.0b2 their powers are profile % (scaled onto
# the usable range above the pump minimum, decision 0056; the numbers were
# kept, their meaning is the share of the usable range). Last phases run
# 120 s: longer than any espresso, the auto-stop ends the shot.

LAST_PHASE = 120.0

_BUILTIN_JSON: list[dict[str, Any]] = [
    {
        "label": PROFILE_STANDARD,
        "type": TYPE_STANDARD,
        "description": (
            "Constant pump power for the whole shot: the 'Standard pump "
            "power' setting (default 100 %, as without profiles); the "
            "setting is not part of this definition."
        ),
        "phases": [
            {"name": "brew", "valve": 1,
             "duration": LAST_PHASE, "pump": 100},
        ],
    },
    {
        "label": PROFILE_SOFT_PI,
        "type": TYPE_PRO,
        "description": (
            "Gentle preinfusion at 40 % (of the usable range above the pump "
            "minimum) until 2 g in the cup or 15 s, then a 4 s linear ramp to "
            "100 %. Untuned starting values."
        ),
        "phases": [
            {"name": "preinfusion", "valve": 1,
             "duration": 15, "pump": 40,
             "targets": [{"type": TARGET_VOLUMETRIC, "operator": OPERATOR_GTE, "value": 2}]},
            {"name": "brew", "valve": 1,
             "duration": LAST_PHASE, "pump": 100,
             "transition": {"type": TRANSITION_LINEAR, "duration": 4}},
        ],
    },
    {
        "label": PROFILE_BLOOMING,
        "type": TYPE_PRO,
        "description": (
            "Blooming espresso after Rao/Decent: fill at 100 % until the "
            "first drops (1.5 g) or 12 s, pump off for 30 s, 5 s ramp into a "
            "flow target of 2.2 g/s. Untuned starting values."
        ),
        "phases": [
            {"name": "fill", "valve": 1,
             "duration": 12, "pump": 100,
             "targets": [{"type": TARGET_VOLUMETRIC, "operator": OPERATOR_GTE, "value": 1.5}]},
            {"name": "bloom", "valve": 1,
             "duration": 30, "pump": {"target": PUMP_TARGET_PAUSE}},
            {"name": "flow", "valve": 1,
             "duration": LAST_PHASE,
             "pump": {"target": PUMP_TARGET_FLOW, "flow": 2.2},
             "transition": {"type": TRANSITION_LINEAR, "duration": 5}},
        ],
    },
    {
        "label": PROFILE_ALLONGE,
        "type": TYPE_PRO,
        "description": (
            "Allongé after Rao: 100 % until the first drops (1.5 g) or 12 s, "
            "then a flow target: the 'Allongé flow target' setting (default "
            "4.5 g/s, the value below; the setting is not part of this "
            "definition); coarse grind, about 1:5. Untuned starting values."
        ),
        "phases": [
            {"name": "fill", "valve": 1,
             "duration": 12, "pump": 100,
             "targets": [{"type": TARGET_VOLUMETRIC, "operator": OPERATOR_GTE, "value": 1.5}]},
            {"name": "flow", "valve": 1,
             "duration": LAST_PHASE,
             "pump": {"target": PUMP_TARGET_FLOW, "flow": 4.5}},
        ],
    },
    {
        "label": PROFILE_LEVER,
        "type": TYPE_PRO,
        "description": (
            "Lever approximation: 100 % until 4 g in the cup (at most 20 s), "
            "hold 100 % for 8 s, then a linear decline to 60 % (of the usable "
            "range above the pump minimum) over 20 s and hold. Untuned "
            "starting values."
        ),
        "phases": [
            {"name": "fill", "valve": 1,
             "duration": 20, "pump": 100,
             "targets": [{"type": TARGET_VOLUMETRIC, "operator": OPERATOR_GTE, "value": 4}]},
            {"name": "peak", "valve": 1,
             "duration": 8, "pump": 100},
            {"name": "decline", "valve": 1,
             "duration": LAST_PHASE, "pump": 60,
             "transition": {"type": TRANSITION_LINEAR, "duration": 20}},
        ],
    },
    {
        "label": PROFILE_TARGET_TIME,
        "type": TYPE_STANDARD,
        "description": (
            "Full power; a shot predicted too fast is slowed down to the "
            "target shot time (the pump throttle of 0.6.0)."
        ),
        X_THROTTLE: THROTTLE_TARGET_TIME,
        "phases": [
            {"name": "brew", "valve": 1,
             "duration": LAST_PHASE, "pump": 100},
        ],
    },
]

# Adjustable parameters (0.9.0, decision 0055): a setting that shapes a
# profile's shot and that a recipe stores for it. The settings themselves
# are the global numbers of the same key (the values for brews without a
# recipe); a recipe stores values only for its profile's ``x_params``.
PARAM_STANDARD_POWER = "standard_pump_power"  # %, the Standard's power
PARAM_TARGET_TIME = "target_shot_time"  # s, the throttle's target
PARAM_ALLONGE_FLOW = "allonge_flow"  # g/s, Allongé's flow target
# The throttle floor ("throttle_floor") was a parameter of Target time up
# to 1.0.0b1; since 1.0.0b2 the pump minimum is a measured property of the
# machine, not of a recipe: a stored value is ignored (decision 0056).
PARAMS: tuple[str, ...] = (
    PARAM_STANDARD_POWER,
    PARAM_TARGET_TIME,
    PARAM_ALLONGE_FLOW,
)
ALLONGE_FLOW_DEFAULT = 4.5  # g/s, the built-in definition's flow target
ALLONGE_FLOW_MIN = 0.5
ALLONGE_FLOW_MAX = FLOW_TARGET_MAX
BUILTIN_PARAMS: dict[str, tuple[str, ...]] = {
    PROFILE_STANDARD: (PARAM_STANDARD_POWER,),
    PROFILE_TARGET_TIME: (PARAM_TARGET_TIME,),
    PROFILE_ALLONGE: (PARAM_ALLONGE_FLOW,),
}

BUILTINS: tuple[Profile, ...] = tuple(
    dataclasses.replace(
        parsed := parse_profile(p, builtin=True),
        id=parsed.key,
        x_params=BUILTIN_PARAMS.get(parsed.key, ()),
    )
    for p in ({**j, X_FORMAT: FORMAT_CURRENT} for j in _BUILTIN_JSON)
)
BUILTIN_LABELS = tuple(p.label for p in BUILTINS)


def builtin(label: str) -> Profile | None:
    """The built-in profile with this id or pre-0.7.0b5 label
    (case-insensitive)."""
    pid = builtin_id(label)
    return next((p for p in BUILTINS if p.key == pid), None) if pid else None


def with_params(profile: Profile, values: dict[str, float]) -> Profile:
    """The profile as it runs with these parameter values (only its own
    ``x_params`` count): the Standard's power on its phases (full power
    leaves it as it is; profile %, scaled like any phase power), Allongé's
    flow target on its flow phases. The pump minimum and the target time
    act in the run and the throttle, not in the definition. An own profile (1.0.0): its ``x_params`` values on their
    phase fields (clamped to their ranges)."""
    if profile.own_params:
        return _apply_own(profile, values)
    params = profile.x_params
    if PARAM_STANDARD_POWER in params:
        power = values.get(PARAM_STANDARD_POWER)
        if power is not None and power < POWER_MAX:
            profile = dataclasses.replace(
                profile,
                phases=tuple(
                    dataclasses.replace(p, power=power) for p in profile.phases
                ),
            )
    if PARAM_ALLONGE_FLOW in params:
        flow = values.get(PARAM_ALLONGE_FLOW)
        if flow is not None:
            profile = dataclasses.replace(
                profile,
                phases=tuple(
                    dataclasses.replace(p, flow=float(flow)) if p.flow is not None else p
                    for p in profile.phases
                ),
            )
    return profile


def params_revision(profile: Profile, values: dict[str, float]) -> str:
    """The definition revision plus the profile's parameter values: changes
    when one of them changes (the profile preview refetches on it)."""
    own = {k: values.get(k) for k in profile.x_params}
    if not own:
        return profile.revision
    text = json.dumps(own, sort_keys=True, default=str)
    extra = hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()[:6]
    return f"{profile.revision}-{extra}"


def profile_id_for(label: str, taken: set[str] | frozenset[str] = frozenset()) -> str:
    """A new imported profile's id (0.9.0): derived from its label, so the
    same label gives the same id (the ids of profiles stored before 0.9.0
    come out the same on every start until they are saved, and a profile
    deleted and imported again finds the bean ratios remembered for it);
    numbered when taken (a profile renamed later keeps its id)."""
    digest = hashlib.sha1(label_key(label).encode("utf-8"), usedforsecurity=False)
    base = f"u{digest.hexdigest()[:12]}"
    pid = base
    n = 1
    while pid in taken:
        n += 1
        pid = f"{base}-{n}"
    return pid


# ---------------------------------------------------------------- library

ERR_BUILTIN = "profile_builtin"
ERR_EXISTS = "profile_exists"
ERR_UNKNOWN = "profile_unknown"


class LibraryError(ValueError):
    """A library operation failed; ``key`` is the translation key."""

    def __init__(self, key: str, label: str) -> None:
        super().__init__(f"{key}: {label}")
        self.key = key
        self.label = label


class ProfileLibrary:
    """Built-ins plus user profiles and the active one (by label)."""

    def __init__(self, active: str = PROFILE_STANDARD) -> None:
        self.user: list[Profile] = []
        self.active_label = active
        # Ids given at the last ``load`` to profiles stored without one
        # (before 0.9.0): the store should be written once.
        self.ids_added = False
        # An invalid ``x_params`` (stored before 1.0.0) was dropped at the
        # last ``load``.
        self.params_dropped = False
        # A profile stored before 1.0.0b2 (no format marker) was converted
        # to the current format at the last ``load`` (numeric 0 -> pause):
        # the store should be written once.
        self.format_migrated = False
        # 1.0.0b4: a stored profile's top-level ratio target was moved into
        # its last phase at the last ``load``: written once like that.
        self.top_ratio_lifted = False

    @property
    def profiles(self) -> list[Profile]:
        """All profiles: built-ins first, then user profiles in import order."""
        return [*BUILTINS, *self.user]

    @property
    def labels(self) -> list[str]:
        return [p.label for p in self.profiles]

    def get(self, label: str | None) -> Profile | None:
        """By id (0.9.0) or label, case-insensitive; a built-in also by its
        pre-0.7.0b5 German label. An id wins over a label."""
        if label is None:
            return None
        found = builtin(label)
        if found is not None:
            return found
        key = label_key(label)
        return next((p for p in self.user if p.id.casefold() == key), None) or next(
            (p for p in self.user if p.key == key), None
        )

    def ref(self, label: str | None) -> str | None:
        """The id of the profile ``label`` names (id or label), None if
        there is none: what references store."""
        found = self.get(label)
        return found.id if found is not None else None

    @property
    def active(self) -> Profile:
        """The active profile (Standard if the stored one is gone)."""
        return self.get(self.active_label) or BUILTINS[0]

    def select(self, label: str) -> Profile:
        profile = self.get(label)
        if profile is None:
            raise LibraryError(ERR_UNKNOWN, label)
        self.active_label = profile.label
        return profile

    def add(self, profile: Profile, overwrite: bool = False) -> bool:
        """Add a user profile; True if it replaced one of the same label."""
        if reserved_label(profile.label):
            raise LibraryError(ERR_BUILTIN, profile.label)
        index = next(
            (i for i, p in enumerate(self.user) if p.key == profile.key), None
        )
        if index is not None:
            if not overwrite:
                raise LibraryError(ERR_EXISTS, profile.label)
            was_active = label_key(self.active_label) == profile.key
            # The same profile with a new definition: it keeps its id.
            self.user[index] = dataclasses.replace(
                profile, id=self.user[index].id, builtin=False
            )
            if was_active:
                self.active_label = profile.label
            return True
        taken = {p.id for p in self.user} | {p.id for p in BUILTINS}
        pid = profile.id if profile.id and profile.id not in taken else (
            profile_id_for(profile.label, taken)
        )
        self.user.append(dataclasses.replace(profile, id=pid, builtin=False))
        return False

    def replace(self, pid: str, profile: Profile) -> Profile:
        """Store a new definition for the user profile with id ``pid`` (the
        profile editor, 1.0.0): it keeps its id and place; its label may
        change, but not to a built-in's or another user profile's."""
        index = next((i for i, p in enumerate(self.user) if p.id == pid), None)
        if index is None:
            if builtin(pid) is not None:
                raise LibraryError(ERR_BUILTIN, pid)
            raise LibraryError(ERR_UNKNOWN, pid)
        if reserved_label(profile.label):
            raise LibraryError(ERR_BUILTIN, profile.label)
        if any(p.key == profile.key and p.id != pid for p in self.user):
            raise LibraryError(ERR_EXISTS, profile.label)
        old = self.user[index]
        new = dataclasses.replace(profile, id=pid, builtin=False)
        self.user[index] = new
        if label_key(self.active_label) == old.key:
            self.active_label = new.label
        return new

    def label_taken(self, label: str, own_id: str | None = None) -> str | None:
        """Why ``label`` cannot name a user profile (``ERR_BUILTIN``: a
        built-in's name; ``ERR_EXISTS``: another user profile's), or None."""
        if reserved_label(label):
            return ERR_BUILTIN
        key = label_key(label)
        if any(p.key == key and p.id != own_id for p in self.user):
            return ERR_EXISTS
        return None

    def remove(self, label: str) -> Profile:
        """Delete a user profile; the active one falls back to Standard."""
        if builtin(label) is not None:
            raise LibraryError(ERR_BUILTIN, label)
        profile = self.get(label)
        if profile is None:
            raise LibraryError(ERR_UNKNOWN, label)
        self.user = [p for p in self.user if p.id != profile.id]
        if label_key(self.active_label) == profile.key:
            self.active_label = PROFILE_STANDARD
        return profile

    def to_store(self) -> dict[str, Any]:
        # The id travels inside the stored definition (``x_id``): older
        # versions keep unknown ``x_`` fields, so it survives a downgrade
        # and back. ``active`` stays the label (older versions read it).
        return {
            "active": self.active.label,
            "user": [{**p.to_json(), X_ID: p.id} for p in self.user],
        }

    def load(self, data: Any, default_active: str = PROFILE_STANDARD) -> int:
        """Restore; returns the number of stored profiles that are invalid
        now (skipped)."""
        self.user = []
        self.ids_added = False
        self.params_dropped = False
        self.format_migrated = False
        self.top_ratio_lifted = False
        skipped = 0
        if not isinstance(data, dict):
            self.active_label = default_active
            return 0
        for raw in data.get("user") or []:
            try:
                try:
                    profile = parse_profile(raw)
                except ProfileError as err:
                    # Before 1.0.0 an imported ``x_params`` was ignored
                    # (kept for the round trip): one that is no valid own
                    # parameter list now is dropped, not the profile.
                    if not (err.path.startswith(X_PARAMS) and isinstance(raw, dict)):
                        raise
                    raw = {k: v for k, v in raw.items() if k != X_PARAMS}
                    profile = parse_profile(raw)
                    self.params_dropped = True
                if legacy_format(raw):
                    self.format_migrated = True  # stored before 1.0.0b2
                if has_top_ratio(raw):
                    if has_top_ratio(profile.raw):
                        # Not taken over (invalid value or a full last
                        # phase): kept as it is, stopped by hand.
                        _LOGGER.warning(
                            "Pump profile %s: its top-level ratio target %s "
                            "cannot become an exit of its last phase (a number "
                            "from %g to %g, room for an exit and for one more "
                            "adjustable value are needed); "
                            "it is kept but not used: the profile is stopped "
                            "by hand. Add a 'Ratio >=' exit to its last phase "
                            "in the profile editor",
                            profile.label,
                            [t for t in raw["targets"] if _is_top_ratio(t)],
                            TOP_RATIO_MIN, TOP_RATIO_MAX,
                        )
                    else:
                        # 1.0.0b4: its top-level ratio moved into the last
                        # phase (``lift_top_ratio``): stored once like that.
                        self.top_ratio_lifted = True
                stored = raw.get(X_ID) if isinstance(raw, dict) else None
                if isinstance(stored, str) and stored.strip():
                    profile = dataclasses.replace(profile, id=stored.strip())
                else:
                    self.ids_added = True  # stored before 0.9.0
                self.add(profile)
            except (ProfileError, LibraryError):
                skipped += 1
        active = data.get("active")
        self.active_label = (
            self.get(active).label
            if isinstance(active, str) and self.get(active) is not None
            else default_active
        )
        return skipped


# --------------------------------------------------------------- executor


def ease(kind: str, x: float) -> float:
    """Transition curve 0..1 -> 0..1."""
    x = min(1.0, max(0.0, x))
    if kind == TRANSITION_EASE_IN:
        return x * x
    if kind == TRANSITION_EASE_OUT:
        return 1.0 - (1.0 - x) ** 2
    if kind == TRANSITION_EASE_IN_OUT:
        return 3 * x * x - 2 * x * x * x
    if kind == TRANSITION_LINEAR:
        return x
    return 1.0


class ProfileRun:
    """One shot of a profile (shot time t from the relay start).

    ``update`` with every scale frame and on a clock tick without one;
    returns the new power (% of the pump's maximum, on its grid) when the
    command changes, else None. ``weight``/``flow`` None = no scale data
    (targets on them are skipped, flow phases hold their power).
    ``power``: the power in effect (apply: the last command; observe: the
    pump's real power, 100 %): the flow controller's relative corrections
    start from it. ``pump_min``: the pump minimum F (physical %, 0 = not
    measured): phase powers are profile % mapped by ``pump_power``; every
    command is physical %."""

    TRACE_MAX = 400

    def __init__(
        self,
        profile: Profile,
        *,
        pump_min: float = 0.0,
        grid: PowerGrid | None = None,
        model: ThrottleModel | None = None,
        dose: float | None = None,
        start_power: float = POWER_MAX,
        stop_exits_end_shot: bool = False,
    ) -> None:
        self.profile = profile
        # 1.0.0b3 (module doc): the last phase's stop exits are the
        # auto-stop's target (a stop switch is configured), not a phase end.
        self._stop_exits = stop_exits(profile) if stop_exits_end_shot else ()
        self.grid = grid if grid is not None else PowerGrid(0.0, 100.0, 1.0)
        self.pump_min = min(POWER_MAX, max(0.0, pump_min))
        # The lowest physical command: F on the pump's grid (rounded up).
        self.floor = self.grid.percent(self.grid.floor_value(self.pump_min))
        # What "off" is on this pump (its entity minimum, 0 or above): a
        # command at or below it counts as off (a pause on a pump whose
        # min is above 0).
        self.off = self.grid.percent(self.grid.value(0.0))
        self.model = model
        self.dose = dose
        self.start_power = start_power
        self.index = -1
        self.phase_start = 0.0
        self.from_power = start_power
        self.flow_start: float | None = None  # flow phase: start power
        self.command: float | None = None
        self.last_change_t: float | None = None
        self.done = False
        # [t, %] on change, [t, index, name, reason] per phase start.
        self.trace: list[list[float]] = []
        self.phases: list[list[Any]] = []
        # Ratio targets ignored (no dose): (phase index, value).
        self.ignored: list[tuple[int, float]] = []
        self.no_scale_skips = 0
        self._flow_reached = False
        # First drops (DROP_GRAMS held DROP_HOLD) and targets met since.
        self.drop_t: float | None = None
        self._drop_since: float | None = None
        self._met_since: dict[int, float] = {}

    @property
    def phase(self) -> Phase | None:
        if self.done or self.index < 0:
            return None
        return self.profile.phases[self.index]

    @staticmethod
    def _target_value(
        target: Target, weight: float | None, flow: float | None
    ) -> float | None:
        if target.type == TARGET_FLOW:
            return flow
        return weight

    def _limit(self, target: Target) -> float | None:
        if target.type != TARGET_RATIO:
            return target.value
        if self.dose is None or self.dose <= 0:
            if (self.index, target.value) not in self.ignored:
                self.ignored.append((self.index, target.value))
            return None
        return target.value * self.dose

    def _exit(self, t: float, weight: float | None, flow: float | None) -> str | None:
        phase = self.phase
        assert phase is not None
        last = self.index == len(self.profile.phases) - 1
        for i, target in enumerate(phase.targets):
            if last and target in self._stop_exits:
                # Ends the shot (the auto-stop cuts there), not the phase; a
                # ratio exit without a dose is still reported as ignored.
                self._limit(target)
                continue
            limit = self._limit(target)
            if limit is None:
                self._met_since.pop(i, None)
                continue
            value = self._target_value(target, weight, flow)
            if value is None:
                self.no_scale_skips += 1
                self._met_since.pop(i, None)
                continue
            if target.type == TARGET_FLOW and self.drop_t is None:
                # The scale flow is ~0 until the first drops: a flow exit
                # (above all ``lte``) would fire at once after the tare.
                continue
            if not Target(target.type, target.operator, limit).met(value):
                self._met_since.pop(i, None)
                continue
            since = self._met_since.setdefault(i, t)
            if t - since >= TARGET_HOLD - 1e-9:
                return target.type
        if t - self.phase_start >= phase.duration - 1e-9:
            return EXIT_DURATION
        return None

    def _enter(
        self, index: int, t: float, reason: str | None, flow: float | None, power: float | None
    ) -> None:
        self.from_power = self.command if self.command is not None else self.start_power
        if index >= len(self.profile.phases):
            self.done = True
            self.index = len(self.profile.phases)
            self.phases.append([round(t, 2), self.index, None, reason or EXIT_END])
            return
        self.index = index
        self.phase_start = t
        phase = self.profile.phases[index]
        self.phases.append([round(t, 2), index, phase.name, reason])
        self.flow_start = None
        self._flow_reached = False
        self._met_since = {}
        if phase.flow is not None:
            self.flow_start = self._flow_start_power(phase.flow, flow, power)

    def _flow_start_power(
        self, target: float, flow: float | None, power: float | None
    ) -> float:
        base = power if power is not None else self.from_power
        if (
            self.model is not None
            and self.model.count > 0
            and flow is not None
            and flow > FLOW_MIN
            and base > 0
        ):
            return self._clamp(
                model_power(self.model, base, target / flow, self.pump_min, FLOW_STEP_MAX)
            )
        return self.from_power if self.from_power > self.off + 1e-9 else POWER_MAX

    def _clamp(self, value: float) -> float:
        return min(POWER_MAX, max(self.floor, value))

    def _scaled(self, percent: float) -> float:
        """Profile % -> physical % (``pump_power``) within [F, 100]."""
        return self._clamp(pump_power(percent, self.pump_min))

    def _transition(self, phase: Phase, t: float, goal: float) -> tuple[float, bool]:
        """Power on the transition to ``goal`` (physical %) and whether it
        is complete. Interpolating the mapped values is interpolating in
        profile % (the map is affine); a start from a pause (pump off)
        starts at 0 % (F)."""
        if phase.transition == TRANSITION_INSTANT or phase.transition_duration <= 0:
            return goal, True
        x = (t - self.phase_start) / phase.transition_duration
        if x >= 1.0:
            return goal, True
        start = self.from_power if self.from_power > self.off + 1e-9 else self._scaled(0.0)
        return start + (goal - start) * ease(phase.transition, x), False

    def _flow_control(
        self, phase: Phase, t: float, weight: float | None, flow: float | None, power: float | None
    ) -> float:
        current = self.command if self.command is not None else self.from_power
        if flow is None or weight is None or self.drop_t is None:
            return current  # no scale data or no drops yet: hold
        if self.last_change_t is not None and t - self.last_change_t < FLOW_WAIT:
            return current  # the flow does not show the last change yet
        assert phase.flow is not None
        error = phase.flow - flow
        if abs(error) <= FLOW_TOLERANCE:
            return current
        base = power if power is not None else current
        # In profile % (1.0.0b2): the pump model, the step bound and the
        # range [0, 100] (= [F, 100] physical), then mapped.
        f = self.pump_min
        base_p = profile_percent(base, f)
        current_p = profile_percent(current, f)
        if flow < FLOW_MIN:
            wanted_p = base_p + FLOW_STEP_MAX
        else:
            ratio = 1.0 + FLOW_GAIN * (phase.flow / flow - 1.0)
            model = self.model or ThrottleModel()
            wanted_p = profile_percent(model_power(model, base, ratio, f, FLOW_STEP_MAX), f)
        wanted_p = min(current_p + FLOW_STEP_MAX, max(current_p - FLOW_STEP_MAX, wanted_p))
        return self._clamp(pump_power(wanted_p, f))

    def _want(
        self, t: float, weight: float | None, flow: float | None, power: float | None
    ) -> float:
        phase = self.phase
        if phase is None:
            return POWER_MAX
        if phase.flow is not None:
            assert self.flow_start is not None
            value, complete = self._transition(phase, t, self.flow_start)
            if not complete:
                return value
            if not self._flow_reached:
                # The transition's end: the start power first, then the
                # controller (which waits FLOW_WAIT after this change).
                self._flow_reached = True
                return self.flow_start
            return self._flow_control(phase, t, weight, flow, power)
        assert phase.power is not None
        if phase.pause:
            if self.from_power <= self.off + 1e-9:
                # From a pause (or off, also at a pump minimum entity value
                # above 0): stays off, no ramp up to F.
                return 0.0
            # To 0 % (F) over the transition, then off.
            value, complete = self._transition(phase, t, self._scaled(0.0))
            return 0.0 if complete else value
        return self._transition(phase, t, self._scaled(phase.power))[0]

    def quantize(self, percent: float) -> float:
        """Physical % -> the % of the entity value that is set: 0 (or the
        entity's minimum) only for <= 0 (a pause; with F = 0 also 0 %),
        else at least F on the grid."""
        if percent <= 0:
            return self.grid.percent(self.grid.value(0.0))
        return self.grid.quantize(min(POWER_MAX, percent), self.pump_min)

    def update(
        self,
        t: float,
        weight: float | None = None,
        flow: float | None = None,
        power: float | None = None,
    ) -> float | None:
        """Advance to shot time ``t``; the new power or None (unchanged)."""
        if weight is not None and self.drop_t is None:
            if weight >= DROP_GRAMS:
                self._drop_since = t if self._drop_since is None else self._drop_since
                if t - self._drop_since >= DROP_HOLD - 1e-9:
                    self.drop_t = self._drop_since
            else:
                self._drop_since = None
        if self.index < 0:
            self._enter(0, t, None, flow, power)
        guard = len(self.profile.phases) + 1
        while not self.done and guard > 0:
            guard -= 1
            reason = self._exit(t, weight, flow)
            if reason is None:
                break
            self._enter(self.index + 1, t, reason, flow, power)
        new = self.quantize(self._want(t, weight, flow, power))
        if self.command is not None and abs(new - self.command) < 1e-6:
            return None
        self.command = new
        self.last_change_t = t
        self._trace(t, new)
        return new

    def _trace(self, t: float, value: float) -> None:
        self.trace.append([round(t, 2), round(value, 2)])
        if len(self.trace) > self.TRACE_MAX:
            # Thin: drop every second point of the older half, keep the ends.
            half = len(self.trace) // 2
            self.trace = self.trace[:half:2] + self.trace[half:]

    def finish(self, t: float | None) -> None:
        """The shot ended (relay off, cut, unload)."""
        if not self.done and t is not None:
            self.phases.append([round(t, 2), self.index, None, EXIT_END])
        self.done = True


def migrate_profile_ids(throttle: dict[str, Any]) -> dict[str, Any]:
    """The stop store's throttle part from before 0.7.0b5 with built-in
    profile ids (StopStore 1.3 -> 1.4): the active profile by its id; an
    imported profile whose label is now reserved (a built-in id or English
    name, ``reserved_label``) renamed to "<label> (imported)", with a
    number when that name exists too ("<label> (imported 2)", ...); the
    active reference follows."""
    data = dict(throttle)
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        return data
    profiles = dict(profiles)
    active = profiles.get("active")
    raws = list(profiles.get("user") or [])
    taken = {
        label_key(r["label"])
        for r in raws
        if isinstance(r, dict) and isinstance(r.get("label"), str)
    }
    user = []
    active_renamed = False
    for raw in raws:
        if isinstance(raw, dict) and isinstance(raw.get("label"), str):
            label = raw["label"].strip()
            if reserved_label(label):
                n = 1
                new = f"{label} (imported)"
                while label_key(new) in taken or reserved_label(new):
                    n += 1
                    new = f"{label} (imported {n})"
                taken.add(label_key(new))
                if isinstance(active, str) and not active_renamed and label_key(active) == label_key(label):
                    active = new
                    active_renamed = True
                raw = {**raw, "label": new}
        user.append(raw)
    if isinstance(active, str) and not active_renamed:
        pid = builtin_id(active)
        if pid is not None:
            active = pid
    profiles["active"] = active
    profiles["user"] = user
    data["profiles"] = profiles
    return data


def migrate_phase_kinds(throttle: dict[str, Any]) -> dict[str, Any]:
    """The stop store's throttle part from before 1.0.0b8 without the
    phases' ``phase`` field (StopStore 1.4 -> 1.5): GaggiMate's
    "preinfusion"/"brew" was a label without effect and is no longer part
    of the format; it is removed from every phase of the own profiles."""
    data = dict(throttle)
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        return data
    user = []
    for raw in profiles.get("user") or []:
        if isinstance(raw, dict) and isinstance(raw.get("phases"), list):
            raw = {
                **raw,
                "phases": [
                    {k: v for k, v in p.items() if k != "phase"} if isinstance(p, dict) else p
                    for p in raw["phases"]
                ],
            }
        user.append(raw)
    data["profiles"] = {**profiles, "user": user}
    return data
