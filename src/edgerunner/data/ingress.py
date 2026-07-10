"""Live EURUSD M1 + spread ingress (A-01, A-02)."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Protocol

from edgerunner.mt5.guard import mt5

log = logging.getLogger(__name__)

SYMBOL = "EURUSD"
TIMEFRAME_M1 = 1  # MetaTrader5.TIMEFRAME_M1


class IngressError(RuntimeError):
    """MT5 down, disconnect, or ingress failure — explicit, not silent stall."""

    def __init__(self, state: str, detail: str = "") -> None:
        self.state = state
        self.detail = detail
        msg = f"ingress {state}" + (f": {detail}" if detail else "")
        super().__init__(msg)


@dataclass(frozen=True)
class M1Bar:
    time: int
    open: float
    high: float
    low: float
    close: float
    is_new: bool


@dataclass(frozen=True)
class SpreadQuote:
    pips: float
    source: str  # tick | fallback


class Ingress(Protocol):
    state: str
    last_m1_time: int | None

    def connect(self) -> None: ...
    def poll(self) -> tuple[M1Bar | None, SpreadQuote]: ...
    def close(self) -> None: ...


def _pip_size(point: float, digits: int) -> float:
    # ponytail: 3/5-digit FX convention
    return point * (10 if digits in (3, 5) else 1)


def _spread_from_tick(bid: float, ask: float, point: float, digits: int) -> float:
    return (ask - bid) / _pip_size(point, digits)


@dataclass
class LiveIngress:
    """Read-only forward EURUSD M1 stream via guarded MT5."""

    config: dict
    symbol: str = SYMBOL
    state: str = "idle"
    last_m1_time: int | None = None
    _point: float = 0.00001
    _digits: int = 5
    _last_close: float | None = None

    def connect(self) -> None:
        self.state = "connecting"
        if not mt5.initialize():
            err = mt5.last_error()
            self.state = "error"
            raise IngressError("mt5_initialize_failed", str(err))

        info = mt5.terminal_info()
        if info is None or not info.connected:
            self.state = "error"
            raise IngressError("mt5_terminal_disconnected", "terminal not connected")

        if not mt5.symbol_select(self.symbol, True):
            err = mt5.last_error()
            self.state = "error"
            raise IngressError("symbol_select_failed", str(err))

        sym = mt5.symbol_info(self.symbol)
        if sym is None:
            self.state = "error"
            raise IngressError("symbol_info_missing", self.symbol)

        self._point = float(sym.point)
        self._digits = int(sym.digits)
        self.state = "streaming"
        log.info("ingress connected symbol=%s", self.symbol)

    def _ensure_live(self) -> None:
        info = mt5.terminal_info()
        if info is None or not info.connected:
            self.state = "error"
            raise IngressError("mt5_disconnected", "terminal lost connection")

    def _read_spread(self) -> SpreadQuote:
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is not None and tick.bid > 0 and tick.ask > 0:
            pips = _spread_from_tick(tick.bid, tick.ask, self._point, self._digits)
            return SpreadQuote(pips=pips, source="tick")
        fallback = float(self.config["broker"]["spread_pips"])
        log.info("spread source=fallback pips=%.2f", fallback)
        return SpreadQuote(pips=fallback, source="fallback")

    def poll(self) -> tuple[M1Bar | None, SpreadQuote]:
        if self.state == "error":
            raise IngressError("error", "poll after error")
        self._ensure_live()

        rates = mt5.copy_rates_from_pos(self.symbol, TIMEFRAME_M1, 0, 1)
        if rates is None or len(rates) == 0:
            err = mt5.last_error()
            self.state = "error"
            raise IngressError("m1_rates_unavailable", str(err))

        row = rates[0]
        bar_time = int(row["time"])
        close = float(row["close"])
        is_new = self.last_m1_time is None or bar_time > self.last_m1_time
        is_update = (
            self.last_m1_time == bar_time
            and self._last_close is not None
            and close != self._last_close
        )
        if self.last_m1_time is not None and bar_time < self.last_m1_time:
            self.state = "error"
            raise IngressError("m1_time_regressed", f"{bar_time} < {self.last_m1_time}")

        if is_new:
            self.last_m1_time = bar_time
            log.info(
                "m1 ts=%d new=1 o=%.5f h=%.5f l=%.5f c=%.5f",
                bar_time,
                row["open"],
                row["high"],
                row["low"],
                close,
            )
        elif is_update:
            log.info("m1 ts=%d new=0 c=%.5f", bar_time, close)

        self._last_close = close
        bar = M1Bar(
            time=bar_time,
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=close,
            is_new=is_new,
        )
        spread = self._read_spread()
        if spread.source == "tick":
            log.debug("spread source=tick pips=%.2f", spread.pips)
        return bar, spread

    def close(self) -> None:
        mt5.shutdown()
        self.state = "closed"
        log.info("ingress closed")


@dataclass
class MockIngress:
    """Dev harness when MT5 unavailable — monotonic M1 + tick spread."""

    config: dict
    symbol: str = SYMBOL
    state: str = "idle"
    last_m1_time: int | None = None
    _open: float = 1.0850
    _close: float = 1.0850
    _tick: int = 0

    def connect(self) -> None:
        self.state = "streaming"
        now = int(time.time())
        self.last_m1_time = now - (now % 60)
        self._open = self._close
        log.info("ingress mock connected symbol=%s", self.symbol)

    def poll(self) -> tuple[M1Bar | None, SpreadQuote]:
        if self.state == "error":
            raise IngressError("error", "poll after error")
        if os.environ.get("EDGERUNNER_MOCK_FAIL") == "1":
            self.state = "error"
            raise IngressError("mt5_disconnected", "mock disconnect")

        now = int(time.time())
        bar_time = now - (now % 60)
        is_new = self.last_m1_time is None or bar_time > self.last_m1_time
        if self.last_m1_time is not None and bar_time < self.last_m1_time:
            self.state = "error"
            raise IngressError("m1_time_regressed", f"{bar_time} < {self.last_m1_time}")

        prev_close = self._close
        if is_new:
            self._open = self._close
        self._close += 0.00001
        self._tick = (self._tick + 1) % 5
        spread_pips = 0.6 + self._tick * 0.1

        if is_new:
            self.last_m1_time = bar_time
            log.info(
                "m1 ts=%d new=1 o=%.5f h=%.5f l=%.5f c=%.5f",
                bar_time,
                self._open,
                max(self._open, self._close),
                min(self._open, self._close),
                self._close,
            )
        elif self._close != prev_close:
            log.info("m1 ts=%d new=0 c=%.5f", bar_time, self._close)

        bar = M1Bar(
            time=bar_time,
            open=self._open,
            high=max(self._open, self._close),
            low=min(self._open, self._close),
            close=self._close,
            is_new=is_new,
        )
        if os.environ.get("EDGERUNNER_MOCK_NO_TICK") == "1":
            fallback = float(self.config["broker"]["spread_pips"])
            log.info("spread source=fallback pips=%.2f", fallback)
            return bar, SpreadQuote(pips=fallback, source="fallback")
        log.debug("spread source=tick pips=%.2f", spread_pips)
        return bar, SpreadQuote(pips=spread_pips, source="tick")

    def close(self) -> None:
        self.state = "closed"


def make_ingress(config: dict, *, mock: bool | None = None) -> Ingress:
    if mock is None:
        mock = os.environ.get("EDGERUNNER_MOCK_MT5", "").lower() in ("1", "true", "yes")
        if not mock:
            try:
                import MetaTrader5  # noqa: F401
            except ImportError:
                mock = True
    return MockIngress(config) if mock else LiveIngress(config)


def _demo(seconds: float, mock: bool) -> int:
    from edgerunner.config import load_config

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = load_config()
    ingress = make_ingress(cfg, mock=mock)
    ingress.connect()
    deadline = time.time() + seconds
    try:
        while time.time() < deadline:
            ingress.poll()
            time.sleep(1)
    except IngressError as exc:
        log.error("%s", exc)
        return 1
    finally:
        ingress.close()
    return 0
