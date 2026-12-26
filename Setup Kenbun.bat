@echo off
title Kenbun - setup
cd /d "%~dp0"
echo.
echo  ===== Setting up Kenbun, your meeting-notes agent =====
echo.

rem --- 1. Python -------------------------------------------------------------
python --version >nul 2>&1
if errorlevel 1 (
    echo  [X] Python is not installed.
    echo      Install it from https://www.python.org/downloads/
    echo      IMPORTANT: tick "Add python.exe to PATH" on the first screen of the installer.
    echo      Then run this setup again.
    goto :end
)
for /f "tokens=2" %%v in ('python --version') do set PYVER=%%v
echo  [OK] Python %PYVER%

rem --- 2. Packages -----------------------------------------------------------
echo.
echo  Installing packages (a few minutes)...
python -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo  [X] Package install failed. Check your internet connection and run this again.
    goto :end
)
echo  [OK] Packages installed

nvidia-smi >nul 2>&1
if errorlevel 1 (
    echo  [i] No NVIDIA graphics card found - Kenbun will transcribe on the CPU. Slower, but works.
) else (
    echo  NVIDIA graphics card found - installing GPU support, about 1 GB...
    python -m pip install --quiet --disable-pip-version-check -r requirements-gpu.txt
    if errorlevel 1 ( echo  [!] GPU support failed to install - Kenbun will use the CPU instead. ) else ( echo  [OK] GPU support installed )
)

rem --- 3. Speech-recognition model --------------------------------------------
echo.
echo  Downloading the speech-recognition model, about 500 MB, one time only...
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')" >nul 2>&1
if errorlevel 1 ( echo  [!] Model download failed - it will download on the first meeting instead. ) else ( echo  [OK] Model ready )

rem --- 4. Who writes the notes ------------------------------------------------
echo.
where claude >nul 2>&1
if errorlevel 1 (
    echo  [!] The AI agent is not installed. Kenbun uses it to write the notes.
    echo      Install it from https://claude.com/claude-code , then open a terminal,
    echo      type  claude  and log in once.
    echo      No subscription? See "HOW TO SET UP.txt" for the free offline option.
) else (
    echo  [OK] AI agent found. If you've never used it, open a terminal, type  claude  and log in once.
)

rem --- 5. Desktop shortcut ---------------------------------------------------
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Kenbun.lnk'); $s.TargetPath='%~dp0Start Kenbun.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0assets\kenbun.ico'; $s.Save()" >nul 2>&1
if not errorlevel 1 echo  [OK] "Kenbun" shortcut added to your desktop

echo.
echo  ===== Done! =====
echo  Before a meeting: double-click "Kenbun" on your desktop.
echo  After the meeting: press Ctrl+C in the Kenbun window. Your notes open in Notepad.

:end
echo.
pause
