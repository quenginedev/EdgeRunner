"""Cross-session KPIs + equity series (E2-A-05, E2-A-06)."""

from __future__ import annotations

from pathlib import Path

from edgerunner.dashboard.index import _closed_trades, load_session, scan_sessions


def _pnl(trade: dict) -> float:
    return float(trade.get("net_pnl") or 0)


def compute_kpis(closed: list[dict], equity_curve: list[dict]) -> dict:
    if not closed:
        return {
            "total_trades": 0,
            "win_rate": 0.0,
            "net_pnl": 0.0,
            "avg_win": None,
            "avg_loss": None,
            "profit_factor": None,
            "max_drawdown": 0.0,
            "avg_hold_time_sec": None,
        }
    pnls = [_pnl(t) for t in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    total = len(pnls)
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    holds = [
        int(t["exit_time"]) - int(t["entry_time"])
        for t in closed
        if t.get("entry_time") is not None and t.get("exit_time") is not None
    ]
    return {
        "total_trades": total,
        "win_rate": round(len(wins) / total * 100, 2),
        "net_pnl": round(sum(pnls), 2),
        "avg_win": round(gross_win / len(wins), 2) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "max_drawdown": _max_drawdown(equity_curve),
        "avg_hold_time_sec": round(sum(holds) / len(holds)) if holds else None,
    }


def _max_drawdown(points: list[dict]) -> float:
    peak: float | None = None
    max_dd = 0.0
    for p in sorted(points, key=lambda x: x["time"]):
        v = float(p["value"])
        peak = v if peak is None or v > peak else peak
        max_dd = max(max_dd, peak - v)
    return round(max_dd, 2)


def filter_sessions(
    sessions: list[dict],
    from_ts: int | None = None,
    to_ts: int | None = None,
) -> list[dict]:
    if from_ts is None and to_ts is None:
        return sessions
    out: list[dict] = []
    for s in sessions:
        ts = s.get("start_ts")
        if ts is None:
            continue
        if from_ts is not None and ts < from_ts:
            continue
        if to_ts is not None and ts > to_ts:
            continue
        out.append(s)
    return out


def sort_sessions(
    sessions: list[dict],
    sort_key: str = "date",
    order: str = "desc",
) -> list[dict]:
    rev = order != "asc"
    if sort_key == "pnl":
        sessions.sort(key=lambda s: float(s.get("net_pnl") or 0), reverse=rev)
    else:
        sessions.sort(key=lambda s: int(s.get("start_ts") or 0), reverse=rev)
    return sessions


def build_equity_series(
    sessions: list[dict],
    logs_root: Path,
) -> tuple[list[dict], dict[str, list[dict]]]:
    """Cumulative stitched equity + per-session overlay series."""
    ordered = sorted(sessions, key=lambda s: int(s.get("start_ts") or 0))
    cumulative: list[dict] = []
    overlays: dict[str, list[dict]] = {}
    offset = 0.0
    last_time = -1
    for row in ordered:
        detail = load_session(row["session_id"], logs_root)
        if not detail:
            continue
        equity = detail.get("equity") or []
        if not equity:
            continue
        equity = sorted(equity, key=lambda x: x["ts"])
        start_eq = float(equity[0]["equity"])
        session_delta = float(equity[-1]["equity"]) - start_eq
        if session_delta == 0:
            session_delta = float(row.get("net_pnl") or equity[-1].get("session_pnl") or 0)
        series: list[dict] = []
        for pt in equity:
            t = int(pt["ts"])
            if t <= last_time:
                t = last_time + 1
            raw = float(pt["equity"])
            rel = raw - start_eq
            if len(equity) == 1 and rel == 0 and session_delta:
                rel = session_delta
            series.append({"time": t, "value": round(raw, 2)})
            cumulative.append({"time": t, "value": round(offset + rel, 2)})
            last_time = t
        overlays[row["session_id"]] = series
        offset += session_delta
    return cumulative, overlays


def round_trips(trades: list[dict]) -> list[dict]:
    """One row per round-trip — closed events + still-open entries."""
    closed_et = {
        t.get("entry_time")
        for t in trades
        if t.get("event") == "close" or t.get("open") is False
    }
    rows = [t for t in trades if t.get("event") == "close" or t.get("open") is False]
    for t in trades:
        if (t.get("event") == "open" or t.get("open") is True) and t.get("entry_time") not in closed_et:
            rows.append(t)
    return sorted(rows, key=lambda x: int(x.get("entry_time") or 0))


def enrich_session(detail: dict) -> dict:
    trades = detail.get("trades") or []
    equity = detail.get("equity") or []
    snaps = detail.get("snapshots") or {}
    closed = _closed_trades(trades)
    equity_series = [
        {"time": int(p["ts"]), "value": round(float(p["equity"]), 2)}
        for p in sorted(equity, key=lambda x: x["ts"])
    ]
    bars = snaps.get("bars") or []
    return {
        **detail,
        "round_trips": round_trips(trades),
        "kpis": compute_kpis(closed, equity_series),
        "chart_mode": "full" if bars else "limited",
        "equity_series": equity_series,
    }


def aggregate(
    logs_root: Path,
    from_ts: int | None = None,
    to_ts: int | None = None,
    sort_key: str = "date",
    order: str = "desc",
) -> dict:
    sessions = [s for s in scan_sessions(logs_root) if s.get("status") == "ok"]
    sessions = filter_sessions(sessions, from_ts, to_ts)
    sessions = sort_sessions(sessions, sort_key, order)

    closed: list[dict] = []
    for row in sessions:
        detail = load_session(row["session_id"], logs_root)
        if detail:
            closed.extend(_closed_trades(detail.get("trades") or []))

    cumulative, overlays = build_equity_series(sessions, logs_root)
    return {
        "kpis": compute_kpis(closed, cumulative),
        "equity": {"cumulative": cumulative, "sessions": overlays},
        "sessions": sessions,
    }


def _demo() -> None:
    root = Path(__file__).resolve().parents[3] / "logs"
    agg = aggregate(root)
    assert agg["kpis"]["total_trades"] >= 1

    # hand-calc fixture: 20260710-155520 — 1 trade, net 0.54, hold 60s, win 100%
    row = next(s for s in scan_sessions(root) if s["session_id"] == "20260710-155520")
    detail = load_session("20260710-155520", root)
    assert detail
    closed = _closed_trades(detail["trades"])
    kpis = compute_kpis(closed, build_equity_series([row], root)[0])
    assert kpis["total_trades"] == 1
    assert kpis["net_pnl"] == 0.54
    assert kpis["win_rate"] == 100.0
    assert kpis["avg_win"] == 0.54
    assert kpis["avg_loss"] is None
    assert kpis["avg_hold_time_sec"] == 60


def _detail_demo() -> None:
    root = Path(__file__).resolve().parents[3] / "logs"
    snap = enrich_session(load_session("20260710-155520", root) or {})
    assert snap["chart_mode"] == "full"
    assert len(snap["round_trips"]) == 1
    assert snap["kpis"]["net_pnl"] == 0.54
    legacy = enrich_session(load_session("20260710-150819", root) or {})
    assert legacy["chart_mode"] == "limited"
    assert legacy["kpis"]["net_pnl"] == 0.54


if __name__ == "__main__":
    _demo()
    _detail_demo()
    print("dashboard.analytics ok")
