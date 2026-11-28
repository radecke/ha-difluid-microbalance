"""Constants for the DiFluid Microbalance integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "difluid_scale"

MANUFACTURER: Final = "DiFluid"
MODEL: Final = "Microbalance"

SERVICE_UUID: Final = "000000ee-0000-1000-8000-00805f9b34fb"
# Cleartext channel (notify/write/read). 0000ff01 is the encrypted channel and
# does not answer cleartext commands, so it is deliberately not used.
CHAR_UUID: Final = "0000aa01-0000-1000-8000-00805f9b34fb"

LOCAL_NAME_PREFIX: Final = "Microbalance"

STATUS_POLL_INTERVAL: Final = timedelta(minutes=5)

# Only connect when the scale advertised within this many seconds. HA keeps a
# switched-off scale in its history for minutes; connecting to it then blocks
# for a long time and hides the next real advertisement.
ADVERTISEMENT_MAX_AGE: Final = 10  # seconds

# Extra connect attempts after a failure while the scale is still in range.
CONNECT_RETRIES: Final = 3
CONNECT_RETRY_DELAY: Final = 1  # seconds

# Pause after the link is up before subscribing, and between the setup writes.
# Right after power-on the scale sometimes refuses the notification subscription
# ("Insufficient authorization") and drops the link ~8 s later; a second attempt
# succeeds. Other implementations wait before subscribing (de1app/Decenza 100 ms,
# DiFluid's demo ~3 s) and space commands (Beanconqueror users: 300 ms).
SETUP_DELAY: Final = 1.0  # seconds
SETUP_COMMAND_GAP: Final = 0.3  # seconds

# Brew detection options (keys in config entry options) and defaults.
CONF_TAIL_SECONDS: Final = "tail_seconds"
CONF_MIN_DURATION: Final = "min_duration"
CONF_MIN_YIELD: Final = "min_yield"
CONF_DOSE_MIN: Final = "dose_min"
CONF_DOSE_MAX: Final = "dose_max"
CONF_STABILITY_TOLERANCE: Final = "stability_tolerance"
CONF_STABILITY_SECONDS: Final = "stability_seconds"
CONF_DOSE_LOOKBACK: Final = "dose_lookback_minutes"
# Adaptive stop: switch turned off when the target is reached (none =
# feature off). Not a brew threshold, so not in DEFAULT_OPTIONS.
CONF_STOP_SWITCH: Final = "stop_switch"
# Pump throttle (0.6.0): number entity (0-100 %) that sets the pump power
# (e.g. an ESPHome PSM dimmer); none = the throttle can only observe.
CONF_PUMP_POWER: Final = "pump_power"
# Removed in 0.7.0b2 (the pump profiles' tare rule, replaced by "Prepare
# brew"): dropped from stored options by the entry migration 1.1 -> 1.2.
LEGACY_CONF_TARE_WINDOW: Final = "tare_window"
# Bean profiles (options flow): list of {id, name, ratio, note}.
CONF_BEANS: Final = "beans"
BEAN_NONE: Final = "none"  # select option: no active bean
# Grind setting (1.0.0b5): range and step of the "Grind setting" number,
# set in the options flow (a definition the user changes on purpose; the
# value itself is runtime state in the recipe store). Defaults: 0-100, 1.
CONF_GRIND_MIN: Final = "grind_min"
CONF_GRIND_MAX: Final = "grind_max"
CONF_GRIND_STEP: Final = "grind_step"
DEFAULT_GRIND_MIN: Final = 0.0
DEFAULT_GRIND_MAX: Final = 100.0
DEFAULT_GRIND_STEP: Final = 1.0
# Most decimals a grind setting (and its step) keeps.
GRIND_DECIMALS: Final = 3
# Dose (1.0.0b8): step of the "Dose" number, the dose a brew gets when no
# dose was weighed (range: CONF_DOSE_MIN/CONF_DOSE_MAX; the value itself is
# runtime state in the recipe store).
DOSE_STEP: Final = 0.5
# Largest target ratio the "Target ratio" number allows (0 = off).
TARGET_RATIO_MAX: Final = 5.0

DEFAULT_OPTIONS: Final[dict[str, float]] = {
    CONF_TAIL_SECONDS: 3.0,
    CONF_MIN_DURATION: 5.0,
    CONF_MIN_YIELD: 5.0,
    CONF_DOSE_MIN: 12.0,
    CONF_DOSE_MAX: 25.0,
    CONF_STABILITY_TOLERANCE: 0.3,
    CONF_STABILITY_SECONDS: 3.0,
    CONF_DOSE_LOOKBACK: 30.0,
}

EVENT_BREW_COMPLETED: Final = f"{DOMAIN}_brew_completed"
# Repair issue: the configured stop switch is missing or unavailable.
ISSUE_STOP_SWITCH: Final = "stop_switch_unavailable"
# The stop switch did not report ``off`` in time at this many auto-stop cuts
# in a row: their latency is unknown, so nothing is learned (repair issue).
ISSUE_SWITCH_LATENCY: Final = "stop_switch_latency_unknown"
# The auto-stop could not turn the stop switch off within its retry window.
ISSUE_CUT_FAILED: Final = "auto_stop_cut_failed"
SWITCH_LATENCY_ISSUE_STREAK: Final = 3
# Repair issues (0.7.0): the active pump profile has a 0 % phase (a bloom)
# but the scale's own "auto stop timing" is on (it may end the brew in the
# bloom) / the pump entity's min is above 0 (it cannot be off).
ISSUE_PROFILE_BLOOM_SCALE: Final = "profile_bloom_scale_auto_stop"
ISSUE_PROFILE_BLOOM_PUMP: Final = "profile_bloom_pump_min"
# Repair issue (1.0.0b2): mode throttle with the profile Target time, but the
# pump minimum is not measured: the throttle only observes.
ISSUE_PUMP_MIN_UNMEASURED: Final = "pump_minimum_not_measured"
SIGNAL_BREWS_UPDATED: Final = f"{DOMAIN}_brews_updated_{{}}"  # .format(entry_id)
SIGNAL_LIVE: Final = f"{DOMAIN}_live_{{}}"  # .format(entry_id)

STORAGE_VERSION: Final = 1
# 1.2 (0.5.0): brews carry ``bean`` and ``metrics``.
STORAGE_MINOR_VERSION: Final = 2
STORAGE_KEY: Final = f"{DOMAIN}.brews.{{}}"  # .format(entry_id)
MAX_STORED_BREWS: Final = 20
# Learned stop model (tau, c, covariance) and the last cut brew.
STOP_STORAGE_VERSION: Final = 1
# 1.2 (0.5.0): ``settings`` (target ratio, target yield, active bean) kept by
# the integration instead of only in the number entities' restore state.
# 1.3 (0.6.0): ``throttle`` (pump throttle settings, power model, its
# learning journal, last result, last relay off).
# 1.5 (1.0.0b8): the phases' ``phase`` field (preinfusion/brew, a label
# without effect) removed from the stored own profiles.
# 1.6 (1.0.0b9): the fixed target yield removed from ``settings``.
STOP_STORAGE_MINOR_VERSION: Final = 6
STOP_STORAGE_KEY: Final = f"{DOMAIN}.stop_learning.{{}}"  # .format(entry_id)
# Runtime state of the bean profiles (0.8.0b2): pump profile and ratio per
# pump profile, by bean id - a file of its own (older versions rewrite the
# stop learning store without unknown keys).
BEANS_STORAGE_VERSION: Final = 1
BEANS_STORAGE_KEY: Final = f"{DOMAIN}.beans.{{}}"  # .format(entry_id)
# Recipes (0.9.0): named sets of bean, pump profile, ratio and the
# profile's parameter values, and the chosen one - a file of their own.
RECIPES_STORAGE_VERSION: Final = 1
RECIPES_STORAGE_KEY: Final = f"{DOMAIN}.recipes.{{}}"  # .format(entry_id)

# Brew tracker housekeeping while a brew is active (stall check, tail end,
# parking backstop) and the live-data push cadence for the card.
BREW_TICK_INTERVAL: Final = timedelta(seconds=0.25)

# "Prepare brew" switch: turns itself off when no brew started within this
# time (backstop against a forgotten switch; a running brew suspends it).
READY_TIMEOUT_SECONDS: Final = 600

CARD_FILENAME: Final = "difluid-brew-card.js"
CARD_URL: Final = f"/{DOMAIN}/{CARD_FILENAME}"
