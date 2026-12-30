#!/usr/bin/env python3
"""
mp3dl_server - Mode serveur de mp3dl, pour etre appele par un autre programme.

Reutilise mp3dl.py sans le modifier : l'interface locale, le menu et la ligne
de commande gardent exactement leur comportement. Contrairement a l'interface
locale, ce serveur :

    - exige un jeton des qu'il ecoute ailleurs que sur la boucle locale ;
    - garde ses travaux sur disque et les reprend apres un redemarrage ;
    - diffuse l'avancement a autant de lecteurs que voulu ;
    - n'ecrit ni pochette (la miniature n'en est pas une), ni numero de piste
      (la position dans la playlist va dans TXXX:PLAYLIST_POSITION).

    python mp3dl_server.py --host 0.0.0.0 --token-file jeton.txt --out out

Copyright (C) 2026 softpython2884
Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import mp3dl
from mutagen import MutagenError
from mutagen.id3 import ID3, TXXX
from mutagen.mp3 import MP3

API = 1
FORMAT = 1                      # version de opensonora.json
MANIFEST = "opensonora.json"
MAX_TRACKS = 200                # par travail
MAX_BODY = 8 * 1024 * 1024
MAX_COLUMNS = 40
MAX_TEXT = 2000
REFUSALS = 2                    # echecs d'une video avant d'en essayer une autre
KEEP_REFUSED = 1000             # videos refusees gardees en memoire
KEEP_JOBS = 50                  # travaux termines gardes en memoire
KEEP_EVENTS = 1000              # evenements rejouables par travail
HEARTBEAT = 15                  # secondes entre deux signes de vie
MIN_TOKEN = 16

ACTIVE = ("running", "cancelling")
#: Debut des messages de mp3dl.download_track -> code stable pour l'appelant.
CODES = (
    ("recherche impossible", "search"),
    ("aucun resultat", "not_found"),
    ("telechargement", "download"),
    ("MP3 introuvable", "convert"),
)
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)")


class Refused(Exception):
    """Requete refusee : code HTTP, code stable, phrase lisible."""

    def __init__(self, status: int, code: str, message: str, **details) -> None:
        super().__init__(message)
        self.status, self.code, self.details = status, code, details


# --------------------------------------------------------------------------
# Lecture des demandes
# --------------------------------------------------------------------------

def _columns(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict) or len(raw) > MAX_COLUMNS:
        raise Refused(400, "invalid", "colonnes invalides")
    out = {}
    for key, value in raw.items():
        if not isinstance(value, (str, int, float)) or len(str(value)) > MAX_TEXT or len(key) > 100:
            raise Refused(400, "invalid", "colonne invalide")
        out[key.strip()] = str(value).strip()
    return out


def parse_csv(text: object) -> list[dict]:
    """Lit un CSV avec la fonction de mp3dl, donc avec les memes regles."""
    if not isinstance(text, str):
        raise Refused(400, "invalid", "champ csv attendu")
    fd, name = tempfile.mkstemp(suffix=".csv")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
        tracks = mp3dl.read_csv_tracks(Path(name))
    except (SystemExit, mp3dl.csv.Error):         # mp3dl quitte si l'en-tete manque
        raise Refused(400, "bad_csv", "CSV illisible") from None
    finally:
        os.unlink(name)
    if not tracks:
        raise Refused(400, "bad_csv", "aucun morceau : la colonne Song est vide ou absente")
    return [{"position": t.index, "columns": t.row} for t in tracks]


def read_lines(body: dict) -> list[dict]:
    """Lignes demandees : une liste 'tracks', ou un 'csv' et sa 'select'."""
    if "csv" in body:
        lines = parse_csv(body["csv"])
        try:
            wanted = set(mp3dl.parse_selection(str(body.get("select") or ""), lines[-1]["position"]))
        except ValueError as exc:
            raise Refused(400, "bad_selection", str(exc)) from None
        lines = [line for line in lines if line["position"] in wanted]
    else:
        raw = body.get("tracks")
        if not isinstance(raw, list):
            raise Refused(400, "invalid", "champ tracks ou csv attendu")
        if len(raw) > MAX_TRACKS:
            raise Refused(413, "too_many", f"{MAX_TRACKS} morceaux au maximum", max=MAX_TRACKS)
        lines, seen = [], set()
        for item in raw:
            position = item.get("position") if isinstance(item, dict) else None
            if type(position) is not int or not 1 <= position <= 100_000 or position in seen:
                raise Refused(400, "invalid", "position invalide")
            seen.add(position)
            columns = _columns(item.get("columns"))
            if not columns.get("Song"):
                raise Refused(400, "invalid", "colonne Song vide")
            lines.append({"position": position, "columns": columns})
    if not lines:
        raise Refused(400, "bad_selection", "aucun morceau selectionne")
    if len(lines) > MAX_TRACKS:
        raise Refused(413, "too_many", f"{MAX_TRACKS} morceaux au maximum", max=MAX_TRACKS)
    return lines


def folder_name(name: str) -> str:
    clean = mp3dl.safe_filename(name)
    return f"_{clean}" if _RESERVED.match(clean) else clean


# --------------------------------------------------------------------------
# Travaux
# --------------------------------------------------------------------------

def save_json(path: Path, data: dict) -> None:
    """Ecrit a cote puis remplace : jamais de fichier a moitie ecrit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


