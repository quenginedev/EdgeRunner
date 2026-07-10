"""Mock UI smoke — run session briefly with mock ingress."""

import logging

from edgerunner.config import load_config
from edgerunner.session import run_session

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(run_session(load_config(), mock=True, run_seconds=5))
