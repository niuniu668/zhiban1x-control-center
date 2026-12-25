@echo off
setlocal
chcp 65001 >nul
set "HERE=%~dp0"
set "PY=%ZHIBAN_PYTHON%"
if not defined PY set "PY=python"
set "ADB=%ZHIBAN_ADB%"
if not defined ADB (
  for /f "delims=" %%I in ('where adb.exe 2^>nul') do if not defined ADB set "ADB=%%I"
)
if not defined ADB set "ADB=adb"

echo ============================================================
echo  GS705B robot microphone -^> VB-Audio Virtual Cable
echo ------------------------------------------------------------
echo  Keep this window open while you use the robot as a mic.
echo  In your app (Teams / WeChat / Zoom / OBS ...), choose:
echo      Microphone: CABLE Output (VB-Audio Virtual Cable)
echo  Press Ctrl+C to stop. Wake-word detection resumes by itself.
echo ============================================================
echo.

"%PY%" "%HERE%pc_mic_bridge.py" --transport adb-hexdump --adb-path "%ADB%" --port 19876 --virtual-mic --virtual-mic-device "CABLE Input"

echo.
echo Bridge exited with code %ERRORLEVEL%.
pause
