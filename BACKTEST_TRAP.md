# Backtest honesto TRAP4-Morad — 2026-12-30

## Configuración testada
- Datos: velas 5m reales de BingX (perpetuos USDT), 2026-11-15 → 2026-12-30
  (~45 días, 12.960 velas/símbolo), 10 símbolos líquidos: BTC, ETH, SOL,
  BNB, XRP, DOGE, ADA, AVAX, LINK, DOT.
- Señal: EXACTAMENTE el código del bot (`trap_strategy.compute_signals`),
  entrada en el open de la vela siguiente a la señal (sin lookahead),
  SL antes que TP si caen en la misma vela, comisión 0,05 %/lado +
  slippage 0,02 %/lado. Sin funding (limitación documentada).

## Hallazgo estructural: el filtro Morad anula la estrategia
Con los parámetros del Pine v2 tal cual (`usar_morad=True`, `desv_min=4`):
**0 señales en 45 días × 10 símbolos.** El filtro de "debilidad" Morad
(intentos fallidos cerca de PDH/PDL/IB o absorción) coincide tan pocas
veces con la trampa de banda que mata la estrategia entera.

| Configuración | Señales (BTC, 45d) |
|---|---|
| Pine v2 completo (Morad ON, desv≥4) | **0** |
| Morad OFF, desv≥2 | 33 |
| Filtros casi todo abierto | 127 |

## Resultado con Morad OFF (la variante operable), 10 símbolos
`TRAP_USAR_MORAD=false TRAP_DESV_MIN=2.0 python backtest_trap.py --symbols <10>`

| Métrica | Valor | Mínimo exigido |
|---|---|---|
| Trades | 234 | ≥200 ✔ |
| Profit Factor | **0.502** | ≥1.3 ✘ |
| Expectativa | **-0.44R/trade** | >0 ✘ |
| Neto | **-104R** | >0 ✘ |
| Win rate | 32.5 % | — |
| Max drawdown | 106R | ≤20R ✘ |

## Veredicto (sin maquillaje)
**La estrategia PIERDE dinero con claridad.** PF 0.50 significa que por
cada 1 unidad arriesgada recupera 0.50. Es la quinta confirmación en este
proyecto de que la familia sweep/reversión/trampa en 5m de cripto líquida
no tiene edge tras costes (CLM 0.23, Trampas 0.51, fusión injugable,
reversión limpia 0.35, TRAP4-Morad 0.50).

**No procede usar dinero real.** El bot queda como generador de señales
informativas (no opera, por diseño). Si se quisiera explorar algo, el
camino honesto sería más histórico + hipótesis de mercado genuina, no
más filtros sobre el mismo OHLCV.
