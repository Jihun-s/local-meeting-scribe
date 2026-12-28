#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# 회의 녹화: 소리만(기본) 또는 화면 + 소리(--video). Ctrl-C로 끝낸다. 자세한 사용법: docs/record.md
export PYTHONUTF8=1
DIR="${0:A:h}"
exec "$DIR/.venv/bin/python" "$DIR/scribe/cli.py" record "$@"
