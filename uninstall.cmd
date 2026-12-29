@echo off
rem Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Uninstall (Windows). Same job as uninstall.sh on the Mac: tools\win\uninstall.py does the work.
rem Korean text starts below the code page switch: cmd.exe reads each line in the current code page.
setlocal
for /f "tokens=2 delims=:." %%c in ('chcp') do set /a OLDCP=%%c
chcp 65001 >nul

rem 제거: uninstall.cmd [--all] [--yes]. 프로그램·바로 가기·설치 쪽지를 지운다. 데이터 폴더·녹화·모델은 두고 알려 준다.
rem 파이썬은 설치가 만든 .venv 를 쓴다(없으면 설치가 받아 둔 것). PATH의 python은 쓰지 않는다: Microsoft Store로 보내는 가짜일 수 있다.

set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
set "PY=%SCRIBE_PYTHON%"
if not defined PY set "PY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%\.tools\python\python.exe"
if exist "%PY%" goto run
echo Python이 없어 제거 프로그램을 실행할 수 없습니다. 직접 넣은 파일이 있으면 다른 곳으로 옮긴 뒤 이 폴더를 지우세요: "%ROOT%"
set CODE=2
goto done

:run
set PYTHONUTF8=1
"%PY%" "%ROOT%\tools\win\uninstall.py" %*
set CODE=%ERRORLEVEL%

:done
if defined OLDCP chcp %OLDCP% >nul
if not "%CODE%"=="10" exit /b %CODE%

rem 파이썬이 남긴 것(돌고 있던 파이썬과 이 파일)만 지운다. 폴더는 비었을 때만 없어진다(/s 없는 rmdir): 사용자가 넣은 파일이 있으면 남는다.
rem 이 줄 뒤로는 이 파일이 없다: (goto)가 배치 실행을 끝내고 같은 줄의 나머지가 돈다.
rem 맨 끝의 ver는 종료 코드를 0으로 돌린다: 비지 않은 폴더를 남긴 것은 실패가 아니다.
rem cd는 그 뒤에 둔다: 배치가 끝나면 setlocal 앞의 폴더로 돌아간다. 더블클릭하면 그것이 이 폴더이고, 서 있는 폴더는 지울 수 없다.
(goto) 2>nul & cd /d "%TEMP%" & (if exist "%ROOT%\.venv" rmdir /s /q "%ROOT%\.venv") & (if exist "%ROOT%\.tools" rmdir /s /q "%ROOT%\.tools") & del /f /q "%ROOT%\uninstall.cmd" & rmdir "%ROOT%" 2>nul & ver >nul
