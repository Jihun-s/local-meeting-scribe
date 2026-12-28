# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""모델을 받는 도구(huggingface_hub와 그 안의 hf-xet)가 받은 것에 대한 기록을 보내지 않게 한다. 기본값은 보내는 것이다.

환경 변수는 그 패키지를 처음 불러올 때 읽힌다. 그래서 huggingface_hub를 쓰는 파일은 그보다 먼저 이것을 불러온다.
"""
import os

os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["HF_XET_TELEMETRY_ENABLED"] = "0"
