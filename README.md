# TRAP4-Morad Bot — señales a Telegram (BingX perpetuos)

Bot de **señales** que porta fielmente el Pine Script
`TRAP4_Morad_v2_corregido.pine` (TRAP 4+ Morad Crypto + Prob, v2 corregido).

## Qué es y qué NO es
- **Solo envía señales a Telegram.** No hay claves de exchange, no hay código
  de órdenes: es imposible que este bot mueva dinero (por diseño).
- Las señales se calculan sobre la **última vela CERRADA** (sin repintado);
  la entrada real habría que ejecutarla en la vela siguiente, como en Pine.
- **La rentabilidad NO está demostrada.** Antes de operar nada con dinero real
  ejecuta `python backtest_trap.py` y lee el veredicto honesto. La familia de
  señales sweep/reversión ya perdió en tests previos de este proyecto
  (PF 0.23-0.51); esta variante debe demostrar lo contrario con datos.

## Instalación
```bash
pip install -r requirements.txt
cp .env.example .env   # rellena TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID
python main.py --once  # smoke test (una pasada)
python main.py         # bucle continuo
```

## Archivos
| Archivo | Rol |
|---|---|
| `trap_strategy.py` | Estrategia pura (mismo código en vivo y backtest) |
| `exchange.py` | Datos públicos BingX vía ccxt (solo lectura, velas cerradas) |
| `notify.py` | Telegram con reintentos/backoff |
| `main.py` | Escáner - señales Telegram (SIGTERM limpio) |
| `backtest_trap.py` | Backtest honesto (entrada en open siguiente, SL antes que TP, costes) |
| `config.py` | Validación al arrancar; secretos solo por entorno |

## Railway
Start command: `python main.py`. Variables de entorno: las de `.env.example`.
No necesita volumen (sin estado persistente; las señales se deduplican en
memoria por símbolo+timestamp).

## Parámetros
Todos los inputs del Pine v2 están en `.env.example` (prefijo `TRAP_`),
con los defaults del script corregido.
