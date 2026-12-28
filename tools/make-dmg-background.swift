// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// 디스크 이미지 창의 배경을 그린다: tools/dmg/background.tiff  (한 번 만들어 커밋해 둔다. 순서나 자리를 바꿀 때만 다시 돌린다)
//   swiftc -O tools/make-dmg-background.swift -o /tmp/make-dmg-background && /tmp/make-dmg-background tools/dmg/background.tiff
//   둘째 인자로 폴더를 주면 눈으로 볼 PNG(1배)도 거기에 둔다.
// macOS 기본 기능만 쓴다(AppKit). 그림: 받아서 처음 여는 사람이 따라갈 세 걸음(앱을 더블클릭하고 「완료」 → 보안 설정에서 「그래도 열기」 → 「설치 시작」).
// 누를 것은 둘뿐이고 화살표가 그 순서다. 「그래도 열기」는 앱이 한 번 막힌 뒤에만 나오므로, 설명을 읽지 않는 사람도 앱부터 누르게 한다.
// 아이콘의 자리는 tools/make-dmg-layout.py의 것과 같아야 한다(아래 Spot). 창은 700×640이고 그림은 조금 크게 그려 가장자리가 비지 않게 한다.
// 내용은 위에서 562까지만 쓴다: Finder의 탭 막대, 경로 막대, 상태 막대를 켜 둔 사람에게도 스크롤 없이 다 보이게 아래를 비워 둔다.
// 바탕은 중간 밝기다: Finder가 아이콘 이름을 밝은 화면에서는 검게, 어두운 화면에서는 희게 쓰므로 둘 다 읽혀야 한다. 설명 글은 흰 판 위에 쓴다.
import AppKit

let W: CGFloat = 720, H: CGFloat = 720

enum Spot {   // 아이콘의 가운데 (창의 왼쪽 위에서 잰다)
    static let app = CGPoint(x: 200, y: 140), settings = CGPoint(x: 500, y: 140)
}

func top(_ y: CGFloat) -> CGFloat { H - y }   // 위에서 잰 자리를 AppKit의 자리(아래에서 잰다)로

func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect { NSRect(x: x, y: top(y + h), width: w, height: h) }

let ink = NSColor(srgbRed: 0.10, green: 0.13, blue: 0.20, alpha: 1)
let soft = NSColor(srgbRed: 0.26, green: 0.30, blue: 0.38, alpha: 1)
let blue = NSColor(srgbRed: 0.13, green: 0.36, blue: 0.80, alpha: 1)

func card(_ r: NSRect) {
    let path = NSBezierPath(roundedRect: r, xRadius: 12, yRadius: 12)
    NSColor(white: 1, alpha: 0.95).setFill()
    path.fill()
}

func badge(_ n: Int, x: CGFloat, y: CGFloat) {   // 번호가 든 동그라미. (x, y)는 가운데
    let d: CGFloat = 26
    blue.setFill()
    NSBezierPath(ovalIn: NSRect(x: x - d / 2, y: top(y) - d / 2, width: d, height: d)).fill()
    let text = NSAttributedString(string: "\(n)", attributes: [.font: NSFont.systemFont(ofSize: 15, weight: .bold), .foregroundColor: NSColor.white])
    let size = text.size()
    text.draw(at: NSPoint(x: x - size.width / 2, y: top(y) - size.height / 2))
}

func line(_ string: String, x: CGFloat, y: CGFloat, size: CGFloat = 13, weight: NSFont.Weight = .regular, color: NSColor = ink) {   // y는 글줄의 가운데
    let text = NSAttributedString(string: string, attributes: [.font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color])
    text.draw(at: NSPoint(x: x, y: top(y) - text.size().height / 2))
}

func arrow(from a: CGPoint, to b: CGPoint) {   // 끌어다 놓는 방향
    NSColor(white: 1, alpha: 0.95).setStroke()
    NSColor(white: 1, alpha: 0.95).setFill()
    let shaft = NSBezierPath()
    shaft.lineWidth = 7
    shaft.lineCapStyle = .round
    shaft.move(to: NSPoint(x: a.x, y: top(a.y)))
    shaft.line(to: NSPoint(x: b.x - 16, y: top(b.y)))
    shaft.stroke()
    let head = NSBezierPath()
    head.move(to: NSPoint(x: b.x, y: top(b.y)))
    head.line(to: NSPoint(x: b.x - 24, y: top(b.y) + 15))
    head.line(to: NSPoint(x: b.x - 24, y: top(b.y) - 15))
    head.close()
    head.fill()
}

