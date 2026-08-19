# mp3dl

![version](https://img.shields.io/badge/version-1.1.0-blue)
![licence](https://img.shields.io/badge/licence-GPL--3.0-green)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![plateforme](https://img.shields.io/badge/plateforme-Windows%20%7C%20Linux%20%7C%20macOS%20%7C%20ChromeOS-lightgrey)

Télécharge en MP3 les morceaux d'un export CSV de playlist Spotify/DJ et écrit
les colonnes du CSV comme métadonnées ID3 (BPM, Camelot, Energy…), lisibles par
Rekordbox, Serato, Traktor et le matériel DJ.

Interface web locale : déposez votre CSV, filtrez, sélectionnez, téléchargez.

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

---

## Pourquoi cette configuration précise

Télécharger de l'audio YouTube avec yt-dlp ne suffit plus à lui seul : une
simple commande échoue aujourd'hui sur des vidéos publiques ordinaires. Empiler
les *player clients* et bricoler des cookies ne règle rien, car ce n'est pas là
qu'est le problème. Il y a deux causes, indépendantes du choix du client.

### Les deux causes réelles

**1. yt-dlp exige désormais un runtime JavaScript externe.** Depuis
l'[annonce officielle](https://github.com/yt-dlp/yt-dlp/issues/15012), la
résolution des challenges YouTube (signature, paramètre `n`) se fait via un
solveur EJS exécuté par Deno. Sans lui :

```
WARNING: Signature solving failed
WARNING: n challenge solving failed
```

Deno seul ne suffit pas : le script solveur doit être téléchargé via
`--remote-components ejs:github`.

**2. YouTube exige un PO token** (proof-of-origin) sur les URLs de flux. Sans
fournisseur de token, les formats audio renvoient `HTTP Error 403: Forbidden`.

### Mesures

| Configuration | Réussite |
|---|---|
| yt-dlp seul (Deno présent, sans EJS) | échec systématique en résolution de signature |
| + solveur EJS | **3 / 5** |
| + serveur PO token, client par défaut | 0 / 5 — les formats `https` restent bloqués |
| + serveur PO token + client `tv_simply` | **8 / 8** |

Le client `tv_simply` est le seul testé qui accepte le PO token *et* sert des
formats téléchargeables. `mweb` et `web` échouent, `tv` renvoie
`The page needs to be reloaded`, `android_vr` renvoie 403. Un seul client
explicite suffit : aucune cascade n'est nécessaire.

### Les quatre briques, toutes requises

1. **Deno** — runtime JS
2. **`--remote-components ejs:github`** — solveur de challenges
3. **Serveur PO token bgutil** sur `127.0.0.1:4416`
4. **`--extractor-args youtube:player_client=tv_simply`**

Retirer n'importe laquelle ramène les 403.

### Si ça casse à nouveau

YouTube modifie ses défenses régulièrement ; cette configuration est datée. Dans
l'ordre :

1. `pip install -U yt-dlp` puis relancer
2. Vérifier que le serveur PO token répond (menu, option 7)
3. Tester à la main pour lire l'erreur réelle :
   ```bash
   yt-dlp --remote-components ejs:github --extractor-args "youtube:player_client=tv_simply" -F "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
   ```
4. Si `tv_simply` tombe, essayer `web_safari`, `mweb`, `tv_embedded` — un seul à
   la fois, en changeant `BASE_YTDLP_ARGS` dans [mp3dl.py](mp3dl.py)
5. Consulter les [issues yt-dlp](https://github.com/yt-dlp/yt-dlp/issues)

Le point d'attention du moment est **SABR** : YouTube bascule progressivement
vers ce protocole de streaming et retire les URLs directes. Le downloader SABR
existe côté yt-dlp ([PR #13515](https://github.com/yt-dlp/yt-dlp/pull/13515))
mais **n'est pas dans la version stable 2026.07.04**. Quand il y sera, il
deviendra probablement la voie la plus robuste.

---

## Installation

Prérequis communs : **Python 3.10+**, **Node.js 20+**, **git**.
Deno et ffmpeg sont installés par le script d'installation.

### Linux, macOS, ChromeOS

```bash
git clone https://github.com/softpython2884/Mp3Utils.git
cd Mp3Utils
chmod +x setup.sh start.sh
./setup.sh
```

`setup.sh` crée un environnement virtuel Python (`.venv`), installe les
paquets, propose d'installer ffmpeg et Deno via votre gestionnaire de paquets
(`apt`, `dnf`, `pacman`, `zypper`, `apk`, `brew`), puis compile le serveur
PO token. Rien n'est installé sans votre accord.

> Le venv n'est pas une coquetterie : sur Debian, Ubuntu et ChromeOS, `pip`
> refuse d'écrire dans le Python système (PEP 668). Si `python3 -m venv` échoue,
> installez `python3-venv`.

Sur **ChromeOS**, travaillez dans le conteneur Linux (Crostini) ; il s'agit
d'une Debian, `apt` fonctionne normalement.

### Windows

```bat
menu.bat
```

Puis l'option **6**. Elle installe les paquets Python, vérifie Deno et ffmpeg
(installation via winget si absents) et compile le serveur PO token.
L'option **7** vérifie chaque brique et indique ce qui manque.

> Le serveur bgutil est compilé depuis les sources. `npm ci` signale des
> vulnérabilités dans ses dépendances de build : elles concernent la chaîne de
> compilation d'un service qui n'écoute que sur `127.0.0.1`, sans exposition
> réseau.

---

## Utilisation

### Interface web

```bash
./start.sh          # Linux, macOS, ChromeOS
start.bat           # Windows
```

Le script démarre le serveur PO token s'il ne tourne pas, puis ouvre
l'interface. Sur Unix, le serveur PO token survit à la fermeture de
l'interface ; `./start.sh --stop` l'arrête.

| Commande | Effet |
|---|---|
| `./start.sh` | Interface web |
| `./start.sh --cli` | Menu en terminal |
| `./start.sh --stop` | Arrête le serveur PO token |
| `MP3DL_PORT=9000 ./start.sh` | Change le port de l'interface |

### Menu terminal (Windows)

Le serveur PO token doit tourner (**option 4**) avant tout téléchargement. Le
menu affiche son état en permanence et refuse de lancer un téléchargement sans
confirmation s'il est arrêté.

| Option | Effet |
|---|---|
| 1 | Choisir un CSV, puis les morceaux à télécharger |
| 2 | Reprendre uniquement les échecs du dernier passage |
| 3 | Un morceau isolé, sans CSV → `out/generic/` |
| 4 / 5 | Démarrer / arrêter le serveur PO token |
| 6 | Installer ou mettre à jour les dépendances |
| 7 | Vérifier l'installation |
| 8 | Ouvrir le dossier de sortie |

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
| `HTTP Error 403` sur tout | Serveur PO token arrêté | Option 4 |
| `Signature solving failed` | Deno absent ou EJS non téléchargé | Option 6, puis 7 |
| `aucun résultat YouTube` | Titre introuvable en l'état | Option 3 avec une requête manuelle |
| `écart de durée` signalé | Mauvaise version retenue | Vérifier, retélécharger via option 3 |
| Le menu se ferme aussitôt | `menu.bat` réenregistré en LF | Réenregistrer en CRLF |
| `externally-managed-environment` | PEP 668, pip bloqué | Utilisez `./setup.sh` (venv) |
| `./start.sh: Permission denied` | Bit exécutable absent | `chmod +x setup.sh start.sh` |
| `deno: command not found` après install | PATH pas rechargé | `export PATH="$HOME/.deno/bin:$PATH"` |
| *Ouvrir le dossier* sans effet | Pas d'environnement graphique | Le chemin s'affiche à la place |
| Serveur PO token muet | Port 4416 déjà pris | Option 5 puis 4 |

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
