# macOS + MetaTrader 5 + Python

The official `MetaTrader5` Python package targets **Windows**. On macOS you need a Windows MT5 runtime reachable from Python. Pick **one** path below and use it consistently.

## Option A — Wine (CrossOver / Wine)

1. Install [CrossOver](https://www.codeweavers.com/crossover) or Homebrew Wine.
2. Install MT5 Windows build inside the Wine bottle.
3. Log in to your broker account in that MT5 instance.
4. Run Python **inside the same Wine prefix** (or a Windows VM that shares the terminal) with `pip install MetaTrader5`.
5. Point EdgeRunner at that environment when you start a session.

**Pros:** No full VM license. **Cons:** Fragile; broker/build combos vary; support is community-driven.

## Option B — Windows VM (Parallels / UTM / VMware)

1. Install Windows 11 ARM or x86 VM (Parallels is common on Apple Silicon).
2. Install MT5 + Python + `MetaTrader5` package **inside the VM**.
3. Clone EdgeRunner into the VM workspace (or shared folder).
4. Run `python -m edgerunner` and later the full paper session from the VM.

**Pros:** Most reliable for MT5 Python API. **Cons:** VM overhead; dual-environment workflow.

## Option C — Remote Windows host

1. Provision a Windows PC/VPS with MT5 logged in.
2. Install Python + EdgeRunner on that host (or develop locally, deploy there).
3. SSH/RDP in to start sessions; optional port-forward for the local web UI (T5).

**Pros:** Stable MT5 + Python pairing. **Cons:** Network latency; host management.

## EdgeRunner constraints (all paths)

- **Read-only data** — no orders through this app (guard enforced).
- **Forward-only** — no Strategy Tester, no bulk history replay.
- **EURUSD M1** — terminal must stream live bars while session runs.

## Choosing at run time

Document your choice in local notes (not git). Set `EDGERUNNER_CONFIG` if you use a non-default config path on the host where Python runs.

When T2 lands, verify live M1 ingress on your chosen path before relying on paper results.
