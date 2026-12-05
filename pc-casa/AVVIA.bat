@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
title Albo pretorio Halley
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PLAYWRIGHT_BROWSERS_PATH=%~dp0runtime\browsers"
set "PY=%~dp0runtime\python\python.exe"

if not exist "%PY%" goto installa
"%PY%" -c "import playwright" 1>nul 2>nul
if errorlevel 1 goto installa
goto avvia

:installa
echo.
echo Prima esecuzione: installo Python e i componenti.
echo Servono alcuni minuti e la connessione a internet.
echo Non chiudere questa finestra.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0installa.ps1"
if errorlevel 1 goto fallita
if not exist "%PY%" goto fallita
"%PY%" -c "import playwright" 1>nul 2>nul
if errorlevel 1 goto fallita

:avvia
echo.
echo Avvio il controllo degli albi Halley.
echo Non chiudere la finestra: tra un atto e l'altro il programma aspetta apposta.
echo.
"%PY%" -u "%~dp0scarica_halley.py"
set "ERR=%ERRORLEVEL%"
echo.
if /I "%~1"=="--nopausa" goto fine
echo Leggi sopra dove si trova lo zip.
echo Il resoconto resta anche in Documenti\AlboPretorio\ultimo-log.txt
echo.
pause
goto fine

:fallita
echo.
echo Installazione non riuscita.
echo Controlla la connessione e rilancia AVVIA.bat.
echo Se compare un avviso di Windows, leggi LEGGIMI.txt nella sezione Problemi.
echo.
if /I "%~1"=="--nopausa" exit /b 1
pause
exit /b 1

:fine
exit /b %ERR%
