"""Scale-provider contract, provider side.

Copied from coffee_assistant provider_api.py, contract 1.0 (the contract is
documented in docs/scale_provider.md of the Coffee Assistant repository).
DiFluid does not import ``coffee_assistant``: this copy holds what a provider
needs (constants, capabilities, the listener hub); the consumer-side
validation (``check_provider``) stays in Coffee Assistant. No homeassistant
import.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

CONTRACT_VERSION = "1.0"  # "<major>.<minor>"; major = breaking, minor = additive

# hass.data[DATA_PROVIDERS] is a dict {ha_device_id: provider}.
DATA_PROVIDERS = "scale_providers"
# Dispatcher signals, sent with the HA device id as the only argument.
SIGNAL_PROVIDER_REGISTERED = "scale_provider_registered_{}"
SIGNAL_PROVIDER_UNREGISTERED = "scale_provider_unregistered_{}"
# Global variants (any device), sent with the HA device id as the argument.
SIGNAL_ANY_REGISTERED = "scale_provider_registered"
SIGNAL_ANY_UNREGISTERED = "scale_provider_unregistered"


@dataclass(frozen=True)
class Capabilities:
    """What a scale can do. ``auto_stop_timing`` None = unknown."""

    timer_count: bool = False
    timer_state: bool = False
    tare: bool = False
    flow: bool = False
    auto_stop_timing: bool | None = None


class ProviderEventHub:
    """Listener bookkeeping and fan-out with error isolation, for providers.

    Call the ``emit_*`` methods on the event loop. A listener that raises is
    logged and skipped; the others still run and the provider is unaffected.
    """

    def __init__(self) -> None:
        self._listeners: list[Any] = []

    def add_listener(self, listener: Any) -> Callable[[], None]:
        """Register a listener; return an idempotent unsubscribe callable."""
        self._listeners.append(listener)

        removed = False

        def _remove() -> None:
            nonlocal removed
            if removed:
                return
            removed = True
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

        return _remove

    def clear(self) -> None:
        """Drop all listeners (call on unload)."""
        self._listeners.clear()

    def __len__(self) -> int:
        return len(self._listeners)

    def _emit(self, method: str, *args: Any) -> None:
        for listener in list(self._listeners):  # snapshot: safe to unsubscribe
            callback = getattr(listener, method, None)
            if callback is None:
                continue
            try:
                callback(*args)
            except Exception:  # noqa: BLE001 - a listener must not break us
                _LOGGER.exception("Scale listener %r failed in %s", listener, method)

    def emit_sample(
        self,
        weight_g: float | None,
        flow_g_s: float | None,
        timer_count: int | None,
        arrival_monotonic: float,
        arrival_wall: float,
    ) -> None:
        """Every frame, also when the weight did not change.

        ``weight_g`` None = frame received, weight not convertible to grams
        (e.g. the scale shows "gering"); consumers must never take it as a
        value.
        """
        self._emit(
            "on_sample",
            weight_g,
            flow_g_s,
            timer_count,
            arrival_monotonic,
            arrival_wall,
        )

    def emit_timer_state(self, running: bool, reset: bool) -> None:
        self._emit("on_timer_state", running, reset)

    def emit_connection(self, connected: bool) -> None:
        self._emit("on_connection", connected)
