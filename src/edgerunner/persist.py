"""Durable session logs — trades + equity + chart snapshots (A-16, E2-A-03, E2-A-11)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path

from edgerunner.data.ingress import M1Bar
from edgerunner.paper.engine import LedgerEntry
from edgerunner.strategy.breakout import BreakoutLevels, EntryIntent

_REPO = Path(__file__).resolve().parents[2]
LOGS_ROOT = _REPO / "logs"
LOG_SNAPSHOT_FILES = ("trades.jsonl", "equity.jsonl", "bars.jsonl", "levels.jsonl", "signals.jsonl")


def new_session_dir(root: Path | None = None) -> Path:
    base = root or LOGS_ROOT
    now = datetime.now(timezone.utc)
    sid = now.strftime("%Y%m%d-%H%M%S")
    d = base / sid
    d.mkdir(parents=True, exist_ok=True)
    meta = {"session_id": sid, "start_ts": int(now.timestamp())}
    (d / "session_meta.json").write_text(
        json.dumps(meta, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    return d


def _line(obj: dict) -> str:
    return json.dumps(obj, separators=(",", ":")) + "\n"


def _ledger_row(entry: LedgerEntry) -> dict:
    return {
        "direction": entry.direction,
        "entry_time": entry.entry_time,
        "entry_price": entry.entry_price,
        "lots": entry.lots,
        "exit_time": entry.exit_time,
        "exit_price": entry.exit_price,
        "gross_pnl": entry.gross_pnl,
        "net_pnl": entry.net_pnl,
        "exit_reason": entry.exit_reason,
        "open": entry.open,
    }


class SessionLog:
    """Append-only JSONL under logs/<session_id>/."""

    def __init__(self, session_dir: Path) -> None:
        self.dir = session_dir
        self.trades_path = session_dir / "trades.jsonl"
        self.equity_path = session_dir / "equity.jsonl"
        self.bars_path = session_dir / "bars.jsonl"
        self.levels_path = session_dir / "levels.jsonl"
        self.signals_path = session_dir / "signals.jsonl"

    def log_trade_open(self, entry: LedgerEntry) -> None:
        row = {"event": "open", **_ledger_row(entry)}
        self.trades_path.open("a", encoding="utf-8").write(_line(row))

    def log_trade_close(self, entry: LedgerEntry) -> None:
        row = {"event": "close", **_ledger_row(entry)}
        self.trades_path.open("a", encoding="utf-8").write(_line(row))

    def log_equity(self, ts: int, equity: float, session_pnl: float, risk_pct: float) -> None:
        row = {
            "ts": ts,
            "equity": round(equity, 2),
            "session_pnl": round(session_pnl, 2),
            "risk_pct": risk_pct,
        }
        self.equity_path.open("a", encoding="utf-8").write(_line(row))

    def log_bar(self, bar: M1Bar) -> None:
        row = {
            "time": bar.time,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "is_new": bar.is_new,
        }
        self.bars_path.open("a", encoding="utf-8").write(_line(row))

    def log_levels(self, levels: BreakoutLevels) -> None:
        self.levels_path.open("a", encoding="utf-8").write(_line(snapshot_to_dict(levels)))

    def log_signal(self, intent: EntryIntent) -> None:
        self.signals_path.open("a", encoding="utf-8").write(_line(snapshot_to_dict(intent)))


def session_data_mtime(session_dir: Path) -> float | None:
    mtimes = [
        p.stat().st_mtime
        for name in LOG_SNAPSHOT_FILES
        if (p := session_dir / name).is_file()
    ]
    return max(mtimes) if mtimes else None


def is_session_live(session_dir: Path, within_sec: float = 5.0) -> bool:
    mt = session_data_mtime(session_dir)
    return mt is not None and (time.time() - mt) <= within_sec


def snapshot_to_dict(obj: object) -> dict | list | object:
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: snapshot_to_dict(v) for k, v in asdict(obj).items()}
    if isinstance(obj, list):
        return [snapshot_to_dict(x) for x in obj]
    return obj


def _demo() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        d = new_session_dir(Path(tmp))
        meta = json.loads((d / "session_meta.json").read_text(encoding="utf-8"))
        assert meta["session_id"] == d.name
        assert meta["start_ts"] > 0
        slog = SessionLog(d)
        bar = M1Bar(time=1_700_000_000, open=1.1, high=1.11, low=1.09, close=1.105, is_new=True)
        lv = BreakoutLevels(session_high=1.11, session_low=1.09, range_high=1.105, range_low=1.095, bar_time=bar.time)
        sig = EntryIntent(direction="long", time=bar.time, price=1.105, level=1.104, level_kind="session_high")
        slog.log_bar(bar)
        slog.log_levels(lv)
        slog.log_signal(sig)
        for path in (slog.bars_path, slog.levels_path, slog.signals_path):
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            assert len(lines) == 1
            json.loads(lines[0])
        slog.log_equity(1_700_000_000, 50.0, 0.0, 1.0)
        assert is_session_live(d)
        assert session_data_mtime(d) is not None


if __name__ == "__main__":
    _demo()
    print("persist ok")
