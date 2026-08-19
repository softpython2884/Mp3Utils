@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
title mp3dl - telechargement MP3 depuis CSV
cd /d "%~dp0"

set "POT_DIR=%LOCALAPPDATA%\bgutil-pot\server"
set "POT_URL=http://127.0.0.1:4416"
set "OUTDIR=%~dp0out"

:menu
cls
echo ======================================================================
echo   mp3dl - telechargement MP3 depuis un CSV de playlist
echo ======================================================================
echo.
call :potstatus
echo.
echo   [1]  Telecharger depuis un CSV
echo   [2]  Reprendre les echecs d'un CSV
echo   [3]  Telecharger un morceau isole  (-^> out\generic)
echo.
echo   [4]  Demarrer le serveur PO token       (requis)
echo   [5]  Arreter le serveur PO token
echo   [6]  Installer / mettre a jour les dependances
echo   [7]  Verifier l'installation
echo.
echo   [8]  Ouvrir le dossier de sortie
echo   [0]  Quitter
echo.
set "choice="
set /p "choice=  Votre choix : "

REM Garde-fou : si l'entree standard est fermee (script pipe, console
REM detachee), set /p ne bloque pas et le menu tournerait en boucle infinie.
if not defined choice (
    set /a EMPTY+=1
    if !EMPTY! geq 3 (
        echo.
        echo   Entree indisponible, fermeture.
        exit /b 1
    )
    goto menu
)
set "EMPTY=0"

if "%choice%"=="1" goto download
if "%choice%"=="2" goto retry
if "%choice%"=="3" goto single
if "%choice%"=="4" goto potstart
if "%choice%"=="5" goto potstop
if "%choice%"=="6" goto install
if "%choice%"=="7" goto check
if "%choice%"=="8" goto openout
if "%choice%"=="0" exit /b 0
goto menu

REM ---------------------------------------------------------------- CSV
:download
cls
echo ======================================================================
echo   Telechargement depuis un CSV
echo ======================================================================
call :potwarn
call :listcsv
if "%CSVCOUNT%"=="0" goto pause_menu
echo.
set "n="
set /p "n=  Numero du CSV (Entree = annuler) : "
if not defined n goto menu
if not defined CSV[%n%] (
    echo.
    echo   Numero invalide.
    goto pause_menu
)
set "selected=!CSV[%n%]!"
echo.
echo   Selection : "1-24"  ou  "1-24&26&28&30-34"  ou  "tout"
set "sel="
set /p "sel=  Morceaux a telecharger : "
if not defined sel goto menu
echo.
python mp3dl.py --csv "!selected!" --select "!sel!"
goto pause_menu

REM -------------------------------------------------------------- reprise
:retry
cls
echo ======================================================================
echo   Reprise des morceaux en echec
echo ======================================================================
call :potwarn
call :listcsv
if "%CSVCOUNT%"=="0" goto pause_menu
echo.
set "n="
set /p "n=  Numero du CSV (Entree = annuler) : "
if not defined n goto menu
if not defined CSV[%n%] (
    echo.
    echo   Numero invalide.
    goto pause_menu
)
echo.
python mp3dl.py --csv "!CSV[%n%]!" --retry-failed
goto pause_menu

REM ------------------------------------------------------------- isole
:single
cls
echo ======================================================================
echo   Morceau isole  (sortie : out\generic)
echo ======================================================================
call :potwarn
echo.
set "q="
set /p "q=  Artiste - Titre : "
if not defined q goto menu
echo.
python mp3dl.py --query "!q!"
goto pause_menu

REM --------------------------------------------------------- serveur POT
:potstart
cls
echo ======================================================================
echo   Demarrage du serveur PO token
echo ======================================================================
echo.
if not exist "%POT_DIR%\build\main.js" (
    echo   [X] Serveur introuvable dans :
    echo       %POT_DIR%
    echo.
    echo   Lancez l'option 6 ^(installer les dependances^) d'abord.
    goto pause_menu
)
call :isup
if "%POTUP%"=="1" (
    echo   [i] Le serveur tourne deja sur %POT_URL%
    goto pause_menu
)
echo   Demarrage dans une fenetre separee...
start "bgutil PO token server" /min cmd /c "cd /d "%POT_DIR%" && node build\main.js"
echo   Attente de la disponibilite...
for /l %%i in (1,1,15) do (
    timeout /t 1 /nobreak >nul
    call :isup
    if "!POTUP!"=="1" (
        echo   [OK] Serveur operationnel sur %POT_URL%
        goto pause_menu
    )
)
echo   [X] Le serveur n'a pas repondu apres 15 secondes.
echo       Verifiez la fenetre "bgutil PO token server".
goto pause_menu

:potstop
cls
echo ======================================================================
echo   Arret du serveur PO token
echo ======================================================================
echo.
set "found="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:"LISTENING" ^| findstr ":4416"') do (
    if not defined found (
        set "found=1"
        taskkill /PID %%p /F >nul 2>&1
        if errorlevel 1 (
            echo   [X] Impossible d'arreter le processus %%p
        ) else (
            echo   [OK] Serveur arrete ^(PID %%p^)
        )
    )
)
if not defined found echo   [i] Aucun serveur en ecoute sur le port 4416.
goto pause_menu

