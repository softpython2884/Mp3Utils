#!/usr/bin/env bash
# mp3dl - lance le serveur PO token puis l'interface web (Linux, macOS, ChromeOS)
#
#   ./start.sh            interface web
#   ./start.sh --cli      menu en terminal
#   ./start.sh --stop     arrete le serveur PO token
#
# Copyright (C) 2026 softpython2884
# Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
POT_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/bgutil-pot"
POT_PORT=4416
POT_LOG="${XDG_STATE_HOME:-$HOME/.local/state}/mp3dl-pot.log"
PORT="${MP3DL_PORT:-8770}"

export PATH="$HOME/.deno/bin:$PATH"

if [ -t 1 ]; then B=$'\033[1m'; DIM=$'\033[2m'; R=$'\033[0m'
                  OK=$'\033[32m'; ERR=$'\033[31m'
else B=""; DIM=""; R=""; OK=""; ERR=""; fi

good() { printf '  %s[OK]%s %s\n' "$OK"  "$R" "$*"; }
bad()  { printf '  %s[X]%s  %s\n' "$ERR" "$R" "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

pot_alive() {
  if have curl; then curl -fsS -m 3 "http://127.0.0.1:$POT_PORT/ping" >/dev/null 2>&1
  elif have wget; then wget -qO- -T 3 "http://127.0.0.1:$POT_PORT/ping" >/dev/null 2>&1
  else return 1; fi
}

pot_pid() {
  # Le PID est retrouve par le port : plus fiable qu'un fichier laisse derriere.
  if have lsof; then lsof -ti :"$POT_PORT" -sTCP:LISTEN 2>/dev/null | head -1
  elif have ss;  then ss -lptnH "sport = :$POT_PORT" 2>/dev/null | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2
  elif have fuser; then fuser "$POT_PORT/tcp" 2>/dev/null | tr -s ' ' | cut -d' ' -f1
  fi
}

stop_pot() {
  pid="$(pot_pid)"
  if [ -n "${pid:-}" ]; then
    kill "$pid" 2>/dev/null && good "serveur PO token arrete (PID $pid)"
  else
    printf '  serveur PO token deja arrete\n'
  fi
}

start_pot() {
  if pot_alive; then good "serveur PO token deja actif"; return 0; fi
  if [ ! -f "$POT_DIR/server/build/main.js" ]; then
    bad "serveur PO token non installe. Lancez d'abord : ./setup.sh"
    return 1
  fi
  if ! have node; then bad "Node.js absent"; return 1; fi

  mkdir -p "$(dirname "$POT_LOG")"
  ( cd "$POT_DIR/server" && nohup node build/main.js >"$POT_LOG" 2>&1 & )

  n=0
  while [ "$n" -lt 20 ]; do
    sleep 0.5
    if pot_alive; then good "serveur PO token demarre"; return 0; fi
    n=$((n + 1))
  done
  bad "le serveur PO token n'a pas repondu (journal : $POT_LOG)"
  return 1
}

python_bin() {
  if [ -x "$VENV/bin/python" ]; then printf '%s' "$VENV/bin/python"
  elif have python3; then printf 'python3'
  else printf 'python'; fi
}

# ------------------------------------------------------------------ options
MODE="web"
case "${1:-}" in
  --stop) stop_pot; exit 0 ;;
  --cli)  MODE="cli" ;;
  --help|-h)
    sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 0 ;;
esac

printf '======================================================================\n'
printf '  mp3dl\n'
printf '======================================================================\n'

PY="$(python_bin)"
if ! "$PY" -c 'import yt_dlp, mutagen' 2>/dev/null; then
  bad "dependances Python manquantes. Lancez d'abord : ./setup.sh"
  exit 1
fi
good "dependances Python"

have ffmpeg || bad "ffmpeg absent : la conversion MP3 echouera"
have deno   || bad "Deno absent : YouTube refusera les telechargements"

start_pot || printf '  %sLes telechargements renverront 403 sans ce serveur.%s\n' "$DIM" "$R"

printf '\n'
if [ "$MODE" = "cli" ]; then
  exec "$PY" "$ROOT/mp3dl.py"
fi

printf '  Interface : %shttp://127.0.0.1:%s/%s\n' "$B" "$PORT" "$R"
printf '  %sCtrl+C pour arreter. Le serveur PO token reste actif ; %s./start.sh --stop%s%s\n\n' \
       "$DIM" "$B" "$R" "$DIM$R"

exec "$PY" "$ROOT/mp3dl_web.py" --port "$PORT"
