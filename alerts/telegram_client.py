"""Lightweight Telegram Bot API client using stdlib `urllib.request`.

Automatically runs in `dry_run` mode when `TELEGRAM_BOT_TOKEN` or `TELEGRAM_CHAT_ID`
is not configured, allowing end-to-end idempotency testing without external credentials.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import urllib.error
import urllib.request
from typing import Callable

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"


@dataclass(frozen=True)
class TelegramSendResult:
    status: str  # "sent" | "dry_run" | "failed"
    telegram_message_id: str | None = None
    error_message: str | None = None


class TelegramClient:
    """Thin wrapper around Telegram Bot API `sendMessage`."""

    def __init__(
        self,
        bot_token: str | None,
        chat_id: str | None,
        timeout_sec: int = 15,
        force_dry_run: bool = False,
        urlopen_fn: Callable[..., object] | None = None,
    ) -> None:
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.timeout_sec = timeout_sec
        self.force_dry_run = force_dry_run
        self._urlopen = urlopen_fn or urllib.request.urlopen

    @property
    def is_dry_run(self) -> bool:
        return self.force_dry_run or not self.bot_token or not self.chat_id

    def send_message(self, text: str) -> TelegramSendResult:
        if self.is_dry_run:
            logger.info("[DRY-RUN] Telegram credentials absent or dry-run enabled; skipping HTTP send.")
            return TelegramSendResult(status="dry_run", telegram_message_id=None, error_message=None)

        endpoint = f"{TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"
        payload = json.dumps(
            {
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with self._urlopen(request, timeout=self.timeout_sec) as response:
                raw_body = response.read().decode("utf-8", errors="replace")
            data = json.loads(raw_body)
            if data.get("ok") is True:
                msg_id = data.get("result", {}).get("message_id")
                return TelegramSendResult(
                    status="sent",
                    telegram_message_id=str(msg_id) if msg_id is not None else None,
                    error_message=None,
                )
            description = str(data.get("description") or "Unknown Telegram API error")
            return TelegramSendResult(status="failed", error_message=description)
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                body = ""
            safe_error = f"HTTP {exc.code}: {body or exc.reason}"
            logger.error("Telegram API HTTP error: %s", safe_error)
            return TelegramSendResult(status="failed", error_message=safe_error)
        except Exception as exc:
            # Never log endpoint URL containing bot token
            safe_error = f"{type(exc).__name__}: {str(exc).replace(self.bot_token, '***')}"
            logger.error("Telegram API request failed: %s", safe_error)
            return TelegramSendResult(status="failed", error_message=safe_error)
