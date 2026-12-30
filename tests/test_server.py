"""Tests du mode serveur : le vrai programme, avec un faux yt-dlp.

    python -m unittest discover tests        (demande ffmpeg et mutagen)
"""

import hashlib
import http.client
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from mutagen.id3 import ID3

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "un-jeton-de-test-assez-long"


def row(title, **more):
    return {"#": "7", "Song": title, "Artist": "Halte Fauve", "Duration": "0:02", "BPM": "120", "Camelot": "8A", **more}


class Server(unittest.TestCase):
    delay = "0"

    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.token = self.dir / "jeton"
        self.token.write_text(TOKEN)
        self.said = self.enterContext(open(self.dir / "erreurs.txt", "w+"))
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "tests" / "fake"), "FAKE_YTDLP_DELAY": self.delay}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "mp3dl_server.py"), "--port", "0", "--out", str(self.dir / "out"), "--token-file", str(self.token)],
            env=env, stdout=subprocess.PIPE, stderr=self.said, text=True)
        self.port = int(self.proc.stdout.readline().split("127.0.0.1:")[1].split("/")[0])

    def stop(self, how=signal.SIGKILL):
        self.proc.send_signal(how)
        self.proc.wait(10)
        self.proc.stdout.close()

    def ask(self, method, path, body=None, token=TOKEN, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if method == "POST":
            headers.setdefault("Content-Type", "application/json")
        c.request(method, path, json.dumps(body or {}) if method == "POST" else None, headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data) if r.getheader("Content-Type", "").startswith("application/json") else data

    def job(self, *titles, name="Concert d'octobre"):
        status, job = self.ask("POST", "/v1/jobs", {"name": name, "tracks": [{"position": i, "columns": row(t)} for i, t in enumerate(titles, 1)]})
        self.assertEqual(status, 201, job)
        return job["id"]

    def wait(self, job_id):
        for _ in range(300):
            job = self.ask("GET", f"/v1/jobs/{job_id}")[1]
            if job["state"] in ("done", "cancelled"):
                return job
            time.sleep(0.05)
        self.fail("travail jamais termine")

    def events(self, job_id, last=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", f"/v1/jobs/{job_id}/events", headers={"Authorization": f"Bearer {TOKEN}", **({"Last-Event-ID": str(last)} if last is not None else {})})
        out, one = [], {}
        for raw in c.getresponse():
            line = raw.decode().rstrip("\n")
            if not line and one:
                out.append((int(one["id"]), one["event"], json.loads(one["data"])))
                one = {}
            elif line and not line.startswith(":"):
                k, v = line.split(": ", 1)
                one[k] = v
        c.close()
        return out


class Fast(Server):
    def test_token(self):
        for token in ("", "faux"):
            self.assertEqual(self.ask("GET", "/v1/info", token=token)[0], 401)
        status, info = self.ask("GET", "/v1/info")
        self.assertEqual((status, info["api"], info["maxTracks"], info["ytdlp"]), (200, 1, 200, "2026.12.12"))
        self.assertEqual(self.ask("POST", "/api/open")[0], 404)

    def test_whole_job(self):
        job_id = self.job("Basse mer", "ABSENT", "PANNE", "LONG")
        job = self.wait(job_id)
        ok, absent, broken, long = job["lines"]
        self.assertEqual([x["state"] for x in job["lines"]], ["done", "error", "error", "done"])
        self.assertEqual((absent["code"], broken["code"], job["done"], job["error"]), ("not_found", "download", 2, 2))
        self.assertAlmostEqual(ok["gap"], 0, delta=0.2)
        self.assertAlmostEqual(long["gap"], 40, delta=0.2)
        self.assertTrue(long["notes"])
        status, data = self.ask("GET", f"/v1/jobs/{job_id}/files/1")
        self.assertEqual((status, hashlib.sha256(data).hexdigest(), len(data)), (200, ok["sha256"], ok["size"]))

        folder = self.dir / "out" / "Concert d'octobre"
        path = folder / "001 - Halte Fauve - Basse mer.mp3"
        tags = ID3(path)
        self.assertEqual((str(tags["TIT2"]), str(tags["TXXX:PLAYLIST_POSITION"]), str(tags["TXXX:CAMELOT"])), ("Basse mer", "1", "8A"))
        self.assertFalse(tags.getall("TRCK") or tags.getall("APIC"))
        self.assertEqual(list((self.dir / "out" / ".waiting").glob("*/*")), [])

        manifest = json.loads((folder / "opensonora.json").read_text())
        self.assertEqual((manifest["format"], manifest["name"]), (1, "Concert d'octobre"))
        self.assertEqual([(r["position"], r["path"]) for r in manifest["tracks"]], [(1, path.name), (4, "004 - Halte Fauve - LONG.mp3")])
        self.assertEqual(manifest["tracks"][0]["columns"]["BPM"], "120")

        self.assertEqual(self.ask("DELETE", f"/v1/jobs/{job_id}/files/1")[0], 200)
        self.assertFalse(path.exists())
        self.assertEqual(self.ask("GET", f"/v1/jobs/{job_id}/files/1")[0], 404)

        self.wait(self.job("Marée haute"))                         # meme playlist : le manifeste est complete
        manifest = json.loads((folder / "opensonora.json").read_text())
        self.assertEqual([r["state"] for r in manifest["tracks"]], ["delivered", "done", "done"])

    def test_other_video_after_refusals(self):
        """La meme video refusee deux fois : la suivante, si sa duree convient."""
        for _ in range(2):
            job = self.wait(self.job("BLOQUE", "BLOQUE SEUL"))
            self.assertEqual([(x["state"], x["code"]) for x in job["lines"]], [("error", "convert")] * 2)
        ok, alone = self.wait(self.job("BLOQUE", "BLOQUE SEUL"))["lines"]
        self.assertEqual((ok["state"], alone["state"]), ("done", "error"))
        self.assertTrue(ok["source"].endswith("b"))

    def test_reader_cut(self):
        """Un lecteur tue net : aucune trace d'erreur, et le serveur continue."""
        c = socket.create_connection(("127.0.0.1", self.port))
        c.sendall(f"GET /v1/info HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {TOKEN}\r\n\r\n".encode())
        c.recv(100)
        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))   # coupe sans dire au revoir
        c.close()
        time.sleep(0.3)
        self.assertEqual(self.ask("GET", "/v1/info")[0], 200)
        self.assertEqual((self.dir / "erreurs.txt").read_text(), "")

    def test_csv(self):
        text = "Song,Artist,Duration\nUn,A,0:02\nDeux,B,0:02\nTrois,C,0:02\n"
        self.assertEqual([t["position"] for t in self.ask("POST", "/v1/parse", {"csv": text})[1]["tracks"]], [1, 2, 3])
        for bad in ("", "Titre\nUn\n", "Song\n\n"):
            self.assertEqual(self.ask("POST", "/v1/parse", {"csv": bad})[1]["code"], "bad_csv")
        self.assertEqual(self.ask("POST", "/v1/jobs", {"name": "x", "csv": text, "select": "9-12"})[1]["code"], "bad_selection")
        status, job = self.ask("POST", "/v1/jobs", {"name": "x", "csv": text, "select": "1&3"})
        self.assertEqual((status, [x["columns"]["Song"] for x in job["lines"]]), (201, ["Un", "Trois"]))

    def test_refusals(self):
        many = [{"position": i, "columns": {"Song": "x"}} for i in range(1, 202)]
        for body, code in (({"name": "x", "tracks": many}, "too_many"), ({"name": "x", "tracks": []}, "bad_selection"), ({"name": ""}, "invalid"),
                           ({"name": "x", "tracks": [{"position": True, "columns": {"Song": "x"}}]}, "invalid"), ({"name": "x", "tracks": [{"position": 1, "columns": {"Song": ["x"]}}]}, "invalid")):
            self.assertEqual(self.ask("POST", "/v1/jobs", body)[1]["code"], code)
        self.assertEqual(self.ask("POST", "/v1/jobs", {}, **{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.ask("GET", "/v1/jobs/inconnu")[0], 404)
        self.assertEqual(self.ask("GET", "/v1/jobs/../../etc/passwd")[0], 404)

    def test_names_stay_in_the_folder(self):
        for name in ("../../ailleurs", "CON", "..", "a/b\\c"):
            job = self.wait(self.job("../../x", name=name))
            self.assertEqual(job["done"], 1, job)
        self.assertEqual({p.parent.parent for p in self.dir.rglob("*.mp3")}, {self.dir / "out"})


class Slow(Server):
    delay = "0.6"

    def test_one_at_a_time_cancel_and_readers(self):
        job_id = self.job("Un", "Deux", "Trois")
        status, busy = self.ask("POST", "/v1/jobs", {"name": "x", "tracks": [{"position": 1, "columns": {"Song": "x"}}]})
        self.assertEqual((status, busy["code"], busy["job"]), (409, "busy", job_id))
        self.assertEqual(self.ask("POST", f"/v1/jobs/{job_id}/cancel")[1]["state"], "cancelling")
        job = self.wait(job_id)
        self.assertEqual((job["state"], [x["state"] for x in job["lines"]]), ("cancelled", ["done", "cancelled", "cancelled"]))

        first, second = self.events(job_id, 0), self.events(job_id, 0)      # deux lecteurs voient tout
        self.assertEqual(first, second)
        self.assertEqual([e[0] for e in first], list(range(1, job["seq"] + 1)))
        self.assertEqual(self.events(job_id, first[1][0]), first[2:])
        self.assertEqual([e[1] for e in self.events(job_id)], ["job"])       # sans numero : l'etat complet

    def test_killed_in_the_middle(self):
        job_id = self.job("Un", "Deux", "Trois")
        while self.ask("GET", f"/v1/jobs/{job_id}")[1]["done"] < 1:
            time.sleep(0.05)
        seq = self.ask("GET", f"/v1/jobs/{job_id}")[1]["seq"]
        time.sleep(0.2)
        self.stop()
        self.start()
        events = self.events(job_id, seq)
        self.assertGreater(events[0][0], seq)
        job = self.wait(job_id)
        self.assertEqual((job["state"], job["done"], events[-1][2]["state"]), ("done", 3, "done"))
        self.assertEqual(len(list(self.dir.rglob("*.mp3"))), 3)


class Start(unittest.TestCase):
    def run_server(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "mp3dl_server.py"), *args], capture_output=True, text=True, timeout=20,
                              env={**os.environ, "PYTHONPATH": str(ROOT / "tests" / "fake")})

    def test_no_token_outside_loopback(self):
        got = self.run_server("--host", "0.0.0.0")
        self.assertEqual(got.returncode, 2)
        self.assertIn("--token-file", got.stderr)

    def test_weak_token(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt") as fh:
            fh.write("court")
            fh.flush()
            self.assertNotEqual(self.run_server("--host", "0.0.0.0", "--token-file", fh.name).returncode, 0)


class Browser(Server):
    """Sans jeton, sur la boucle locale : une page web ne peut rien demander."""

    def start(self):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "tests" / "fake")}
        self.proc = subprocess.Popen([sys.executable, str(ROOT / "mp3dl_server.py"), "--port", "0", "--out", str(self.dir / "out")],
                                     env=env, stdout=subprocess.PIPE, text=True)
        self.port = int(self.proc.stdout.readline().split("127.0.0.1:")[1].split("/")[0])

    def test_origin_and_host(self):
        self.assertEqual(self.ask("GET", "/v1/info", token="")[0], 200)
        self.assertEqual(self.ask("GET", "/v1/info", token="", Origin="https://example.com")[0], 403)
        self.assertEqual(self.ask("GET", "/v1/info", token="", Host="example.com")[0], 403)


del Server
if __name__ == "__main__":
    unittest.main()
