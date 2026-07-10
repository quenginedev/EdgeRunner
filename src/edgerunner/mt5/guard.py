"""Read-only MT5 facade. Guard always on — no bypass flag (A-03, A-17)."""

from __future__ import annotations

_BLOCKED = frozenset({"order_send", "order_check"})

_ALLOWED = frozenset(
    {
        "initialize",
        "shutdown",
        "last_error",
        "version",
        "login",
        "terminal_info",
        "account_info",
        "symbols_total",
        "symbols_get",
        "symbol_info",
        "symbol_info_tick",
        "symbol_select",
        "copy_rates_from_pos",
        "copy_rates_from",
        "copy_rates_range",
        "copy_ticks_from",
        "copy_ticks_range",
        "copy_ticks_from_pos",
        "positions_total",
        "positions_get",
        "orders_total",
        "orders_get",
        "history_orders_total",
        "history_orders_get",
        "history_deals_total",
        "history_deals_get",
        "market_book_add",
        "market_book_get",
        "market_book_release",
    }
)


class OrderApiBlockedError(RuntimeError):
    """Raised when a blocked order/position-mutate API is accessed."""


class MT5GuardViolation(RuntimeError):
    """Raised when an API is not on the read-only allowlist."""


class GuardedMT5:
    # ponytail: allowlist wrapper; guard cannot be disabled via config

    def __init__(self) -> None:
        self._mod = None

    def _load(self):
        if self._mod is None:
            try:
                import MetaTrader5 as mt5  # type: ignore[import-untyped]
            except ImportError:
                return None
            self._mod = mt5
        return self._mod

    def __getattr__(self, name: str):
        if name in _BLOCKED:
            raise OrderApiBlockedError(
                f"MT5 API '{name}' blocked by safety guard (A-03/A-17)"
            )
        if name not in _ALLOWED:
            raise MT5GuardViolation(f"MT5 API '{name}' not on read-only allowlist")
        mod = self._load()
        if mod is None:
            raise ImportError("MetaTrader5 package not installed (pip install -e '.[mt5]')")
        return getattr(mod, name)

    def prove_guard_blocks_order_api(self) -> None:
        try:
            _ = self.order_send  # noqa: B018 — intentional guard probe
        except OrderApiBlockedError:
            return
        raise RuntimeError("guard failed: order_send reachable")


mt5 = GuardedMT5()
