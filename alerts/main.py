"""CLI entry point to run the idempotent Telegram promo alert dispatcher."""

from __future__ import annotations

import logging
import sys

from alerts.service import run_alert_dispatch


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )
    summary = run_alert_dispatch()
    print(f"=== ALERT DISPATCH SUMMARY === {summary}")
    return 1 if summary.get("failed", 0) > 0 and summary.get("sent", 0) == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
