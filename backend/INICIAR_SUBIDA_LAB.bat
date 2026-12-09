@echo off
REM Deja esta ventana abierta: sube cada ensayo nuevo a la nube cuando termina.
cd /d "%~dp0"
py subir_ensayos_lab.py
pause