class Jobs:
    """Les travaux, un seul a la fois, et leur etat sur disque."""

    def __init__(self, out: Path) -> None:
        self.out = out.resolve()
        self.state = self.out / ".jobs"
        self.waiting = self.out / ".waiting"
        self.changed = threading.Condition()
        self.jobs: dict[str, dict] = {}
        self.events: dict[str, list[tuple[int, str, dict]]] = {}
        self.refused: dict[str, int] = {}                    # adresse -> echecs
        self.stopping = False
        self.thread: threading.Thread | None = None
        self.state.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.waiting, ignore_errors=True)      # restes d'un arret brutal
        for path in sorted(self.state.glob("*.json")):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                self.jobs[job["id"]] = job
            except (OSError, ValueError, KeyError):
                print(f"[!] etat illisible, ignore : {path.name}", file=sys.stderr)
        for job in self.jobs.values():
            for line in job["lines"]:
                if line["state"] == "running":
                    line["state"] = "waiting" if job["state"] == "running" else "cancelled"

    def resume(self) -> None:
        """Reprend le travail coupe par un arret du serveur."""
        with self.changed:
            for job in self.jobs.values():
                if job["state"] in ACTIVE:
                    self._launch(job)
                    return

    # -- lecture -------------------------------------------------------
    def get(self, job_id: str) -> dict:
        job = self.jobs.get(job_id)
        if not job:
            raise Refused(404, "not_found", "travail inconnu")
        return job

    @staticmethod
    def public(job: dict, lines: bool = True) -> dict:
        out = {k: v for k, v in job.items() if k != "lines"}
        out["total"] = len(job["lines"])
        for state in ("done", "error"):
            out[state] = sum(1 for line in job["lines"] if line["state"] == state)
        if lines:
            out["lines"] = [dict(line) for line in job["lines"]]
        return out

    # -- ecriture, toujours sous self.changed --------------------------
    def _note(self, job: dict, kind: str, data: dict) -> None:
        job["seq"] += 1
        job["updated"] = time.time()
        log = self.events.setdefault(job["id"], [])
        log.append((job["seq"], kind, data))
        del log[:-KEEP_EVENTS]
        save_json(self.state / f"{job['id']}.json", job)
        self.changed.notify_all()

    def _launch(self, job: dict) -> None:
        self.thread = threading.Thread(target=self._run, args=(job,), daemon=True)
        self.thread.start()

    def create(self, name: str, lines: list[dict]) -> dict:
        with self.changed:
            busy = next((j for j in self.jobs.values() if j["state"] in ACTIVE), None)
            if busy:
                raise Refused(409, "busy", "un travail est deja en cours", job=busy["id"])
            now = time.time()
            job = {
                "id": secrets.token_urlsafe(16), "name": name, "folder": folder_name(name),
                "state": "running", "created": now, "updated": now, "seq": 0,
                "lines": [{"position": line["position"], "columns": line["columns"], "state": "waiting",
                           "code": "", "message": "", "notes": [], "file": "", "size": 0, "sha256": "",
                           "duration": None, "gap": None, "source": ""} for line in lines],
            }
            self.jobs[job["id"]] = job
            self._note(job, "job", self.public(job))
            self._launch(job)
            old = [j for j in self.jobs.values() if j["state"] not in ACTIVE]
            for gone in sorted(old, key=lambda j: j["updated"])[:-KEEP_JOBS]:
                del self.jobs[gone["id"]]
                self.events.pop(gone["id"], None)
                (self.state / f"{gone['id']}.json").unlink(missing_ok=True)
            return self.public(job)

    def cancel(self, job_id: str) -> dict:
        """Arrete apres le morceau en cours : yt-dlp ne s'interrompt pas."""
        with self.changed:
            job = self.get(job_id)
            if job["state"] == "running":
                job["state"] = "cancelling"
                for line in job["lines"]:
                    if line["state"] == "waiting":
                        line["state"] = "cancelled"
                self._note(job, "job", self.public(job))
            return self.public(job)

    # -- execution -----------------------------------------------------
    def _run(self, job: dict) -> None:
        for line in job["lines"]:
            with self.changed:
                if self.stopping:
                    return
                if line["state"] != "waiting":
                    continue
                line["state"] = "running"
                self._note(job, "line", dict(line))
            try:
                result = self._fetch(job, line)
            except BaseException as exc:                        # noqa: BLE001
                # SystemExit compris : une erreur ne doit pas figer le travail.
                result = {"state": "error", "code": "internal", "message": str(exc)[:500]}
            with self.changed:
                if self.stopping:
                    return
                line.update(result)
                self._note(job, "line", dict(line))
        with self.changed:
            job["state"] = "cancelled" if job["state"] == "cancelling" else "done"
            self._note(job, "job", self.public(job))

    def _fetch(self, job: dict, line: dict) -> dict:
        columns = line["columns"]
        # Sans '#', mp3dl n'ecrit pas TRCK : ce n'est pas un numero de piste.
        track = mp3dl.Track(
            row={k: v for k, v in columns.items() if k != "#"}, index=line["position"],
            title=columns["Song"], artist=columns.get("Artist", ""),
            duration=mp3dl._mmss_to_seconds(columns.get("Duration", "")),
        )
        waiting = self.waiting / job["id"] / str(line["position"])
        shutil.rmtree(waiting, ignore_errors=True)
        waiting.mkdir(parents=True)
        cfg = argparse.Namespace(quality="320K", key_tag="camelot", no_cover=True, overwrite=False, dry_run=False)
        try:
            avoid = frozenset(url for url, times in self.refused.items() if times >= REFUSALS)
            got = mp3dl.download_track(track, waiting, cfg, avoid)
            if got.status == "error" or not got.path:
                if got.source_url:
                    self.refused[got.source_url] = self.refused.pop(got.source_url, 0) + 1
                    for url in list(self.refused)[:-KEEP_REFUSED]:
                        del self.refused[url]
                code = next((c for start, c in CODES if got.message.startswith(start)), "internal")
                return {"state": "error", "code": code, "message": got.message[:500], "source": got.source_url}
            tags = ID3(got.path)
            tags.setall("TXXX:PLAYLIST_POSITION", [TXXX(encoding=3, desc="PLAYLIST_POSITION", text=str(line["position"]))])
            tags.save(got.path, v2_version=4)
            seconds = MP3(got.path).info.length
            result = {
                "state": "done", "code": "", "message": "", "notes": got.notes, "source": got.source_url,
                "size": got.path.stat().st_size, "sha256": sha256(got.path), "duration": round(seconds, 1),
                "gap": round(seconds - track.duration, 1) if track.duration else None,
            }
            result["file"] = self._place(job, line, got.path, result)
            return result
        except MutagenError as exc:
            return {"state": "error", "code": "convert", "message": str(exc)[:500]}
        finally:
            shutil.rmtree(waiting, ignore_errors=True)

    def _place(self, job: dict, line: dict, path: Path, result: dict) -> str:
        """Deplace le fichier fini d'un coup, puis met a jour opensonora.json."""
        folder = self.out / job["folder"]
        folder.mkdir(parents=True, exist_ok=True)
        with self.changed:
            manifest = self._manifest(folder, job["name"])
            same = self._row(manifest, line["columns"])
            taken = {r["path"] for r in manifest["tracks"] if r is not same}
            target, n = folder / path.name, 2
            while target.name in taken:
                target = folder / f"{path.stem} ({n}){path.suffix}"
                n += 1
            os.replace(path, target)
            row = {"position": line["position"], "state": "done", "path": target.name, "sha256": result["sha256"],
                   "gap": result["gap"], "columns": line["columns"]}
            if same is None:
                manifest["tracks"].append(row)
            else:
                same.update(row)
            manifest["tracks"].sort(key=lambda r: r["position"])
            save_json(folder / MANIFEST, manifest)
        return f"{job['folder']}/{target.name}"

    @staticmethod
    def _manifest(folder: Path, name: str) -> dict:
        try:
            data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
            if data.get("format") == FORMAT and isinstance(data.get("tracks"), list):
                return data
        except (OSError, ValueError, AttributeError):
            pass
        return {"format": FORMAT, "name": name, "tracks": []}

    @staticmethod
    def _row(manifest: dict, columns: dict[str, str]) -> dict | None:
        def key(c: dict[str, str]) -> tuple[str, str, str]:
            return c.get("Song", "").casefold(), c.get("Artist", "").casefold(), c.get("Duration", "")
        return next((r for r in manifest["tracks"] if key(r["columns"]) == key(columns)), None)

    # -- remise des fichiers -------------------------------------------
    def file(self, job_id: str, position: str) -> tuple[dict, Path]:
        job = self.get(job_id)
        line = next((x for x in job["lines"] if str(x["position"]) == position), None)
        if not line or not line["file"]:
            raise Refused(404, "not_found", "fichier inconnu")
        path = (self.out / line["file"]).resolve()
        if not path.is_relative_to(self.out) or not path.is_file():
            raise Refused(410, "gone", "fichier deplace ou efface")
        return line, path

    def discard(self, job_id: str, position: str) -> None:
        """Efface un fichier que l'appelant a recu et range chez lui."""
        with self.changed:
            line, path = self.file(job_id, position)
            path.unlink()
            manifest = self._manifest(path.parent, "")
            for row in manifest["tracks"]:
                if row["path"] == path.name:
                    row.update(path="", state="delivered")
            save_json(path.parent / MANIFEST, manifest)
            line["file"] = ""
            job = self.get(job_id)
            self._note(job, "line", dict(line))


