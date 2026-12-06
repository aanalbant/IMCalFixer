@echo off
setlocal
cd /d "%~dp0"
py -m pip install --upgrade pip && py -m pip install -r requirements-build.txt
if errorlevel 1 exit /b 1
py -m pytest -q tests
if errorlevel 1 exit /b 1
py -m PyInstaller --noconfirm --clean --onefile --windowed --name IMCalFixer --collect-all tkinterdnd2 IMCalFixer.py
if errorlevel 1 exit /b 1
echo EXE created at dist\IMCalFixer.exe
echo Compile installer\IMCalFixer.iss with Inno Setup 6 to create the installer.
