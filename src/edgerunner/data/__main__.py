"""CLI: python -m edgerunner.data --mock|--live"""

from edgerunner.data.ingress import _demo

if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description="EURUSD M1 ingress demo")
    p.add_argument("--seconds", type=float, default=10)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--mock", action="store_true", help="mock harness")
    g.add_argument("--live", action="store_true", help="live MT5")
    args = p.parse_args()
    mock = True if args.mock or not args.live else False
    raise SystemExit(_demo(args.seconds, mock))
