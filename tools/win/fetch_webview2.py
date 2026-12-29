# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""WebView2 SDK에서 껍데기 앱이 쓰는 DLL 셋을 받아 둔다 (Windows).

  python tools/win/fetch_webview2.py [<둘 폴더>]      생략하면 프로그램 폴더의 .tools/webview2

nuget.org의 고정된 판(pins.json)을 받아 sha256을 견주고, 셋(Microsoft 서명)과 사용 조건 글만 꺼낸다. 표준 라이브러리만 쓴다.
저장소에는 DLL을 넣지 않는다: 설치가 이 모듈로 받고, 개발할 때는 이 명령으로 받는다.
"""
import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DLLS = {"Microsoft.Web.WebView2.Core.dll": "lib/net462/Microsoft.Web.WebView2.Core.dll",
        "Microsoft.Web.WebView2.WinForms.dll": "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
        "WebView2Loader.dll": "runtimes/win-x64/native/WebView2Loader.dll"}
NOTES = {"LICENSE.txt": "LICENSE.txt", "NOTICE.txt": "NOTICE.txt"}   # 다시 나눠 줄 때 함께 둬야 하는 글
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def pin():
    return json.loads((HERE / "pins.json").read_text(encoding="utf-8"))["webview2"]


def address(version):
    return f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{version}/microsoft.web.webview2.{version}.nupkg"


def default_dir():
    return Path(os.environ.get("SCRIBE_WEBVIEW2_DIR") or ROOT / ".tools" / "webview2")


def present(folder):
    return all((Path(folder) / name).is_file() for name in DLLS)


def unpack(data, sha256, folder):
    """받은 묶음(data)의 해시가 맞을 때만 쓸 파일을 folder에 꺼낸다. 맞지 않으면 아무것도 두지 않는다."""
    got = hashlib.sha256(data).hexdigest()
    if got != sha256.lower():
        raise ValueError(f"내려받은 파일이 정해진 버전과 다릅니다 (sha256 {got[:12]}…, 예상 값 {sha256[:12]}…). 아무것도 저장하지 않았습니다.")
    folder = Path(folder)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {name: z.read(inside) for name, inside in {**DLLS, **NOTES}.items()}
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    return sorted(files)


def signed(folder, powershell=POWERSHELL):
    """DLL 셋이 Microsoft의 유효한 서명을 달고 있는가: 맞다(True), 나쁘다(False), 확인하지 못했다(None).
    PowerShell에 글자로 묻는다(스크립트 파일을 실행하지 않는다)."""
    ask = ("foreach ($n in $env:SCRIBE_CHECK_NAMES.Split('|')) { $s = Get-AuthenticodeSignature -LiteralPath (Join-Path $env:SCRIBE_CHECK_DIR $n);"
           " [Console]::Out.WriteLine($n + '|' + $s.Status + '|' + $s.SignerCertificate.Subject) }")
    # PowerShell 7 창에서 시작하면 7의 모듈 폴더가 PSModulePath로 내려와, 5.1이 Get-AuthenticodeSignature를 불러오지 못한다. 비우면 5.1이 제 것을 쓴다
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    done = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", "iex ([Console]::In.ReadToEnd())"], input=ask.encode("ascii"),
                          capture_output=True, env={**env, "SCRIBE_CHECK_DIR": str(folder), "SCRIBE_CHECK_NAMES": "|".join(DLLS)},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [line.split("|", 2) for line in done.stdout.decode("utf-8", "replace").splitlines() if line.count("|") >= 2]
    good = [status == "Valid" and "CN=Microsoft Corporation" in subject for _, status, subject in lines if status]   # 상태가 비면 답을 못 받은 것이다
    if not all(good):
        return False
    return True if len(good) == len(DLLS) else None


def fetch(folder, read=None):
    """받아서 확인하고 둔다. read(주소) → bytes 는 시험에서 바꿔 끼운다."""
    read = read or (lambda url: urllib.request.urlopen(url, timeout=120).read())
    wanted = pin()
    return unpack(read(address(wanted["version"])), wanted["sha256"], folder)


def main(argv):
    folder = Path(argv[0]) if argv else default_dir()
    if present(folder):
        print(f"[WebView2] 이미 있습니다: {folder}")
    else:
        print(f"[WebView2] SDK {pin()['version']}을 nuget.org에서 내려받습니다 (약 10MB) → {folder}")
        try:
            fetch(folder)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
            print(f"[WebView2] 내려받지 못했습니다: {e}", file=sys.stderr)
            return 1
    if sys.platform == "win32" and not signed(folder):
        print("[WebView2] DLL의 서명을 확인하지 못해 사용하지 않습니다.", file=sys.stderr)
        return 1
    print("[WebView2] 준비되었습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
