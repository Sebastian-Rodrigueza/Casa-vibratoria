@echo off
REM Puente laboratorio -> Supabase: deja esta ventana abierta para que la pagina vea el laboratorio en vivo y pueda guardar.
cd /d "%~dp0.."
py backend\puente_lab.py
pause
