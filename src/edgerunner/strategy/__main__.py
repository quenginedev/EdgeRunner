"""Forward mock harness — no bulk replay (A-14)."""

from __future__ import annotations

import logging

from edgerunner.config import load_config
from edgerunner.data.ingress import M1Bar, SpreadQuote
from edgerunner.strategy.breakout import BreakoutStrategy, EntryIntent, ExitEvent

log = logging.getLogger(__name__)


def _bar(t: int, o: float, h: float, l: float, c: float, *, is_new: bool) -> M1Bar:
    return M1Bar(time=t, open=o, high=h, low=l, close=c, is_new=is_new)


def _spread(pips: float) -> SpreadQuote:
    return SpreadQuote(pips=pips, source="tick")


def _warmup(strat: BreakoutStrategy, base: int, n: int, px: float = 1.1000) -> int:
    """Seed N completed bars at flat price — forward push only. Returns next bar ts."""
    for i in range(n):
        t = base + i * 60
        strat.on_poll(_bar(t, px, px, px, px, is_new=True), _spread(0.5))
    return base + n * 60


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _demo() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = load_config()
    base = 1_700_000_000 - (1_700_000_000 % 86400)

    n = cfg["strategy"]["lookback_bars"]

    # A-04: levels update on forward bar close only
    s = BreakoutStrategy(cfg)
    t = _warmup(s, base, n)
    assert s.state.levels is not None
    lv0 = s.state.levels
    s.on_poll(_bar(t, 1.1000, 1.1005, 1.0995, 1.1002, is_new=True), _spread(0.5))
    _assert(s.state.levels is not None and s.state.levels.bar_time > lv0.bar_time, "levels stale")

    # A-05: wick-only no signal; close beyond → intent
    s2 = BreakoutStrategy(cfg)
    t2 = _warmup(s2, base + 2000, n, 1.1000)
    s2.on_poll(_bar(t2, 1.1000, 1.1010, 1.0990, 1.1000, is_new=True), _spread(0.5))
    wick_close = s2.on_poll(
        _bar(t2 + 60, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True),
        _spread(0.5),
    )
    _assert(not any(isinstance(e, EntryIntent) for e in wick_close), "wick-only fired")
    brk = s2.on_poll(
        _bar(t2 + 120, 1.1012, 1.1012, 1.1012, 1.1012, is_new=True),
        _spread(0.5),
    )
    _assert(any(isinstance(e, EntryIntent) and e.direction == "long" for e in brk), "no long on close break")

    # A-06: SL before TP when both in bar
    s3 = BreakoutStrategy(cfg)
    t3 = _warmup(s3, base + 3000, n, 1.1000)
    s3.on_poll(_bar(t3, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True), _spread(0.5))
    s3.on_poll(_bar(t3 + 60, 1.1012, 1.1012, 1.1012, 1.1012, is_new=True), _spread(0.5))
    _assert(s3.state.position is not None, "no position")
    pos = s3.state.position
    sl_hit = s3.on_poll(
        _bar(t3 + 60, pos.entry_price, pos.entry_price, pos.sl - 0.0001, pos.sl, is_new=False),
        _spread(0.5),
    )
    _assert(
        any(isinstance(e, ExitEvent) and e.reason == "sl" for e in sl_hit),
        "sl exit missing",
    )

    # A-09: spread gate blocks entry; exits still allowed
    s4 = BreakoutStrategy(cfg)
    t4 = _warmup(s4, base + 4000, n, 1.1000)
    wide = s4.on_poll(
        _bar(t4, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True),
        _spread(cfg["strategy"]["spread_max_pips"] + 1.0),
    )
    _assert(not any(isinstance(e, EntryIntent) for e in wide), "entry through gate")
    _assert(not s4.state.gate_open, "gate should close")
    s4.on_poll(
        _bar(t4 + 60, 1.1016, 1.1016, 1.1016, 1.1016, is_new=True),
        _spread(cfg["strategy"]["spread_max_pips"] + 1.0),
    )
    narrow = s4.on_poll(
        _bar(t4 + 120, 1.1016, 1.1016, 1.1016, 1.1016, is_new=True),
        _spread(0.5),
    )
    _assert(s4.state.gate_open, "gate should reopen")
    _assert(any(isinstance(e, EntryIntent) for e in narrow), "entry after gate reopen")

    s5 = BreakoutStrategy(cfg)
    t5 = _warmup(s5, base + 5000, n, 1.1000)
    s5.on_poll(_bar(t5, 1.1000, 1.1015, 1.0995, 1.1012, is_new=True), _spread(0.5))
    s5.on_poll(_bar(t5 + 60, 1.1012, 1.1012, 1.1012, 1.1012, is_new=True), _spread(0.5))
    pos5 = s5.state.position
    _assert(pos5 is not None, "setup position")
    exit_wide = s5.on_poll(
        _bar(t5 + 60, pos5.entry_price, pos5.tp + 0.0001, pos5.entry_price, pos5.tp, is_new=False),
        _spread(cfg["strategy"]["spread_max_pips"] + 2.0),
    )
    _assert(any(isinstance(e, ExitEvent) and e.reason == "tp" for e in exit_wide), "exit blocked by gate")

    log.info("strategy mock harness ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(_demo())
