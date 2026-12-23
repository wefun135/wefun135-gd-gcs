@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo === GD-GCS ND401 Bridge (Windows PyInstaller Build) ===
if not exist ".venv\Scripts\python.exe" (
    echo Creating Python venv...
    py -3.12 -m venv .venv || python -m venv .venv || exit /b 1
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip || exit /b 1
python -m pip install pymavlink pygame paramiko pyinstaller || exit /b 1

if exist "dist" rmdir /s /q "dist"
if exist "build" rmdir /s /q "build"

pyinstaller --noconfirm --onedir --console --name bridge ^
    --collect-all pymavlink ^
    --collect-all pygame ^
    --hidden-import paramiko ^
    bridge.py || exit /b 1

if exist "config.json" (
    copy /y "config.json" "dist\bridge\config.json" >nul
) else if exist "config.example.json" (
    copy /y "config.example.json" "dist\bridge\config.json" >nul
)
echo.
echo === Done: dist\bridge\bridge.exe ===
endlocal
