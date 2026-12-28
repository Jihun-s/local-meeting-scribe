# Third-party notices

Some code in this repository is adapted from other projects. The installer also downloads packages and models that other people made. This page lists both.

## Code adapted from other projects

| File | Adapted from | Copyright |
|---|---|---|
| `scribe/vad.py` | [faster-whisper](https://github.com/SYSTRAN/faster-whisper), `vad.py` | Copyright (c) 2023 SYSTRAN |
| | which is adapted from [Silero VAD](https://github.com/snakers4/silero-vad) | Copyright (c) 2020-present Silero Team |
| `scribe/engine_fw.py` (`by_parts`) | faster-whisper, `feature_extractor.py` | Copyright (c) 2023 SYSTRAN |
| `scribe/engine_mlx.py` (`mel_by_parts`) | [mlx-whisper](https://github.com/ml-explore/mlx-examples), `audio.py` | Copyright © 2023 Apple Inc. |
| | which is based on [Whisper](https://github.com/openai/whisper) | Copyright (c) 2022 OpenAI |

All of this code is under the MIT License:

```text
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Models

These are not part of this repository. Your computer downloads them from Hugging Face during installation, or the first time they are needed. They are used unchanged.

| Model | Used for | Source | License |
|---|---|---|---|
| Whisper large-v3 by OpenAI | Transcription | Mac: [mlx-community/whisper-large-v3-mlx](https://huggingface.co/mlx-community/whisper-large-v3-mlx)<br>Windows: [Systran/faster-whisper-large-v3](https://huggingface.co/Systran/faster-whisper-large-v3) | MIT |
| ResNet34-LM by the [WeSpeaker](https://github.com/wenet-e2e/wespeaker) project | Telling speakers apart | [Wespeaker/wespeaker-voxceleb-resnet34-LM](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Silero VAD by the Silero Team | Finding speech | Mac: [onnx-community/silero-vad](https://huggingface.co/onnx-community/silero-vad)<br>Windows: part of the faster-whisper package | MIT |

Ollama and its models are installed only if you choose to use them. They have their own terms.

## Packages

These are not part of this repository either. The installer downloads them from PyPI, and each one brings its own license text. `requirements-mac.txt` and `requirements-win.txt` list the versions.

- **MIT:** anyio, charset-normalizer, ctranslate2, faster-whisper, filelock, h11, mlx, mlx-metal, mlx-whisper, more-itertools, onnxruntime, PyYAML, tiktoken, truststore, urllib3
- **BSD:** av, click, colorama, fsspec, httpcore, httpcore2, httpx, httpx2, idna, llvmlite (with parts under Apache 2.0), numba, numpy (with parts under other permissive licenses), protobuf, scipy
- **Apache 2.0:** flatbuffers, hf-xet, huggingface_hub, packaging (or BSD), regex (with parts under CNRI-Python), requests, tokenizers
- **MPL 2.0:** certifi, tqdm (with parts under MIT)
- **PSF 2.0:** typing_extensions
- **NVIDIA’s own license agreements (Windows only):** nvidia-cublas-cu12, nvidia-cuda-nvrtc-cu12, nvidia-cudnn-cu12. These are not open source. See the [CUDA agreement](https://docs.nvidia.com/cuda/eula/) and the license file in each package.

The av package (PyAV) contains FFmpeg and other media libraries, including x264 and x265, which are under the GPL.

## Other downloads

- **Python** ([PSF License](https://docs.python.org/3/license.html)). On Windows the installer downloads its own copy. On a Mac it does so only if it finds no suitable Python, using [uv](https://github.com/astral-sh/uv) (MIT or Apache 2.0).
- **Microsoft WebView2 SDK** (Windows only, Copyright (C) Microsoft Corporation, BSD-style license). Its `LICENSE.txt` and `NOTICE.txt` are kept next to the files. The WebView2 Runtime that draws the window belongs to Windows and is under Microsoft’s terms.
