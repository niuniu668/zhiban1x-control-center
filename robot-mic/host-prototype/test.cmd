@echo off
setlocal
set "HERE=%~dp0"
call "%HERE%build.cmd"
if errorlevel 1 exit /b 1
echo [test] Running test_mic_host.exe ...
"%HERE%test_mic_host.exe"
set "RC=%ERRORLEVEL%"
echo [test] exit code = %RC%
exit /b %RC%
