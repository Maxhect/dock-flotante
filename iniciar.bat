@echo off
REM Ejecuta el Dock Flotante sin ventana de consola (instala PySide6 si falta)
cd /d "%~dp0"
python -c "import PySide6" 2>nul || python -m pip install -r requirements.txt
start "" pythonw dock_flotante.py
