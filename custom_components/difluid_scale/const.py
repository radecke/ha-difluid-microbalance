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

# Option: the source address of the scanner to connect through (absent:
# Home Assistant chooses). "automatic" is the form value for "absent".
CONF_PREFERRED_PROXY: Final = "preferred_proxy"
PREFERRED_PROXY_AUTOMATIC: Final = "automatic"
# From the start of a connection setup: how long to wait for the preferred
# proxy to report the scale, and how long attempts stay on it.
PREFERRED_PROXY_WAIT: Final = 10.0  # seconds
PREFERRED_PROXY_CHECK_INTERVAL: Final = 0.25  # seconds

# Pause after the link is up before subscribing, and between the setup writes.
# Right after power-on the scale sometimes refuses the notification subscription
# ("Insufficient authorization") and drops the link ~8 s later; a second attempt
# succeeds. Other implementations wait before subscribing (de1app/Decenza 100 ms,
# DiFluid's demo ~3 s) and space commands (Beanconqueror users: 300 ms).
SETUP_DELAY: Final = 1.0  # seconds
SETUP_COMMAND_GAP: Final = 0.3  # seconds

# Scale-provider contract this integration implements (see
# ``scale_provider.py``); the key and signal names live there.

# ---------------------------------------------------------------------------
# Legacy, for migration/cleanup only (DiFluid 1.0.0b9 and 0.7.0 data).
#
# Brew tracking, auto-stop, profiles, beans and recipes moved to the
# Coffee Assistant integration. DiFluid no longer reads or writes any of
# this; it only needs the names to (a) remove the old entities from the
# entity registry, (b) detect old data that Coffee Assistant can import and
# (c) delete that data after the import (marker below).
# ---------------------------------------------------------------------------

# Config entry options of the brew features (keys in ``entry.options``).
LEGACY_CONF_TAIL_SECONDS: Final = "tail_seconds"
LEGACY_CONF_MIN_DURATION: Final = "min_duration"
LEGACY_CONF_MIN_YIELD: Final = "min_yield"
LEGACY_CONF_DOSE_MIN: Final = "dose_min"
LEGACY_CONF_DOSE_MAX: Final = "dose_max"
LEGACY_CONF_STABILITY_TOLERANCE: Final = "stability_tolerance"
LEGACY_CONF_STABILITY_SECONDS: Final = "stability_seconds"
LEGACY_CONF_DOSE_LOOKBACK: Final = "dose_lookback_minutes"
LEGACY_CONF_STOP_SWITCH: Final = "stop_switch"
LEGACY_CONF_PUMP_POWER: Final = "pump_power"
LEGACY_CONF_BEANS: Final = "beans"
LEGACY_CONF_GRIND_MIN: Final = "grind_min"
LEGACY_CONF_GRIND_STEP: Final = "grind_step"
LEGACY_CONF_GRIND_MAX: Final = "grind_max"
# Dropped by the old migration 1.1 -> 1.2 (0.7.0b2); may still be present in
# an entry that never got past 1.1.
LEGACY_CONF_TARE_WINDOW: Final = "tare_window"
LEGACY_OPTION_KEYS: Final = (
    LEGACY_CONF_TAIL_SECONDS,
    LEGACY_CONF_MIN_DURATION,
    LEGACY_CONF_MIN_YIELD,
    LEGACY_CONF_DOSE_MIN,
    LEGACY_CONF_DOSE_MAX,
    LEGACY_CONF_STABILITY_TOLERANCE,
    LEGACY_CONF_STABILITY_SECONDS,
    LEGACY_CONF_DOSE_LOOKBACK,
    LEGACY_CONF_STOP_SWITCH,
    LEGACY_CONF_PUMP_POWER,
    LEGACY_CONF_BEANS,
    LEGACY_CONF_GRIND_MIN,
    LEGACY_CONF_GRIND_MAX,
    LEGACY_CONF_GRIND_STEP,
    LEGACY_CONF_TARE_WINDOW,
)

# Store keys of the brew features (``.format(entry_id)``): (key, version).
LEGACY_STORES: Final = (
    (f"{DOMAIN}.brews.{{}}", 1),
    (f"{DOMAIN}.stop_learning.{{}}", 1),
    (f"{DOMAIN}.beans.{{}}", 1),
    (f"{DOMAIN}.recipes.{{}}", 1),
)

# Import marker written by Coffee Assistant after it took over the data
# (``{"imported": true, "station_entry_id": str, "imported_at": ISO-8601}``).
# A reference to the Coffee Assistant side, not an import of it.
IMPORT_MARKER_KEY: Final = f"{DOMAIN}.coffee_assistant_import.{{}}"
IMPORT_MARKER_VERSION: Final = 1

# Entity unique ids of the removed features are ``<address>_<suffix>``.
LEGACY_ENTITY_SUFFIXES: Final[dict[str, tuple[str, ...]]] = {
    "sensor": (
        "last_dose",
        "last_yield",
        "brew_ratio",
        "brew_duration",
        "brew_count",
        "coffee_total",
        "stop_latency",
        "stop_switch_latency",
        "stop_drip",
        "stop_samples",
        "stop_deviation",
        "predicted_shot_time",
        "last_pump_power",
        "throttle_power_exponent",
        "throttle_samples",
    ),
    "number": (
        "dose_correction",
        "target_ratio",
        "target_yield",  # already removed in 1.0.0b9, still there in 0.7.0
        "target_shot_time",
        "throttle_floor",
        "standard_pump_power",
        "allonge_flow",
        "full_flow",
        "grind_setting",
        "fallback_dose",
    ),
    "button": ("reset_stop_learning", "reset_throttle_learning"),
    "select": ("bean", "throttle_mode", "pump_profile", "recipe"),
    "switch": ("brew_ready", "throttle_learning"),
    "event": ("auto_stop", "throttle"),
}

# Repair issue: the brew features moved to Coffee Assistant.
ISSUE_COFFEE_ASSISTANT_AVAILABLE: Final = "coffee_assistant_available"

# Old Lovelace resource of the brew card (served by DiFluid up to 1.0.0b9).
LEGACY_CARD_URL_PREFIX: Final = f"/{DOMAIN}/"

# Weight, flow rate and timer write their state at most this often (seconds).
ENTITY_WRITE_INTERVAL = 0.5
