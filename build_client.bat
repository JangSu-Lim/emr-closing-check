@echo off
cd /d "%~dp0"
echo ========================================
echo   Build EMR client (Nuitka) - 5~15 min
echo ========================================
taskkill /IM emr_client.exe /F >nul 2>&1
if exist "build_client\emr_client.exe" del /f /q "build_client\emr_client.exe"
python -m nuitka --standalone --onefile --onefile-no-compression --assume-yes-for-downloads --enable-plugin=pyside6 --windows-console-mode=disable --output-filename=emr_client.exe --nofollow-import-to=PIL --nofollow-import-to=numpy --nofollow-import-to=tkinter --jobs=2 --output-dir=build_client emr_client.py
echo.
if exist "build_client\emr_client.exe" (
  echo [OK] Build success: build_client\emr_client.exe
) else (
  echo [FAIL] Build failed - check errors above
)
echo.
pause