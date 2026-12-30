#!/usr/bin/env python3
"""
mp3dl - Telecharge en MP3 les morceaux d'un export CSV de playlist Spotify/DJ,
et ecrit les colonnes du CSV comme metadonnees ID3 (tags standards + tags
custom lisibles par le materiel DJ / Rekordbox / Serato / Traktor).

Configuration de telechargement :
    yt-dlp a jour + runtime JS Deno + solveur EJS (--remote-components ejs:github)

Le choix du client YouTube est laisse a yt-dlp, qui l'adapte a chaque version.
Voir README.md pour le pourquoi.

Copyright (C) 2026 softpython2884
Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.
"""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

__version__ = "1.3.0"

try:
    import yt_dlp
except ImportError:
    sys.exit("yt-dlp absent. Lancez : pip install -r requirements.txt")

try:
    from mutagen.id3 import (
        APIC, COMM, ID3, ID3NoHeaderError, TALB, TBPM, TCON, TDRC,
        TIT2, TKEY, TLEN, TPE1, TRCK, TSRC, TXXX,
    )
except ImportError:
    sys.exit("mutagen absent. Lancez : pip install -r requirements.txt")


# --------------------------------------------------------------------------
# Configuration de telechargement (ne pas modifier sans retester)
# --------------------------------------------------------------------------

#: Arguments yt-dlp valides empiriquement. `parse_options` les convertit en
#: options Python, ce qui garantit un comportement identique a la ligne de
#: commande testee.
#:
#: Aucun client YouTube n'est impose : yt-dlp choisit lui-meme ceux qui
#: fonctionnent, et ce choix evolue avec ses mises a jour. Forcer un client
#: precis casse des que YouTube le bloque.
BASE_YTDLP_ARGS = [
    "--remote-components", "ejs:github",
    "-f", "ba/b",
    "-x",
    "--audio-format", "mp3",
]

#: Nombre de resultats YouTube examines pour choisir la meilleure correspondance.
SEARCH_RESULTS = 4

#: Ecart de duree tolere (secondes) entre le CSV et la video retenue.
DURATION_TOLERANCE = 12

#: Au-dela de cet age (jours), yt-dlp est probablement depasse par les
#: changements de YouTube : c'est la cause d'echec la plus frequente.
YTDLP_MAX_AGE_DAYS = 45

#: Format d'un identifiant de video YouTube.
YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


# --------------------------------------------------------------------------
# Selection de morceaux : "1-24", "1-24&26&28&30-34", "tout"
# --------------------------------------------------------------------------

def parse_selection(spec: str, total: int) -> list[int]:
    """Convertit une specification de selection en liste d'index 1-based triee.

    Accepte les separateurs & , et espace ; les plages a-b ; les mots-cles
    'tout' / 'all' / '*'. Leve ValueError sur une syntaxe invalide.
    """
    spec = (spec or "").strip()
    if not spec:
        raise ValueError("selection vide")
    if spec.lower() in {"tout", "all", "*", "t"}:
        return list(range(1, total + 1))

    picked: set[int] = set()
    for chunk in re.split(r"[&,;\s]+", spec):
        if not chunk:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if lo > hi:
                lo, hi = hi, lo
            picked.update(range(lo, hi + 1))
            continue
        if chunk.isdigit():
            picked.add(int(chunk))
            continue
        raise ValueError(f"element de selection invalide : {chunk!r}")

    valid = sorted(i for i in picked if 1 <= i <= total)
    if not valid:
        raise ValueError(f"aucun numero valide dans la plage 1-{total}")
    return valid


# --------------------------------------------------------------------------
# Lecture du CSV
# --------------------------------------------------------------------------

@dataclass
class Track:
    """Une ligne du CSV, plus les champs derives dont on a besoin."""

    row: dict[str, str]
    index: int                       # position dans le fichier, 1-based
    title: str
    artist: str
    duration: int | None             # secondes, depuis la colonne Duration
    source: str = ""                 # identifiant d'une video YouTube choisie a la main

    @property
    def label(self) -> str:
        return f"{self.artist} - {self.title}" if self.artist else self.title


def _mmss_to_seconds(value: str) -> int | None:
    """Convertit 'MM:SS' ou 'HH:MM:SS' en secondes."""
    value = (value or "").strip()
    if not value:
        return None
    parts = value.split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    total = 0
    for n in nums:
        total = total * 60 + n
    return total


