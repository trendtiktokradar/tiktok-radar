#!/usr/bin/env bash
# trends v3: bucle (una pasada cada ~10 min) + vigilante.  run.sh start|stop|status|once|ensure
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$ROOT/../../.." && pwd)"
D="$ROOT/data"; mkdir -p "$D" "$ROOT/logs"
PY="$REPO/.venv/bin/python"; [ -x "$PY" ] || PY=python3
INTERVAL="${V3_INTERVAL_S:-600}"
LOG="$ROOT/logs/v3.log"
LOOP_PID="$D/loop.pid"; WD_PID="$D/watchdog.pid"
alive() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
case "${1:-status}" in
  _loop)
    echo $$ > "$LOOP_PID"
    while true; do
      [ -f "$ROOT/logs/v3.log" ] && [ "$(wc -c < "$LOG")" -gt 1500000 ] && tail -n 1500 "$LOG" > "$LOG.1" && mv "$LOG.1" "$LOG"
      s=$(date +%s)
      echo "$(date '+%F %T') --- pasada ---" >> "$LOG"
      timeout 900 "$PY" "$ROOT/v3.py" pass >> "$LOG" 2>&1 || echo "$(date '+%F %T') pasada fallida" >> "$LOG"
      e=$(( $(date +%s) - s )); w=$(( INTERVAL - e )); [ "$w" -lt 30 ] && w=30
      sleep "$w"
    done ;;
  _watchdog)
    echo $$ > "$WD_PID"
    while true; do
      sleep 300
      if ! alive "$LOOP_PID"; then
        echo "$(date '+%F %T') watchdog: bucle caído, lo relanzo" >> "$LOG"
        nohup setsid bash "$0" _loop >/dev/null 2>&1 < /dev/null &
      fi
      hb=0; [ -f "$D/last_pass_ok" ] && hb=$(cat "$D/last_pass_ok")
      age=$(( $(date +%s) - hb ))
      if [ "$age" -gt 7200 ]; then
        lw=0; [ -f "$D/last_warn" ] && lw=$(cat "$D/last_warn")
        if [ $(( $(date +%s) - lw )) -gt 7200 ]; then
          "$PY" "$ROOT/v3.py" tgtest "⚠️ trends v3: llevo más de 2 h sin completar una pasada. Lo estoy relanzando." >/dev/null 2>&1 || true
          date +%s > "$D/last_warn"
        fi
      fi
    done ;;
  start|ensure)
    if ! alive "$LOOP_PID"; then
      nohup setsid bash "$0" _loop >/dev/null 2>&1 < /dev/null & sleep 0.3; echo "bucle arrancado"
    fi
    if ! alive "$WD_PID"; then
      nohup setsid bash "$0" _watchdog >/dev/null 2>&1 < /dev/null & sleep 0.3; echo "vigilante arrancado"
    fi ;;
  stop)
    for f in "$LOOP_PID" "$WD_PID"; do alive "$f" && kill "$(cat "$f")" 2>/dev/null || true; rm -f "$f"; done; echo parado ;;
  once) exec "$PY" "$ROOT/v3.py" pass ;;
  status)
    alive "$LOOP_PID" && echo "bucle: en marcha ($(cat "$LOOP_PID"))" || echo "bucle: parado"
    alive "$WD_PID" && echo "vigilante: en marcha ($(cat "$WD_PID"))" || echo "vigilante: parado"
    [ -f "$D/latest.json" ] && head -12 "$D/latest.json" ;;
esac
