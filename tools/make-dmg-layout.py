#!/usr/bin/env python3
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
"""디스크 이미지 창의 배치를 만든다: tools/dmg/DS_Store  (한 번 만들어 커밋해 둔다. 자리나 창 크기를 바꿀 때만 다시 돌린다)

    python3 -m venv /tmp/dmg-layout && /tmp/dmg-layout/bin/pip install ds-store mac-alias
    /tmp/dmg-layout/bin/python tools/make-dmg-layout.py [<나올 파일, 기본 tools/dmg/DS_Store>]

Finder를 조종하지 않는다(AppleScript 권한이 필요 없다). Finder가 창을 어떻게 그릴지 적어 두는 숨은 파일(.DS_Store)을 직접 쓴다:
창의 크기, 아이콘의 크기와 자리, 배경 그림(.background/background.tiff). tools/make-release.sh가 이 파일을 이미지에 그대로 넣는다.
배경 그림은 「Meeting Scribe」라는 이름의 볼륨 안의 그 경로로 적힌다. 볼륨 이름이나 그림의 이름을 바꾸면 다시 만든다.
아이콘의 자리는 tools/make-dmg-background.swift의 Spot과 같아야 한다(그림의 화살표와 말풍선이 그 자리를 가리킨다).
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ds_store import DSStore
from mac_alias import Alias

ROOT = Path(__file__).resolve().parent.parent
VOLUME = "Meeting Scribe"                      # make-release.sh의 -volname과 같다
PICTURE = ".background/background.tiff"
WINDOW = (700, 640)                            # 창 안쪽의 크기. 그림(720×720)이 이보다 조금 크다. 내용은 562까지: 탭·경로·상태 막대를 켠 사람도 스크롤 없이 본다
TITLE_BAR = 28
ICON, TEXT = 80, 12

# 아이콘의 가운데 (창 안쪽의 왼쪽 위에서 잰다)
PLACES = {
    "Meeting Scribe.app": (200, 140),
    "Open Security Settings.inetloc": (500, 140),
    "READ ME FIRST.txt": (200, 500),
    "LICENSE.txt": (350, 500),
    "NOTICE.txt": (500, 500),
}
# 숨은 것. 숨김 파일을 보이게 해 둔 사람에게만 보이므로 창 밖(오른쪽)에 둔다
HIDDEN = {
    ".background": (860, 150),
    ".version": (860, 300),
    ".DS_Store": (860, 450),
    ".fseventsd": (1000, 150),
    ".Trashes": (1000, 300),
}


def alias_of_the_picture(work):
    """같은 이름의 볼륨을 잠깐 만들어 붙이고, 그 안의 그림을 가리키는 alias를 얻는다.
    alias에는 볼륨이 붙은 자리도 적힌다. 임시 폴더에 붙여 만들고(같은 이름의 이미지가 이미 붙어 있어도 된다),
    그 자리는 받는 사람에게 붙을 자리(/Volumes/<이름>)로 적는다: 이 PC의 임시 폴더가 적히지 않게."""
    src, image, point = work / "src", work / "layout.dmg", work / "mnt"
    (src / ".background").mkdir(parents=True)
    shutil.copy(ROOT / "tools" / "dmg" / "background.tiff", src / PICTURE)
    point.mkdir()
    subprocess.run(["hdiutil", "create", "-volname", VOLUME, "-srcfolder", str(src), "-fs", "HFS+", "-format", "UDZO", str(image)],
                   check=True, capture_output=True)
    subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", str(point), str(image)], check=True, capture_output=True)
    try:
        alias = Alias.for_file(str(point / PICTURE))
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", "-force", str(point)], capture_output=True)
    alias.volume.posix_path = "/Volumes/" + VOLUME
    return alias.to_bytes()


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tools" / "dmg" / "DS_Store"
    work = Path(tempfile.mkdtemp()).resolve()
    try:
        alias = alias_of_the_picture(work)
        made = work / "DS_Store"
        with DSStore.open(str(made), "w+") as store:
            store["."]["vSrn"] = ("long", 1)
            store["."]["bwsp"] = {
                "WindowBounds": "{{200, 120}, {%d, %d}}" % (WINDOW[0], WINDOW[1] + TITLE_BAR),
                "ShowSidebar": False, "ShowToolbar": False, "ShowStatusBar": False, "ShowPathbar": False, "ShowTabView": False,
                "ContainerShowSidebar": False, "PreviewPaneVisibility": False, "SidebarWidth": 0,
            }
            store["."]["icvp"] = {
                "viewOptionsVersion": 1,
                "backgroundType": 2, "backgroundImageAlias": alias,
                "backgroundColorRed": 0.44, "backgroundColorGreen": 0.49, "backgroundColorBlue": 0.59,   # 그림을 못 찾았을 때 쓰지는 않지만 그림의 바탕과 맞춰 둔다
                "arrangeBy": "none", "gridSpacing": 100.0, "gridOffsetX": 0.0, "gridOffsetY": 0.0,
                "iconSize": float(ICON), "textSize": float(TEXT), "labelOnBottom": True,
                "showIconPreview": False, "showItemInfo": False, "scrollPositionX": 0.0, "scrollPositionY": 0.0,
            }
            store["."]["icvl"] = ("type", b"icnv")
            for name, place in {**PLACES, **HIDDEN}.items():
                store[name]["Iloc"] = place
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(made, out)
        print(f"{out}  ({out.stat().st_size} bytes, 아이콘 {len(PLACES)}개)")
    finally:
        shutil.rmtree(work, True)


if __name__ == "__main__":
    main()
