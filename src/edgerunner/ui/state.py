"""Thread-safe session snapshot for UI (A-12, A-13)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from edgerunner.persist import snapshot_to_dict
from edgerunner.strategy.breakout import BreakoutLevels, EntryIntent


@dataclass
class BarPoint:
    time: int
    open: float
    high: float
    low: float
    close: float


@dataclass
class TradeMarker:
    direction: str
    entry_time: int
    entry_price: float
    exit_time: int | None
    exit_price: float | None
    open: bool
    net_pnl: float | None


@dataclass
class SessionSnapshot:
    bars: list[BarPoint] = field(default_factory=list)
    levels: BreakoutLevels | None = None
    signals: list[EntryIntent] = field(default_factory=list)
    trades: list[TradeMarker] = field(default_factory=list)
    equity: float = 0.0
    starting_equity: float = 0.0
    session_pnl: float = 0.0
    risk_pct: float = 0.0
    spread_pips: float = 0.0
    spread_source: str = ""
    gate_open: bool = True
    position_direction: str | None = None
    position_entry: float | None = None
    position_sl: float | None = None
    position_tp: float | None = None
    session_dir: str = ""
    ingress_state: str = "idle"


class SessionState:
    def __init__(self, starting_equity: float, max_bars: int = 200) -> None:
        self._lock = threading.Lock()
        self._max_bars = max_bars
        self._snap = SessionSnapshot(starting_equity=starting_equity, equity=starting_equity)

    def update(self, **kwargs: object) -> None:
        with self._lock:
            for k, v in kwargs.items():
                setattr(self._snap, k, v)

    def upsert_bar(self, bar: BarPoint) -> None:
        with self._lock:
            bars = self._snap.bars
            if bars and bars[-1].time == bar.time:
                bars[-1] = bar
            else:
                bars.append(bar)
            if len(bars) > self._max_bars:
                del bars[: len(bars) - self._max_bars]

    def add_signal(self, intent: EntryIntent) -> None:
        with self._lock:
            self._snap.signals.append(intent)
            if len(self._snap.signals) > 100:
                self._snap.signals = self._snap.signals[-100:]

    def to_json(self) -> dict:
        with self._lock:
            s = self._snap
            pos = None
            if s.position_direction:
                pos = {
                    "direction": s.position_direction,
                    "entry_price": s.position_entry,
                    "sl": s.position_sl,
                    "tp": s.position_tp,
                }
            return {
                "bars": [snapshot_to_dict(b) for b in s.bars],
                "levels": snapshot_to_dict(s.levels) if s.levels else None,
                "signals": [snapshot_to_dict(x) for x in s.signals],
                "trades": [snapshot_to_dict(t) for t in s.trades],
                "equity": s.equity,
                "starting_equity": s.starting_equity,
                "session_pnl": s.session_pnl,
                "risk_pct": s.risk_pct,
                "spread_pips": s.spread_pips,
                "spread_source": s.spread_source,
                "gate_open": s.gate_open,
                "position": pos,
                "session_dir": s.session_dir,
                "ingress_state": s.ingress_state,
            }
