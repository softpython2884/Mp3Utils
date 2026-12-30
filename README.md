# mp3dl

![version](https://img.shields.io/badge/version-1.3.0-blue)
![licence](https://img.shields.io/badge/licence-GPL--3.0-green)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![plateforme](https://img.shields.io/badge/plateforme-Windows%20%7C%20Linux%20%7C%20macOS%20%7C%20ChromeOS-lightgrey)

Télécharge en MP3 les morceaux d'un export CSV de playlist Spotify/DJ et écrit
les colonnes du CSV comme métadonnées ID3 (BPM, Camelot, Energy…), lisibles par
Rekordbox, Serato, Traktor et le matériel DJ.

Interface web locale : déposez votre CSV, filtrez, sélectionnez, téléchargez.
Ou cherchez simplement un titre par son nom.

```bash
./start.sh          # Linux, macOS, ChromeOS
start.bat           # Windows
```

L'interface s'ouvre sur `http://127.0.0.1:8770`. Rien n'est exposé au réseau :
le serveur n'écoute que sur la boucle locale.

---

## Obtenir un CSV depuis Spotify

Aucune clé d'API n'est nécessaire. Passez par
**[Chosic Spotify Playlist Exporter](https://www.chosic.com/spotify-playlist-exporter/)** :

1. Collez l'URL de votre playlist Spotify
2. Exportez en CSV
3. Déposez le fichier à la racine de ce dossier

Le fichier [exemple.csv](exemple.csv) montre le format attendu. Seules les
colonnes `Song`, `Artist` et `Duration` sont indispensables ; toutes les autres
enrichissent les tags ID3 quand elles sont présentes.

---

## L'interface

**1 · Déposez** — glissez le CSV sur la zone prévue, ou choisissez un fichier
déjà présent dans le dossier.

**2 · Sélectionnez** — trois façons de composer votre lot, combinables :

| Moyen | Exemple |
|---|---|
| Clic sur les lignes | sélection à la souris |
| Champ de plages | `74-77&72&71&70&68&66&64&61&15&14` |
| Recherche | voir ci-dessous |

La recherche accepte plusieurs critères à la fois (tous doivent correspondre) :

| Saisie | Effet |
|---|---|
| `phonk` | titre, artiste, album ou genre |
| `128` | BPM à ±1 près |
| `120-130` | plage de BPM |
| `8A` | tonalité Camelot |
| `meduza 124` | artiste **et** BPM |

Les boutons *Tout*, *Aucun*, *Résultats affichés* et *Inverser* agissent sur ce
qui est filtré : cherchez `120-130`, cliquez *Résultats affichés*, et vous avez
sélectionné tous les morceaux de cette plage de tempo. La sélection est
conservée quand vous changez de recherche.

**3 · Téléchargez** — progression morceau par morceau, puis un récapitulatif
avec *Ouvrir le dossier*, *Télécharger d'autres titres* et, en cas d'échec,
*Réessayer les échecs*.

Un écart de durée entre le CSV et la vidéo retenue est signalé par ⚠ sur la
ligne concernée.

### Chercher un titre, sans CSV

Sous la zone de dépôt, le champ **Chercher un titre** accepte un artiste et un
titre (`Daft Punk Around the World`) ou un lien YouTube collé tel quel.

Chaque résultat affiche sa miniature, sa durée, sa chaîne (✓ si elle est
officielle), son nombre de vues, et les tags qu'il recevra :
`→ Daft Punk — Around The World`. Les mentions sans intérêt pour un tag
(*Official Video*, *Lyrics*, *Clip officiel*…) sont retirées, les versions
(*Radio Edit*, *Extended Mix*, *feat.*) conservées.

Un clic sur **Télécharger** et le MP3 arrive dans `out/generic/`, nommé
`Artiste - Titre.mp3`, en 320 kbps avec tags et pochette. C'est vous qui
choisissez la vidéo : utile quand plusieurs versions coexistent (clip, version
album, radio edit). *Télécharger d'autres titres* ramène à la recherche.

---

## Pourquoi cette configuration

En plus de yt-dlp, deux briques sont nécessaires :

1. **Deno**, un runtime JavaScript. yt-dlp s'en sert pour résoudre les
   challenges YouTube (signature, paramètre `n`) — voir
   l'[annonce officielle](https://github.com/yt-dlp/yt-dlp/issues/15012).
2. **`--remote-components ejs:github`**, qui télécharge le script solveur
   exécuté par Deno. Deno seul ne suffit pas ; sans ce script :

   ```
   WARNING: Signature solving failed
   WARNING: n challenge solving failed
   ```

### Ne pas imposer de client YouTube

yt-dlp interroge YouTube à travers des *player clients* (`web`, `tv`, `mweb`…).
Forcer celui qui marche aujourd'hui est tentant, mais YouTube les bloque les uns
après les autres : un client imposé casse du jour au lendemain, alors que yt-dlp
ajuste son propre choix à chaque version. mp3dl laisse donc yt-dlp choisir et se
contente de le garder à jour.

### Mesures (décembre 2026)

| Configuration | Réussite |
|---|---|
| yt-dlp de juillet 2026, même avec Deno + EJS | 0 / 5 — solveur incompatible avec le player YouTube actuel |
| yt-dlp 2026.12.12, client imposé `tv_simply` + PO token | 0 / 5 — `HTTP Error 403` |
| yt-dlp 2026.12.12, client choisi par yt-dlp, sans EJS | les fichiers passent, avec `Signature solving failed` |
| yt-dlp 2026.12.12, client choisi par yt-dlp + Deno + EJS | **11 / 11** |

Les deux premières lignes donnent les deux règles : **yt-dlp à jour**, et
**aucun client imposé**. Aucun serveur PO token n'est nécessaire.

### Mise à jour automatique

`start.bat`, `start.sh` et `menu.bat` mettent yt-dlp à jour à chaque lancement
(quelques secondes ; sans connexion, ils continuent avec la version installée).
L'interface affiche la version de yt-dlp et prévient si elle date de plus de
45 jours.

### Si ça casse à nouveau

1. Relancer le programme, ce qui met yt-dlp à jour
2. Tester à la main pour lire l'erreur réelle :
   ```bash
   yt-dlp --remote-components ejs:github -F "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
   ```
3. Si la version stable n'a pas encore de correctif, essayer la version de
   développement : `python -m pip install -U --pre "yt-dlp[default]"`
4. Consulter les [issues yt-dlp](https://github.com/yt-dlp/yt-dlp/issues)

---

## Mode serveur

Pour qu'un autre programme (par exemple
[OpenSonora](https://github.com/softpython2884/OpenSonora)) demande des
morceaux à mp3dl. L'interface locale n'est pas concernée.

```bash
python mp3dl_server.py                                          # cette machine seulement, port 8771
python mp3dl_server.py --host 0.0.0.0 --token-file jeton.txt    # réseau : jeton obligatoire
```

Le fichier du jeton est créé s'il n'existe pas. Chaque requête le présente dans
`Authorization: Bearer …`. La connexion n'est pas chiffrée : garde ce serveur
sur ta machine ou ton réseau privé, n'ouvre pas son port sur internet.

| Route | Rôle |
|---|---|
| `GET /v1/info` | versions, âge de yt-dlp, ffmpeg, Deno, place libre |
| `POST /v1/parse` | `{csv}` → lignes lues |
| `POST /v1/jobs` | `{name, csv, select}` ou `{name, tracks: [{position, columns}]}` ; 200 morceaux au maximum, un travail à la fois (`409 busy` sinon) |
| `GET /v1/jobs`, `GET /v1/jobs/{id}` | liste, état complet |
| `GET /v1/jobs/{id}/events` | avancement (SSE), plusieurs lecteurs, reprise avec `Last-Event-ID` |
| `POST /v1/jobs/{id}/cancel` | arrête après le morceau en cours |
| `GET /v1/jobs/{id}/files/{position}` | le MP3, avec son `X-Content-SHA256` |
| `DELETE /v1/jobs/{id}/files/{position}` | efface le MP3 une fois reçu |

Différences avec les fichiers de l'interface locale : pas de miniature en guise
de pochette, et la position dans la playlist va dans `TXXX:PLAYLIST_POSITION`,
pas dans le numéro de piste. Chaque playlist a un `opensonora.json` à côté de
ses fichiers : version du format, nom, et par morceau la position, l'état, le
chemin, le SHA-256, l'écart de durée en secondes et les colonnes du CSV.

Quand la même vidéo échoue deux fois, la demande suivante du même morceau en prend
une autre, à condition que sa durée convienne.

Un travail coupé par un arrêt du serveur reprend au redémarrage. Avec Docker,
voir le `Dockerfile`. Tests, sans réseau : `python -m unittest discover tests`.

---

## Installation

Seul prérequis : **Python 3.10+**. Deno et ffmpeg sont installés par le script
d'installation.

### Linux, macOS, ChromeOS

```bash
git clone https://github.com/softpython2884/Mp3Utils.git
cd Mp3Utils
chmod +x setup.sh start.sh
./setup.sh
```

`setup.sh` crée un environnement virtuel Python (`.venv`), installe les
paquets, puis propose d'installer ffmpeg et Deno via votre gestionnaire de
paquets (`apt`, `dnf`, `pacman`, `zypper`, `apk`, `brew`). Rien n'est installé
sans votre accord.

> Le venv n'est pas une coquetterie : sur Debian, Ubuntu et ChromeOS, `pip`
> refuse d'écrire dans le Python système (PEP 668). Si `python3 -m venv` échoue,
> installez `python3-venv`.

Sur **ChromeOS**, travaillez dans le conteneur Linux (Crostini) ; il s'agit
d'une Debian, `apt` fonctionne normalement.

### Windows

```bat
menu.bat
```

Puis l'option **4**. Elle installe les paquets Python et vérifie Deno et ffmpeg
(installation via winget si absents). L'option **5** vérifie chaque brique et
indique ce qui manque.

### Depuis la version 1.1

Le serveur PO token n'est plus utilisé. Vous pouvez supprimer son dossier
(`%LOCALAPPDATA%\bgutil-pot` sous Windows, `~/.local/share/bgutil-pot`
ailleurs) et son plugin : `python -m pip uninstall bgutil-ytdlp-pot-provider`.

---

## Utilisation

### Interface web

```bash
./start.sh          # Linux, macOS, ChromeOS
start.bat           # Windows
```

Le script met yt-dlp à jour, puis ouvre l'interface.

| Commande | Effet |
|---|---|
| `./start.sh` | Interface web |
| `./start.sh --cli` | Menu en terminal |
| `MP3DL_PORT=9000 ./start.sh` | Change le port de l'interface |

### Menu terminal (Windows)

`menu.bat` met lui aussi yt-dlp à jour au lancement et affiche sa version.

| Option | Effet |
|---|---|
| 1 | Choisir un CSV, puis les morceaux à télécharger |
| 2 | Reprendre uniquement les échecs du dernier passage |
| 3 | Un morceau isolé, sans CSV → `out/generic/` |
| 4 | Installer ou mettre à jour les dépendances |
| 5 | Vérifier l'installation |
| 6 | Ouvrir le dossier de sortie |

### Syntaxe de sélection

| Saisie | Morceaux |
|---|---|
| `1-24` | 1 à 24 |
| `1-24&26&28&30-34` | 1 à 24, 26, 28, 30 à 34 |
| `tout` | tous |

Les séparateurs `&`, `,`, `;` et l'espace sont interchangeables. Les numéros hors
plage sont ignorés silencieusement, les plages inversées (`5-1`) corrigées.

### Sortie

```
out/
  exemple/                     <- un dossier par CSV
    001 - Scott Buckley - Snowfall.mp3
    _rapport.csv               <- statut de chaque morceau
  generic/                     <- morceaux hors CSV
```

Les fichiers déjà présents sont ignorés : relancer une sélection ne
retélécharge rien. `--overwrite` force.

---

## Ligne de commande

```bash
python mp3dl.py --csv "exemple.csv" --select "1-24&30-34"
python mp3dl.py --csv "exemple.csv" --select tout --key-tag musical
python mp3dl.py --csv "exemple.csv" --retry-failed
python mp3dl.py --query "Artiste - Titre"
python mp3dl.py --csv "exemple.csv" --select "1-10" --dry-run
```

| Option | Défaut | Rôle |
|---|---|---|
| `--select` | (demandé) | Sélection de morceaux |
| `--quality` | `320K` | Débit MP3 (`320K` = CBR 320 kbps) |
| `--key-tag` | `camelot` | Contenu de `TKEY` : `camelot` ou `musical` |
| `--no-cover` | off | Ne pas intégrer de pochette |
| `--overwrite` | off | Retélécharger les fichiers existants |
| `--dry-run` | off | Simuler sans écrire |
| `--retry-failed` | off | Ne reprendre que les échecs |

---

## Choix du morceau

Pour chaque ligne, le script interroge YouTube avec `Artiste - Titre` et examine
les 4 premiers résultats. Il retient celui dont la **durée est la plus proche**
de la colonne `Duration`, ce qui écarte les remix, lives et versions ralenties.
Un écart supérieur à 12 s est signalé dans la sortie et dans `_rapport.csv` sans
bloquer le téléchargement — à vérifier à l'oreille.

---

## Métadonnées écrites

Audio : **MP3 320 kbps CBR**, pochette JPEG issue de la miniature YouTube
(le WebP est reconverti, la plupart des lecteurs DJ ne l'affichant pas).

### Tags standards

| Tag | Colonne CSV |
|---|---|
| `TIT2` | Song |
| `TPE1` | Artist |
| `TALB` | Album |
| `TRCK` | # |
| `TBPM` | BPM (arrondi entier — les lecteurs DJ rejettent les décimales) |
| `TCON` | Genres |
| `TDRC` | Album Date |
| `TSRC` | ISRC |
| `TKEY` | Camelot par défaut, sinon Key (`G Minor` → `Gm`) |
| `TLEN` | Duration |
| `COMM` | Résumé `BPM 175 \| Camelot 6A \| Energy 64 \| Key Gm` |

### Tags custom (`TXXX`)

`CAMELOT`, `ENERGY`, `ENERGYLEVEL`, `INITIALKEY`, `MUSICAL_KEY`,
`DANCEABILITY`, `ACOUSTICNESS`, `INSTRUMENTALNESS`, `VALENCE`, `SPEECHINESS`,
`LIVENESS`, `LOUDNESS_DB`, `POPULARITY`, `TIME_SIGNATURE`, `EXPLICIT`,
`ADDED_AT`, `ALBUM_DATE`, `SPOTIFY_TRACK_ID`, `SPOTIFY_DURATION`

`ENERGYLEVEL` et `INITIALKEY` suivent les conventions Mixed In Key, relues par
plusieurs outils DJ. Réécrire un fichier remplace ces tags sans les dupliquer.

---

## Dépannage

| Symptôme | Cause | Correctif |
|---|---|---|
| `HTTP Error 403` ou `Requested format is not available` sur tout | yt-dlp dépassé par un changement de YouTube | Relancer (mise à jour auto), sinon version de développement — voir plus haut |
| `Signature solving failed` | Deno absent ou EJS non téléchargé | Option 4, puis 5 |
| `aucun résultat YouTube` | Titre introuvable en l'état | Option 3 avec une requête manuelle |
| `écart de durée` signalé | Mauvaise version retenue | Vérifier, retélécharger via option 3 |
| Le menu se ferme aussitôt | `menu.bat` réenregistré en LF | Réenregistrer en CRLF |
| `externally-managed-environment` | PEP 668, pip bloqué | Utilisez `./setup.sh` (venv) |
| `./start.sh: Permission denied` | Bit exécutable absent | `chmod +x setup.sh start.sh` |
| `deno: command not found` après install | PATH pas rechargé | `export PATH="$HOME/.deno/bin:$PATH"` |
| *Ouvrir le dossier* sans effet | Pas d'environnement graphique | Le chemin s'affiche à la place |

---

## Licence

**GNU General Public License v3.0 ou ultérieure** — voir [LICENSE](LICENSE).

Copyright (C) 2026 softpython2884.

Ce programme est un logiciel libre : vous pouvez le redistribuer et le modifier
selon les termes de la GPL v3. Il est distribué **sans aucune garantie**, sans
même la garantie implicite de qualité marchande ou d'adéquation à un usage
particulier.

---

## Légal

Ne téléchargez que ce que vous avez le droit de télécharger. Le téléchargement
d'œuvres protégées sans autorisation est illicite dans la plupart des
juridictions, et contraire aux conditions d'utilisation de YouTube. Cet outil
n'a d'usage légitime que sur du contenu libre de droits, sous licence permissive,
ou vous appartenant.
