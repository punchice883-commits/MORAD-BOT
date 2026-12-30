"""Acceso a datos públicos de BingX (SOLO LECTURA: tickers/velas).

Sin claves de API: este bot de señales no necesita ni usa acceso a cuenta.
"""
from __future__ import annotations

import logging
import time

import ccxt
import pandas as pd

log = logging.getLogger("exchange")

_TF_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000,
}


class Exchange:
    def __init__(self) -> None:
        self.ex = ccxt.bingx({"enableRateLimit": True})

    def fetch_closed_ohlcv(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        """Velas CERRADAS únicamente (descarta la vela en curso).

        Devuelve DataFrame con columnas: ts, open, high, low, close, volume.
        """
        tf_ms = _TF_MS[timeframe]
        now_ms = int(time.time() * 1000)
        # La vela cuyo cierre aún no ha ocurrido está en curso: la excluimos.
        last_closed_open = (now_ms // tf_ms) * tf_ms - tf_ms
        raw = self.ex.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit + 2)
        rows = [r for r in raw if r[0] <= last_closed_open]
        if not rows:
            return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        return df.astype({"ts": "int64", "open": float, "high": float,
                          "low": float, "close": float, "volume": float})

    def fetch_history(self, symbol: str, timeframe: str, max_calls: int = 30) -> pd.DataFrame:
        """Histórico paginado (para backtest). BingX 5m da ~45 días.

        VERIFICADO EN VIVO: BingX ignora `since` en fetch_ohlcv (devuelve
        siempre la ventana más reciente); la paginación hacia atrás funciona
        con params={'until': <ts>} (devuelve velas anteriores a ese ts).
        """
        tf_ms = _TF_MS[timeframe]
        now_ms = int(time.time() * 1000)
        last_closed_open = (now_ms // tf_ms) * tf_ms - tf_ms
        all_rows: list[list] = []
        until: int | None = None
        for _ in range(max_calls):
            params = {"until": until} if until is not None else {}
            batch = self.ex.fetch_ohlcv(symbol, timeframe=timeframe, limit=1000, params=params)
            batch = [r for r in batch if r[0] <= last_closed_open]
            if not batch:
                break
            all_rows = batch + all_rows
            if len(all_rows) >= 2 and all_rows[-1][0] - all_rows[0][0] >= 44 * 86_400_000:
                break  # BingX 5m no da más de ~45 días
            until = batch[0][0] - 1
            time.sleep(self.ex.rateLimit / 1000.0)
        # dedup por timestamp y orden cronológico
        seen: dict[int, list] = {}
        for r in all_rows:
            seen[r[0]] = r
        rows = [seen[k] for k in sorted(seen)]
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        return df.astype({"ts": "int64", "open": float, "high": float,
                          "low": float, "close": float, "volume": float})
