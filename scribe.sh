#!/bin/zsh
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# scribe/cli.py 실행 래퍼 (init, where, terms check, terms apply)
export PYTHONUTF8=1
export HF_HUB_VERBOSITY=error
DIR="${0:A:h}"
exec "$DIR/.venv/bin/python" "$DIR/scribe/cli.py" "$@"
