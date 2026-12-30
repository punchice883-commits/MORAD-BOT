"""TRAP 4+ Morad v2 — port fiel del Pine Script corregido a Python.

Función pura sobre velas CERRADAS: signal[i] usa solo datos hasta i (sin
lookahead). El escáner (main.py) y el backtest (backtest_trap.py) usan
exactamente este mismo código.

Correspondencia Pine -> Python:
  nuevoDia            -> cambio de día UTC por timestamp
  timeframe.change("D") -> day != cur_day
  ta.ema / ta.atr / ta.rsi -> EMA/RMA(Wilder)/RSI(Wilder) sembrados con SMA
  bandaSup/bandaInf   -> base ± mult * atr(ema_len)
  desvUp/desvDn       -> (high-base)/atr, (base-low)/atr (ATR protegido)
  arriba/abajo        -> contadores de velas por encima/debajo de banda
  rojas/verdes        -> contadores de velas bajistas/alcistas
  volGiro/patronL/S   -> giro de volumen tras racha de velas del lado opuesto
  stopS/stopL, rbS/rbL-> stop estructural y reward:risk al menos 1.0
  Morad (IB/PDH/PDL, absorción, debilidad) -> sesiones UTC + fallos cerca de niveles
  FIX 3 (tope stop%)  -> max_stop_pct
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class TrapParams:
    # TRAP 4 originales
    ema_len: int = 55
    mult: float = 4.0
    desv_min: float = 4.0
    ventana: int = 10
    separa: int = 10
    rsi_len: int = 20
    rsi_long: float = 30.0
    rsi_short: float = 70.0
    stop_atr: float = 0.5
    min_rb: float = 1.0
    vol_min: float = 0.0
    # Volumen
    pico_vol: float = 1.5
    velas_patron: int = 3
    # Superextremo
    mult_super: float = 6.0
    solo_super: bool = False
    # Morad
    usar_morad: bool = True
    solo_morad: bool = False
    ib_horas: int = 1
    vol_absorcion: float = 2.0
    rango_abs: float = 0.4
    intentos_debil: int = 2
    # FIX 3 del Pine v2
    max_stop_pct: float = 4.0


def _ema_seed(vals: np.ndarray, n: int) -> np.ndarray:
    """EMA con semilla SMA (como Pine ta.ema)."""
    out = np.full(len(vals), np.nan)
    if len(vals) < n:
        return out
    out[n - 1] = vals[:n].mean()
    k = 2.0 / (n + 1.0)
    for i in range(n, len(vals)):
        out[i] = vals[i] * k + out[i - 1] * (1.0 - k)
    return out


def _rma_seed(vals: np.ndarray, n: int) -> np.ndarray:
    """RMA de Wilder con semilla SMA (como Pine ta.atr / ta.rsi)."""
    out = np.full(len(vals), np.nan)
    if len(vals) < n:
        return out
    out[n - 1] = vals[:n].mean()
    for i in range(n, len(vals)):
        out[i] = (vals[i] + out[i - 1] * (n - 1.0)) / n
    return out


def _atr(c: np.ndarray, h: np.ndarray, l: np.ndarray, n: int) -> np.ndarray:
    pc = np.roll(c, 1)
    pc[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    return _rma_seed(tr, n)


def _rsi(c: np.ndarray, n: int) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    ru = _rma_seed(up, n)
    rd = _rma_seed(dn, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = ru / rd
        out = 100.0 - 100.0 / (1.0 + rs)
    out[~np.isfinite(ru) | ~np.isfinite(rd)] = np.nan
    return out


def _fmax(vals, n):
    """ta.highest sobre los últimos n elementos; -inf si no hay datos."""
    seg = vals[max(0, len(vals) - n):]
    seg = [x for x in seg if np.isfinite(x)]
    return max(seg) if seg else -math.inf


def _fmin(vals, n):
    """ta.lowest sobre los últimos n elementos; +inf si no hay datos."""
    seg = vals[max(0, len(vals) - n):]
    seg = [x for x in seg if np.isfinite(x)]
    return min(seg) if seg else math.inf


def compute_signals(df: pd.DataFrame, p: TrapParams = TrapParams()) -> pd.DataFrame:
    """Señales TRAP4+Morad sobre velas CERRADAS.

    df: columnas ts (ms), open, high, low, close, volume — orden cronológico.
    Devuelve copia con columnas: signal (+1 long / -1 short / 0), stop, target.
    signal[i] se decide solo con datos <= i (vela i cerrada; entrada en i+1).
    """
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    v = df["volume"].to_numpy(float)
    ts = df["ts"].to_numpy(np.int64)
    n = len(df)

    base = _ema_seed(c, p.ema_len)
    atrB = _atr(c, h, l, p.ema_len)
    atrStop = _atr(c, h, l, 100)
    atr14 = _atr(c, h, l, 14)
    r = _rsi(c, p.rsi_len)

    atrBandaSafe = np.maximum(np.nan_to_num(atrB, nan=0.0), 1e-12)
    bSup = base + p.mult * atrB
    bInf = base - p.mult * atrB

    signal = np.zeros(n, dtype=int)
    stop = np.full(n, np.nan)
    target = np.full(n, np.nan)

    arriba = abajo = 0
    rojas = verdes = 0
    fallosAlc = fallosBaj = 0
    ultima = None
    curDay = None
    ibHigh = ibLow = pdh = pdl = math.nan
    dayHigh = dayLow = math.nan
    desvUpH: list[float] = []
    desvDnH: list[float] = []
    rsiH: list[float] = []
    volH: list[float] = []

    for i in range(n):
        hora = datetime.fromtimestamp(ts[i] / 1000.0, tz=timezone.utc).hour
        day = ts[i] // 86_400_000
        nuevoDia = curDay is not None and day != curDay

        if nuevoDia:
            pdh, pdl = dayHigh, dayLow
            ibHigh, ibLow = h[i], l[i]
            dayHigh, dayLow = h[i], l[i]
            curDay = day
        elif curDay is None:
            curDay = day
            ibHigh, ibLow = h[i], l[i]
            dayHigh, dayLow = h[i], l[i]
        else:
            dayHigh = max(dayHigh, h[i])
            dayLow = min(dayLow, l[i])
        if hora < p.ib_horas:
            ibHigh = max(ibHigh, h[i])
            ibLow = min(ibLow, l[i])

        prevArriba, prevAbajo = arriba, abajo
        prevRojas, prevVerdes = rojas, verdes

        B = base[i]
        aS = atrStop[i]
        bS = bSup[i]
        bI = bInf[i]

        desvUp = (h[i] - B) / atrBandaSafe[i] if np.isfinite(B) else math.nan
        desvDn = (B - l[i]) / atrBandaSafe[i] if np.isfinite(B) else math.nan
        desvUpH.append(desvUp)
        desvDnH.append(desvDn)
        rsiH.append(r[i])
        volH.append(v[i])

        # contadores de velas (siempre se actualizan, como en Pine)
        arriba = arriba + 1 if (np.isfinite(bS) and h[i] > bS) else 0
        abajo = abajo + 1 if (np.isfinite(bI) and l[i] < bI) else 0
        rojas = rojas + 1 if c[i] < o[i] else 0
        verdes = verdes + 1 if c[i] > o[i] else 0


        # ventana de desviación: min(max(prev,1), max(ventana,1)) + 1
        wS = min(max(prevArriba, 1), max(p.ventana, 1)) + 1
        wL = min(max(prevAbajo, 1), max(p.ventana, 1)) + 1
        desvShort = _fmax(desvUpH, wS)
        desvLong = _fmax(desvDnH, wL)

        rsiMax = _fmax(rsiH, 3)
        rsiMin = _fmin(rsiH, 3)

        mediaVol = float(np.nanmean(volH[-21:-1])) if len(volH) >= 21 else math.nan
        volX = (max(v[i - 1], v[i]) / mediaVol) if (np.isfinite(mediaVol) and mediaVol > 0) else 0.0

        volGiro = i >= 2 and v[i] < v[i - 1] and v[i] > v[i - 2]
        patronL = c[i] > o[i] and prevRojas >= p.velas_patron and volGiro
        patronS = c[i] < o[i] and prevVerdes >= p.velas_patron and volGiro
        pico = volX >= p.pico_vol
        okVolL = pico or patronL
        okVolS = pico or patronS

        # stops estructurales (Pine: max(high[1],high)+stopAtr*atrStop)
        if np.isfinite(aS) and i >= 1:
            sS = max(h[i - 1], h[i]) + p.stop_atr * aS
            sL = min(l[i - 1], l[i]) - p.stop_atr * aS
        else:
            sS = sL = math.nan
        rbS = (c[i] - B) / (sS - c[i]) if (np.isfinite(sS) and sS > c[i] and np.isfinite(B)) else math.nan
        rbL = (B - c[i]) / (c[i] - sL) if (np.isfinite(sL) and c[i] > sL and np.isfinite(B)) else math.nan

        # Morad: absorción + debilidad cerca de PDH/PDL/IB
        a14 = atr14[i]
        esAbs = (np.isfinite(mediaVol) and mediaVol > 0 and np.isfinite(a14)
                 and v[i] > mediaVol * p.vol_absorcion and (h[i] - l[i]) < a14 * p.rango_abs)
        cercaPDH = np.isfinite(pdh) and np.isfinite(a14) and a14 > 0 and abs(h[i] - pdh) / a14 < 0.8
        cercaPDL = np.isfinite(pdl) and np.isfinite(a14) and a14 > 0 and abs(l[i] - pdl) / a14 < 0.8
        cercaIBH = np.isfinite(ibHigh) and np.isfinite(a14) and a14 > 0 and abs(h[i] - ibHigh) / a14 < 0.6
        cercaIBL = np.isfinite(ibLow) and np.isfinite(a14) and a14 > 0 and abs(l[i] - ibLow) / a14 < 0.6
        if i >= 1:
            if cercaPDH or cercaIBH:
                if h[i] > h[i - 1] and c[i] < o[i]:
                    fallosAlc += 1
                elif c[i] > o[i]:
                    fallosAlc = 0
            if cercaPDL or cercaIBL:
                if l[i] < l[i - 1] and c[i] > o[i]:
                    fallosBaj += 1
                elif c[i] < o[i]:
                    fallosBaj = 0
        debilidadVend = fallosBaj >= p.intentos_debil or (esAbs and c[i] > o[i])
        debilidadComp = fallosAlc >= p.intentos_debil or (esAbs and c[i] < o[i])

        listo = i >= max(p.ema_len * 3, 150) - 1 and np.isfinite(aS) and i >= 2 and np.isfinite(r[i - 2])
        libre = ultima is None or (i - ultima) >= p.separa
        comun = listo and libre and volX >= p.vol_min

        velaShort = (np.isfinite(bS) and c[i] < bS and c[i] < o[i] and prevArriba <= p.ventana
                     and ((h[i] > bS and i >= 1 and c[i - 1] < bS) or (i >= 1 and c[i - 1] > bS)))
        velaLong = (np.isfinite(bI) and c[i] > bI and c[i] > o[i] and prevAbajo <= p.ventana
                    and ((l[i] < bI and i >= 1 and c[i - 1] > bI) or (i >= 1 and c[i - 1] < bI)))

        filtroMoradL = (not p.usar_morad) or debilidadVend
        filtroMoradS = (not p.usar_morad) or debilidadComp
        if p.solo_morad:
            filtroMoradL = filtroMoradL and debilidadVend
            filtroMoradS = filtroMoradS and debilidadComp

        superL = np.isfinite(desvLong) and desvLong >= p.mult_super
        superS = np.isfinite(desvShort) and desvShort >= p.mult_super

        # FIX 3 del Pine v2: tope de stop en % (0 = desactivado)
        stopOkL = p.max_stop_pct == 0 or (np.isfinite(sL) and c[i] > sL
                    and (c[i] - sL) / c[i] * 100.0 <= p.max_stop_pct)
        stopOkS = p.max_stop_pct == 0 or (np.isfinite(sS) and sS > 0
                    and (sS - c[i]) / c[i] * 100.0 <= p.max_stop_pct)

        senalLong = (comun and velaLong and np.isfinite(desvLong) and desvLong >= p.desv_min
                     and rsiMin <= p.rsi_long and np.isfinite(sL) and sL > 0
                     and np.isfinite(rbL) and rbL >= p.min_rb and okVolL
                     and (superL or not p.solo_super) and filtroMoradL and stopOkL)
        senalShort = (comun and velaShort and np.isfinite(desvShort) and desvShort >= p.desv_min
                      and rsiMax >= p.rsi_short and np.isfinite(rbS) and rbS >= p.min_rb
                      and okVolS and (superS or not p.solo_super) and filtroMoradS and stopOkS)

        if senalLong:
            signal[i] = 1
            stop[i] = sL
            target[i] = B
            ultima = i
        elif senalShort:
            signal[i] = -1
            stop[i] = sS
            target[i] = B
            ultima = i

    out = df.copy()
    out["signal"] = signal
    out["stop"] = stop
    out["target"] = target
    return out
