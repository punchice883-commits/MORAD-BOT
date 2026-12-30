"""Backtest HONESTO de TRAP4-Morad usando EXACTAMENTE el código de señal
del bot (trap_strategy.compute_signals). Sin lookahead:

- La señal de la vela i (cerrada) se ejecuta en el OPEN de la vela i+1.
- SL y TP se evalúan vela a vela; si ambos caen en la misma vela, cuenta SL.
- Costes: comisión taker por lado + slippage (configurables).
- Sin funding (limitación documentada).

Uso:
    python backtest_trap.py --symbols BTC/USDT:USDT,ETH/USDT:USDT [--offline]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys

import numpy as np
import pandas as pd

from trap_strategy import TrapParams, compute_signals
from exchange import Exchange

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s",
                    stream=sys.stdout)
log = logging.getLogger("backtest")

CACHE_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trap_cache.db")

FEE_PCT = 0.05   # % por lado (taker BingX ~0.05; verificar en VST)
SLIP_PCT = 0.02  # % de slippage por lado


def load_history(ex: Exchange, symbol: str, timeframe: str, offline: bool) -> pd.DataFrame:
    if not offline:
        try:
            df = ex.fetch_history(symbol, timeframe)
            if len(df) > 500:
                _cache_save(symbol, timeframe, df)
                return df
            log.warning("%s: solo %d velas en red; uso caché si existe", symbol, len(df))
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: fetch red falló (%s); uso caché", symbol, exc)
    df = _cache_load(symbol, timeframe)
    if df is not None and len(df) > 0:
        return df
    raise SystemExit(f"[backtest] Sin datos para {symbol} (red falló y no hay caché).")


def _cache_save(symbol: str, timeframe: str, df: pd.DataFrame) -> None:
    con = sqlite3.connect(CACHE_DB)
    con.execute("CREATE TABLE IF NOT EXISTS ohlcv (symbol TEXT, tf TEXT, ts INTEGER, "
                "open REAL, high REAL, low REAL, close REAL, volume REAL, "
                "PRIMARY KEY (symbol, tf, ts))")
    rows = [(symbol, timeframe, int(r.ts), r.open, r.high, r.low, r.close, r.volume)
            for r in df.itertuples()]
    con.executemany("INSERT OR REPLACE INTO ohlcv VALUES (?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()


def _cache_load(symbol: str, timeframe: str) -> pd.DataFrame | None:
    if not os.path.exists(CACHE_DB):
        return None
    con = sqlite3.connect(CACHE_DB)
    df = pd.read_sql_query(
        "SELECT ts, open, high, low, close, volume FROM ohlcv "
        "WHERE symbol=? AND tf=? ORDER BY ts", con, params=(symbol, timeframe))
    con.close()
    return df if len(df) else None


def simulate(df: pd.DataFrame, params: TrapParams) -> list[dict]:
    """Simula sobre velas cerradas. Entrada en open de la vela siguiente."""
    res = compute_signals(df, params)
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    ts = df["ts"].to_numpy(np.int64)
    n = len(df)
    trades: list[dict] = []
    i = 0
    while i < n - 1:
        side = int(res["signal"].iloc[i])
        if side == 0:
            i += 1
            continue
        entry = o[i + 1] * (1 + side * SLIP_PCT / 100.0)
        stop = float(res["stop"].iloc[i])
        target = float(res["target"].iloc[i])
        risk = abs(entry - stop)
        if risk <= 0:
            i += 1
            continue
        exit_px = None
        reason = ""
        j = n - 1
        # SL antes que TP si ambos caen en la misma vela (conservador)
        for j in range(i + 1, n):
            hit_stop = (l[j] <= stop) if side == 1 else (h[j] >= stop)
            hit_tgt = (h[j] >= target) if side == 1 else (l[j] <= target)
            if hit_stop:
                gap = (side == 1 and o[j] < stop) or (side == -1 and o[j] > stop)
                exit_px = o[j] if gap else stop
                reason = "sl"
                break
            if hit_tgt:
                exit_px = target
                reason = "tp"
                break
        if exit_px is None:  # posición abierta al final de los datos
            exit_px = c[-1]
            reason = "end"
        exit_px *= (1 - side * SLIP_PCT / 100.0)
        gross_r = (exit_px - entry) * side / risk
        costs = 2 * (FEE_PCT + SLIP_PCT) / 100.0 * entry / risk
        trades.append({
            "ts_entry": int(ts[i + 1]), "side": side, "entry": entry,
            "exit": exit_px, "reason": reason, "gross_r": gross_r,
            "net_r": gross_r - costs,
        })
        i = j + 1  # una posición cada vez (sin solaparse)
    return trades



def metrics(trades: list[dict]) -> dict:
    if not trades:
        return {"trades": 0}
    net = np.array([t["net_r"] for t in trades])
    wins = net[net > 0]
    losses = net[net <= 0]
    eq = np.cumsum(net)
    peak = np.maximum.accumulate(eq)
    pf = float(wins.sum() / abs(losses.sum())) if losses.sum() != 0 else float("inf")
    return {
        "trades": len(trades),
        "net_r": round(float(net.sum()), 2),
        "win_rate": round(float(len(wins) / len(net)), 3),
        "profit_factor": round(pf, 3),
        "expectancy_r": round(float(net.mean()), 4),
        "max_dd_r": round(float((peak - eq).max()), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Backtest honesto TRAP4-Morad")
    parser.add_argument("--symbols", default="BTC/USDT:USDT,ETH/USDT:USDT,SOL/USDT:USDT")
    parser.add_argument("--timeframe", default="5m")
    parser.add_argument("--offline", action="store_true", help="usa solo la caché local")
    args = parser.parse_args()

    # Parámetros desde entorno (mismos TRAP_* que el bot en vivo): así el
    # backtest y el escáner usan EXACTAMENTE la misma configuración.
    from config import _trap_params_from_env
    params = _trap_params_from_env()

    ex = Exchange()
    all_trades: list[dict] = []
    for symbol in [s.strip() for s in args.symbols.split(",") if s.strip()]:
        try:
            df = load_history(ex, symbol, args.timeframe, args.offline)
        except SystemExit as exc:
            log.error("%s", exc)
            continue
        if len(df) < 500:
            log.warning("%s: %d velas, insuficiente", symbol, len(df))
            continue
        trades = simulate(df, params)
        log.info("%s: %d velas (%s -> %s), %d trades", symbol, len(df),
                 pd.Timestamp(int(df["ts"].iloc[0]), unit="ms"),
                 pd.Timestamp(int(df["ts"].iloc[-1]), unit="ms"), len(trades))
        for t in trades:
            t["symbol"] = symbol
        all_trades.extend(trades)

    m = metrics(all_trades)
    print("\n===== RESULTADOS TRAP4-Morad (con costes) =====")
    print(json.dumps(m, indent=2, ensure_ascii=False))
    if m.get("trades", 0) == 0:
        print("Veredicto: SIN TRADES — nada que evaluar.")
    elif m["trades"] < 200:
        print(f"Veredicto: muestra insuficiente ({m['trades']} trades < 200) — NO concluyente.")
    elif (m.get("profit_factor", 0) >= 1.3 and m.get("expectancy_r", 0) > 0
          and m.get("max_dd_r", 99) <= 20):
        print("Veredicto: cumple mínimos — validar con más datos/VST antes de real.")
    else:
        print("Veredicto: NO CUMPLE los mínimos (PF>=1.3, expectancy>0, maxDD<=20R). No procede real.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())