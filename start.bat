@echo off
REM mp3dl - lance le serveur PO token puis l'interface web (Windows)
REM
REM Copyright (C) 2026 softpython2884
REM Distribue sous licence GNU GPL v3 ou ulterieure. Voir LICENSE.

setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
title mp3dl - interface web
cd /d "%~dp0"

set "POT_DIR=%LOCALAPPDATA%\bgutil-pot\server"
set "POT_URL=http://127.0.0.1:4416"
set "PORT=8770"

echo ======================================================================
echo   mp3dl - interface web
echo ======================================================================
echo.

REM -- dependances Python -------------------------------------------------
python -c "import yt_dlp, mutagen" 2>nul
if errorlevel 1 (
    echo   [X] Dependances Python manquantes.
    echo       Lancez menu.bat puis l'option 6.
    echo.
    pause
    exit /b 1
)
echo   [OK] dependances Python

where ffmpeg >nul 2>&1 || echo   [!]  ffmpeg absent : la conversion MP3 echouera
where deno   >nul 2>&1 || echo   [!]  Deno absent : YouTube refusera les telechargements

REM -- serveur PO token ---------------------------------------------------
set "POTUP=0"
curl -s -m 3 "%POT_URL%/ping" >nul 2>&1 && set "POTUP=1"

if "%POTUP%"=="1" (
    echo   [OK] serveur PO token deja actif
) else (
    if not exist "%POT_DIR%\build\main.js" (
        echo   [X] Serveur PO token non installe.
        echo       Lancez menu.bat puis l'option 6.
        echo.
        pause
        exit /b 1
    )
    echo   Demarrage du serveur PO token...
    start "bgutil PO token server" /min cmd /c "cd /d "%POT_DIR%" && node build\main.js"
    for /l %%i in (1,1,20) do (
        timeout /t 1 /nobreak >nul
        curl -s -m 2 "%POT_URL%/ping" >nul 2>&1 && (
            echo   [OK] serveur PO token demarre
            goto :ready
        )
    )
    echo   [X] Le serveur PO token n'a pas repondu.
    echo       Les telechargements renverront 403.
)

:ready
echo.
echo   Interface : http://127.0.0.1:%PORT%/
echo   Ctrl+C pour arreter.
echo.
python mp3dl_web.py --port %PORT%

echo.
pause
