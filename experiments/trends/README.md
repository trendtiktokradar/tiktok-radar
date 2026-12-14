# Test de viabilidad: detectar tendencias TikTok ANTES de que salga la coin

Segunda ronda (22–24 nov 2026, 48 h), con filtros que pidió Alex:
solo trends de EE. UU., Reino Unido y Europa; sin TikTok Shop ni rebajas;
ALERTA solo cuando el trend sube en TikTok **y** empieza a salir en X;
de las coins, se señala la primera con volumen real, no la primera creada.

No toca el radar, la web, fastwatch ni el Buscador.

## Cómo leer los resultados

- `data/latest.md` — última pasada. Sección **ALERTAS** arriba, luego los que suben en TikTok sin señal en X, el resto y las coins.
- `data/latest.json` — el mismo retrato, completo.
- `data/snapshots/YYYYMMDD-HHMM.json` — un archivo por pasada (~cada 90 min).
- `data/ledger.jsonl` — una línea por pasada.
- `data/deadline.txt` — hora de fin (Europe/Madrid). El bucle se para solo al llegar.
- `data/alerts_sent.json` / `data/alerts.jsonl` — avisos ya enviados por Telegram (registro propio, no toca `state/telegram.json` salvo para leer el `chat_id`).
- `data/backtest.md` — backtest de la ronda anterior.

Cuando el agente retome esto (~48 h): mira `data/ledger.jsonl` y `data/latest.md`, compara snapshots, y fíjate en términos que aparecieron **sin coin** y luego pasaron a **con volumen real**, y en cuántas ALERTAS se adelantaron a la coin.

## Arrancar / parar el recolector

```bash
experiments/trends/loop.sh status
experiments/trends/loop.sh start    # nohup, cada 90 min, hasta deadline.txt
experiments/trends/loop.sh stop
experiments/trends/loop.sh once     # una pasada ahora
experiments/trends/loop.sh ensure   # lo relanza si está armado y se cayó
```

Log: `experiments/trends/logs/collect.log`. Pid: `data/collect.pid`.

Tras un reinicio del box, `scripts/ensure_loop.sh` (enganchado a `~/.profile` y `~/.bashrc`) llama a `experiments/trends/loop.sh ensure`. El bucle no se relanza si ya pasó la hora de fin.

## Qué recoge cada pasada

- Creative Center (top hashtags, 7/30/90 d, US + GB + Europa). Fuera: PH, ID, MX, BR, etc.
- Filtro de ruido: etiquetas de TikTok Shop, rebajas y compras (blackfriday, cybermonday, 11.11, haul, tiktokshop, …).
- Google Trends RSS (US/GB/Europa).
- Reddit RSS reducido (pocos subs, solo rising, títulos cortos; si hay 429 se omite).
- Know Your Meme RSS (contexto; no vale por sí solo para ALERTA).
- YouTube no se usa (no funcionó en la ronda anterior).
- Señal en X, sin API ni login:
  1. Tendencias oficiales de X en [trends24.in](https://trends24.in) (US/GB/Europa, ~12 h).
  2. Menciones recientes (7 d) vía RSS de Nitter (`nitter.meowing.monster` / `ruf.st`; otras instancias suelen fallar). Umbral: estar en trends oficiales, o ≥ 3 menciones *específicas* (#término, $TICKER o el término si tiene ≥ 8 letras). Palabras genéricas (token, jeton, …) no generan ALERTA.
  3. Google/KYM **no** se usan como prueba de presencia en X (mucho ruido). Si Nitter cae, solo puede haber ALERTA si el término está en trends oficiales.
- Coins Solana (DexScreener + Jupiter): se anota si hay alguna, y por separado la **primera con volumen real** (vol 24h ≥ 10k USD y liquidez ≥ 1k USD), no la primera creada.

`data/` está en el `.gitignore` de esta carpeta. No hace falta commitear el experimento.
