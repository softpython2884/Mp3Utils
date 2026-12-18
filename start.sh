#!/usr/bin/env bash
# mp3dl - met yt-dlp a jour puis lance l'interface web (Linux, macOS, ChromeOS)
#
#   ./start.sh            interface web
#   ./start.sh --cli      menu en terminal
#
# Copyright (C) 2026 softpython2884
# Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
PORT="${MP3DL_PORT:-8770}"

export PATH="$HOME/.deno/bin:$PATH"

if [ -t 1 ]; then B=$'\033[1m'; DIM=$'\033[2m'; R=$'\033[0m'
                  OK=$'\033[32m'; ERR=$'\033[31m'
else B=""; DIM=""; R=""; OK=""; ERR=""; fi

good() { printf '  %s[OK]%s %s\n' "$OK"  "$R" "$*"; }
bad()  { printf '  %s[X]%s  %s\n' "$ERR" "$R" "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

python_bin() {
  if [ -x "$VENV/bin/python" ]; then printf '%s' "$VENV/bin/python"
  elif have python3; then printf 'python3'
  else printf 'python'; fi
}

# ------------------------------------------------------------------ options
MODE="web"
case "${1:-}" in
  --cli)  MODE="cli" ;;
  --help|-h)
    sed -n '2,5p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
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

# YouTube change souvent : un yt-dlp ancien est la premiere cause d'echec.
printf '  Mise a jour de yt-dlp...\n'
"$PY" -m pip install -U -q --disable-pip-version-check yt-dlp >/dev/null 2>&1 \
  || printf '  %sMise a jour impossible (hors ligne ?), on continue.%s\n' "$DIM" "$R"
good "yt-dlp $("$PY" -c 'import yt_dlp; print(yt_dlp.version.__version__)')"

have ffmpeg || bad "ffmpeg absent : la conversion MP3 echouera"
have deno   || bad "Deno absent : YouTube refusera les telechargements"

printf '\n'
if [ "$MODE" = "cli" ]; then
  exec "$PY" "$ROOT/mp3dl.py"
fi

printf '  Interface : %shttp://127.0.0.1:%s/%s\n' "$B" "$PORT" "$R"
printf '  %sCtrl+C pour arreter.%s\n\n' "$DIM" "$R"

exec "$PY" "$ROOT/mp3dl_web.py" --port "$PORT"
