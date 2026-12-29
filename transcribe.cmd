@echo off
rem Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Wrapper for scribe/transcribe.py (Windows). Same job as transcribe.sh on the Mac.
rem Korean text starts below the code page switch: cmd.exe reads each line in the current code page.
setlocal
for /f "tokens=2 delims=:." %%c in ('chcp') do set /a OLDCP=%%c
chcp 65001 >nul

rem transcribe.py 실행 래퍼: UTF-8·HF 로그 설정 후 가상 환경의 python으로 실행 (인자는 그대로 전달)
rem 파이썬은 설치가 만든 .venv 를 쓴다. 개발 중에는 SCRIBE_PYTHON 에 패키지가 든 가상 환경의 python.exe 를 적는다.
rem PATH의 python은 쓰지 않는다: Microsoft Store로 보내는 가짜 python.exe일 수 있다.

set "PY=%SCRIBE_PYTHON%"
if not defined PY set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto run
echo Python을 찾을 수 없습니다: %PY%
echo This folder is not installed yet. Run the one-line install in README.md.
set CODE=2
goto done

:run
set PYTHONUTF8=1
set HF_HUB_VERBOSITY=error
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
"%PY%" "%~dp0scribe\transcribe.py" %*
set CODE=%ERRORLEVEL%

:done
if defined OLDCP chcp %OLDCP% >nul
exit /b %CODE%
