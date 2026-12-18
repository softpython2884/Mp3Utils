@echo off
REM mp3dl - met yt-dlp a jour puis lance l'interface web (Windows)
REM
REM Copyright (C) 2026 softpython2884
REM Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.

setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
title mp3dl - interface web
cd /d "%~dp0"

set "PORT=8770"

echo ======================================================================
echo   mp3dl - interface web
echo ======================================================================
echo.

REM -- dependances Python -------------------------------------------------
python -c "import yt_dlp, mutagen" 2>nul
if errorlevel 1 (
    echo   [X] Dependances Python manquantes.
    echo       Lancez menu.bat puis l'option 4.
    echo.
    pause
    exit /b 1
)

REM -- yt-dlp a jour ------------------------------------------------------
REM YouTube change souvent : un yt-dlp ancien est la premiere cause d'echec.
echo   Mise a jour de yt-dlp...
python -m pip install -U -q --disable-pip-version-check yt-dlp >nul 2>&1
if errorlevel 1 echo   [!]  Mise a jour impossible ^(hors ligne ?^), on continue.
for /f %%v in ('python -c "import yt_dlp;print(yt_dlp.version.__version__)"') do echo   [OK] yt-dlp %%v

where ffmpeg >nul 2>&1 || echo   [!]  ffmpeg absent : la conversion MP3 echouera
where deno   >nul 2>&1 || echo   [!]  Deno absent : YouTube refusera les telechargements

echo.
echo   Interface : http://127.0.0.1:%PORT%/
echo   Ctrl+C pour arreter.
echo.
python mp3dl_web.py --port %PORT%

echo.
pause
