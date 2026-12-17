@echo off
REM Genera DockFlotante.exe (un solo archivo, sin consola) en la carpeta dist\
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name DockFlotante dock_flotante.py
echo.
echo Listo: dist\DockFlotante.exe
pause
