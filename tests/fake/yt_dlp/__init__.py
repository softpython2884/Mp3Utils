"""Faux yt-dlp des tests : aucun reseau, un son genere pour chaque recherche.

Un titre contenant ABSENT n'est pas trouve, PANNE echoue au telechargement,
LONG revient avec 40 s de trop. BLOQUE a une premiere video refusee pour
toujours, sans exception comme le vrai yt-dlp, et une seconde qui marche.
"""

import argparse
import os
import subprocess
import time
import zlib
from types import SimpleNamespace

version = SimpleNamespace(__version__=os.environ.get("FAKE_YTDLP_VERSION", "2026.12.12"))
found: dict[str, tuple[str, float]] = {}
refused: dict[str, bool] = {}


def parse_options(args):
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", dest="out", default="")
    known, _ = ap.parse_known_args(args)
    return SimpleNamespace(ydl_opts={"outtmpl": known.out})


class YoutubeDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def extract_info(self, query, download):
        assert not download
        query = query.split(":", 1)[1]
        if "ABSENT" in query:
            return {"entries": []}
        seconds = 2 + (40 if "LONG" in query else 0)
        url = f"https://example.invalid/{zlib.crc32(query.encode())}"
        found[url] = (query, seconds)
        if "BLOQUE" in query:
            refused[url] = True
            found[url + "b"] = (query, seconds + 1)
            return {"entries": [{"id": "x", "title": query, "duration": seconds, "webpage_url": url},
                                {"id": "y", "title": query, "duration": seconds + 1 + (60 if "SEUL" in query else 0), "webpage_url": url + "b"}]}
        return {"entries": [{"id": "x", "title": query, "duration": seconds, "webpage_url": url}]}

    def download(self, urls):
        query, seconds = found[urls[0]]
        time.sleep(float(os.environ.get("FAKE_YTDLP_DELAY", "0")))
        if "PANNE" in query:
            raise RuntimeError("HTTP Error 403")
        if urls[0] in refused:
            return 1
        out = self.opts["outtmpl"].replace("%(ext)s", "mp3")
        tone = 200 + zlib.crc32(query.encode()) % 2000
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine={tone}:duration={seconds}",
                        "-b:a", "128k", out], check=True)
