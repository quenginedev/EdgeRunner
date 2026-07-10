import argparse
import logging
import os

from edgerunner.config import load_config
from edgerunner.forward import assert_forward_only
from edgerunner.mt5.guard import mt5
from edgerunner.session import run_harness, run_session


def main() -> None:
    p = argparse.ArgumentParser(description="EdgeRunner paper session")
    p.add_argument("--mock", action="store_true", help="mock MT5 ingress")
    p.add_argument("--harness", action="store_true", help="deterministic forward harness + logs")
    p.add_argument("--port", type=int, default=8765, help="UI port")
    p.add_argument("--seconds", type=float, default=None, help="stop after N seconds")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    cfg = load_config()
    assert_forward_only()
    mt5.prove_guard_blocks_order_api()

    if args.harness:
        raise SystemExit(run_harness(cfg))

    mock: bool | None
    if args.mock or os.environ.get("EDGERUNNER_MOCK_MT5", "").lower() in ("1", "true", "yes"):
        mock = True
    else:
        mock = None
    raise SystemExit(
        run_session(cfg, mock=mock, ui_port=args.port, run_seconds=args.seconds)
    )


if __name__ == "__main__":
    main()
