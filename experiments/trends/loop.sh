#!/usr/bin/env bash
# Bucle propio del test de viabilidad (no toca loop.sh / radar / fastwatch / buscador).
#   experiments/trends/loop.sh start|stop|status|once|ensure
# Se para solo al llegar a data/deadline.txt (48 h desde el armado).
# scripts/ensure_loop.sh llama a `ensure` tras un reinicio del box.
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$ROOT/../.." && pwd)"
PIDF="$ROOT/data/collect.pid"
LOG="$ROOT/logs/collect.log"
DEADLINE="$ROOT/data/deadline.txt"
INTERVAL="${TRENDS_INTERVAL_S:-5400}"   # 90 min
PY="${TRENDS_PY:-$REPO/.venv/bin/python}"
[ -x "$PY" ] || PY=python3
mkdir -p "$ROOT/logs" "$ROOT/data"

running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }

deadline_epoch() {
  [ -f "$DEADLINE" ] || return 1
  awk -F= '/^until_epoch=/{print $2; exit}' "$DEADLINE"
}

past_deadline() {
  local until
  until="$(deadline_epoch || true)"
  [ -n "$until" ] || return 1
  [ "$(date +%s)" -ge "$until" ]
}

deadline_iso() {
  awk -F= '/^until_iso=/{print $2; exit}' "$DEADLINE" 2>/dev/null || true
}

rotate() {
  if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 2000000 ]; then
    tail -n 2000 "$LOG" > "$LOG.1" && mv "$LOG.1" "$LOG"
  fi
}

stop_self() {
  rm -f "$PIDF"
}

run_loop() {
    echo $$ > "$PIDF"
    echo "$(date '+%F %T') loop arrancado (pid $$, cada ${INTERVAL}s, fin=$(deadline_iso))" >> "$LOG"
    if past_deadline; then
        echo "$(date '+%F %T') plazo de 48 h cumplido ($(deadline_iso)). Paro." >> "$LOG"
        stop_self
        exit 0
    fi
    # si ya hay un retrato reciente, espera el intervalo (evita dos pasadas seguidas al arrancar)
    LATEST="$ROOT/data/latest.json"
    if [ -f "$LATEST" ]; then
      age=$(( $(date +%s) - $(stat -c %Y "$LATEST") ))
      if [ "$age" -lt "$INTERVAL" ]; then
        wait=$(( INTERVAL - age ))
        echo "$(date '+%F %T') último retrato hace ${age}s; duermo ${wait}s" >> "$LOG"
        sleep "$wait"
      fi
    fi
    while true; do
        if past_deadline; then
            echo "$(date '+%F %T') plazo de 48 h cumplido ($(deadline_iso)). Paro." >> "$LOG"
            stop_self
            exit 0
        fi
        rotate
        echo "$(date '+%F %T') --- pasada ---" >> "$LOG"
        if ! "$PY" "$ROOT/collect.py" >> "$LOG" 2>&1; then
            echo "$(date '+%F %T') collect.py falló (exit $?). Reintento en 15 min." >> "$LOG"
            sleep 900
            continue
        fi
        # no dormir más allá del plazo
        if past_deadline; then
            echo "$(date '+%F %T') plazo de 48 h cumplido tras la pasada. Paro." >> "$LOG"
            stop_self
            exit 0
        fi
        now=$(date +%s)
        until="$(deadline_epoch || true)"
        if [ -n "$until" ]; then
          left=$(( until - now ))
          if [ "$left" -le 0 ]; then
            echo "$(date '+%F %T') plazo de 48 h cumplido. Paro." >> "$LOG"
            stop_self
            exit 0
          fi
          if [ "$left" -lt "$INTERVAL" ]; then
            echo "$(date '+%F %T') última espera ${left}s (hasta el fin del plazo)" >> "$LOG"
            sleep "$left"
            continue
          fi
        fi
        sleep "$INTERVAL"
    done
}

case "${1:-status}" in
  start)
    if past_deadline; then
      echo "plazo de 48 h cumplido ($(deadline_iso)). no arranco."
      exit 0
    fi
    if [ ! -f "$DEADLINE" ]; then
      echo "no hay data/deadline.txt: el experimento no está armado. no arranco."
      exit 0
    fi
    if running; then echo "ya está en marcha (pid $(cat "$PIDF"))"; exit 0; fi
    rotate
    cd "$ROOT" && nohup setsid bash "$0" _run >> "$LOG" 2>&1 < /dev/null &
    sleep 0.4
    echo "arrancado. log: $LOG fin: $(deadline_iso)"
    ;;
  _run) run_loop ;;
  stop)
    if running; then
      kill "$(cat "$PIDF")" 2>/dev/null || true
      sleep 0.5
      kill -9 "$(cat "$PIDF")" 2>/dev/null || true
      echo "parado"
    else
      echo "no estaba en marcha"
    fi
    rm -f "$PIDF"
    ;;
  once) exec "$PY" "$ROOT/collect.py" ;;
  status)
    if past_deadline; then echo "plazo cumplido ($(deadline_iso))"; fi
    if running; then echo "en marcha (pid $(cat "$PIDF"))"; else echo "parado"; fi
    [ -f "$DEADLINE" ] && echo "fin: $(deadline_iso)"
    [ -f "$ROOT/data/latest.md" ] && head -10 "$ROOT/data/latest.md"
    ;;
  ensure)
    # Tras un reinicio: relanzar solo si el experimento está armado y no ha caducado.
    if past_deadline; then exit 0; fi
    [ -f "$DEADLINE" ] || exit 0
    if ! running; then
      echo "$(date '+%F %T') caído: lo arranco" >> "$LOG"
      bash "$0" start >> "$LOG" 2>&1 || true
    fi
    ;;
  *) echo "uso: $0 start|stop|status|once|ensure"; exit 1 ;;
esac
