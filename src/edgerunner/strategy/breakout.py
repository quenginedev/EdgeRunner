"""Breakout levels, entry intents, exits, spread gate (A-04–A-06, A-09)."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from edgerunner.data.ingress import M1Bar, SpreadQuote

log = logging.getLogger(__name__)

Direction = Literal["long", "short"]
ExitReason = Literal["sl", "tp", "time_stop"]


@dataclass(frozen=True)
class BreakoutLevels:
    session_high: float
    session_low: float
    range_high: float
    range_low: float
    bar_time: int


@dataclass(frozen=True)
class EntryIntent:
    direction: Direction
    time: int
    price: float
    level: float
    level_kind: str


@dataclass
class OpenPosition:
    direction: Direction
    entry_time: int
    entry_price: float
    sl: float
    tp: float
    bars_held: int = 0


@dataclass(frozen=True)
class ExitEvent:
    reason: ExitReason
    time: int
    price: float


@dataclass
class StrategyState:
    levels: BreakoutLevels | None = None
    position: OpenPosition | None = None
    gate_open: bool = True
    last_spread_pips: float = 0.0


@dataclass
class BreakoutStrategy:
    config: dict
    _lookback: int = field(init=False)
    _sl_pips: float = field(init=False)
    _tp_r: float = field(init=False)
    _time_stop: int = field(init=False)
    _spread_max: float = field(init=False)
    _pip: float = field(init=False, default=0.0001)
    _completed: deque[M1Bar] = field(init=False)
    _forming: M1Bar | None = field(init=False, default=None)
    _session_day: int | None = field(init=False, default=None)
    _session_high: float | None = field(init=False, default=None)
    _session_low: float | None = field(init=False, default=None)
    state: StrategyState = field(init=False)

    def __post_init__(self) -> None:
        s = self.config["strategy"]
        self._lookback = int(s["lookback_bars"])
        self._sl_pips = float(s["stop_loss_pips"])
        self._tp_r = float(s["take_profit_r"])
        self._time_stop = int(s["time_stop_bars"])
        self._spread_max = float(s["spread_max_pips"])
        self._completed = deque(maxlen=max(self._lookback, 1))
        self.state = StrategyState()

    def on_poll(self, bar: M1Bar, spread: SpreadQuote) -> list[object]:
        """Forward bar + spread tick → level/entry/exit events."""
        out: list[object] = []
        self._sync_gate(spread)
        out.extend(self._check_exits(bar))

        if bar.is_new:
            if self._forming is not None:
                out.extend(self._on_bar_closed(self._forming))
            self._forming = bar
        elif self._forming is not None and bar.time == self._forming.time:
            self._forming = bar

        return out

    def _sync_gate(self, spread: SpreadQuote) -> None:
        was = self.state.gate_open
        self.state.last_spread_pips = spread.pips
        self.state.gate_open = spread.pips <= self._spread_max
        if was and not self.state.gate_open:
            log.info("spread_gate closed spread=%.2f max=%.2f", spread.pips, self._spread_max)
        elif not was and self.state.gate_open:
            log.info("spread_gate open spread=%.2f max=%.2f", spread.pips, self._spread_max)

    def _range_levels(self) -> tuple[float | None, float | None]:
        if not self._completed:
            return None, None
        highs = [b.high for b in self._completed]
        lows = [b.low for b in self._completed]
        return max(highs), min(lows)

    def _resistance(self) -> tuple[float | None, str]:
        rh, _ = self._range_levels()
        vals: list[tuple[float, str]] = []
        if self._session_high is not None:
            vals.append((self._session_high, "session_high"))
        if rh is not None:
            vals.append((rh, "range_high"))
        if not vals:
            return None, ""
        best = max(vals, key=lambda x: x[0])
        return best

    def _support(self) -> tuple[float | None, str]:
        _, rl = self._range_levels()
        vals: list[tuple[float, str]] = []
        if self._session_low is not None:
            vals.append((self._session_low, "session_low"))
        if rl is not None:
            vals.append((rl, "range_low"))
        if not vals:
            return None, ""
        best = min(vals, key=lambda x: x[0])
        return best

    def _emit_levels(self, bar_time: int) -> BreakoutLevels | None:
        rh, rl = self._range_levels()
        if self._session_high is None or self._session_low is None or rh is None or rl is None:
            return None
        lv = BreakoutLevels(
            session_high=self._session_high,
            session_low=self._session_low,
            range_high=rh,
            range_low=rl,
            bar_time=bar_time,
        )
        self.state.levels = lv
        log.info(
            "levels ts=%d sess H/L=%.5f/%.5f range H/L=%.5f/%.5f",
            bar_time,
            lv.session_high,
            lv.session_low,
            lv.range_high,
            lv.range_low,
        )
        return lv

    def _roll_session(self, bar: M1Bar) -> None:
        day = datetime.fromtimestamp(bar.time, tz=timezone.utc).date().toordinal()
        if self._session_day != day:
            self._session_day = day
            self._session_high = bar.high
            self._session_low = bar.low
            return
        self._session_high = max(self._session_high or bar.high, bar.high)
        self._session_low = min(self._session_low or bar.low, bar.low)

    def _on_bar_closed(self, bar: M1Bar) -> list[object]:
        out: list[object] = []
        resistance, res_kind = self._resistance()
        support, sup_kind = self._support()

        if self.state.position is not None:
            self.state.position.bars_held += 1
            if self._time_stop > 0 and self.state.position.bars_held >= self._time_stop:
                ev = self._close_position("time_stop", bar.time, bar.close)
                if ev:
                    out.append(ev)

        if self.state.position is None and self.state.gate_open:
            if resistance is not None and bar.close > resistance:
                out.append(self._open("long", bar, resistance, res_kind))
            elif support is not None and bar.close < support:
                out.append(self._open("short", bar, support, sup_kind))

        self._roll_session(bar)
        self._completed.append(bar)
        lv = self._emit_levels(bar.time)
        if lv:
            out.insert(0, lv)
        return out

    def _open(self, direction: Direction, bar: M1Bar, level: float, kind: str) -> EntryIntent:
        sl_dist = self._sl_pips * self._pip
        if direction == "long":
            sl = bar.close - sl_dist
            tp = bar.close + sl_dist * self._tp_r
        else:
            sl = bar.close + sl_dist
            tp = bar.close - sl_dist * self._tp_r
        self.state.position = OpenPosition(
            direction=direction,
            entry_time=bar.time,
            entry_price=bar.close,
            sl=sl,
            tp=tp,
        )
        intent = EntryIntent(
            direction=direction,
            time=bar.time,
            price=bar.close,
            level=level,
            level_kind=kind,
        )
        log.info(
            "entry %s ts=%d px=%.5f level=%s@%.5f sl=%.5f tp=%.5f",
            direction,
            bar.time,
            bar.close,
            kind,
            level,
            sl,
            tp,
        )
        return intent

    def _check_exits(self, bar: M1Bar) -> list[ExitEvent]:
        pos = self.state.position
        if pos is None:
            return []
        if pos.direction == "long":
            if bar.low <= pos.sl:
                ev = self._close_position("sl", bar.time, pos.sl)
                return [ev] if ev else []
            if bar.high >= pos.tp:
                ev = self._close_position("tp", bar.time, pos.tp)
                return [ev] if ev else []
        else:
            if bar.high >= pos.sl:
                ev = self._close_position("sl", bar.time, pos.sl)
                return [ev] if ev else []
            if bar.low <= pos.tp:
                ev = self._close_position("tp", bar.time, pos.tp)
                return [ev] if ev else []
        return []

    def _close_position(self, reason: ExitReason, ts: int, price: float) -> ExitEvent | None:
        if self.state.position is None:
            return None
        ev = ExitEvent(reason=reason, time=ts, price=price)
        log.info("exit %s ts=%d px=%.5f", reason, ts, price)
        self.state.position = None
        return ev
