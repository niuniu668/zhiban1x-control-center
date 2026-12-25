@echo off
rem Build offline host prototype unit tests (no device access).
rem Prefer %CC% or gcc on PATH, fallback to %ZIG% or zig on PATH.
setlocal
set "HERE=%~dp0"
set "SRC=%HERE%spsc_ring.c %HERE%zmic_proto.c %HERE%sine_gen.c %HERE%mic_stream.c %HERE%test_mic_host.c"
set "OUT=%HERE%test_mic_host.exe"

set "CCBIN="
if defined CC if exist "%CC%" set "CCBIN=%CC%"
if not defined CCBIN (
    for /f "delims=" %%I in ('where gcc.exe 2^>nul') do if not defined CCBIN set "CCBIN=%%I"
)
if defined CCBIN (
    echo [build] Using gcc: %CCBIN%
    "%CCBIN%" -std=gnu11 -O2 -Wall -Wextra -Werror %SRC% -o "%OUT%" -lws2_32 -lm
    goto :check
)

set "ZIGBIN="
if defined ZIG if exist "%ZIG%" set "ZIGBIN=%ZIG%"
if not defined ZIGBIN (
    for /f "delims=" %%I in ('where zig.exe 2^>nul') do if not defined ZIGBIN set "ZIGBIN=%%I"
)
if defined ZIGBIN (
    echo [build] Using zig cc: %ZIGBIN%
    "%ZIGBIN%" cc -std=gnu11 -O2 -Wall -Wextra -Werror %SRC% -o "%OUT%" -lws2_32 -lm
    goto :check
)

echo [build] ERROR: no C compiler found. Set CC to gcc.exe or ZIG to zig.exe.
exit /b 2

:check
if errorlevel 1 (
    echo [build] FAILED
    exit /b 1
)
echo [build] OK: %OUT%
exit /b 0
