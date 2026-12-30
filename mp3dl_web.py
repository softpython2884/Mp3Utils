#!/usr/bin/env python3
"""
mp3dl_web - Interface web locale pour mp3dl.

Sert une page unique sur 127.0.0.1 permettant de deposer un CSV et choisir
ses morceaux, ou de chercher un titre sur YouTube, puis de suivre les
telechargements en direct. Bibliotheque standard
uniquement : aucune dependance web a installer.

Le serveur n'ecoute que sur la boucle locale et n'est jamais expose au reseau.

Copyright (C) 2026 softpython2884
Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import platform
import queue
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import mp3dl

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"

#: Taille maximale acceptee pour un CSV depose (8 Mio) : un garde-fou, pas une
#: mesure de securite, le serveur etant limite a la boucle locale.
MAX_UPLOAD = 8 * 1024 * 1024


# --------------------------------------------------------------------------
# Etat des travaux de telechargement
# --------------------------------------------------------------------------

class Job:
    """Un lot de telechargements, execute dans un thread dedie.

    Les evenements de progression sont publies dans une file, que le flux SSE
    consomme. La file est bornee : un navigateur ferme ne fait pas grossir la
    memoire indefiniment.
    """

    def __init__(self, job_id: str, tracks: list[mp3dl.Track], outdir: Path,
                 cfg: argparse.Namespace) -> None:
        self.id = job_id
        self.tracks = tracks
        self.outdir = outdir
        self.cfg = cfg
        self.events: queue.Queue = queue.Queue(maxsize=2000)
        self.done = threading.Event()
        self.cancelled = threading.Event()
        self.results: list[mp3dl.Result] = []

    def emit(self, kind: str, **data) -> None:
        try:
            self.events.put_nowait({"type": kind, **data})
        except queue.Full:
            pass

    def run(self) -> None:
        total = len(self.tracks)
        self.emit("start", total=total, outdir=str(self.outdir))
        for i, track in enumerate(self.tracks, 1):
            if self.cancelled.is_set():
                self.emit("cancelled", done=i - 1, total=total)
                break
            self.emit("track", index=i, total=total, n=track.index,
                      label=track.label, status="running")
            try:
                res = mp3dl.download_track(track, self.outdir, self.cfg)
            except Exception as exc:                            # noqa: BLE001
                res = mp3dl.Result(track, "error", None, str(exc))
            self.results.append(res)
            self.emit("track", index=i, total=total, n=track.index,
                      label=track.label, status=res.status,
                      message=res.message, notes=res.notes,
                      filename=res.path.name if res.path else "")

        ok = sum(1 for r in self.results if r.status == "ok")
        skipped = sum(1 for r in self.results if r.status == "skip")
        failed = [r for r in self.results if r.status == "error"]
        if self.results:
            try:
                mp3dl.write_report(self.outdir, self.results)
            except OSError:
                pass
        self.emit("done", ok=ok, skipped=skipped, failed=len(failed),
                  outdir=str(self.outdir),
                  failures=[{"n": r.track.index, "label": r.track.label,
                             "message": r.message} for r in failed])
        self.done.set()


JOBS: dict[str, Job] = {}
JOB_LOCK = threading.Lock()
_job_counter = 0


def new_job_id() -> str:
    global _job_counter
    with JOB_LOCK:
        _job_counter += 1
        return f"job{_job_counter}"


# --------------------------------------------------------------------------
# Ouverture du dossier de sortie
# --------------------------------------------------------------------------

def open_folder(path: Path) -> tuple[bool, str]:
    """Ouvre un dossier dans le gestionnaire de fichiers du systeme.

    Sous ChromeOS ou une session sans environnement graphique, il n'y a rien a
    ouvrir : on renvoie l'echec pour que l'interface affiche le chemin.
    """
    path = path.resolve()
    if not path.is_dir():
        return False, "dossier introuvable"
    system = platform.system()
    try:
        if system == "Windows":
            subprocess.Popen(["explorer", str(path)])
        elif system == "Darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, str(path)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{exc}"


# --------------------------------------------------------------------------
# Serveur HTTP
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = f"mp3dl/{mp3dl.__version__}"
    protocol_version = "HTTP/1.1"

    # Journal silencieux : la console sert au suivi des telechargements.
    def log_message(self, fmt: str, *args) -> None:
        pass

    # -- utilitaires de reponse ----------------------------------------
    def _send(self, code: int, body: bytes, ctype: str,
              extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            raise ValueError("fichier trop volumineux")
        return self.rfile.read(length) if length else b""

    # -- GET -----------------------------------------------------------
    def do_GET(self) -> None:                                   # noqa: N802
        url = urlparse(self.path)
        route = url.path

        if route in ("/", "/index.html"):
            return self._serve_static("index.html")
        if route.startswith("/static/"):
            return self._serve_static(route[len("/static/"):])
        if route == "/api/status":
            return self._json(200, {
                "version": mp3dl.__version__,
                "ytdlp": mp3dl.ytdlp_version(),
                "ytdlp_age": mp3dl.ytdlp_age_days(),
                "ytdlp_outdated": mp3dl.ytdlp_outdated(),
                "platform": platform.system(),
                "outdir": str(ROOT / "out"),
            })
        if route == "/api/csvs":
            return self._json(200, {"files": [p.name for p in mp3dl.find_csvs(ROOT)]})
        if route == "/api/local":
            return self._local_csv(parse_qs(url.query).get("name", [""])[0])
        if route == "/api/progress":
            return self._sse(parse_qs(url.query).get("job", [""])[0])
        self._json(404, {"error": "route inconnue"})

    def _serve_static(self, name: str) -> None:
        target = (WEB_DIR / name).resolve()
        # Empeche de remonter hors de web/ via ../
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            return self._json(404, {"error": "fichier introuvable"})
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def _local_csv(self, name: str) -> None:
        """Charge un CSV deja present a la racine du projet."""
        if not name:
            return self._json(400, {"error": "nom manquant"})
        target = (ROOT / name).resolve()
        if not str(target).startswith(str(ROOT.resolve())) or target.suffix.lower() != ".csv":
            return self._json(400, {"error": "chemin invalide"})
        if not target.is_file():
            return self._json(404, {"error": "fichier introuvable"})
        try:
            tracks = mp3dl.read_csv_tracks(target)
        except Exception as exc:                                # noqa: BLE001
            return self._json(400, {"error": f"lecture impossible : {exc}"})
        self._json(200, {"name": target.stem, "tracks": [_track_json(t) for t in tracks]})

    def _sse(self, job_id: str) -> None:
        """Flux d'evenements de progression (Server-Sent Events)."""
        job = JOBS.get(job_id)
        if not job:
            return self._json(404, {"error": "travail inconnu"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            while True:
                try:
                    event = job.events.get(timeout=15)
                except queue.Empty:
                    # Commentaire SSE : maintient la connexion ouverte.
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    if job.done.is_set():
                        break
                    continue
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode("utf-8"))
                self.wfile.flush()
                if event["type"] in ("done", "cancelled"):
                    break
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -- POST ----------------------------------------------------------
    def do_POST(self) -> None:                                  # noqa: N802
        route = urlparse(self.path).path
        try:
            raw = self._read_body()
        except ValueError as exc:
            return self._json(413, {"error": str(exc)})

        if route == "/api/parse":
            return self._parse_csv(raw)
        if route == "/api/download":
            return self._start_download(raw)
        if route == "/api/search":
            return self._search(raw)
        if route == "/api/cancel":
            job = JOBS.get(json.loads(raw or b"{}").get("job", ""))
            if job:
                job.cancelled.set()
            return self._json(200, {"ok": bool(job)})
        if route == "/api/open":
            payload = json.loads(raw or b"{}")
            target = Path(payload.get("path") or (ROOT / "out"))
            ok, info = open_folder(target)
            return self._json(200, {"ok": ok, "path": info})
        self._json(404, {"error": "route inconnue"})

    def _parse_csv(self, raw: bytes) -> None:
        """Analyse un CSV depose depuis le navigateur."""
        payload = json.loads(raw or b"{}")
        text = payload.get("content", "")
        name = mp3dl.safe_filename(Path(payload.get("name", "playlist")).stem)
        # read_csv_tracks travaille sur un fichier : on passe par un temporaire
        # dans out/, ce qui evite toute ecriture hors du projet.
        tmp_dir = ROOT / "out"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f".upload-{name}.csv"
        try:
            tmp.write_text(text, encoding="utf-8")
            tracks = mp3dl.read_csv_tracks(tmp)
        except Exception as exc:                                # noqa: BLE001
            return self._json(400, {"error": f"CSV illisible : {exc}"})
        finally:
            tmp.unlink(missing_ok=True)
        if not tracks:
            return self._json(400, {"error": "aucun morceau trouve (colonne 'Song' absente ?)"})
        self._json(200, {"name": name, "tracks": [_track_json(t) for t in tracks]})

    def _search(self, raw: bytes) -> None:
        """Recherche libre sur YouTube : texte ou lien colle."""
        query = (json.loads(raw or b"{}").get("q") or "").strip()
        if not query:
            return self._json(400, {"error": "recherche vide"})
        if len(query) > 300:
            return self._json(400, {"error": "recherche trop longue"})
        try:
            results = mp3dl.search_youtube(query)
        except Exception as exc:                                # noqa: BLE001
            return self._json(502, {"error": f"recherche impossible : {exc}"})
        self._json(200, {"results": results})

    def _start_download(self, raw: bytes) -> None:
        payload = json.loads(raw or b"{}")
        rows = payload.get("tracks") or []
        if not rows:
            return self._json(400, {"error": "aucun morceau selectionne"})

        name = mp3dl.safe_filename(payload.get("name") or "generic")
        outdir = ROOT / "out" / name
        outdir.mkdir(parents=True, exist_ok=True)

        tracks = [
            mp3dl.Track(
                row=r.get("row") or {},
                index=int(r.get("n") or 0),
                title=r.get("title") or "",
                artist=r.get("artist") or "",
                duration=r.get("duration"),
                source=str(r.get("source") or ""),
            )
            for r in rows if r.get("title")
        ]
        if not tracks:
            return self._json(400, {"error": "morceaux invalides"})
        if any(t.source and not mp3dl.YOUTUBE_ID_RE.match(t.source) for t in tracks):
            return self._json(400, {"error": "identifiant de video invalide"})

        cfg = argparse.Namespace(
            quality=payload.get("quality") or "320K",
            key_tag=payload.get("key_tag") or "camelot",
            no_cover=bool(payload.get("no_cover")),
            overwrite=bool(payload.get("overwrite")),
            dry_run=False,
        )
        job = Job(new_job_id(), tracks, outdir, cfg)
        JOBS[job.id] = job
        threading.Thread(target=job.run, daemon=True).start()
        self._json(200, {"job": job.id, "count": len(tracks), "outdir": str(outdir)})


def _track_json(t: mp3dl.Track) -> dict:
    return {
        "n": t.index,
        "title": t.title,
        "artist": t.artist,
        "duration": t.duration,
        "bpm": t.row.get("BPM", ""),
        "camelot": t.row.get("Camelot", ""),
        "energy": t.row.get("Energy", ""),
        "genres": t.row.get("Genres", ""),
        "album": t.row.get("Album", ""),
        "row": t.row,
    }


# --------------------------------------------------------------------------
# Point d'entree
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="mp3dl-web",
        description="Interface web locale pour mp3dl.",
    )
    ap.add_argument("--port", type=int, default=8770, help="Port d'ecoute (defaut 8770)")
    ap.add_argument("--no-browser", action="store_true", help="Ne pas ouvrir le navigateur")
    ap.add_argument("--version", action="version", version=f"mp3dl-web {mp3dl.__version__}")
    cfg = ap.parse_args(argv)

    if not (WEB_DIR / "index.html").is_file():
        print(f"Interface introuvable : {WEB_DIR / 'index.html'}")
        return 1

    # Ecoute limitee a la boucle locale : jamais accessible depuis le reseau.
    for port in range(cfg.port, cfg.port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        print(f"Aucun port libre entre {cfg.port} et {cfg.port + 19}")
        return 1

    url = f"http://127.0.0.1:{port}/"
    print("=" * 66)
    print(f"  mp3dl {mp3dl.__version__} - interface web")
    print("=" * 66)
    print(f"  Adresse : {url}")
    print(f"  Sortie  : {ROOT / 'out'}")
    print(f"  yt-dlp  : {mp3dl.ytdlp_version()}")
    if mp3dl.ytdlp_outdated():
        print(f"  [!] yt-dlp date de {mp3dl.ytdlp_age_days()} jours : s'il echoue,")
        print("      python -m pip install -U yt-dlp")
    print("\n  Ctrl+C pour arreter.\n")

    if not cfg.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nArret.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
