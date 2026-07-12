"""Main loop: ingress → strategy → paper → UI + logs (T5)."""

from __future__ import annotations

import logging
import signal
import time
from typing import TYPE_CHECKING

from edgerunner.data.ingress import IngressError, M1Bar, make_ingress
from edgerunner.forward import max_warmup_bars
from edgerunner.mt5.guard import mt5
from edgerunner.paper.engine import LedgerEntry, PaperEngine
from edgerunner.persist import SessionLog, new_session_dir
from edgerunner.strategy.breakout import BreakoutLevels, BreakoutStrategy, EntryIntent, ExitEvent
from edgerunner.ui import BarPoint, SessionState, TradeMarker, start_ui

if TYPE_CHECKING:
    from edgerunner.data.ingress import Ingress

log = logging.getLogger(__name__)

TIMEFRAME_M1 = 1
_EQUITY_INTERVAL = 60.0


def _warmup_live(ingress: Ingress, strategy: BreakoutStrategy, config: dict) -> None:
    from edgerunner.data.ingress import LiveIngress

    if not isinstance(ingress, LiveIngress):
        return
    n = min(max_warmup_bars(config), 100)
    rates = mt5.copy_rates_from_pos(ingress.symbol, TIMEFRAME_M1, 0, n)
    if rates is None or len(rates) < 2:
        return
    spread_pips = float(config["broker"]["spread_pips"])
    from edgerunner.data.ingress import SpreadQuote

    sp = SpreadQuote(pips=spread_pips, source="fallback")
    for row in rates[:-1]:
        bar = M1Bar(
            time=int(row["time"]),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            is_new=True,
        )
        strategy.on_poll(bar, sp)


def _ledger_markers(ledger: list[LedgerEntry]) -> list[TradeMarker]:
    out: list[TradeMarker] = []
    for e in ledger:
        out.append(
            TradeMarker(
                direction=e.direction,
                entry_time=e.entry_time,
                entry_price=e.entry_price,
                exit_time=e.exit_time,
                exit_price=e.exit_price,
                open=e.open,
                net_pnl=e.net_pnl,
            )
        )
    return out


def _position_fields(strategy: BreakoutStrategy) -> dict:
    pos = strategy.state.position
    if pos is None:
        return {
            "position_direction": None,
            "position_entry": None,
            "position_sl": None,
            "position_tp": None,
        }
    return {
        "position_direction": pos.direction,
        "position_entry": pos.entry_price,
        "position_sl": pos.sl,
        "position_tp": pos.tp,
    }


