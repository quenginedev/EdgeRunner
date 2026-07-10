"""Session index — scan logs/ read-only (E2-A-02)."""

from __future__ import annotations

import json
from pathlib import Path

from edgerunner.persist import LOGS_ROOT, is_session_live


def read_jsonl(path: Path) -> tuple[list[dict], list[str]]:
    if not path.is_file():
        return [], []
    rows: list[dict] = []
    errors: list[str] = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if not isinstance(obj, dict):
                errors.append(f"{path.name}:{i}: expected object, got {type(obj).__name__}")
                continue
            rows.append(obj)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}:{i}: {exc.msg}")
    return rows, errors


def _closed_trades(trades: list[dict]) -> list[dict]:
    out: list[dict] = []
    for row in trades:
        if row.get("event") == "close" or row.get("open") is False:
            out.append(row)
    return out


def _index_session(session_dir: Path) -> dict | None:
    trades, trade_errs = read_jsonl(session_dir / "trades.jsonl")
    equity, equity_errs = read_jsonl(session_dir / "equity.jsonl")
    warnings = trade_errs + equity_errs

    if not trades and not equity:
        if not any(session_dir.iterdir()):
            return {"session_id": session_dir.name, "status": "empty", "warnings": ["empty directory"]}
        return None

    meta: dict | None = None
    meta_path = session_dir / "session_meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            warnings.append(f"session_meta.json: {exc.msg}")

    closed = _closed_trades(trades)
    net_pnl = sum(float(t.get("net_pnl") or 0) for t in closed)
    bars, bar_errs = read_jsonl(session_dir / "bars.jsonl")
    levels, level_errs = read_jsonl(session_dir / "levels.jsonl")
    signals, sig_errs = read_jsonl(session_dir / "signals.jsonl")
    warnings.extend(bar_errs + level_errs + sig_errs)

    return {
        "session_id": session_dir.name,
        "status": "ok",
        "start_ts": meta.get("start_ts") if meta else None,
        "trade_count": len(closed),
        "net_pnl": round(net_pnl, 2),
        "has_trades": bool(trades),
        "has_equity": bool(equity),
        "has_snapshots": bool(bars or levels or signals),
        "live": is_session_live(session_dir),
        "warnings": warnings,
    }


def scan_sessions(logs_root: Path | None = None) -> list[dict]:
    root = logs_root or LOGS_ROOT
    if not root.is_dir():
        return []
    out: list[dict] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        row = _index_session(d)
        if row is not None:
            out.append(row)
    return out


def load_session(session_id: str, logs_root: Path | None = None) -> dict | None:
    root = logs_root or LOGS_ROOT
    session_dir = root / session_id
    if not session_dir.is_dir():
        return None

    trades, trade_errs = read_jsonl(session_dir / "trades.jsonl")
    equity, equity_errs = read_jsonl(session_dir / "equity.jsonl")
    if not trades and not equity:
        return None

    meta: dict | None = None
    meta_path = session_dir / "session_meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            trade_errs.append(f"session_meta.json: {exc.msg}")

    bars, bar_errs = read_jsonl(session_dir / "bars.jsonl")
    levels, level_errs = read_jsonl(session_dir / "levels.jsonl")
    signals, sig_errs = read_jsonl(session_dir / "signals.jsonl")
    warnings = trade_errs + equity_errs + bar_errs + level_errs + sig_errs

    return {
        "session_id": session_id,
        "metadata": meta,
        "trades": trades,
        "equity": equity,
        "snapshots": {
            "bars": bars or None,
            "levels": levels or None,
            "signals": signals or None,
        },
        "live": is_session_live(session_dir),
        "warnings": warnings,
    }


def _realtime_demo() -> None:
    import tempfile

    from edgerunner.paper.engine import LedgerEntry
    from edgerunner.persist import SessionLog, new_session_dir

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        d = new_session_dir(root)
        sid = d.name
        slog = SessionLog(d)
        n0 = len((load_session(sid, root) or {}).get("equity") or [])
        slog.log_equity(1_700_000_000, 50.0, 0.0, 1.0)
        n1 = len((load_session(sid, root) or {}).get("equity") or [])
        assert n1 == n0 + 1
        slog.log_trade_close(
            LedgerEntry(
                direction="long",
                entry_time=1_700_000_000,
                entry_price=1.1,
                lots=0.01,
                exit_time=1_700_000_060,
                exit_price=1.101,
                gross_pnl=1.0,
                net_pnl=0.54,
                exit_reason="tp",
                open=False,
            )
        )
        row = next(s for s in scan_sessions(root) if s["session_id"] == sid)
        assert row["net_pnl"] == 0.54
        assert row["live"]
        from edgerunner.dashboard.analytics import aggregate

        agg = aggregate(root)
        assert agg["kpis"]["total_trades"] == 1
        assert agg["kpis"]["net_pnl"] == 0.54
        assert any(s["session_id"] == sid and s["net_pnl"] == 0.54 for s in agg["sessions"])


def _demo() -> None:
    rows = scan_sessions()
    assert isinstance(rows, list)
    ok = [r for r in rows if r.get("status") == "ok"]
    assert ok, "expected at least one seeded session"
    detail = load_session(ok[0]["session_id"])
    assert detail and "trades" in detail


if __name__ == "__main__":
    _demo()
    _realtime_demo()
    print("dashboard.index ok")
