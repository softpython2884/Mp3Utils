# mp3dl en mode serveur. Aucun port n'est publie ici : le programme appelant
# doit etre sur le meme reseau Docker.
#   docker build -t mp3dl-server .
FROM denoland/deno:bin-2.6.3 AS deno
FROM mwader/static-ffmpeg:8.0.1 AS ffmpeg

FROM python:3.13.11-slim
COPY --from=deno /deno /usr/local/bin/deno
COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/
RUN useradd -m -u 1000 mp3dl && install -d -o 1000 -g 1000 -m 1777 /out /token
WORKDIR /app
COPY requirements.txt mp3dl.py mp3dl_server.py LICENSE ./
RUN pip install --no-cache-dir -r requirements.txt
# Avec un autre utilisateur, donner un HOME inscriptible (HOME=/tmp).
USER 1000:1000
ENV PYTHONUNBUFFERED=1
VOLUME ["/out", "/token"]
# Comme start.sh : yt-dlp est mis a jour a chaque demarrage.
CMD ["sh", "-c", "pip install --user -U -q --disable-pip-version-check yt-dlp || true; exec python mp3dl_server.py --host 0.0.0.0 --out /out --token-file /token/token"]
