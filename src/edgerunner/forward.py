"""Forward-only runtime — no backtest / bulk replay (A-14)."""

# ponytail: v1 has no backtest mode; warm-up uses live sliding window only (config warmup.max_bars)

BACKTEST_MODE = False


def assert_forward_only() -> None:
    if BACKTEST_MODE:
        raise RuntimeError("backtest mode disabled (A-14)")


def max_warmup_bars(config: dict) -> int:
    return int(config.get("warmup", {}).get("max_bars", 100))
