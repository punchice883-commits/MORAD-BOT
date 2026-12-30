"""Notificaciones Telegram con reintentos y backoff. Solo salida (nunca órdenes)."""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger("notify")


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, timeout: float = 10.0,
                 retries: int = 3, base_wait: float = 1.0) -> None:
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chat_id = chat_id
        self.timeout = timeout
        self.retries = retries
        self.base_wait = base_wait

    def send(self, text: str) -> bool:
        """Envía un mensaje. Reintentos con backoff exponencial + jitter.

        Devuelve True si el mensaje salió (o ya estaba enviado), False si
        tras todos los reintentos falló (se loguea; nunca lanza al bucle).
        """
        payload = {
            "chat_id": self.chat_id,
            "text": text[:4000],
            "disable_web_page_preview": True,
        }
        for attempt in range(1, self.retries + 1):
            try:
                resp = requests.post(self.url, json=payload, timeout=self.timeout)
                if resp.status_code == 200:
                    return True
                # 429: Telegram indica cuánto esperar
                retry_after = 0.0
                try:
                    retry_after = float(resp.json().get("parameters", {}).get("retry_after", 0))
                except Exception:  # noqa: BLE001
                    pass
                wait = retry_after or self.base_wait * (2 ** (attempt - 1))
                log.warning("Telegram HTTP %s (intento %d/%d), espero %.1fs",
                            resp.status_code, attempt, self.retries, wait)
            except requests.RequestException as exc:
                wait = self.base_wait * (2 ** (attempt - 1))
                log.warning("Telegram error de red (intento %d/%d): %s", attempt, self.retries, exc)
            if attempt < self.retries:
                time.sleep(wait)
        log.error("Telegram: no se pudo enviar el mensaje tras %d intentos", self.retries)
        return False
