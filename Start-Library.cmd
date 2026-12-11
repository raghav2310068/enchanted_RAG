@echo off
setlocal
cd /d "%~dp0"
uv --version >nul 2>&1
if errorlevel 1 (
    echo Install uv from https://docs.astral.sh/uv/getting-started/installation/ and reopen this launcher.
    pause
    exit /b 1
)
if not exist ".venv312\Scripts\python.exe" (
    uv --no-cache venv --python 3.12 .venv312
    if errorlevel 1 goto failed
)
uv --no-cache pip install --python ".venv312\Scripts\python.exe" -r requirements.txt
if errorlevel 1 goto failed
".venv312\Scripts\python.exe" -m streamlit run app.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo The library could not start. See the error above.
pause
exit /b 1
