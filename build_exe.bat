@echo off
setlocal
cd /d "%~dp0"
echo Budowanie Ednor.exe...
if not exist ".venv\Scripts\python.exe" (
  py -m venv .venv || goto :fail
)
set "PYTHON=.venv\Scripts\python.exe"
"%PYTHON%" -m pip install "pyinstaller>=6,<7" || goto :fail
"%PYTHON%" -m core.ednor_app --windows-resource ednor-version.tmp || goto :fail
"%PYTHON%" -m PyInstaller --noconfirm --onefile --windowed --name Ednor --icon "assets\ednor.ico" --add-data "assets;assets" --version-file ednor-version.tmp gui_cutting.py || goto :fail
del ednor-version.tmp
echo Gotowe: dist\Ednor.exe
pause
exit /b 0

:fail
if exist ednor-version.tmp del ednor-version.tmp
echo Nie udalo sie zbudowac Ednor.exe.
pause
exit /b 1
