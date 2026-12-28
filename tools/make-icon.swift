// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// 앱 아이콘을 그린다: shell/mac/AppIcon.icns  (한 번 만들어 커밋해 둔다. 모양을 바꿀 때만 다시 돌린다)
//   swiftc -O tools/make-icon.swift -o /tmp/make-icon && /tmp/make-icon shell/mac/AppIcon.icns
// macOS 기본 기능만 쓴다(AppKit, iconutil). 그림: 둥근 네모 바탕에 소리 막대 다섯 개와 그 아래 글줄 두 개(소리 → 글).
import AppKit

func draw(_ size: Int) -> Data {
    let s = CGFloat(size)
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: s, height: s)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let inset = s * 0.1                                         // macOS 아이콘 격자: 둘레에 여백을 둔다
    let box = NSRect(x: inset, y: inset, width: s - 2 * inset, height: s - 2 * inset)
    let plate = NSBezierPath(roundedRect: box, xRadius: box.width * 0.225, yRadius: box.width * 0.225)
    NSGradient(colors: [NSColor(srgbRed: 0.16, green: 0.42, blue: 0.86, alpha: 1), NSColor(srgbRed: 0.10, green: 0.24, blue: 0.60, alpha: 1)])!
        .draw(in: plate, angle: -90)
    NSColor.white.setFill()
    let heights: [CGFloat] = [0.18, 0.34, 0.46, 0.28, 0.14]     // 소리 막대
    let bar = box.width * 0.075, gap = box.width * 0.055
    let width = CGFloat(heights.count) * bar + CGFloat(heights.count - 1) * gap
    var x = box.midX - width / 2
    let mid = box.minY + box.height * 0.60
    for h in heights {
        let height = box.height * h
        NSBezierPath(roundedRect: NSRect(x: x, y: mid - height / 2, width: bar, height: height), xRadius: bar / 2, yRadius: bar / 2).fill()
        x += bar + gap
    }
    NSColor(white: 1, alpha: 0.78).setFill()                    // 글줄
    let line = box.height * 0.05
    for (i, part) in [CGFloat(1.0), 0.62].enumerated() {
        let y = box.minY + box.height * (0.235 - CGFloat(i) * 0.095)
        NSBezierPath(roundedRect: NSRect(x: box.midX - width / 2, y: y, width: width * part, height: line), xRadius: line / 2, yRadius: line / 2).fill()
    }
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write(Data("usage: make-icon <out.icns>\n".utf8))
    exit(2)
}
let out = URL(fileURLWithPath: CommandLine.arguments[1])
let set = FileManager.default.temporaryDirectory.appendingPathComponent("scribe-\(ProcessInfo.processInfo.processIdentifier).iconset")
try? FileManager.default.removeItem(at: set)
try FileManager.default.createDirectory(at: set, withIntermediateDirectories: true)
for (points, scale) in [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)] {
    let name = "icon_\(points)x\(points)" + (scale == 2 ? "@2x" : "") + ".png"
    try draw(points * scale).write(to: set.appendingPathComponent(name))
}
let tool = Process()
tool.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
tool.arguments = ["-c", "icns", "-o", out.path, set.path]
try tool.run()
tool.waitUntilExit()
try? FileManager.default.removeItem(at: set)
exit(tool.terminationStatus)