REM ------------------------------------------------------------ install
:install
cls
echo ======================================================================
echo   Installation des dependances
echo ======================================================================
echo.
echo   [1/4] Paquets Python...
python -m pip install --upgrade -r requirements.txt
if errorlevel 1 (
    echo   [X] Echec de l'installation Python.
    goto pause_menu
)
echo.
echo   [2/4] Verification de Deno ^(runtime JS requis par yt-dlp^)...
where deno >nul 2>&1
if errorlevel 1 (
    echo   [!] Deno absent. Installation via winget...
    winget install --id DenoLand.Deno -e --accept-source-agreements --accept-package-agreements
    echo   [i] Rouvrez ce menu pour que le PATH soit pris en compte.
) else (
    for /f "tokens=2" %%v in ('deno --version 2^>nul ^| findstr /b "deno"') do echo   [OK] Deno %%v
)
echo.
echo   [3/4] Verification de ffmpeg...
where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo   [!] ffmpeg absent. Installation via winget...
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
) else (
    echo   [OK] ffmpeg present
)
echo.
echo   [4/4] Serveur PO token bgutil...
if exist "%POT_DIR%\build\main.js" (
    echo   [OK] Deja installe dans %POT_DIR%
) else (
    where node >nul 2>&1
    if errorlevel 1 (
        echo   [X] Node.js absent : indispensable pour le serveur PO token.
        echo       Installez-le puis relancez cette option.
        goto pause_menu
    )
    where git >nul 2>&1
    if errorlevel 1 (
        echo   [X] git absent : necessaire pour recuperer le serveur.
        goto pause_menu
    )
    echo   Recuperation du serveur bgutil ^(~1 min^)...
    git clone --depth 1 --branch 1.3.1 https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git "%LOCALAPPDATA%\bgutil-pot"
    if errorlevel 1 (
        echo   [X] Echec du clone.
        goto pause_menu
    )
    pushd "%POT_DIR%"
    echo   Installation des paquets npm...
    call npm ci
    echo   Compilation TypeScript...
    call npx tsc
    popd
    if exist "%POT_DIR%\build\main.js" (
        echo   [OK] Serveur PO token installe.
    ) else (
        echo   [X] La compilation n'a pas produit build\main.js
    )
)
echo.
echo   Installation terminee.
goto pause_menu

REM -------------------------------------------------------------- check
:check
cls
echo ======================================================================
echo   Verification de l'installation
echo ======================================================================
echo.
call :probe "Python"   python --version
call :probe "yt-dlp"   yt-dlp --version
call :probe "ffmpeg"   ffmpeg -version
call :probe "Deno"     deno --version
call :probe "Node.js"  node --version
echo.
python -c "import mutagen;print('  [OK] mutagen ' + mutagen.version_string)" 2>nul || echo   [X] mutagen absent
python -c "import yt_dlp_plugins.extractor.getpot_bgutil_http" 2>nul && echo   [OK] plugin PO token bgutil || echo   [X] plugin PO token bgutil absent
if exist "%POT_DIR%\build\main.js" (echo   [OK] serveur PO token installe) else (echo   [X] serveur PO token non installe)
echo.
call :isup
if "%POTUP%"=="1" (echo   [OK] serveur PO token en ecoute sur %POT_URL%) else (echo   [X] serveur PO token arrete - option 4 pour le demarrer)
goto pause_menu

:probe
setlocal
set "label=%~1"
shift
where %1 >nul 2>&1
if errorlevel 1 (
    echo   [X] %label% absent
) else (
    echo   [OK] %label% present
)
endlocal & exit /b 0

REM ------------------------------------------------------------- sortie
:openout
if not exist "%OUTDIR%" mkdir "%OUTDIR%"
start "" explorer "%OUTDIR%"
goto menu

REM ------------------------------------------------------------- outils
:listcsv
set "CSVCOUNT=0"
echo.
echo   CSV disponibles :
for %%f in ("%~dp0*.csv") do (
    set /a CSVCOUNT+=1
    set "CSV[!CSVCOUNT!]=%%~ff"
    echo     [!CSVCOUNT!] %%~nxf
)
if "%CSVCOUNT%"=="0" echo     ^(aucun CSV dans %~dp0^)
exit /b 0

:isup
set "POTUP=0"
curl -s -m 3 "%POT_URL%/ping" >nul 2>&1 && set "POTUP=1"
exit /b 0

:potstatus
call :isup
if "%POTUP%"=="1" (
    echo   Serveur PO token : ACTIF
) else (
    echo   Serveur PO token : ARRETE  ^<- requis, voir option 4
)
exit /b 0

:potwarn
call :isup
if not "%POTUP%"=="1" (
    echo.
    echo   [!] Serveur PO token arrete : YouTube renverra 403.
    echo       Utilisez l'option 4 avant de telecharger.
)
exit /b 0

:pause_menu
echo.
pause
goto menu