func draw(scale: CGFloat) -> NSBitmapImageRep {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(W * scale), pixelsHigh: Int(H * scale), bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: W, height: H)   // 점으로 잰 크기: 2배 그림도 같은 크기로 놓인다
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    NSColor(srgbRed: 0.44, green: 0.49, blue: 0.59, alpha: 1).setFill()   // 한 가지 색: 파일이 작다
    NSRect(x: 0, y: 0, width: W, height: H).fill()

    // 1. 앱을 더블클릭, 막히면 「완료」
    card(rect(20, 14, 660, 54))
    badge(1, x: 46, y: 41)
    line("Double-click Meeting Scribe below. macOS blocks it the first time: click “Done”.", x: 70, y: 31, weight: .semibold)
    line("아래의 「Meeting Scribe」를 더블클릭합니다. 처음 한 번은 macOS가 막습니다: 「완료」를 누릅니다.", x: 70, y: 51, color: soft)
    arrow(from: CGPoint(x: Spot.app.x + 70, y: Spot.app.y), to: CGPoint(x: Spot.settings.x - 70, y: Spot.settings.y))
    badge(1, x: Spot.app.x - 56, y: Spot.app.y - 34)        // 아이콘 옆의 번호: 글을 읽지 않아도 순서가 보인다
    badge(2, x: Spot.settings.x - 56, y: Spot.settings.y - 34)

    // 2. 보안 설정에서 「그래도 열기」
    card(rect(20, 214, 660, 152))
    badge(2, x: 46, y: 238)
    line("Then double-click “Open Security Settings” → “Open”.", x: 70, y: 238, weight: .semibold)
    line("At the very bottom: “Open Anyway” → your Mac password. Only this once.", x: 70, y: 258, weight: .semibold)
    line("그다음 「Open Security Settings」를 더블클릭 → 「열기」.", x: 70, y: 281, color: soft)
    line("맨 아래의 「그래도 열기」 → Mac 로그인 암호. 처음 한 번뿐입니다.", x: 70, y: 301, color: soft)
    // 1번을 건너뛰면 단추가 없다: 설정 화면만 열리고 할 것이 없어 보인다
    line("No “Open Anyway”? It appears only after step 1: double-click Meeting Scribe once more.", x: 70, y: 327, size: 12, weight: .medium, color: blue)
    line("「그래도 열기」가 없으면 1번을 먼저: 앱을 열어 막힌 뒤에만 나옵니다.", x: 70, y: 346, size: 12, weight: .medium, color: blue)

    // 3. 앱이 열리면 「설치 시작」
    card(rect(20, 380, 660, 54))
    badge(3, x: 46, y: 407)
    line("Meeting Scribe opens: click 「설치 시작」 (Install). Later, find it in Launchpad or Spotlight.", x: 70, y: 397, weight: .semibold)
    line("앱이 열리면 「설치 시작」을 누릅니다. 다음부터는 Launchpad나 Spotlight에서 「Meeting Scribe」로 엽니다.", x: 70, y: 417, color: soft)

    // 아래 줄: 더 읽을 것
    NSColor(white: 1, alpha: 0.35).setFill()
    rect(20, 452, 660, 1).fill()
    NSGraphicsContext.restoreGraphicsState()
    return rep
}

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "tools/dmg/background.tiff"
let reps = [draw(scale: 1), draw(scale: 2)]
guard let tiff = NSBitmapImageRep.tiffRepresentationOfImageReps(in: reps, using: .lzw, factor: 0) else { fatalError("tiff") }
try! tiff.write(to: URL(fileURLWithPath: out))
if CommandLine.arguments.count > 2 {
    try! reps[0].representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[2] + "/background.png"))
}
print("\(out)  (\(tiff.count) bytes)")
