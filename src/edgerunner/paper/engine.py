"""Paper fills, costs, equity, compounding risk (A-07, A-08, A-10, A-11)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Literal

from edgerunner.data.ingress import SpreadQuote
from edgerunner.strategy.breakout import EntryIntent, ExitEvent, OpenPosition

log = logging.getLogger(__name__)

PIP = 0.0001
# ponytail: EURUSD USD-account convention; broker-specific pip value later
PIP_VALUE_PER_LOT = 10.0
CONTRACT_SIZE = 100_000

FillSide = Literal["entry", "exit"]


@dataclass
class LedgerEntry:
    direction: str
    entry_time: int
    entry_price: float
    lots: float
    exit_time: int | None = None
    exit_price: float | None = None
    gross_pnl: float | None = None
    net_pnl: float | None = None
    exit_reason: str | None = None
    open: bool = True


@dataclass
class PaperEngine:
    config: dict
    apply_delays: bool = True
    _start: float = field(init=False)
    _equity: float = field(init=False)
    _risk_pct: float = field(init=False)
    _ms_idx: int = field(init=False, default=0)
    _spread_pips: float = field(init=False)
    _slip_pips: float = field(init=False)
    _comm_side: float = field(init=False)
    _milestones: list[dict] = field(init=False)
    ledger: list[LedgerEntry] = field(init=False)
    _open: LedgerEntry | None = field(init=False, default=None)
    _entry_mid: float = field(init=False, default=0.0)
    _entry_comm: float = field(init=False, default=0.0)
    _entry_delay_ms: int = field(init=False, default=0)
    _exit_delay_ms: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        self._start = float(self.config["starting_equity"])
        self._equity = self._start
        risk = self.config["risk"]
        self._risk_pct = float(risk["base_pct"])
        self._milestones = list(risk.get("milestones", []))
        broker = self.config["broker"]
        self._spread_pips = float(broker["spread_pips"])
        self._slip_pips = float(broker["slippage_pips"])
        self._comm_side = float(broker["commission_per_lot_side"])
        self._entry_delay_ms = int(broker.get("entry_delay_ms", 0))
        self._exit_delay_ms = int(broker.get("exit_delay_ms", 0))
        self.ledger = []

    @property
    def equity(self) -> float:
        return self._equity

    @property
    def risk_pct(self) -> float:
        return self._risk_pct

    def apply_broker_balance(self, balance: float) -> None:
        """Mid-session broker reads never overwrite paper equity (A-10)."""
        log.debug("broker balance %.2f ignored paper=%.2f", balance, self._equity)

    def _spread_for(self, spread: SpreadQuote) -> float:
        return spread.pips if spread.pips > 0 else self._spread_pips

    def _fill(
        self,
        mid: float,
        direction: str,
        side: FillSide,
        spread_pips: float,
    ) -> float:
        slip = self._slip_pips * PIP
        half = (spread_pips * PIP) / 2
        if direction == "long":
            return mid + half + slip if side == "entry" else mid - half - slip
        return mid - half - slip if side == "entry" else mid + half + slip

    def _size_lots(self, sl_pips: float) -> float:
        if sl_pips <= 0:
            return 0.01
        risk_usd = self._equity * self._risk_pct / 100
        lots = risk_usd / (sl_pips * PIP_VALUE_PER_LOT)
        return max(0.01, round(lots, 2))

    def _bump_risk(self) -> None:
        while self._ms_idx < len(self._milestones):
            ms = self._milestones[self._ms_idx]
            if "equity_pct_gain" in ms:
                thresh = self._start * (1 + float(ms["equity_pct_gain"]) / 100)
            else:
                thresh = float(ms["equity_abs"])
            if self._equity < thresh:
                break
            target = float(ms["risk_pct"])
            if target > self._risk_pct:
                self._risk_pct = target
                log.info("risk milestone %.2f%% equity=%.2f", self._risk_pct, self._equity)
            self._ms_idx += 1

    def on_entry(
        self,
        intent: EntryIntent,
        pos: OpenPosition,
        spread: SpreadQuote,
    ) -> LedgerEntry | None:
        if self.apply_delays and self._entry_delay_ms > 0:
            time.sleep(self._entry_delay_ms / 1000)
        if self._open is not None:
            return None
        sp = self._spread_for(spread)
        sl_pips = abs(intent.price - pos.sl) / PIP
        lots = self._size_lots(sl_pips)
        fill = self._fill(intent.price, intent.direction, "entry", sp)
        comm = lots * self._comm_side
        self._equity -= comm
        self._entry_comm = comm
        self._entry_mid = intent.price
        entry = LedgerEntry(
            direction=intent.direction,
            entry_time=intent.time,
            entry_price=fill,
            lots=lots,
        )
        self._open = entry
        self.ledger.append(entry)
        log.info(
            "paper entry %s lots=%.2f fill=%.5f equity=%.2f risk=%.2f%%",
            intent.direction,
            lots,
            fill,
            self._equity,
            self._risk_pct,
        )
        return entry

    def on_exit(self, exit_ev: ExitEvent, spread: SpreadQuote) -> LedgerEntry | None:
        if self.apply_delays and self._exit_delay_ms > 0:
            time.sleep(self._exit_delay_ms / 1000)
        entry = self._open
        if entry is None:
            return None
        sp = self._spread_for(spread)
        exit_fill = self._fill(exit_ev.price, entry.direction, "exit", sp)
        sign = 1.0 if entry.direction == "long" else -1.0
        gross = sign * (exit_ev.price - self._entry_mid) * entry.lots * CONTRACT_SIZE
        fill_pnl = sign * (exit_fill - entry.entry_price) * entry.lots * CONTRACT_SIZE
        exit_comm = entry.lots * self._comm_side
        net = fill_pnl - self._entry_comm - exit_comm
        entry.exit_time = exit_ev.time
        entry.exit_price = exit_fill
        entry.gross_pnl = gross
        entry.net_pnl = net
        entry.exit_reason = exit_ev.reason
        entry.open = False
        self._equity += fill_pnl - exit_comm
        self._open = None
        self._entry_comm = 0.0
        self._bump_risk()
        log.info(
            "paper exit %s gross=%.2f net=%.2f equity=%.2f",
            exit_ev.reason,
            gross,
            net,
            self._equity,
        )
        return entry

    def on_events(
        self,
        events: list[object],
        spread: SpreadQuote,
        position: OpenPosition | None,
    ) -> list[LedgerEntry]:
        """Consume strategy EntryIntent / ExitEvent stream."""
        out: list[LedgerEntry] = []
        for ev in events:
            if isinstance(ev, EntryIntent) and position is not None:
                le = self.on_entry(ev, position, spread)
                if le:
                    out.append(le)
            elif isinstance(ev, ExitEvent):
                le = self.on_exit(ev, spread)
                if le:
                    out.append(le)
        return out