def read_csv_tracks(path: Path) -> list[Track]:
    """Lit le CSV en tolerant BOM UTF-8 et repli cp1252."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit(f"Impossible de decoder {path.name}")

    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        raise SystemExit(f"{path.name} : en-tete introuvable")

    tracks: list[Track] = []
    for i, row in enumerate(reader, start=1):
        clean = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        title = clean.get("Song", "")
        if not title:
            continue
        tracks.append(Track(
            row=clean,
            index=i,
            title=title,
            artist=clean.get("Artist", ""),
            duration=_mmss_to_seconds(clean.get("Duration", "")),
        ))
    return tracks


# --------------------------------------------------------------------------
# Nommage des fichiers
# --------------------------------------------------------------------------

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str, maxlen: int = 120) -> str:
    """Rend une chaine utilisable comme nom de fichier Windows."""
    name = unicodedata.normalize("NFC", name)
    name = _ILLEGAL.sub("-", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > maxlen:
        name = name[:maxlen].rstrip(" .")
    return name or "sans-titre"


# --------------------------------------------------------------------------
# Conversion de tonalite
# --------------------------------------------------------------------------

_KEY_RE = re.compile(r"^\s*([A-G][#b♯♭]?(?:/[A-G][#b♯♭]?)?)\s*(major|minor|maj|min)?\s*$", re.I)


def musical_key_short(value: str) -> str:
    """'G Minor' -> 'Gm', 'D#/E-flat Minor' -> 'D#m', 'C Major' -> 'C'."""
    if not value:
        return ""
    m = _KEY_RE.match(value.replace("♭", "b").replace("♯", "#"))
    if not m:
        return value.strip()
    root = m.group(1).split("/")[0]
    mode = (m.group(2) or "").lower()
    return f"{root}m" if mode.startswith("min") else root


# --------------------------------------------------------------------------
# Ecriture des tags ID3
# --------------------------------------------------------------------------

#: colonne CSV -> nom du champ TXXX. Ces champs sont lus par la plupart des
#: logiciels DJ via leur editeur de tags, et survivent a l'import Rekordbox.
TXXX_MAP = {
    "Camelot": "CAMELOT",
    "Energy": "ENERGY",
    "Dance": "DANCEABILITY",
    "Acoustic": "ACOUSTICNESS",
    "Instrumental": "INSTRUMENTALNESS",
    "Valence": "VALENCE",
    "Speech": "SPEECHINESS",
    "Live": "LIVENESS",
    "Loud (Db)": "LOUDNESS_DB",
    "Popularity": "POPULARITY",
    "Time Signature": "TIME_SIGNATURE",
    "Explicit": "EXPLICIT",
    "Added At": "ADDED_AT",
    "Spotify Track Id": "SPOTIFY_TRACK_ID",
    "Album Date": "ALBUM_DATE",
    "Duration": "SPOTIFY_DURATION",
}


def write_tags(mp3_path: Path, track: Track, key_tag: str,
               cover: tuple[bytes, str] | None) -> None:
    """Ecrit les tags ID3v2.4 sur le MP3 telecharge.

    key_tag choisit ce qui va dans TKEY : 'camelot' (defaut, ce que lisent les
    lecteurs DJ configures en Camelot) ou 'musical' (notation classique).
    Les deux valeurs restent disponibles en TXXX quoi qu'il arrive.
    """
    row = track.row
    try:
        tags = ID3(mp3_path)
    except ID3NoHeaderError:
        tags = ID3()

    # --- tags standards -------------------------------------------------
    tags.setall("TIT2", [TIT2(encoding=3, text=track.title)])
    if track.artist:
        tags.setall("TPE1", [TPE1(encoding=3, text=track.artist)])
    if row.get("Album"):
        tags.setall("TALB", [TALB(encoding=3, text=row["Album"])])
    if row.get("#", "").isdigit():
        tags.setall("TRCK", [TRCK(encoding=3, text=row["#"])])
    if row.get("BPM"):
        # TBPM doit etre entier : les lecteurs DJ rejettent les decimales.
        try:
            tags.setall("TBPM", [TBPM(encoding=3, text=str(int(round(float(row["BPM"])))))])
        except ValueError:
            pass
    if row.get("Genres"):
        genres = [g.strip() for g in row["Genres"].split(",") if g.strip()]
        if genres:
            tags.setall("TCON", [TCON(encoding=3, text=genres)])
    if row.get("Album Date"):
        tags.setall("TDRC", [TDRC(encoding=3, text=row["Album Date"])])
    if row.get("ISRC"):
        tags.setall("TSRC", [TSRC(encoding=3, text=row["ISRC"])])
    if track.duration:
        tags.setall("TLEN", [TLEN(encoding=3, text=str(track.duration * 1000))])

    camelot = row.get("Camelot", "")
    musical = musical_key_short(row.get("Key", ""))
    chosen = camelot if key_tag == "camelot" else musical
    if chosen:
        tags.setall("TKEY", [TKEY(encoding=3, text=chosen)])

    # --- commentaire lisible -------------------------------------------
    bits = [b for b in (
        f"BPM {row['BPM']}" if row.get("BPM") else "",
        f"Camelot {camelot}" if camelot else "",
        f"Energy {row['Energy']}" if row.get("Energy") else "",
        f"Key {musical}" if musical else "",
    ) if b]
    if bits:
        tags.setall("COMM", [COMM(encoding=3, lang="fra", desc="", text=" | ".join(bits))])

    # --- tags custom ----------------------------------------------------
    # On retire les TXXX qu'on gere pour eviter les doublons a la reexecution.
    managed = set(TXXX_MAP.values()) | {"MUSICAL_KEY", "ENERGYLEVEL", "INITIALKEY"}
    for frame in list(tags.getall("TXXX")):
        if frame.desc in managed:
            tags.delall(f"TXXX:{frame.desc}")

    def add_txxx(desc: str, value: str) -> None:
        if value:
            tags.add(TXXX(encoding=3, desc=desc, text=value))

    for column, desc in TXXX_MAP.items():
        add_txxx(desc, row.get(column, ""))
    add_txxx("MUSICAL_KEY", musical)
    # Conventions Mixed In Key, relues par plusieurs outils DJ.
    add_txxx("ENERGYLEVEL", row.get("Energy", ""))
    add_txxx("INITIALKEY", chosen)

    # --- pochette -------------------------------------------------------
    if cover and not tags.getall("APIC"):
        data, mime = cover
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))

    tags.save(mp3_path, v2_version=4)


# --------------------------------------------------------------------------
# Recherche et telechargement
# --------------------------------------------------------------------------

def build_ydl_opts(extra: list[str], quiet: bool = True) -> dict:
    """Construit les options yt-dlp a partir des arguments CLI valides."""
    parsed = yt_dlp.parse_options(BASE_YTDLP_ARGS + extra)
    opts = dict(parsed.ydl_opts)
    opts.update({
        "quiet": quiet,
        "no_warnings": quiet,
        "noprogress": quiet,
        "consoletitle": False,
    })
    return opts


def ytdlp_version() -> str:
    """Version de yt-dlp installee, au format AAAA.MM.JJ."""
    return yt_dlp.version.__version__


def ytdlp_age_days() -> int | None:
    """Age de la version de yt-dlp en jours, ou None si illisible.

    Les versions de yt-dlp sont des dates : 2026.12.12 est sortie le
    12 decembre 2026.
    """
    m = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", ytdlp_version())
    if not m:
        return None
    try:
        released = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return max(0, (date.today() - released).days)


def ytdlp_outdated() -> bool:
    age = ytdlp_age_days()
    return age is not None and age > YTDLP_MAX_AGE_DAYS


def pick_best_match(entries: list[dict], track: Track) -> dict | None:
    """Choisit le resultat YouTube le plus proche du morceau du CSV.

    Le critere principal est l'ecart de duree : c'est ce qui distingue le vrai
    morceau d'un remix, d'un live ou d'une video de 10 heures. A defaut de duree
    dans le CSV, on garde le premier resultat.
    """
    usable = [e for e in entries if e and e.get("duration")]
    if not usable:
        return entries[0] if entries else None
    if not track.duration:
        return usable[0]

    def score(entry: dict) -> tuple[int, int, int]:
        gap = abs(int(entry["duration"]) - track.duration)
        title = (entry.get("title") or "").lower()
        penalty = 1 if any(w in title for w in ("live", "cover", "remix", "sped up", "slowed")) else 0
        # Un remix explicitement nomme dans le CSV ne doit pas etre penalise.
        if penalty and any(w in track.title.lower() for w in ("live", "remix")):
            penalty = 0
        return (0 if gap <= DURATION_TOLERANCE else 1, penalty, gap)

    return min(usable, key=score)


# --------------------------------------------------------------------------
# Recherche libre (interface web : "chercher un titre")
# --------------------------------------------------------------------------

#: Parentheses ou crochets sans valeur pour un tag : "(Official Video)",
#: "[Lyrics]", "(Clip officiel)"... "(Radio Edit)" ou "(feat. X)" restent.
_TITLE_NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*\b(official|officiel|officielle|video|vid[eé]o|clip|audio|"
    r"lyrics?|paroles|visuali[sz]er|hd|hq|4k|remaster(ed)?|mv)\b[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
_TRAILING_NOISE = re.compile(
    r"\s+(official\s+(music\s+)?(video|audio)|clip\s+officiel)\s*$", re.IGNORECASE)


def guess_artist_title(video_title: str, channel: str) -> tuple[str, str]:
    """Deduit (artiste, titre) d'une video YouTube, pour les tags et le nom.

    "Daft Punk - Around The World (Official Video)" donne
    ("Daft Punk", "Around The World"). Sans tiret, l'artiste est la chaine,
    debarrassee des suffixes " - Topic" et "VEVO".
    """
    title = _TITLE_NOISE.sub("", video_title or "")
    title = re.sub(r"\s{2,}", " ", title).strip()
    from_channel = re.sub(r"\s*-\s*Topic$", "", (channel or "").strip())
    from_channel = re.sub(r"\s*(VEVO|Official)$", "", from_channel, flags=re.IGNORECASE).strip()

    parts = re.split(r"\s+[-–—]\s+", title, maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        artist, name = parts[0].strip(), parts[1].strip()
    else:
        artist, name = from_channel, title
    name = _TRAILING_NOISE.sub("", name).strip().strip("\"'«» ")
    return artist, name or (video_title or "").strip()


def youtube_id_from_url(text: str) -> str | None:
    """Extrait l'identifiant d'un lien YouTube colle tel quel, sinon None.

    Seuls les domaines YouTube sont reconnus : le serveur ne va jamais
    chercher une adresse arbitraire.
    """
    try:
        url = urllib.parse.urlparse(text.strip())
    except ValueError:
        return None
    if url.scheme not in ("http", "https"):
        return None
    host = (url.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    vid = None
    if host == "youtu.be":
        vid = url.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "music.youtube.com"):
        if url.path == "/watch":
            vid = urllib.parse.parse_qs(url.query).get("v", [""])[0]
        else:
            m = re.match(r"^/(shorts|embed|live)/([^/?#]+)", url.path)
            vid = m.group(2) if m else None
    return vid if vid and YOUTUBE_ID_RE.match(vid) else None


def _search_result(entry: dict) -> dict | None:
    vid = entry.get("id") or ""
    if not YOUTUBE_ID_RE.match(vid) or entry.get("live_status") == "is_live":
        return None
    channel = entry.get("channel") or entry.get("uploader") or ""
    artist, title = guess_artist_title(entry.get("title") or "", channel)
    duration = entry.get("duration")
    return {
        "id": vid,
        "video_title": entry.get("title") or "",
        "channel": channel,
        "verified": bool(entry.get("channel_is_verified")),
        "duration": int(duration) if duration else None,
        "views": entry.get("view_count"),
        "artist": artist,
        "title": title,
        "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
    }


def search_youtube(query: str, limit: int = 8) -> list[dict]:
    """Cherche sur YouTube et renvoie des resultats prets a afficher.

    La recherche est "plate" (pas d'analyse de chaque video) : quelques
    secondes pour huit resultats. Un lien YouTube colle donne sa seule video.
    """
    vid = youtube_id_from_url(query)
    if vid:
        target = f"https://www.youtube.com/watch?v={vid}"
        opts = build_ydl_opts(["--skip-download", "--no-playlist"])
    else:
        target = f"ytsearch{limit}:{query}"
        opts = build_ydl_opts(["--skip-download", "--flat-playlist"])
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(target, download=False) or {}
    entries = info.get("entries") if "entries" in info else [info]
    return [r for r in (_search_result(e) for e in entries or [] if e) if r]


def _source(entry: dict) -> str:
    return entry.get("webpage_url") or entry.get("original_url") or entry.get("id") or ""


def _thumbnail_url(entry: dict) -> str | None:
    """Choisit la miniature : un JPEG direct si possible, sinon la meilleure."""
    thumbs = [t for t in (entry.get("thumbnails") or []) if t.get("url")]
    jpegs = [t for t in thumbs if ".jpg" in t["url"] or ".jpeg" in t["url"]]
    pool = jpegs or thumbs
    if pool:
        return max(pool, key=lambda t: (t.get("preference", 0), t.get("width") or 0))["url"]
    return entry.get("thumbnail")


def fetch_cover(entry: dict) -> tuple[bytes, str] | None:
    """Recupere la miniature et la renvoie en (donnees, mime).

    YouTube sert souvent du WebP, que la plupart des lecteurs DJ ne savent pas
    afficher : on le reconvertit en JPEG via ffmpeg. Tout echec est silencieux,
    une pochette manquante ne doit jamais faire echouer un telechargement.
    """
    url = _thumbnail_url(entry)
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
    except (urllib.error.URLError, OSError):
        return None
    if not data:
        return None

    if data[:2] == b"\xff\xd8":
        return data, "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data, "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        converted = _webp_to_jpeg(data)
        return (converted, "image/jpeg") if converted else None
    return None


def _webp_to_jpeg(data: bytes) -> bytes | None:
    """Convertit une image WebP en JPEG avec ffmpeg (deja requis par yt-dlp)."""
    try:
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error",
             "-f", "webp_pipe", "-i", "pipe:0", "-f", "mjpeg", "-q:v", "2", "pipe:1"],
            input=data, capture_output=True, timeout=30, check=False,
        )
        out = proc.stdout
        return out if out[:2] == b"\xff\xd8" else None
    except (OSError, subprocess.SubprocessError):
        return None


@dataclass
class Result:
    track: Track
    status: str                      # 'ok' | 'skip' | 'error'
    path: Path | None = None
    message: str = ""
    source_url: str = ""
    notes: list[str] = field(default_factory=list)


def download_track(track: Track, outdir: Path, cfg: argparse.Namespace,
                   avoid: frozenset[str] = frozenset()) -> Result:
    """Cherche le morceau sur YouTube, telecharge l'audio, ecrit les tags.

    Si `track.source` designe une video, elle est telechargee directement :
    c'est le cas quand l'utilisateur l'a choisie lui-meme dans l'interface.

    avoid : adresses deja refusees. Une autre video n'est prise que si sa duree
    convient ; sinon on garde la meilleure, meme refusee.
    """
    # Un morceau hors CSV (index 0) n'a pas de numero de piste a afficher.
    stem = safe_filename(f"{track.index:03d} - {track.label}" if track.index > 0 else track.label)
    target = outdir / f"{stem}.mp3"

    if target.exists() and not cfg.overwrite:
        return Result(track, "skip", target, "deja present")

    notes: list[str] = []
    best: dict | None = None

    if track.source:
        if not YOUTUBE_ID_RE.match(track.source):
            return Result(track, "error", None, "identifiant de video invalide")
        url = f"https://www.youtube.com/watch?v={track.source}"
    else:
        # --- recherche --------------------------------------------------
        query = f"{track.artist} - {track.title}" if track.artist else track.title
        try:
            with yt_dlp.YoutubeDL(build_ydl_opts(["--skip-download"])) as ydl:
                info = ydl.extract_info(f"ytsearch{SEARCH_RESULTS}:{query}", download=False)
        except Exception as exc:                               # noqa: BLE001
            return Result(track, "error", None, f"recherche impossible : {exc}")

        entries = [e for e in (info or {}).get("entries", []) if e]
        if not entries:
            return Result(track, "error", None, "aucun resultat YouTube")

        best = pick_best_match(entries, track)
        if best and _source(best) in avoid:
            other = pick_best_match([e for e in entries if _source(e) not in avoid], track)
            if other and (not track.duration or abs(int(other.get("duration") or 0) - track.duration) <= DURATION_TOLERANCE):
                best = other
        if not best:
            return Result(track, "error", None, "aucun resultat exploitable")

        if track.duration and best.get("duration"):
            gap = abs(int(best["duration"]) - track.duration)
            if gap > DURATION_TOLERANCE:
                notes.append(f"ecart de duree {gap}s (CSV {track.duration}s / video {int(best['duration'])}s)")

        url = _source(best)

    if cfg.dry_run:
        return Result(track, "ok", target, "simulation", url, notes)

    # --- telechargement -------------------------------------------------
    outtmpl = str(outdir / f"{stem}.%(ext)s")
    dl_args = ["--audio-quality", cfg.quality, "-o", outtmpl, "--no-playlist"]
    if cfg.overwrite:
        dl_args.append("--force-overwrites")
    try:
        with yt_dlp.YoutubeDL(build_ydl_opts(dl_args)) as ydl:
            if track.source:
                # Video choisie a la main : ses informations servent a la pochette.
                best = ydl.extract_info(url, download=True) or {}
            else:
                ydl.download([url])
    except Exception as exc:                                   # noqa: BLE001
        return Result(track, "error", None, f"telechargement : {exc}", url, notes)

    if not target.exists():
        found = list(outdir.glob(f"{glob_escape(stem)}.*"))
        mp3s = [p for p in found if p.suffix.lower() == ".mp3"]
        if not mp3s:
            return Result(track, "error", None, "MP3 introuvable apres conversion", url, notes)
        target = mp3s[0]

    # --- tags -----------------------------------------------------------
    cover = None if cfg.no_cover else fetch_cover(best)
    try:
        write_tags(target, track, cfg.key_tag, cover)
    except Exception as exc:                                   # noqa: BLE001
        notes.append(f"tags non ecrits : {exc}")

    return Result(track, "ok", target, "", url, notes)


def glob_escape(text: str) -> str:
    """Neutralise [ ] * ? pour un motif glob (les titres en contiennent)."""
    return re.sub(r"([\[\]*?])", r"[\1]", text)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def find_csvs(root: Path) -> list[Path]:
    return sorted((p for p in root.glob("*.csv")), key=lambda p: p.name.lower())


def choose_csv_interactive(root: Path) -> Path | None:
    csvs = find_csvs(root)
    if not csvs:
        print(f"Aucun CSV trouve dans {root}")
        return None
    print("\nCSV disponibles :")
    for i, p in enumerate(csvs, 1):
        print(f"  [{i}] {p.name}")
    while True:
        raw = input("\nNumero du CSV (ou 'q' pour quitter) : ").strip()
        if raw.lower() in {"q", "quit", ""}:
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(csvs):
            return csvs[int(raw) - 1]
        print("Saisie invalide.")


def preview(tracks: list[Track], limit: int = 12) -> None:
    print(f"\n{len(tracks)} morceaux :")
    for t in tracks[:limit]:
        dur = f"{t.duration // 60}:{t.duration % 60:02d}" if t.duration else "?"
        bpm = t.row.get("BPM", "?")
        cam = t.row.get("Camelot", "?")
        print(f"  {t.index:3d}. {t.label[:58]:<58} {dur:>6}  {bpm:>4} BPM  {cam}")
    if len(tracks) > limit:
        print(f"  ... et {len(tracks) - limit} autres")


def write_report(outdir: Path, results: list[Result]) -> Path:
    report = outdir / "_rapport.csv"
    with report.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["#", "Statut", "Artiste", "Titre", "Fichier", "Source", "Remarques"])
        for r in results:
            w.writerow([
                r.track.index, r.status, r.track.artist, r.track.title,
                r.path.name if r.path else "", r.source_url,
                "; ".join([r.message] + r.notes).strip("; "),
            ])
    return report


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(
        prog="mp3dl",
        description="Telecharge en MP3 les morceaux d'un CSV de playlist et y ecrit les tags ID3.",
    )
    ap.add_argument("--version", action="version", version=f"mp3dl {__version__}")
    ap.add_argument("--csv", type=Path, help="Fichier CSV a traiter")
    ap.add_argument("--select", help="Selection : '1-24', '1-24&26&30-34', 'tout'")
    ap.add_argument("--query", action="append", default=[],
                    help="Morceau isole 'Artiste - Titre' (sans CSV, va dans out/generic). Repetable.")
    ap.add_argument("--out", type=Path, default=root / "out", help="Dossier de sortie racine")
    ap.add_argument("--quality", default="320K", help="Qualite MP3 (defaut 320K = CBR 320 kbps)")
    ap.add_argument("--key-tag", choices=["camelot", "musical"], default="camelot",
                    help="Contenu du tag TKEY (defaut : camelot)")
    ap.add_argument("--no-cover", action="store_true", help="Ne pas integrer de pochette")
    ap.add_argument("--overwrite", action="store_true", help="Retelecharger les fichiers existants")
    ap.add_argument("--dry-run", action="store_true", help="Simuler sans telecharger")
    ap.add_argument("--retry-failed", action="store_true",
                    help="Ne traiter que les morceaux en echec du dernier rapport")
    cfg = ap.parse_args(argv)

    print("=" * 68)
    print(f"  mp3dl {__version__} - telechargement MP3 depuis CSV de playlist")
    print("=" * 68)

    # YouTube change souvent ses defenses ; un yt-dlp ancien est la cause
    # d'echec la plus frequente. Simple avertissement, rien n'est bloque.
    if ytdlp_outdated():
        print(f"\n[!] yt-dlp {ytdlp_version()} date de {ytdlp_age_days()} jours.")
        print("    Si les telechargements echouent, mettez-le a jour :")
        print("    python -m pip install -U yt-dlp")

    # --- mode sans CSV --------------------------------------------------
    if cfg.query:
        outdir = cfg.out / "generic"
        outdir.mkdir(parents=True, exist_ok=True)
        tracks = [
            Track(row={"Song": q, "Artist": ""}, index=i, title=q, artist="", duration=None)
            for i, q in enumerate(cfg.query, 1)
        ]
    else:
        csv_path = cfg.csv or choose_csv_interactive(root)
        if not csv_path:
            return 1
        if not csv_path.exists():
            print(f"Introuvable : {csv_path}")
            return 1

        all_tracks = read_csv_tracks(csv_path)
        if not all_tracks:
            print(f"{csv_path.name} ne contient aucun morceau.")
            return 1

        outdir = cfg.out / safe_filename(csv_path.stem)
        outdir.mkdir(parents=True, exist_ok=True)
        preview(all_tracks)

        if cfg.retry_failed:
            report = outdir / "_rapport.csv"
            if not report.exists():
                print(f"\nAucun rapport precedent dans {outdir}")
                return 1
            with report.open(encoding="utf-8-sig") as fh:
                failed = {int(r["#"]) for r in csv.DictReader(fh) if r.get("Statut") == "error"}
            if not failed:
                print("\nAucun echec a reprendre.")
                return 0
            wanted = sorted(failed)
            print(f"\nReprise de {len(wanted)} morceaux en echec.")
        else:
            spec = cfg.select
            if not spec:
                print("\nSelection : '1-24', '1-24&26&28&30-34', ou 'tout'")
                spec = input("Votre choix : ").strip()
            try:
                wanted = parse_selection(spec, len(all_tracks))
            except ValueError as exc:
                print(f"\nSelection invalide : {exc}")
                return 1

        index = {t.index: t for t in all_tracks}
        tracks = [index[i] for i in wanted if i in index]

    if not tracks:
        print("\nAucun morceau selectionne.")
        return 1

    print(f"\n{len(tracks)} morceaux a traiter -> {outdir}")
    if cfg.dry_run:
        print("(simulation : aucun fichier ne sera ecrit)")
    print("-" * 68)

    results: list[Result] = []
    for n, track in enumerate(tracks, 1):
        print(f"[{n}/{len(tracks)}] {track.label[:56]}", flush=True)
        res = download_track(track, outdir, cfg)
        results.append(res)
        if res.status == "ok":
            for note in res.notes:
                print(f"        ! {note}")
            print(f"        -> {res.path.name if res.path else ''}")
        elif res.status == "skip":
            print(f"        = {res.message}")
        else:
            print(f"        X {res.message}")

    ok = sum(1 for r in results if r.status == "ok")
    skipped = sum(1 for r in results if r.status == "skip")
    failed = [r for r in results if r.status == "error"]

    print("-" * 68)
    print(f"Termine : {ok} telecharges, {skipped} deja presents, {len(failed)} echecs")
    if failed:
        print("\nEchecs :")
        for r in failed:
            print(f"  {r.track.index:3d}. {r.track.label[:44]:<44} {r.message[:40]}")
        print("\n  Relancez avec --retry-failed pour ne reprendre que ceux-la.")

    if not cfg.dry_run:
        report = write_report(outdir, results)
        print(f"\nRapport : {report}")
    print(f"Dossier : {outdir}")
    return 0 if not failed else 3


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrompu.")
        sys.exit(130)
