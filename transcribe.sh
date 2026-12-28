#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# transcribe.py 실행 래퍼: UTF-8·HF 로그 설정 후 venv의 python으로 실행 (인자는 그대로 전달)
export PYTHONUTF8=1
export HF_HUB_VERBOSITY=error
DIR="${0:A:h}"
exec "$DIR/.venv/bin/python" "$DIR/scribe/transcribe.py" "$@"
