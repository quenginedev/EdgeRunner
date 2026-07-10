"""Paper engine self-check — forward mock only (A-14)."""

from __future__ import annotations

import logging

from edgerunner.config import load_config
from edgerunner.data.ingress import M1Bar, SpreadQuote
from edgerunner.paper.engine import PaperEngine
from edgerunner.strategy.breakout import BreakoutStrategy, EntryIntent, ExitEvent

log = logging.getLogger(__name__)


def _bar(t: int, o: float, h: float, l: float, c: float, *, is_new: bool) -> M1Bar:
    return M1Bar(time=t, open=o, high=h, low=l, close=c, is_new=is_new)


def _spread(pips: float) -> SpreadQuote:
    return SpreadQuote(pips=pips, source="tick")


def _warmup(strat: BreakoutStrategy, base: int, n: int, px: float = 1.1000) -> int:
    for i in range(n):
        t = base + i * 60
        strat.on_poll(_bar(t, px, px, px, px, is_new=True), _spread(0.5))
    return base + n * 60


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _run_paper(strat: BreakoutStrategy, paper: PaperEngine, bar: M1Bar, sp: SpreadQuote) -> None:
    events = strat.on_poll(bar, sp)
    paper.on_events(events, sp, strat.state.position)


def _demo() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = load_config()
    base = 1_700_000_000 - (1_700_000_000 % 86400)
    n = cfg["strategy"]["lookback_bars"]

    # A-10: equity seeds from config; broker balance ignored
    paper = PaperEngine(cfg)
    _assert(paper.equity == cfg["starting_equity"], "equity init")
    before = paper.equity
    paper.apply_broker_balance(9999.0)
    _assert(paper.equity == before, "broker overwrote equity")

    # A-07, A-08: ledger + costs on round-trip
    strat = BreakoutStrategy(cfg)
    t = _warmup(strat, base, n, 1.1000)
    _run_paper(strat, paper, _bar(t, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True), _spread(0.8))
    _run_paper(strat, paper, _bar(t + 60, 1.1012, 1.1012, 1.1012, 1.1012, is_new=True), _spread(0.8))
    pos = strat.state.position
    _assert(pos is not None, "no strat position")
    _run_paper(
        strat,
        paper,
        _bar(t + 60, pos.entry_price, pos.tp + 0.0001, pos.entry_price, pos.tp, is_new=False),
        _spread(0.8),
    )
    _assert(len(paper.ledger) == 1, "ledger count")
    tr = paper.ledger[0]
    _assert(not tr.open, "still open")
    _assert(tr.direction == "long" and tr.exit_reason == "tp", "trade fields")
    _assert(tr.gross_pnl is not None and tr.net_pnl is not None, "pnl missing")
    _assert(tr.net_pnl < tr.gross_pnl, "costs not applied")
    _assert(tr.entry_time and tr.exit_time and tr.lots > 0, "ledger incomplete")

    # zero-cost → net == gross
    zcfg = {**cfg, "broker": {**cfg["broker"], "spread_pips": 0, "slippage_pips": 0, "commission_per_lot_side": 0}}
    zpaper = PaperEngine(zcfg)
    zstrat = BreakoutStrategy(zcfg)
    tz = _warmup(zstrat, base + 1000, n, 1.1000)
    _run_paper(zstrat, zpaper, _bar(tz, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True), _spread(0))
    _run_paper(zstrat, zpaper, _bar(tz + 60, 1.1012, 1.1012, 1.1012, 1.1012, is_new=True), _spread(0))
    zp = zstrat.state.position
    _run_paper(
        zstrat,
        zpaper,
        _bar(tz + 60, zp.entry_price, zp.tp + 0.0001, zp.entry_price, zp.tp, is_new=False),
        _spread(0),
    )
    zt = zpaper.ledger[0]
    _assert(zt.gross_pnl == zt.net_pnl, "zero-cost net!=gross")

    # A-11: risk steps at milestones only; no step-down on drawdown
    mcfg = {
        **cfg,
        "starting_equity": 50.0,
        "broker": {**cfg["broker"], "spread_pips": 0, "slippage_pips": 0, "commission_per_lot_side": 0},
        "risk": {**cfg["risk"], "base_pct": 1.0},
    }
    mp = PaperEngine(mcfg)
    base_risk = mp.risk_pct
    mp._equity = 74.0
    mp._bump_risk()
    _assert(mp.risk_pct == base_risk, "risk early bump")
    mp._equity = 75.0
    mp._bump_risk()
    _assert(mp.risk_pct >= 1.25, "risk +50%/$75 bump")
    peak_risk = mp.risk_pct
    mp._equity = 55.0
    mp._bump_risk()
    _assert(mp.risk_pct == peak_risk, "risk stepped down on dd")

    # sizing uses current equity + risk
    sp = BreakoutStrategy(mcfg)
    pp = PaperEngine(mcfg)
    ts = _warmup(sp, base + 2000, n, 1.1000)
    eq0 = pp.equity
    _run_paper(sp, pp, _bar(ts, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True), _spread(0.5))
    lots0 = pp.ledger[-1].lots if pp.ledger else 0
    pp._equity = eq0 * 2
    pp._risk_pct = 2.0
    _run_paper(sp, pp, _bar(ts + 60, 1.1012, 1.1012, 1.1012, 1.1012, is_new=True), _spread(0.5))
    _run_paper(sp, pp, _bar(ts + 120, 1.1016, 1.1016, 1.1016, 1.1016, is_new=True), _spread(0.5))
    lots1 = pp.ledger[-1].lots
    _assert(lots1 > lots0, "sizing not equity/risk scaled")

    log.info("paper mock harness ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(_demo())
