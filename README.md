# EdgeRunner

EURUSD M1 breakout **paper-trading** on live MT5 data. Forward-only — no backtest, no live orders.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
# optional MT5 bindings (Windows / Wine / remote host):
pip install -e ".[mt5]"
```

macOS users: see [docs/macos-mt5.md](docs/macos-mt5.md) before connecting.

## Run

Live paper session:

```bash
python -m edgerunner
```

Trade analytics dashboard (read-only, no MT5):

```bash
python -m edgerunner.dashboard
```

Default ports: live UI `8765`, dashboard `8766` (both configurable via `config/default.yaml` or `--port`). Both can run concurrently on different ports.

Loads `config/default.yaml` (override with `EDGERUNNER_CONFIG`). Edit config to change broker costs, risk, strategy params — no source edits needed.

`broker.entry_delay_ms` / `broker.exit_delay_ms` add wall-clock wait (ms) before paper entry/exit fills in live sessions (default `0`). Dev harness (`python -m edgerunner --harness`) bypasses delays regardless of config.

## Safety

- MT5 order APIs are blocked at the wrapper layer (guard always on).
- Real account balance is never touched by this app.
