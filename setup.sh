#!/usr/bin/env bash
# mp3dl - installation des dependances (Linux, macOS, ChromeOS)
#
# Copyright (C) 2026 softpython2884
# Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
POT_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/bgutil-pot"
POT_TAG="1.3.1"

if [ -t 1 ]; then
  B=$'\033[1m'; DIM=$'\033[2m'; R=$'\033[0m'
  OK=$'\033[32m'; WARN=$'\033[33m'; ERR=$'\033[31m'
else
  B=""; DIM=""; R=""; OK=""; WARN=""; ERR=""
fi

say()  { printf '%s\n' "$*"; }
good() { printf '  %s[OK]%s %s\n'   "$OK"   "$R" "$*"; }
warn() { printf '  %s[!]%s  %s\n'   "$WARN" "$R" "$*"; }
bad()  { printf '  %s[X]%s  %s\n'   "$ERR"  "$R" "$*"; }
head2(){ printf '\n%s%s%s\n' "$B" "$*" "$R"; }

ask() {
  # ask "question"  -> 0 si oui. Repond non si l'entree n'est pas interactive.
  if [ ! -t 0 ]; then return 1; fi
  printf '  %s [o/N] ' "$1"
  read -r reply
  case "$reply" in [oOyY]*) return 0 ;; *) return 1 ;; esac
}

have() { command -v "$1" >/dev/null 2>&1; }

# Gestionnaire de paquets du systeme, si on en trouve un.
PKG=""
PKG_INSTALL=""
detect_pkg() {
  if   have brew;     then PKG="brew";    PKG_INSTALL="brew install"
  elif have apt-get;  then PKG="apt";     PKG_INSTALL="sudo apt-get install -y"
  elif have dnf;      then PKG="dnf";     PKG_INSTALL="sudo dnf install -y"
  elif have pacman;   then PKG="pacman";  PKG_INSTALL="sudo pacman -S --noconfirm"
  elif have zypper;   then PKG="zypper";  PKG_INSTALL="sudo zypper install -y"
  elif have apk;      then PKG="apk";     PKG_INSTALL="sudo apk add"
  fi
}

say "======================================================================"
say "  mp3dl - installation"
say "======================================================================"

detect_pkg
[ -n "$PKG" ] && say "${DIM}  Gestionnaire de paquets detecte : $PKG${R}"

# ---------------------------------------------------------------- Python
head2 "[1/5] Python"

PY=""
for c in python3 python; do
  if have "$c" && "$c" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done

if [ -z "$PY" ]; then
  bad "Python 3.10 ou superieur est introuvable."
  [ -n "$PKG" ] && say "      Essayez : $PKG_INSTALL python3 python3-venv"
  exit 1
fi
good "$("$PY" --version 2>&1)"

# Un venv evite l'erreur PEP 668 « externally-managed-environment » sur
# Debian, Ubuntu et ChromeOS, ou pip refuse d'ecrire dans le Python systeme.
if [ ! -x "$VENV/bin/python" ]; then
  say "  Creation de l'environnement virtuel..."
  if ! "$PY" -m venv "$VENV" 2>/dev/null; then
    bad "Creation du venv impossible : le module venv est absent."
    case "$PKG" in
      apt) say "      Installez-le : sudo apt-get install -y python3-venv" ;;
      *)   say "      Installez le paquet venv de votre distribution." ;;
    esac
    exit 1
  fi
fi
good "environnement virtuel : ${VENV#"$ROOT"/}"

head2 "[2/5] Paquets Python"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
if "$VENV/bin/python" -m pip install --quiet --upgrade -r "$ROOT/requirements.txt"; then
  good "yt-dlp, mutagen et le plugin PO token installes"
else
  bad "echec de l'installation des paquets Python"
  exit 1
fi

# ---------------------------------------------------------------- ffmpeg
head2 "[3/5] ffmpeg"
if have ffmpeg; then
  good "$(ffmpeg -version 2>/dev/null | head -1 | cut -c1-56)"
elif [ -n "$PKG" ] && ask "ffmpeg est absent. L'installer via $PKG ?"; then
  $PKG_INSTALL ffmpeg && good "ffmpeg installe" || bad "echec"
else
  bad "ffmpeg absent : la conversion MP3 ne fonctionnera pas."
  [ -n "$PKG" ] && say "      Plus tard : $PKG_INSTALL ffmpeg"
fi

# ------------------------------------------------------------------ Deno
head2 "[4/5] Deno (runtime JS requis par yt-dlp)"
export PATH="$HOME/.deno/bin:$PATH"
if have deno; then
  good "$(deno --version 2>/dev/null | head -1)"
else
  installed=0
  if [ "$PKG" = "brew" ] && ask "Deno est absent. L'installer via brew ?"; then
    brew install deno && installed=1
  elif [ "$PKG" = "pacman" ] && ask "Deno est absent. L'installer via pacman ?"; then
    sudo pacman -S --noconfirm deno && installed=1
  fi
  if [ "$installed" -eq 0 ] && ! have deno; then
    say "  ${DIM}Installateur officiel : https://deno.land/install.sh${R}"
    if ask "Telecharger et executer l'installateur officiel Deno ?"; then
      if have curl; then
        curl -fsSL https://deno.land/install.sh | sh -s -- -y && installed=1
      elif have wget; then
        wget -qO- https://deno.land/install.sh | sh -s -- -y && installed=1
      else
        bad "ni curl ni wget : installez Deno manuellement."
      fi
    fi
  fi
  export PATH="$HOME/.deno/bin:$PATH"
  if have deno; then
    good "$(deno --version 2>/dev/null | head -1)"
    say "  ${DIM}Ajoutez a votre shell : export PATH=\"\$HOME/.deno/bin:\$PATH\"${R}"
  else
    bad "Deno absent : YouTube refusera les telechargements."
  fi
fi

# -------------------------------------------------------- serveur PO token
head2 "[5/5] Serveur PO token"
if [ -f "$POT_DIR/server/build/main.js" ]; then
  good "deja installe dans $POT_DIR"
elif ! have node; then
  bad "Node.js absent : indispensable pour le serveur PO token."
  [ -n "$PKG" ] && say "      Essayez : $PKG_INSTALL nodejs npm"
elif ! have git; then
  bad "git absent : necessaire pour recuperer le serveur."
  [ -n "$PKG" ] && say "      Essayez : $PKG_INSTALL git"
else
  say "  Recuperation du serveur bgutil (~1 min)..."
  rm -rf "$POT_DIR"
  mkdir -p "$(dirname "$POT_DIR")"
  if git clone --quiet --depth 1 --branch "$POT_TAG" \
       https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git "$POT_DIR"; then
    ( cd "$POT_DIR/server" && npm ci --silent && npx --yes tsc ) >/dev/null 2>&1
    if [ -f "$POT_DIR/server/build/main.js" ]; then
      good "serveur PO token compile"
    else
      bad "la compilation n'a pas produit build/main.js"
      say "      Reessayez a la main : cd \"$POT_DIR/server\" && npm ci && npx tsc"
    fi
  else
    bad "echec du clone"
  fi
fi

say ""
say "======================================================================"
say "  Installation terminee."
say ""
say "  Lancez l'interface :  ${B}./start.sh${R}"
say "======================================================================"
