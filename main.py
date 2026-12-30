"""TRAP4-Morad Bot — escáner de SEÑALES a Telegram (BingX perpetuos).

SOLO SEÑALES: este bot no coloca órdenes en ningún momento. No hay claves
de exchange, no hay código de trading. Las señales se emiten sobre la ÚLTIMA
VELA CERRADA (sin repintado) y la entrada real sería en la vela siguiente.

Uso:
    python main.py            # bucle continuo
    python main.py --once     # una pasada (smoke test / cron)
"""
from __future__ import annotations

import argparse
import logging
import signal as os_signal
import sys
import time

from config import Config, ConfigError, get_config
from exchange import Exchange
from notify import TelegramNotifier
from trap_strategy import compute_signals

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("main")

_shutdown = False


def _handle_sigterm(signum, frame) -> None:  # noqa: ANN001
    global _shutdown
    _shutdown = True
    log.info("SIGTERM recibido: apagado limpio en curso...")


def format_signal(symbol: str, side: int, row, prev_close: float) -> str:
    direction = "LONG" if side == 1 else "SHORT"
    entry = row["close"]
    stop = row["stop"]
    target = row["target"]
    dist_stop = abs(entry - stop)
    rr = abs(target - entry) / dist_stop if dist_stop > 0 else 0.0
    stop_pct = dist_stop / entry * 100.0
    chg = (entry - prev_close) / prev_close * 100.0 if prev_close > 0 else 0.0
    return (
        f"🎯 TRAP4-Morad · {direction} {symbol}\n"
        f"Entrada (vela siguiente): {entry:.6g}\n"
        f"Stop: {stop:.6g} ({stop_pct:.2f}%)\n"
        f"Objetivo (EMA{55}): {target:.6g}\n"
        f"R:R objetivo: {rr:.2f}\n"
        f"Cierre vela señal: {chg:+.2f}% | TF 5m cerrada\n"
        f"⚠️ Solo señal: este bot NO opera. Gestiona el riesgo tú."
    )


def scan_once(cfg: Config, ex: Exchange, tg: TelegramNotifier,
              last_signal_ts: dict[str, int]) -> int:
    """Una pasada por todos los símbolos. Devuelve nº de señales enviadas."""
    sent = 0
    for symbol in cfg.symbols:
        if _shutdown:
            break
        try:
            df = ex.fetch_closed_ohlcv(symbol, cfg.timeframe, cfg.candles)
        except Exception as exc:  # noqa: BLE001 — un símbolo caído no mata el bucle
            log.error("Fetch %s falló: %s", symbol, exc)
            continue
        if len(df) < 200:
            log.warning("%s: solo %d velas cerradas, insuficiente", symbol, len(df))
            continue
        try:
            res = compute_signals(df, cfg.trap)
        except Exception as exc:  # noqa: BLE001
            log.error("Estrategia %s falló: %s", symbol, exc)
            continue
        last = res.iloc[-1]
        side = int(last["signal"])
        ts = int(last["ts"])
        if side != 0 and last_signal_ts.get(symbol) != ts:
            prev_close = float(res.iloc[-2]["close"])
            msg = format_signal(symbol, side, last, prev_close)
            if tg.send(msg):
                last_signal_ts[symbol] = ts
                sent += 1
                log.info("Señal %s %s enviada (ts=%d)", symbol, side, ts)
            else:
                log.error("No se pudo enviar la señal de %s; reintentaré el próximo ciclo", symbol)
        else:
            log.info("%s: sin señal en la última vela cerrada", symbol)
    return sent


def main() -> int:
    parser = argparse.ArgumentParser(description="Bot de señales TRAP4-Morad (solo Telegram)")
    parser.add_argument("--once", action="store_true", help="una pasada y salir")
    args = parser.parse_args()

    os_signal.signal(os_signal.SIGTERM, _handle_sigterm)
    os_signal.signal(os_signal.SIGINT, _handle_sigterm)

    try:
        cfg = get_config()
    except ConfigError as exc:
        log.error("%s", exc)
        return 2

    ex = Exchange()
    tg = TelegramNotifier(cfg.tg_token, cfg.tg_chat_id)
    log.info("Bot de señales iniciado: %d símbolos, TF %s, cada %ds. SOLO SEÑALES (no opera).",
             len(cfg.symbols), cfg.timeframe, cfg.scan_interval)

    last_signal_ts: dict[str, int] = {}
    if args.once:
        n = scan_once(cfg, ex, tg, last_signal_ts)
        log.info("Pasada única completada: %d señales enviadas", n)
        return 0

    while not _shutdown:
        try:
            scan_once(cfg, ex, tg, last_signal_ts)
        except Exception as exc:  # noqa: BLE001 — el bucle nunca muerte
            log.exception("Ciclo falló (sigue vivo): %s", exc)
        for _ in range(cfg.scan_interval):
            if _shutdown:
                break
            time.sleep(1)
    log.info("Apagado limpio. Señales enviadas en esta sesión: %d", sum(1 for _ in last_signal_ts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
