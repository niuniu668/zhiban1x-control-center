@echo off
rem Launch 智伴控制中心 without a console window (备用启动脚本；桌面快捷方式直接指向 pythonw.exe)
cd /d "%~dp0"
set "PYW=%ZHIBAN_PYTHONW%"
if not defined PYW (
  for /f "delims=" %%I in ('where pythonw.exe 2^>nul') do if not defined PYW set "PYW=%%I"
)
if not defined PYW (
  for /f "delims=" %%I in ('where python.exe 2^>nul') do if not defined PYW set "PYW=%%~dpIpythonw.exe"
)
if not defined PYW (
  echo pythonw.exe not found. Install Python 3.10+ and add it to PATH, or set ZHIBAN_PYTHONW.
  pause
  exit /b 1
)
start "" "%PYW%" "%~dp0main.py"
