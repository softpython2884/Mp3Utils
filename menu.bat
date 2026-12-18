@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
title mp3dl - telechargement MP3 depuis CSV
cd /d "%~dp0"

set "OUTDIR=%~dp0out"

REM YouTube change souvent : un yt-dlp ancien est la premiere cause d'echec.
REM Mise a jour silencieuse au lancement ; hors ligne, on continue.
python -c "import yt_dlp" 2>nul && (
    echo   Mise a jour de yt-dlp...
    python -m pip install -U -q --disable-pip-version-check yt-dlp >nul 2>&1
)

:menu
cls
echo ======================================================================
echo   mp3dl - telechargement MP3 depuis un CSV de playlist
echo ======================================================================
echo.
call :ytstatus
echo.
echo   [1]  Telecharger depuis un CSV
echo   [2]  Reprendre les echecs d'un CSV
echo   [3]  Telecharger un morceau isole  (-^> out\generic)
echo.
echo   [4]  Installer / mettre a jour les dependances
echo   [5]  Verifier l'installation
echo.
echo   [6]  Ouvrir le dossier de sortie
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
if "%choice%"=="4" goto install
if "%choice%"=="5" goto check
if "%choice%"=="6" goto openout
if "%choice%"=="0" exit /b 0
goto menu

REM ---------------------------------------------------------------- CSV
:download
cls
echo ======================================================================
echo   Telechargement depuis un CSV
echo ======================================================================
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
echo.
set "q="
set /p "q=  Artiste - Titre : "
if not defined q goto menu
echo.
python mp3dl.py --query "!q!"
goto pause_menu

REM ------------------------------------------------------------ install
:install
cls
echo ======================================================================
echo   Installation des dependances
echo ======================================================================
echo.
echo   [1/3] Paquets Python...
python -m pip install --upgrade -r requirements.txt
if errorlevel 1 (
    echo   [X] Echec de l'installation Python.
    goto pause_menu
)
echo.
echo   [2/3] Verification de Deno ^(runtime JS requis par yt-dlp^)...
where deno >nul 2>&1
if errorlevel 1 (
    echo   [!] Deno absent. Installation via winget...
    winget install --id DenoLand.Deno -e --accept-source-agreements --accept-package-agreements
    echo   [i] Rouvrez ce menu pour que le PATH soit pris en compte.
) else (
    for /f "tokens=2" %%v in ('deno --version 2^>nul ^| findstr /b "deno"') do echo   [OK] Deno %%v
)
echo.
echo   [3/3] Verification de ffmpeg...
where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo   [!] ffmpeg absent. Installation via winget...
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
) else (
    echo   [OK] ffmpeg present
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
call :probe "ffmpeg"   ffmpeg -version
call :probe "Deno"     deno --version
echo.
python -c "import yt_dlp;print('  [OK] yt-dlp ' + yt_dlp.version.__version__)" 2>nul || echo   [X] yt-dlp absent
python -c "import mutagen;print('  [OK] mutagen ' + mutagen.version_string)" 2>nul || echo   [X] mutagen absent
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

:ytstatus
set "YTV="
for /f %%v in ('python -c "import yt_dlp;print(yt_dlp.version.__version__)" 2^>nul') do set "YTV=%%v"
if defined YTV (
    echo   yt-dlp %YTV%
) else (
    echo   yt-dlp absent  ^<- option 4
)
exit /b 0

:pause_menu
echo.
pause
goto menu
