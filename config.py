"""Configuración validada al arrancar. Secretos SOLO por variables de entorno."""
from __future__ import annotations

import os
import sys


class ConfigError(SystemExit):
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"[config] {name} debe ser numérico (recibido: {raw!r})")


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, default))


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"[config] {name} debe ser true/false (recibido: {raw!r})")


class Config:
    def __init__(self) -> None:
        # Telegram (obligatorio para enviar señales)
        self.tg_token = _env("TELEGRAM_BOT_TOKEN")
        self.tg_chat_id = _env("TELEGRAM_CHAT_ID")
        if not self.tg_token or not self.tg_chat_id:
            raise ConfigError(
                "[config] Faltan TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID. "
                "Copia .env.example a .env y rellénalos."
            )

        # Símbolos (perpetuos USDT de BingX vía ccxt)
        syms = _env("SYMBOLS", "BTC/USDT:USDT,ETH/USDT:USDT,SOL/USDT:USDT")
        self.symbols = [s.strip() for s in syms.split(",") if s.strip()]
        if not self.symbols:
            raise ConfigError("[config] SYMBOLS vacío.")

        self.timeframe = _env("TIMEFRAME", "5m")
        self.scan_interval = max(15, _env_int("SCAN_INTERVAL_SECONDS", 60))
        self.candles = max(300, _env_int("CANDLES_LIMIT", 400))

        # Parámetros de estrategia (defaults = Pine v2 corregido)
        self.trap = _trap_params_from_env()

        # Seguridad: este bot SOLO envía señales. Nunca coloca órdenes.
        #No hay claves de exchange en este bot a propósito.
        self._validate()

    def _validate(self) -> None:
        if self.timeframe not in ("1m", "3m", "5m", "15m", "30m", "1h", "4h"):
            raise ConfigError(f"[config] TIMEFRAME inválido: {self.timeframe}")
        if self.scan_interval < 15:
            raise ConfigError("[config] SCAN_INTERVAL_SECONDS mínimo 15 (rate limits).")


def _trap_params_from_env():
    from trap_strategy import TrapParams
    return TrapParams(
        ema_len=_env_int("TRAP_EMA_LEN", 55),
        mult=_env_float("TRAP_MULT", 4.0),
        desv_min=_env_float("TRAP_DESV_MIN", 4.0),
        ventana=_env_int("TRAP_VENTANA", 10),
        separa=_env_int("TRAP_SEPARA", 10),
        rsi_len=_env_int("TRAP_RSI_LEN", 20),
        rsi_long=_env_float("TRAP_RSI_LONG", 30.0),
        rsi_short=_env_float("TRAP_RSI_SHORT", 70.0),
        stop_atr=_env_float("TRAP_STOP_ATR", 0.5),
        min_rb=_env_float("TRAP_MIN_RB", 1.0),
        pico_vol=_env_float("TRAP_PICO_VOL", 1.5),
        velas_patron=_env_int("TRAP_VELAS_PATRON", 3),
        mult_super=_env_float("TRAP_MULT_SUPER", 6.0),
        solo_super=_env_bool("TRAP_SOLO_SUPER", False),
        usar_morad=_env_bool("TRAP_USAR_MORAD", True),
        solo_morad=_env_bool("TRAP_SOLO_MORAD", False),
        ib_horas=_env_int("TRAP_IB_HORAS", 1),
        vol_absorcion=_env_float("TRAP_VOL_ABSORCION", 2.0),
        rango_abs=_env_float("TRAP_RANGO_ABS", 0.4),
        intentos_debil=_env_int("TRAP_INTENTOS_DEBIL", 2),
        max_stop_pct=_env_float("TRAP_MAX_STOP_PCT", 4.0),
    )


_config: Config | None = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = Config()
    return _config
