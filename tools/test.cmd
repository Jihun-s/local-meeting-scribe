@echo off
rem Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Unit tests on Windows. Korean text starts below the code page switch: cmd.exe reads each line in the current code page.
setlocal
for /f "tokens=2 delims=:." %%c in ('chcp') do set /a OLDCP=%%c
chcp 65001 >nul

rem 단위 테스트 (Windows). Mac의 ".venv/bin/python -m unittest discover -s tests"와 같은 일을 한다.
rem   tools\test.cmd                전부
rem   tools\test.cmd -p test_x.py   한 파일 (unittest discover의 옵션을 그대로 받는다)
rem 파이썬은 SCRIBE_TEST_PYTHON(패키지가 든 가상 환경의 python.exe), 없으면 저장소의 .venv 를 쓴다.
rem PATH의 python은 쓰지 않는다: Microsoft Store로 보내는 가짜 python.exe일 수 있다.

set "ROOT=%~dp0.."
set "PY=%SCRIBE_TEST_PYTHON%"
if not defined PY set "PY=%ROOT%\.venv\Scripts\python.exe"
if exist "%PY%" goto run
echo 테스트를 돌릴 파이썬이 없습니다: %PY%
echo   SCRIBE_TEST_PYTHON 에 패키지가 든 가상 환경의 python.exe 를 적어 주세요.
set CODE=2
goto done

:run
rem 글자는 UTF-8로, 모델은 받지 않고, 저장소에 __pycache__ 를 남기지 않는다
set PYTHONUTF8=1
set HF_HUB_OFFLINE=1
set PYTHONDONTWRITEBYTECODE=1
pushd "%ROOT%"
"%PY%" -m unittest discover -s tests %*
set CODE=%ERRORLEVEL%
popd

:done
if defined OLDCP chcp %OLDCP% >nul
exit /b %CODE%