# --------------------------------------------------------------------------
# Serveur HTTP
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = f"mp3dl-server/{mp3dl.__version__}"
    protocol_version = "HTTP/1.1"
    timeout = 60
    jobs: Jobs
    token = ""

    def log_message(self, fmt: str, *args) -> None:
        pass

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _check(self) -> None:
        if self.token:
            kind, _, given = self.headers.get("Authorization", "").partition(" ")
            if kind.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), self.token.encode()):
                raise Refused(401, "bad_token", "jeton absent ou invalide")
            return
        # Sans jeton, une page web ouverte sur cette machine ne doit rien pouvoir.
        host = urlparse(f"//{self.headers.get('Host', '')}").hostname or ""
        if self.headers.get("Origin") or not is_loopback(host):
            raise Refused(403, "forbidden", "requete refusee")

    def _body(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise Refused(415, "invalid", "application/json attendu")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "invalid", "longueur invalide") from None
        if not 0 <= length <= MAX_BODY:
            self.close_connection = True
            raise Refused(413, "too_large", "demande trop volumineuse")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise Refused(400, "invalid", "JSON illisible") from None
        if not isinstance(body, dict):
            raise Refused(400, "invalid", "objet JSON attendu")
        return body

    def _route(self, method: str) -> None:
        try:
            self._check()
            parts = urlparse(self.path).path.strip("/").split("/")
            jobs = self.jobs
            match (method, parts):
                case ("GET", ["v1", "info"]):
                    self._json(200, info(jobs))
                case ("POST", ["v1", "parse"]):
                    self._json(200, {"tracks": parse_csv(self._body().get("csv"))})
                case ("GET", ["v1", "jobs"]):
                    with jobs.changed:
                        found = sorted(jobs.jobs.values(), key=lambda j: j["created"], reverse=True)
                        out = [jobs.public(j, lines=False) for j in found]
                    self._json(200, {"jobs": out})
                case ("POST", ["v1", "jobs"]):
                    body = self._body()
                    name = body.get("name")
                    if not isinstance(name, str) or not name.strip() or len(name) > 200:
                        raise Refused(400, "invalid", "nom de playlist attendu")
                    self._json(201, jobs.create(name.strip(), read_lines(body)))
                case ("GET", ["v1", "jobs", job_id]):
                    with jobs.changed:
                        out = jobs.public(jobs.get(job_id))
                    self._json(200, out)
                case ("GET", ["v1", "jobs", job_id, "events"]):
                    self._stream(job_id)
                case ("POST", ["v1", "jobs", job_id, "cancel"]):
                    self._body()
                    self._json(200, jobs.cancel(job_id))
                case ("GET", ["v1", "jobs", job_id, "files", position]):
                    self._file(job_id, position)
                case ("DELETE", ["v1", "jobs", job_id, "files", position]):
                    jobs.discard(job_id, position)
                    self._json(200, {})
                case _:
                    raise Refused(404, "not_found", "route inconnue")
        except Refused as exc:
            # Le corps n'a peut-etre pas ete lu : la connexion ne resservira pas.
            self.close_connection = True
            self._json(exc.status, {"code": exc.code, "message": str(exc), **exc.details})
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def do_GET(self) -> None:                                   # noqa: N802
        self._route("GET")

    def do_POST(self) -> None:                                  # noqa: N802
        self._route("POST")

    def do_DELETE(self) -> None:                                # noqa: N802
        self._route("DELETE")

    def _file(self, job_id: str, position: str) -> None:
        line, path = self.jobs.file(job_id, position)
        with path.open("rb") as fh:
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(os.fstat(fh.fileno()).st_size))
            self.send_header("X-Content-SHA256", line["sha256"])
            self.end_headers()
            shutil.copyfileobj(fh, self.wfile, 1 << 18)

    def _stream(self, job_id: str) -> None:
        """Evenements SSE. Chaque lecteur avance a son rythme et peut reprendre."""
        jobs = self.jobs
        last = self.headers.get("Last-Event-ID", "")
        seen = int(last) if last.isdigit() else -1
        with jobs.changed:
            jobs.get(job_id)
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        while True:
            with jobs.changed:
                job = jobs.jobs.get(job_id)
                if not job:
                    return
                log = jobs.events.get(job_id, [])
                if seen != job["seq"] and (seen < 0 or seen > job["seq"] or not log or log[0][0] > seen + 1):
                    todo = [(job["seq"], "job", jobs.public(job))]     # trop ancien : tout l'etat
                else:
                    todo = [e for e in log if e[0] > seen]
                over = job["state"] not in ACTIVE
                if not todo and not over:
                    jobs.changed.wait(HEARTBEAT)
            for seq, kind, data in todo:
                self.wfile.write(f"id: {seq}\nevent: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
                seen = seq
            if not todo:
                if over:
                    return
                self.wfile.write(b": ok\n\n")
            self.wfile.flush()


class Httpd(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:
        """Un lecteur qui se ferme d'un coup n'est pas une erreur."""
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def info(jobs: Jobs) -> dict:
    return {
        "api": API, "version": mp3dl.__version__, "maxTracks": MAX_TRACKS,
        "ytdlp": mp3dl.ytdlp_version(), "ytdlpAge": mp3dl.ytdlp_age_days(), "ytdlpOutdated": mp3dl.ytdlp_outdated(),
        "ytdlpMaxAge": mp3dl.YTDLP_MAX_AGE_DAYS,
        "ffmpeg": bool(shutil.which("ffmpeg")), "deno": bool(shutil.which("deno")),
        "diskFree": shutil.disk_usage(jobs.out).free,
    }


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def read_token(path: Path) -> str:
    """Lit le jeton, ou en cree un la premiere fois."""
    try:
        token = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        token = secrets.token_urlsafe(32)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token + "\n")
        print(f"  Jeton cree dans {path}")
    except (OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"Jeton illisible : {exc}") from None
    if len(token) < MIN_TOKEN:
        raise SystemExit(f"Jeton trop court dans {path} : {MIN_TOKEN} caracteres au minimum")
    return token


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(prog="mp3dl_server", description="Mode serveur de mp3dl.")
    ap.add_argument("--host", default="127.0.0.1", help="Adresse d'ecoute (defaut 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8771, help="Port (defaut 8771)")
    ap.add_argument("--out", type=Path, default=root / "out", help="Dossier de sortie")
    ap.add_argument("--token-file", type=Path, help="Fichier du jeton, cree s'il n'existe pas")
    cfg = ap.parse_args(argv)

    if not is_loopback(cfg.host) and not cfg.token_file:
        ap.error("--token-file est obligatoire hors de 127.0.0.1")
    Handler.token = read_token(cfg.token_file) if cfg.token_file else ""
    try:
        Handler.jobs = Jobs(cfg.out)
        httpd = Httpd((cfg.host, cfg.port), Handler)
    except OSError as exc:
        print(f"Impossible de demarrer : {exc}", file=sys.stderr)
        return 1
    httpd.daemon_threads = True
    print(f"mp3dl {mp3dl.__version__} - mode serveur sur http://{cfg.host}:{httpd.server_port}/ (yt-dlp {mp3dl.ytdlp_version()})", flush=True)
    Handler.jobs.resume()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with Handler.jobs.changed:
            Handler.jobs.stopping = True
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