def run_session(
    config: dict,
    *,
    mock: bool | None = None,
    ui_port: int = 8765,
    poll_interval: float = 1.0,
    run_seconds: float | None = None,
) -> int:
    session_dir = new_session_dir()
    slog = SessionLog(session_dir)
    state = SessionState(float(config["starting_equity"]))
    state.update(session_dir=str(session_dir))

    ui_srv = start_ui(state, port=ui_port)
    ingress = make_ingress(config, mock=mock)
    strategy = BreakoutStrategy(config)
    paper = PaperEngine(config)
    stop = False

    def _sig(_signum: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    last_equity_write = 0.0
    seen_opens: set[int] = set()
    seen_closes: set[int] = set()

    try:
        ingress.connect()
        _warmup_live(ingress, strategy, config)
        state.update(ingress_state=ingress.state)
        slog.log_equity(int(time.time()), paper.equity, 0.0, paper.risk_pct)

        deadline = time.time() + run_seconds if run_seconds else None
        while not stop:
            if deadline and time.time() >= deadline:
                break
            bar, spread = ingress.poll()
            events = strategy.on_poll(bar, spread)
            paper.on_events(events, spread, strategy.state.position)

            slog.log_bar(bar)
            state.upsert_bar(
                BarPoint(
                    time=bar.time,
                    open=bar.open,
                    high=bar.high,
                    low=bar.low,
                    close=bar.close,
                )
            )
            for ev in events:
                if isinstance(ev, BreakoutLevels):
                    slog.log_levels(ev)
                    state.update(levels=ev)
                elif isinstance(ev, EntryIntent):
                    slog.log_signal(ev)
                    state.add_signal(ev)

            for entry in paper.ledger:
                if entry.entry_time not in seen_opens:
                    seen_opens.add(entry.entry_time)
                    slog.log_trade_open(entry)

            for entry in paper.ledger:
                if not entry.open and entry.entry_time not in seen_closes:
                    seen_closes.add(entry.entry_time)
                    slog.log_trade_close(entry)

            pnl = paper.equity - float(config["starting_equity"])
            state.update(
                equity=paper.equity,
                session_pnl=pnl,
                risk_pct=paper.risk_pct,
                spread_pips=spread.pips,
                spread_source=spread.source,
                gate_open=strategy.state.gate_open,
                trades=_ledger_markers(paper.ledger),
                ingress_state=ingress.state,
                **_position_fields(strategy),
            )

            now = time.time()
            if now - last_equity_write >= _EQUITY_INTERVAL:
                slog.log_equity(int(now), paper.equity, pnl, paper.risk_pct)
                last_equity_write = now

            time.sleep(poll_interval)

    except IngressError as exc:
        log.error("%s", exc)
        state.update(ingress_state=getattr(exc, "state", "error"))
        return 1
    finally:
        slog.log_equity(
            int(time.time()),
            paper.equity,
            paper.equity - float(config["starting_equity"]),
            paper.risk_pct,
        )
        ingress.close()
        ui_srv.shutdown()
        log.info("session logs %s", session_dir)

    return 0


def run_harness(config: dict) -> int:
    """Forward deterministic bars → full loop + logs (dev, A-16)."""
    from edgerunner.data.ingress import M1Bar, SpreadQuote

    session_dir = new_session_dir()
    slog = SessionLog(session_dir)
    state = SessionState(float(config["starting_equity"]))
    state.update(session_dir=str(session_dir))
    strategy = BreakoutStrategy(config)
    paper = PaperEngine(config, apply_delays=False)
    base = 1_700_000_000 - (1_700_000_000 % 86400)
    n = int(config["strategy"]["lookback_bars"])
    sp = SpreadQuote(pips=0.8, source="tick")
    seen_opens: set[int] = set()
    seen_closes: set[int] = set()

    def bar(t: int, o: float, h: float, l: float, c: float, *, is_new: bool) -> M1Bar:
        return M1Bar(time=t, open=o, high=h, low=l, close=c, is_new=is_new)

    def step(b: M1Bar) -> None:
        events = strategy.on_poll(b, sp)
        paper.on_events(events, sp, strategy.state.position)
        slog.log_bar(b)
        state.upsert_bar(BarPoint(b.time, b.open, b.high, b.low, b.close))
        for ev in events:
            if isinstance(ev, BreakoutLevels):
                slog.log_levels(ev)
                state.update(levels=ev)
            elif isinstance(ev, EntryIntent):
                slog.log_signal(ev)
                state.add_signal(ev)
        for entry in paper.ledger:
            if entry.entry_time not in seen_opens:
                seen_opens.add(entry.entry_time)
                slog.log_trade_open(entry)
            if not entry.open and entry.entry_time not in seen_closes:
                seen_closes.add(entry.entry_time)
                slog.log_trade_close(entry)
        pnl = paper.equity - float(config["starting_equity"])
        state.update(
            equity=paper.equity,
            session_pnl=pnl,
            risk_pct=paper.risk_pct,
            spread_pips=sp.pips,
            spread_source=sp.source,
            gate_open=strategy.state.gate_open,
            trades=_ledger_markers(paper.ledger),
            ingress_state="harness",
            **_position_fields(strategy),
        )

    px = 1.1000
    t = base
    for i in range(n):
        step(bar(t + i * 60, px, px, px, px, is_new=True))
    t = base + n * 60
    step(bar(t, px, px + 0.0015, px - 0.0005, px + 0.0012, is_new=True))
    step(bar(t + 60, px + 0.0012, px + 0.0012, px + 0.0012, px + 0.0012, is_new=True))
    pos = strategy.state.position
    if pos is None:
        log.error("harness: no entry")
        return 1
    step(bar(t + 60, pos.entry_price, pos.tp + 0.0001, pos.entry_price, pos.tp, is_new=False))
    slog.log_equity(t + 60, paper.equity, paper.equity - float(config["starting_equity"]), paper.risk_pct)
    if not paper.ledger or paper.ledger[0].open:
        log.error("harness: no closed trade")
        return 1
    log.info("harness ok logs %s trades=%d", session_dir, len(paper.ledger))
    return 0
