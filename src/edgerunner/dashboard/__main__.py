"""Dashboard entrypoint — python -m edgerunner.dashboard (E2-A-01)."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from edgerunner.config import load_config
from edgerunner.dashboard.server import start_dashboard
from edgerunner.persist import LOGS_ROOT


def _logs_root(cfg: dict) -> Path:
    dash = cfg.get("dashboard") or {}
    rel = dash.get("logs_root") or os.environ.get("EDGERUNNER_LOGS_ROOT", "logs")
    p = Path(rel)
    return p if p.is_absolute() else LOGS_ROOT.parent / p


def main() -> None:
    p = argparse.ArgumentParser(description="EdgeRunner trade analytics dashboard")
    p.add_argument("--host", default=None, help="bind host")
    p.add_argument("--port", type=int, default=None, help="bind port")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = load_config()
    dash = cfg.get("dashboard") or {}
    host = args.host or dash.get("host") or os.environ.get("EDGERUNNER_DASHBOARD_HOST", "127.0.0.1")
    port = args.port or dash.get("port") or int(os.environ.get("EDGERUNNER_DASHBOARD_PORT", "8766"))

    srv = start_dashboard(_logs_root(cfg), host=host, port=port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
