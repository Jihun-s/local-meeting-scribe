// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// scribe-record — 회의 녹화 (Mac). PC에서 나는 소리와 마이크를 트랙 두 개로, 필요하면 화면도 함께 담는다.
//
//   scribe-record --out <파일.mov> [--video] [--no-mic] [--seconds N]     Ctrl-C로 끝낸다 (--seconds: N초 뒤 스스로 끝낸다)
//       --display <번호> | --window <번호> | --app <앱 식별자>   화면에 담을 것 (--video와 함께. 생략 시 주 화면 전체)
//       --audio-app <앱 식별자>   그 앱의 소리만 담는다 (생략 시 이 Mac에서 나는 소리 전부)
//       --levels        1초마다 트랙별 소리 크기를 한 줄로 낸다: @level {"t": 3, "system": -18.2, "mic": null}  (dBFS, 없는 트랙은 null)
//       --stop-on-eof   표준 입력이 닫히면 끝낸다. 녹화를 시킨 프로그램(앱)이 죽어도 파일을 마무리하게 한다
//                       그 입력의 줄로 녹음 중에 트랙을 끄고 켠다: mute system | unmute system | mute mic | unmute mic
//                       시작할 때와 줄을 받을 때마다 지금 상태를 낸다: @mute {"system": false, "mic": true} (끈 트랙에는 무음을 쓴다)
//                       마이크를 담으면 녹음하는 기기의 상태도 낸다(시작할 때와 바뀔 때):
//                       @mic {"state": "on|gone|none|changed|failed", "name": 기기 이름, "default": 바뀐 기본 입력, "available": 새로 꽂힌 기기}
//       --mic-device <기기 ID>   그 입력 기기로 녹음한다(--inputs의 id). 생략하면 시작할 때의 기본 입력. 녹음 중에는 기기를 바꾸지 않는다
//   scribe-record --check                                  권한 상태만 보여 준다
//   scribe-record --targets                                녹화할 수 있는 모니터·창·앱을 JSON으로 (권한이 있어야 한다)
//   scribe-record --permissions                            권한 상태를 기계가 읽는 한 줄로: screen=granted|missing mic=granted|denied|unasked|nodevice
//   scribe-record --inputs                                 소리 입력 기기 목록을 JSON으로: {"inputs": [{"id", "name", "virtual"}], "default": id|null}
//   scribe-record --outputs                                {"outputs": [], "default": null, "listen": true}: 출력 기기는 고르지 않는다(PC 소리를 다 담는다)
//   scribe-record --listen [--no-mic | --mic-device ID] [--keep-seconds N] [--dry-run]
//                       녹화 전 소리 확인: 파일 없이 듣기만 한다. @listen {"mic": 이름, "system": 이름} 다음 0.2초마다 @level.
//                       입력 줄 tone(시험 소리) · keep(마이크를 녹음해 들려준다) → @play {"state": "tone|keep|playing|done"[, "error"]}.
//                       마이크 권한은 묻지 않는다(허용됐을 때만 듣는다). 입력이 닫히면 끝난다. --dry-run: 장치를 열지 않는다(시험용)
//                       소리를 듣지 않고 기기 정보만 읽는다(권한이 없어도 묻는 창이 뜨지 않는다)
//   scribe-record --flash window <번호> | app <식별자> | display [<번호>] [--dry-run]
//                       고른 것의 둘레에 테두리를 잠깐 깜빡인다(고르는 화면에서). 위치만 읽는다. --dry-run: 그리지 않고 자리만 낸다
//   scribe-record --ask screen|mic                         macOS에 권한을 요청하고(처음이면 묻는 창이 뜬다) 같은 줄을 낸다
//   scribe-record --selftest <파일.mov> [--video] [--seconds N]   캡처 없이 만든 소리·화면으로 파일 쓰기만 시험한다
//       창(--window)을 찍으면 그 상태를 바뀔 때만 낸다(앱(--app)은 끝났을 때의 gone만): @screen {"state": "hidden|on|gone"}
//                       hidden: 최소화·숨김·다른 데스크톱이라 그림이 멈췄다(소리는 계속) · on: 다시 보인다 · gone: 닫혔다(한 번, 그 뒤로는 내지 않는다)
//   scribe-record --selftest <파일.mov> --until-signal            같은 시험을 실제 녹화처럼 신호가 올 때까지 돌린다
//       --window-file <파일.json>   (시험용) 찍는 창이 창 목록에 어떻게 보이는지를 이 파일에서 읽는다: {"known", "shown", "alpha", "moving"}
//       --inputs-file <파일.json>   (시험용) 기기 목록을 이 파일에서 읽는다. 녹음 중에 파일을 바꾸면 기기를 뽑고 꽂은 것처럼 움직인다
//
// macOS 기본 기능(ScreenCaptureKit, AVFoundation)만 쓴다. 아무것도 이 Mac 밖으로 보내지 않는다.
// 파일은 QuickTime(.mov)이고 10초마다 조각을 써서, 도중에 죽어도 그때까지의 내용이 남는다.

import AVFoundation
import Accelerate
import AppKit
import CoreAudio
import CoreGraphics
import Foundation
import ScreenCaptureKit

func say(_ text: String) {
    FileHandle.standardOutput.write((text + "\n").data(using: .utf8)!)
}

func fail(_ text: String, code: Int32 = 1) -> Never {
    FileHandle.standardError.write((text + "\n").data(using: .utf8)!)
    exit(code)
}

enum Kind: String { case video, system, mic }

/// 소리 샘플에서 가장 큰 크기(0~1). 32비트 실수 PCM이 아니면 nil (캡처와 자체 시험은 모두 이 형식이다).
func peak(of sample: CMSampleBuffer) -> Float? {
    guard let format = CMSampleBufferGetFormatDescription(sample),
          let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(format)?.pointee,
          asbd.mFormatID == kAudioFormatLinearPCM, asbd.mFormatFlags & kAudioFormatFlagIsFloat != 0, asbd.mBitsPerChannel == 32,
          let block = CMSampleBufferGetDataBuffer(sample) else { return nil }
    var length = 0
    var pointer: UnsafeMutablePointer<Int8>?
    guard CMBlockBufferGetDataPointer(block, atOffset: 0, lengthAtOffsetOut: &length, totalLengthOut: nil, dataPointerOut: &pointer) == kCMBlockBufferNoErr,
          let pointer, length >= 4 else { return nil }
    var top: Float = 0
    pointer.withMemoryRebound(to: Float.self, capacity: length / 4) { vDSP_maxmgv($0, 1, &top, vDSP_Length(length / 4)) }
    return top
}

/// 1초마다 트랙별 소리 크기를 한 줄로 낸다(--levels). 앱이 이 줄로 소리가 들어오는지 보여 준다. 샘플을 받는 큐에서만 부른다.
final class Levels {
    private var top: [Kind: Float] = [:]
    private var second = 0
    private var timer: DispatchSourceTimer?

    func heard(_ sample: CMSampleBuffer, kind: Kind) {
        guard kind != .video, let value = peak(of: sample) else { return }
        top[kind] = max(top[kind] ?? 0, value)
    }

    func start(on queue: DispatchQueue) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 1, repeating: 1)
        timer.setEventHandler { [self] in
            second += 1
            func db(_ kind: Kind) -> String {
                guard let value = top[kind] else { return "null" }  // 이 1초 동안 이 트랙의 소리가 오지 않았다
                return String(format: "%.1f", max(-120, 20 * log10(Double(max(value, 1e-6)))))
            }
            var others = ""
            if let heard = otherMics?.take(), !heard.isEmpty,
               let data = try? JSONSerialization.data(withJSONObject: heard, options: [.sortedKeys]) {
                others = ", \"others\": " + String(data: data, encoding: .utf8)!
            }
            say("@level {\"t\": \(second), \"system\": \(db(.system)), \"mic\": \(db(.mic))\(others)}")
            top = [:]
        }
        timer.resume()
        self.timer = timer
    }

    func stop() { timer?.cancel() }
}

var levels: Levels?  // --levels일 때만 있다

/// 고른 기기 말고 다른 실제 마이크(가상 장치는 빼고)의 소리 크기만 잰다. 아무것도 쓰지 않는다.
/// 다른 마이크에서 소리가 크게 들리면 앱이 마이크를 바꾸라고 알린다(바꾸는 것은 사용자). 마이크를 녹음하고 --levels일 때만 있다.
final class OtherMics: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate {
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "scribe-other-mics")
    private var top: [String: Float] = [:]
    private var watching: [Input] = []
    private var sessions: [String: AVCaptureSession] = [:]
    private var owners: [ObjectIdentifier: String] = [:]   // 출력 → 기기 ID
    private let pretend: Bool   // 자체 시험: 기기를 열지 않고 목록 파일의 heard를 쓴다

    init(pretend: Bool) { self.pretend = pretend }

    /// 잴 기기를 맞춘다: 지금 목록에서 고른 기기와 가상 장치를 뺀 것. 1초마다, 그리고 바꾼 뒤에 부른다.
    func follow(_ now: Inputs, except chosen: String?) {
        let wanted = now.list.filter { !$0.virtual && $0.id != chosen }
        guard wanted.map(\.id) != watching.map(\.id) else { return }
        watching = wanted
        guard !pretend else { return }
        let ids = Set(wanted.map(\.id))
        for (id, session) in sessions where !ids.contains(id) {
            sessions[id] = nil
            queue.async { session.stopRunning() }
        }
        for input in wanted where sessions[input.id] == nil {
            guard let device = AVCaptureDevice(uniqueID: input.id), let source = try? AVCaptureDeviceInput(device: device) else { continue }
            let session = AVCaptureSession()
            let output = AVCaptureAudioDataOutput()
            output.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMIsFloatKey: true, AVLinearPCMBitDepthKey: 32,
                                    AVLinearPCMIsNonInterleaved: false, AVNumberOfChannelsKey: 1]
            output.setSampleBufferDelegate(self, queue: queue)
            guard session.canAddInput(source), session.canAddOutput(output) else { continue }
            session.addInput(source)
            session.addOutput(output)
            lock.lock(); owners[ObjectIdentifier(output)] = input.id; lock.unlock()
            sessions[input.id] = session
            queue.async { session.startRunning() }
        }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let value = peak(of: sample) else { return }
        lock.lock()
        if let id = owners[ObjectIdentifier(output)] { top[id] = max(top[id] ?? 0, value) }
        lock.unlock()
    }

    /// 지난 1초 동안 기기마다 가장 큰 소리(dB). 소리가 오지 않은 기기는 -120.
    func take() -> [String: Double] {
        lock.lock(); defer { top = [:]; lock.unlock() }
        var heard: [String: Double] = [:]
        for input in watching {
            let value = pretend ? (input.heard ?? -120) : top[input.id].map { 20 * log10(Double(max($0, 1e-6))) } ?? -120
            heard[input.id] = (max(-120, value) * 10).rounded() / 10
        }
        return heard
    }

    func stop() {
        for session in sessions.values { queue.async { session.stopRunning() } }
        sessions = [:]
        watching = []
    }
}

var otherMics: OtherMics?

/// 녹음 중에 끈 트랙. --stop-on-eof로 이어진 입력의 줄(`mute mic` 등)로 바뀐다. 입력을 읽는 스레드와 샘플을 받는 큐가 함께 쓰므로 잠근다.
final class Mutes {
    private let lock = NSLock()
    private var off: Set<Kind> = []
    private var tracks: Set<Kind> = [.system, .mic]   // 녹음하는 소리 트랙. 없는 트랙은 끄지 않는다

    func only(_ kinds: Set<Kind>) { lock.lock(); tracks = kinds; off.formIntersection(kinds); lock.unlock() }

    func set(_ kind: Kind, off wanted: Bool) {
        lock.lock()
        if tracks.contains(kind) { if wanted { off.insert(kind) } else { off.remove(kind) } }
        lock.unlock()
    }

    func has(_ kind: Kind) -> Bool { lock.lock(); defer { lock.unlock() }; return off.contains(kind) }

    /// 앱이 읽는 한 줄: @mute {"system": false, "mic": true}
    func line() -> String {
        lock.lock(); defer { lock.unlock() }
        return "@mute {\"system\": \(off.contains(.system)), \"mic\": \(off.contains(.mic))}"
    }
}

let mutes = Mutes()
var listening = false  // --stop-on-eof: 입력의 줄로 끄고 켜기를 받는다. 이때만 @mute 줄을 낸다
var micChoice: ((String) -> Void)?   // 입력의 `mic <기기 ID>`를 받을 곳(녹화가 시작되고 마이크를 지켜볼 때). 그 큐로 넘긴다
var micWatch: MicWatch?  // 마이크를 담을 때만 있다

/// 같은 형식·시각·길이의 무음 샘플. 만들지 못하면 nil
func silenced(_ sample: CMSampleBuffer) -> CMSampleBuffer? {
    guard let desc = CMSampleBufferGetFormatDescription(sample) else { return nil }
    return quiet(desc, frames: CMSampleBufferGetNumSamples(sample), at: CMSampleBufferGetPresentationTimeStamp(sample))
}

/// 그 형식의 무음 frames개를 time에 놓은 샘플.
func quiet(_ desc: CMFormatDescription, frames: Int, at time: CMTime) -> CMSampleBuffer? {
    let format = AVAudioFormat(cmAudioFormatDescription: desc)
    guard frames > 0, format.sampleRate > 0, let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)) else { return nil }
    pcm.frameLength = AVAudioFrameCount(frames)
    for buffer in UnsafeMutableAudioBufferListPointer(pcm.mutableAudioBufferList) {
        if let data = buffer.mData { memset(data, 0, Int(buffer.mDataByteSize)) }
    }
    return audioSample(pcm, desc: desc, at: time)
}

/// 소리 자료(pcm)를 time에 놓은 샘플. desc는 pcm의 형식과 같아야 한다.
func audioSample(_ pcm: AVAudioPCMBuffer, desc: CMFormatDescription, at time: CMTime) -> CMSampleBuffer? {
    let frames = Int(pcm.frameLength)
    guard frames > 0, pcm.format.sampleRate > 0 else { return nil }
    var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: CMTimeScale(pcm.format.sampleRate)),
                                    presentationTimeStamp: time, decodeTimeStamp: .invalid)
    var made: CMSampleBuffer?
    guard CMSampleBufferCreate(allocator: kCFAllocatorDefault, dataBuffer: nil, dataReady: false, makeDataReadyCallback: nil,
                               refcon: nil, formatDescription: desc, sampleCount: frames, sampleTimingEntryCount: 1,
                               sampleTimingArray: &timing, sampleSizeEntryCount: 0, sampleSizeArray: nil, sampleBufferOut: &made) == noErr,
          let made,
          CMSampleBufferSetDataBufferFromAudioBufferList(made, blockBufferAllocator: kCFAllocatorDefault,
                                                         blockBufferMemoryAllocator: kCFAllocatorDefault, flags: 0,
                                                         bufferList: pcm.audioBufferList) == noErr else { return nil }
    return made
}

/// 받은 소리 샘플을 쓴다. 끈 트랙이면 같은 길이의 무음으로 바꿔 쓴다: 트랙이 끊기지 않아 두 트랙의 시각이 그대로 맞는다.
/// 무음을 만들지 못하면 진짜 소리를 쓰지 않고 그 샘플을 버린다(끈 동안의 소리가 파일에 남지 않게).
/// 마이크는 지켜보는 기기가 녹음 중일 때만 쓴다. 트랙과 형식이 다른 소리(다른 기기로 바꿨거나, 같은 기기가 다른 형식으로 돌아왔다)는
/// 트랙의 형식으로 바꿔 쓴다(그대로 쓰면 파일 쓰기가 통째로 실패한다). 바꾸지 못하면 쓰지 않고 알린다.
/// 끊겼던 동안의 빈 시간은 다음 소리를 쓰기 전에 무음으로 채운다.
func write(_ received: CMSampleBuffer, kind: Kind, to w: TrackWriter) {
    var sample = received
    if kind == .mic {
        guard (micWatch?.state ?? "on") == "on" else { return }   // 멈춘 뒤에 늦게 온 소리
        if !w.sameFormat(sample, kind: .mic) {
            let made = w.convert(sample, kind: .mic)
            if made.failed { micWatch?.formatChanged(); return }
            guard let converted = made.sample else { return }   // 바꾸는 장치가 아직 낼 것이 없다(처음 몇 ms)
            sample = converted
        }
        w.fill(.mic, until: CMSampleBufferGetPresentationTimeStamp(sample))
    }
    guard let sample = mutes.has(kind) ? silenced(sample) : sample else { return }
    levels?.heard(sample, kind: kind)
    w.append(sample, kind: kind)
}

/// 받은 샘플을 트랙별로 파일에 쓴다. 캡처와 자체 시험이 같이 쓴다. 한 큐에서만 부른다.
// MARK: - 마이크 입력 기기

/// 소리 입력 기기 하나. id는 CoreAudio의 기기 UID로, AVCaptureDevice.uniqueID와 같다(ScreenCaptureKit의 microphoneCaptureDeviceID에 그대로 준다).
struct Input {
    let id: String
    let name: String
    let virtual: Bool     // 다른 앱이 만든 가상 장치(회의 앱의 소리 장치 같은 것). 사람 목소리가 아닐 수 있다
    var rate: Double?     // 자체 시험에서만: 이 기기가 내는 소리의 표본화 주파수(--inputs-file)
    var fails = false     // 자체 시험에서만: 이 기기로는 바꾸지 못한다(--inputs-file의 "fails": true)
    var heard: Double?    // 자체 시험에서만: 다른 마이크로 잴 때 이 기기에서 들리는 소리 크기(dB)
}

struct Inputs {
    var list: [Input] = []
    var defaultID: String?

    func find(_ id: String?) -> Input? { id.flatMap { id in list.first { $0.id == id } } }
    var defaultInput: Input? { find(defaultID) }

    var json: String {
        let rows: [[String: Any]] = list.map { ["id": $0.id, "name": $0.name, "virtual": $0.virtual] }
        let data = try! JSONSerialization.data(withJSONObject: ["inputs": rows, "default": defaultID ?? NSNull()] as [String: Any], options: [.sortedKeys])
        return String(data: data, encoding: .utf8)!
    }
}

var inputsFile: String?   // --inputs-file: 기기 목록을 이 파일에서 읽는다(시험용)
var builtinInputs: Inputs?   // 자체 시험에서 파일을 주지 않았을 때의 기기 하나

/// 지금의 소리 입력 기기. 소리를 듣지 않고 기기 정보만 읽는다: 마이크 권한이 없어도 되고 묻는 창이 뜨지 않는다.
/// 시험용 파일을 읽지 못하면 nil(바뀐 것이 없는 것으로 본다).
func readInputs() -> Inputs? {
    if let inputsFile {
        guard let data = FileManager.default.contents(atPath: inputsFile),
              let top = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let rows = top["inputs"] as? [[String: Any]] else { return nil }
        let list = rows.compactMap { row -> Input? in
            guard let id = row["id"] as? String, let name = row["name"] as? String else { return nil }
            return Input(id: id, name: name, virtual: row["virtual"] as? Bool ?? false, rate: row["rate"] as? Double,
                         fails: row["fails"] as? Bool ?? false, heard: row["heard"] as? Double)
        }
        let chosen = top["default"] as? String
        return Inputs(list: list, defaultID: list.contains { $0.id == chosen } ? chosen : nil)
    }
    return builtinInputs ?? coreAudioInputs()
}

func audioValue<T>(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ empty: T) -> T? {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var value = empty
    var size = UInt32(MemoryLayout<T>.size)
    return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr ? value : nil
}

func audioText(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String? {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr, let value else { return nil }
    return value.takeRetainedValue() as String
}

/// 이 Mac의 입력 기기: 입력 스트림이 있고 숨겨지지 않은 기기, 그리고 macOS의 기본 입력.
func coreAudioInputs() -> Inputs {
    let system = AudioObjectID(kAudioObjectSystemObject)
    var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr, size > 0 else { return Inputs() }
    var devices = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &devices) == noErr else { return Inputs() }
    var list: [Input] = []
    for device in devices {
        var streams = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams, mScope: kAudioObjectPropertyScopeInput, mElement: kAudioObjectPropertyElementMain)
        var bytes: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(device, &streams, 0, nil, &bytes) == noErr, bytes > 0,
              audioValue(device, kAudioDevicePropertyIsHidden, UInt32(0)) != 1,
              let id = audioText(device, kAudioDevicePropertyDeviceUID), let name = audioText(device, kAudioObjectPropertyName) else { continue }
        list.append(Input(id: id, name: name, virtual: audioValue(device, kAudioDevicePropertyTransportType, UInt32(0)) == kAudioDeviceTransportTypeVirtual))
    }
    let chosen = audioValue(system, kAudioHardwarePropertyDefaultInputDevice, AudioDeviceID(0)).flatMap { $0 == 0 ? nil : audioText($0, kAudioDevicePropertyDeviceUID) }
    return Inputs(list: list, defaultID: list.contains { $0.id == chosen } ? chosen : nil)
}

/// 녹음하는 마이크 기기를 지킨다. 시작할 때 정한 기기로 고정하고(기본 입력이 바뀌어도 따라가지 않는다: 가상 장치로 넘어가는 일을 막는다),
/// 1초마다 기기 목록을 보고 빠지면 멈추고(halt) 같은 기기가 돌아오면 다시 띄운다(resume). 바뀐 것은 줄로 알린다. 캡처 큐에서만 부른다.
///   on: 그 기기로 녹음하고 있다 · gone: 연결이 끊겼다(무음으로 채운다) · none: 시작할 때 기기가 없어 마이크 없이 녹음한다
///   changed: 돌아온 소리의 형식이 달라 이 녹화에는 더 담지 않는다 · failed: macOS가 마이크 녹음을 거듭 멈췄다
final class MicWatch {
    private(set) var pinned: Input?
    private(set) var state: String
    var halt: () -> Void = {}
    var resume: (Input) -> Void = { _ in }
    var swap: (Input) -> Void = { _ in }   // 고른 기기로 바꾼다. 끝나면 switched나 switchFailed를 (캡처 큐에서) 부른다
    private var fellBack: Bool
    private var error: String?   // 바로 앞의 바꾸기가 실패한 까닭. 다음 상태 변화에서 지운다
    private var switching = false
    private var now: Inputs
    private var toldInputs = ""
    private var defaultName: String?
    private var available: String?
    private var told = ""
    private var stops = 0
    private var timer: DispatchSourceTimer?

    /// 녹음할 기기: 고른 기기(chosen), 없으면 기본 입력, 그것도 없으면 첫 기기. 기기가 하나도 없으면 마이크 없이(none).
    init(now: Inputs, chosen: String?) {
        pinned = now.find(chosen) ?? now.defaultInput ?? now.list.first
        fellBack = chosen != nil && pinned != nil && pinned?.id != chosen
        state = pinned == nil ? "none" : "on"
        self.now = now
        update(now)
    }

    private func update(_ now: Inputs) {
        self.now = now
        otherMics?.follow(now, except: state == "none" ? nil : pinned?.id)
        if let pinned {
            defaultName = now.defaultID == pinned.id ? nil : now.defaultInput?.name
        } else {
            available = (now.defaultInput ?? now.list.first)?.name
        }
    }

    var line: String {
        var said: [String: Any] = ["state": state, "name": pinned?.name ?? NSNull(), "id": pinned?.id ?? NSNull(),
                                   "default": defaultName ?? NSNull(), "available": available ?? NSNull(), "switch": true]
        if let error { said["error"] = error }
        let data = try! JSONSerialization.data(withJSONObject: said, options: [.sortedKeys])
        return "@mic " + String(data: data, encoding: .utf8)!
    }

    /// 바뀌었으면 @mic 한 줄, 기기 목록이 바뀌었으면 @inputs 한 줄. again: 바뀌지 않았어도 @mic을 낸다(`mic` 줄에 대한 답)
    private func tell(again: Bool = false) {
        guard listening else { return }
        if again || line != told {
            told = line
            say(line)
        }
        let listed = "@inputs " + now.json
        if listed != toldInputs {
            toldInputs = listed
            say(listed)
        }
    }

    /// 입력의 `mic <기기 ID>`: 그 기기로 바꾼다. 답은 언제나 @mic 한 줄이다. 캡처 큐에서 부른다.
    func choose(_ id: String) {
        guard pinned != nil else { return refuse("마이크 없이 시작한 녹화에는 마이크를 더할 수 없습니다.") }
        guard !switching else { return refuse("다른 기기로 바꾸는 중입니다.") }
        let now = readInputs() ?? self.now
        update(now)
        guard let input = now.find(id) else { return refuse("그 기기를 찾지 못했습니다(빠졌을 수 있습니다).") }
        if input.id == pinned?.id && state == "on" {
            error = nil
            return tell(again: true)
        }
        switching = true
        swap(input)
    }

    private func refuse(_ why: String) {
        error = why
        tell(again: true)
    }

    func switched(to input: Input) {
        switching = false
        pinned = input
        state = "on"
        stops = 0
        fellBack = false
        error = nil
        update(readInputs() ?? now)
        say("[마이크] \(input.name)(으)로 바꿨습니다.")
        tell(again: true)
    }

    func switchFailed(_ input: Input, _ why: String) {
        switching = false
        error = why
        say("[마이크] \(input.name)(으)로 바꾸지 못해 \(pinned?.name ?? "")(으)로 계속 녹음합니다: \(why)")
        tell(again: true)
    }

    /// 녹화를 시작했다고 알린 뒤에 부른다. human: 사람이 읽는 줄도 낸다(실제 녹화).
    func announce(human: Bool) {
        if human {
            if let pinned {
                say("  마이크: \(pinned.name)\(pinned.virtual ? " (가상 장치)" : "")\(fellBack ? " — 고른 기기가 없어 기본 입력으로 녹음합니다" : "")")
            } else {
                say("  마이크: 연결된 마이크가 없어 PC 소리만 녹음합니다.")
            }
        }
        tell()
    }

    /// 1초마다: 기기 목록을 다시 읽어 빠지고 돌아온 것을 다루고, each(끊긴 동안 무음 채우기)를 부른다.
    func start(on queue: DispatchQueue, each: @escaping () -> Void) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 1, repeating: 1)
        timer.setEventHandler { [self] in
            if let now = readInputs() { check(now) }
            each()
        }
        timer.resume()
        self.timer = timer
    }

    func stop() { timer?.cancel() }

    func check(_ now: Inputs) {
        if let pinned {
            let present = now.find(pinned.id)
            if state == "on", present == nil {
                state = "gone"
                halt()
                say("[마이크] \(pinned.name) 연결이 끊겼습니다. 다시 연결하면 이어서 녹음합니다. 그동안 마이크는 무음으로 채우고 PC 소리는 계속 녹음합니다.")
            } else if state == "gone", let present {
                state = "on"
                resume(present)
                say("[마이크] \(pinned.name) 다시 녹음합니다.")
            }
        }
        update(now)
        tell()
    }

    /// 마이크 스트림이 스스로 멈췄다. 기기가 남아 있으면 다음 확인 때 다시 띄운다. 거듭 멈추면 그만둔다.
    func stopped(_ why: String) {
        guard state == "on" else { return }
        stops += 1
        state = stops > 3 ? "failed" : "gone"
        halt()
        say("[마이크] 녹음이 멈췄습니다: \(why)" + (state == "failed" ? " — 이 녹화에서는 마이크를 더 담지 않습니다. PC 소리는 계속 녹음합니다." : ""))
        tell()
    }

    /// 돌아온 소리의 형식(표본화 주파수, 채널 수)이 트랙과 다르다: 이 녹화에는 더 담지 않는다.
    func formatChanged() {
        guard state == "on" else { return }
        state = "changed"
        halt()
        say("[마이크] 마이크 소리의 형식이 바뀌어 이 녹화에는 더 담지 않습니다. 담으려면 녹화를 끝내고 새로 시작하세요.")
        tell()
    }
}

final class TrackWriter {
    let writer: AVAssetWriter
    let wanted: Set<Kind>
    let videoSize: (width: Int, height: Int)
    private var inputs: [Kind: AVAssetWriterInput] = [:]
    private var formats: [Kind: CMFormatDescription] = [:]
    private var firstSeen: CMTime?
    private(set) var start: CMTime?
    private(set) var last: CMTime?
    private(set) var dropped = 0
    var missing: [Kind] { [.system, .mic].filter { wanted.contains($0) && !heard.contains($0) } }   // 소리가 한 번도 오지 않은 트랙
    private var heard: Set<Kind> = []        // 소리가 온 트랙 (무음으로 채운 것은 치지 않는다)
    private var ends: [Kind: CMTime] = [:]   // 트랙마다 쓴 소리가 끝나는 시각
    private var picture: CMSampleBuffer?     // 마지막으로 온 그림. 화면이 멈춰 있으면 새 그림이 오지 않으므로 이것을 다시 쓴다
    private var pictureAt: CMTime?           // 영상 트랙에 마지막으로 쓴 때
    static let wait = CMTime(seconds: 3, preferredTimescale: 600)  // 이만큼 기다려도 안 오는 트랙은 빼고 시작

    init(url: URL, wanted: Set<Kind>, videoSize: (width: Int, height: Int)) throws {
        writer = try AVAssetWriter(outputURL: url, fileType: .mov)
        writer.movieFragmentInterval = CMTime(seconds: 10, preferredTimescale: 600)
        self.wanted = wanted
        self.videoSize = videoSize
    }

    var tracks: [Kind] { [.video, .system, .mic].filter { inputs[$0] != nil } }

    private func makeInput(_ kind: Kind) -> AVAssetWriterInput {
        let input: AVAssetWriterInput
        if kind == .video {
            input = AVAssetWriterInput(mediaType: .video, outputSettings: [
                AVVideoCodecKey: AVVideoCodecType.h264,
                AVVideoWidthKey: videoSize.width,
                AVVideoHeightKey: videoSize.height,
                AVVideoCompressionPropertiesKey: [
                    AVVideoAverageBitRateKey: 800_000,
                    AVVideoMaxKeyFrameIntervalDurationKey: 10,
                    AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
                ],
            ])
        } else {
            let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(formats[kind]!)!.pointee
            let channels = min(Int(asbd.mChannelsPerFrame), 2)
            var settings: [String: Any] = [
                AVFormatIDKey: kAudioFormatMPEG4AAC,
                AVSampleRateKey: min(asbd.mSampleRate, 48_000),  // 그보다 높은 주파수(오디오 인터페이스)는 AAC가 받지 않는다
                AVNumberOfChannelsKey: channels,
            ]
            // 블루투스 헤드셋은 통화 중에 마이크가 8~16kHz로 내려간다. 그 주파수에서 64kbps는 AAC가 받지 않아
            // 파일 쓰기가 통째로 실패한다. 낮은 주파수에서는 비트레이트를 인코더에 맡긴다.
            if asbd.mSampleRate >= 32_000 { settings[AVEncoderBitRateKey] = 64_000 * channels }
            input = AVAssetWriterInput(mediaType: .audio, outputSettings: settings, sourceFormatHint: formats[kind])
        }
        input.expectsMediaDataInRealTime = true
        return input
    }

    /// 필요한 트랙의 첫 샘플이 다 왔거나 기다릴 만큼 기다렸으면 쓰기를 시작한다.
    private func startIfReady(at time: CMTime) -> Bool {
        if firstSeen == nil { firstSeen = time }
        var ready = wanted.filter { $0 == .video || formats[$0] != nil }
        let audioReady = ready.contains { $0 != .video }
        if ready.count < wanted.count && !(audioReady && time - firstSeen! >= TrackWriter.wait) {
            return false
        }
        // 블루투스 마이크는 첫 소리가 더 늦기도 하다. 트랙은 녹음을 시작한 뒤에 더할 수 없으므로 흔한 형식으로 미리 만들고,
        // 소리가 오면 그 형식으로 바꿔 쓴다(write). 그때까지는 무음으로 채운다(fillQuietMic).
        if wanted.contains(.mic), formats[.mic] == nil, let usual = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1) {
            formats[.mic] = usual.formatDescription
            ready.insert(.mic)
        }
        for kind in [Kind.video, .system, .mic] where ready.contains(kind) {
            let input = makeInput(kind)
            guard writer.canAdd(input) else { fail("트랙을 만들지 못했습니다: \(kind.rawValue)") }
            writer.add(input)
            inputs[kind] = input
        }
        guard writer.startWriting() else {
            fail("파일을 쓰지 못합니다: \(writer.error?.localizedDescription ?? "알 수 없는 오류")")
        }
        writer.startSession(atSourceTime: time)
        start = time
        return true
    }

    func append(_ sample: CMSampleBuffer, kind: Kind) {
        guard wanted.contains(kind), CMSampleBufferDataIsReady(sample) else { return }
        let time = CMSampleBufferGetPresentationTimeStamp(sample)
        if kind == .video { picture = sample } else { heard.insert(kind) }
        if start == nil {
            if kind != .video, formats[kind] == nil { formats[kind] = CMSampleBufferGetFormatDescription(sample) }
            if !startIfReady(at: time) { return }
        }
        guard let input = inputs[kind], time >= start! else { return }
        // 끊긴 동안 무음으로 채운 곳과 겹치는 마이크 소리(다시 띄운 직후)는 버린다: 시각이 거꾸로 가면 파일 쓰기가 실패한다
        if kind == .mic, let end = ends[.mic], (end - time).seconds > 0.02 { return }
        if kind == .video, let pictureAt, time <= pictureAt { return }
        if kind != .video { repeatPicture(now: time) }
        guard input.isReadyForMoreMediaData, input.append(sample) else {
            dropped += 1
            if writer.status == .failed {
                brokenOff(self)
            }
            return
        }
        let end = time + CMSampleBufferGetDuration(sample)
        if last == nil || end > last! { last = end.isValid ? end : time }
        if end.isValid, kind != .video, ends[kind] == nil || end > ends[kind]! { ends[kind] = end }
        if kind == .video { pictureAt = time }
    }

    /// 화면이 멈춰 있으면(발표 자료, 닫힌 창) 새 그림이 오지 않는다. 영상이 멈춘 채로는 10초마다의 쓰기가 닫히지 않아,
    /// 도중에 꺼지면 소리까지 다 잃는다. 그래서 새 그림이 없으면 마지막 그림을 2초쯤마다 다시 쓴다(같은 그림이라 아주 작다).
    /// 소리보다 1초 앞에 놓는다: 막 바뀐 화면의 그림이 조금 늦게 와도 시각이 거꾸로 가지 않는다.
    private func repeatPicture(now: CMTime) {
        guard let start, let picture, let input = inputs[.video] else { return }
        var at = start   // 첫 그림은 소리보다 먼저 와서 아직 쓰지 못했다
        if let pictureAt {
            guard (now - pictureAt).seconds >= 3 else { return }
            at = now - CMTime(seconds: 1, preferredTimescale: 600)
        }
        var timing = CMSampleTimingInfo(duration: CMSampleBufferGetDuration(picture), presentationTimeStamp: at, decodeTimeStamp: .invalid)
        var again: CMSampleBuffer?
        guard input.isReadyForMoreMediaData,
              CMSampleBufferCreateCopyWithNewTiming(allocator: kCFAllocatorDefault, sampleBuffer: picture, sampleTimingEntryCount: 1,
                                                    sampleTimingArray: &timing, sampleBufferOut: &again) == noErr,
              let again, input.append(again) else { return }   // 다음 소리에서 다시 해 본다
        pictureAt = at
    }

    func hasHeard(_ kind: Kind) -> Bool { heard.contains(kind) }

    func end(_ kind: Kind) -> CMTime? { ends[kind] }

    /// 이 샘플이 그 트랙의 형식(표본화 주파수, 채널 수)과 같은가. 트랙의 형식이 아직 정해지지 않았으면 그렇다고 본다.
    func sameFormat(_ sample: CMSampleBuffer, kind: Kind) -> Bool {
        guard let track = formats[kind], let mine = CMAudioFormatDescriptionGetStreamBasicDescription(track)?.pointee,
              let desc = CMSampleBufferGetFormatDescription(sample),
              let theirs = CMAudioFormatDescriptionGetStreamBasicDescription(desc)?.pointee else { return true }
        return mine.mSampleRate == theirs.mSampleRate && mine.mChannelsPerFrame == theirs.mChannelsPerFrame && mine.mFormatID == theirs.mFormatID
    }

    private var converters: [String: AVAudioConverter] = [:]   // 들어온 형식 → 트랙 형식

    /// 트랙과 형식이 다른 소리를 트랙의 형식(표본화 주파수, 채널 수)으로 바꾼다. 시각은 그대로 둔다.
    /// failed: 바꿀 수 없다. sample이 nil이고 failed가 아니면 아직 낼 것이 없다(표본화 주파수를 바꾸는 장치가 처음 몇 ms를 모은다).
    func convert(_ sample: CMSampleBuffer, kind: Kind) -> (failed: Bool, sample: CMSampleBuffer?) {
        guard let trackDesc = formats[kind], let desc = CMSampleBufferGetFormatDescription(sample) else { return (true, nil) }
        let to = AVAudioFormat(cmAudioFormatDescription: trackDesc)
        let from = AVAudioFormat(cmAudioFormatDescription: desc)
        let key = "\(from.sampleRate)/\(from.channelCount)/\(from.commonFormat.rawValue)/\(from.isInterleaved)"
        let converter: AVAudioConverter
        if let known = converters[key] {
            converter = known
        } else {
            guard let made = AVAudioConverter(from: from, to: to) else { return (true, nil) }
            converters[key] = made
            converter = made
        }
        let frames = CMSampleBufferGetNumSamples(sample)
        guard frames > 0, from.sampleRate > 0, let input = AVAudioPCMBuffer(pcmFormat: from, frameCapacity: AVAudioFrameCount(frames)) else { return (false, nil) }
        input.frameLength = AVAudioFrameCount(frames)
        guard CMSampleBufferCopyPCMDataIntoAudioBufferList(sample, at: 0, frameCount: Int32(frames), into: input.mutableAudioBufferList) == noErr,
              let output = AVAudioPCMBuffer(pcmFormat: to, frameCapacity: AVAudioFrameCount(Double(frames) * to.sampleRate / from.sampleRate) + 64)
        else { return (true, nil) }
        var given = false
        var problem: NSError?
        let status = converter.convert(to: output, error: &problem) { _, state in
            if given { state.pointee = .noDataNow; return nil }
            given = true
            state.pointee = .haveData
            return input
        }
        if status == .error || problem != nil { return (true, nil) }
        if output.frameLength == 0 { return (false, nil) }
        guard let made = audioSample(output, desc: trackDesc, at: CMSampleBufferGetPresentationTimeStamp(sample)) else { return (true, nil) }
        return (false, made)
    }

    /// 소리 트랙의 빈 시간을 무음으로 채운다: 그 트랙이 끝난 곳부터 time까지. 0.1초보다 짧은 틈은 두고, 한 번에 0.5초씩 쓴다.
    /// 입력이 바쁘면 patient일 때만 조금 기다리고, 아니면 다음에 잇는다(끊긴 동안은 1초마다 부른다).
    func fill(_ kind: Kind, until time: CMTime, patient: Bool = false) {
        guard let start, let input = inputs[kind], let desc = formats[kind], time.isValid,
              let rate = CMAudioFormatDescriptionGetStreamBasicDescription(desc)?.pointee.mSampleRate, rate > 0 else { return }
        var from = ends[kind] ?? start
        guard (time - from).seconds >= 0.1 else { return }
        var waited = 0
        while (time - from).seconds * rate >= 1 {
            if !input.isReadyForMoreMediaData {
                guard patient, waited < 200 else { return }
                waited += 1
                usleep(10_000)
                continue
            }
            let frames = Int(min((time - from).seconds, 0.5) * rate)
            guard frames > 0, let silence = quiet(desc, frames: frames, at: from), input.append(silence) else {
                dropped += 1
                return
            }
            from = from + CMTime(value: CMTimeValue(frames), timescale: CMTimeScale(rate))
            ends[kind] = from
            if last == nil || from > last! { last = from }
        }
    }

    func finish(_ done: @escaping () -> Void) {
        guard start != nil else { done(); return }
        if let system = ends[.system] { fill(.mic, until: system, patient: true) }   // 마이크가 끊긴 채 끝나도 두 트랙의 길이를 맞춘다
        inputs.values.forEach { $0.markAsFinished() }
        writer.finishWriting(completionHandler: done)
    }

    var seconds: Double { (start != nil && last != nil) ? (last! - start!).seconds : 0 }
}

/// 파일을 마무리한 뒤: 무엇을 담았는지 알리고 끝낸다
func conclude(_ w: TrackWriter, code: Int32 = 0) -> Never {
    if w.start != nil, w.writer.status != .completed { brokenOff(w) }
    summary(w, url: w.writer.outputURL)
    exit(w.start == nil ? 1 : code)
}

/// 파일을 더 쓸 수 없게 됐다(디스크가 가득 찼다, 디스크가 빠졌다): 그때까지의 것을 읽을 수 있게 해 두고 끝낸다
func brokenOff(_ w: TrackWriter) -> Never {
    keepWhole(w.writer.outputURL)
    say("[녹화 중단] \(w.writer.error?.localizedDescription ?? "파일을 끝까지 쓰지 못했습니다")")
    exit(1)
}

/// 쓰다 만 조각이 끝에 남으면 그 앞의 온전한 부분까지 열리지 않는다. 끝을 넘는 조각을 잘라 낸다.
/// 첫머리(moov)도 못 쓴 파일은 어떤 프로그램으로도 열 수 없으므로 지운다(10초를 못 채웠을 때).
func keepWhole(_ url: URL) {
    guard let file = try? FileHandle(forUpdating: url), let size = try? file.seekToEnd() else { return }
    defer { try? file.close() }
    var at: UInt64 = 0, readable = false
    while at + 8 <= size {
        guard (try? file.seek(toOffset: at)) != nil, let head = try? file.read(upToCount: 16), head.count >= 8 else { return }   // 읽지 못하면 손대지 않는다
        let number = { (bytes: Data) in bytes.reduce(UInt64(0)) { $0 << 8 | UInt64($1) } }
        var length = number(head.prefix(4))
        if length == 1, head.count == 16 { length = number(head.suffix(8)) }   // 4GB가 넘는 조각
        guard length >= 8, length <= size - at else { break }
        if head.dropFirst(4).prefix(4) == Data("moov".utf8) { readable = true }
        at += length
    }
    if !readable { try? FileManager.default.removeItem(at: url) } else if at < size { try? file.truncate(atOffset: at) }
}

func summary(_ w: TrackWriter, url: URL) {
    if w.start == nil {
        say("[녹화 끝] 소리가 한 번도 들어오지 않아 파일을 만들지 않았습니다.")
        return
    }
    let size = ((try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? NSNumber)?.doubleValue ?? 0
    let s = Int(w.seconds.rounded())
    let length = String(format: "%02d:%02d:%02d", s / 3600, s % 3600 / 60, s % 60)
    say("[녹화 끝] \(length) / \(String(format: "%.1f", size / 1_048_576))MB / 트랙: \(w.tracks.map(\.rawValue).joined(separator: ", "))")
    if !w.missing.isEmpty { say("  담지 못한 트랙: \(w.missing.map(\.rawValue).joined(separator: ", "))") }
    if w.dropped > 0 { say("  놓친 샘플 \(w.dropped)개") }
    say("  \(url.path)")
}

// MARK: - 캡처

final class Capture: NSObject, SCStreamOutput, SCStreamDelegate {
    let writer: TrackWriter
    let queue = DispatchQueue(label: "scribe-record")
    var stream: SCStream?
    var videoStream: SCStream?  // 화면을 소리와 따로 잡을 때의 화면 쪽. 없으면 stream 하나가 둘 다 낸다
    var micStream: SCStream?    // 마이크만 받는 스트림(고른 기기로 고정). 이것이 멈춰도 PC 소리와 화면은 계속 녹음한다. 캡처 큐에서만 바꾼다

    init(writer: TrackWriter) { self.writer = writer }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        switch type {
        case .screen:
            guard stream === (videoStream ?? self.stream) else { return }  // 소리·마이크 쪽 스트림이 내는 작은 그림은 버린다
            // 화면이 바뀌지 않은 프레임(idle)에는 그림이 없다
            guard let info = (CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first,
                  let raw = info[.status] as? Int, SCFrameStatus(rawValue: raw) == .complete else { return }
            pictures += 1
            writer.append(sample, kind: .video)
        case .audio:
            guard stream === self.stream else { return }  // 마이크 스트림이 같이 내는 PC 소리는 버린다
            write(sample, kind: .system, to: writer)
        case .microphone:
            guard stream === micStream else { return }
            write(sample, kind: .mic, to: writer)
        @unknown default: break
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        if stream !== self.stream && stream !== videoStream {  // 마이크 스트림: 마이크만 멈춘다. 기기가 남아 있으면 다시 띄운다
            queue.async {
                guard stream === self.micStream else { return }
                self.micStream = nil
                micWatch?.stopped(error.localizedDescription)
            }
            return
        }
        if let videoStream, stream === videoStream {  // 찍던 창이 닫혔다. 소리는 따로 잡고 있으므로 계속 녹음한다
            screenGone(error.localizedDescription)
            return
        }
        say("[녹화 중단] \(error.localizedDescription)")
        queue.async { self.writer.finish { conclude(self.writer, code: 1) } }
    }
}

/// 찍던 창(앱)이 닫혔다: 사람이 읽는 줄과 기계가 읽는 @screen 줄을 한 번만 낸다. 소리는 계속 녹음한다.
/// 끝낼지는 녹화를 시킨 쪽(앱의 서버)이 정한다: 잠깐 뒤 저절로 끝내고 저장하거나, 사용자가 고르면 계속 녹음한다.
var screenToldGone = false
func screenGone(_ why: String) {
    guard !screenToldGone else { return }
    screenToldGone = true
    say("[화면 중단] \(why) — 소리는 계속 녹음합니다.")
    say("@screen {\"state\": \"gone\"}")
}

/// 찍는 창이 창 목록에 지금 어떻게 보이는가
struct Look {
    var known: Bool     // 전체 목록에 있다. 최소화하거나 숨긴 창도 있고, 없어진 창은 없다
    var shown: Bool     // 지금 화면에 있다(다른 창에 가려진 것도). 최소화·숨김·다른 데스크톱이면 false
    var alpha: Double   // 닫는 움직임이 0으로 만든다. 닫힌 창이 아직 목록에 남아 있을 때 알아보는 데 쓴다
}

var windowFile: String?   // --window-file: 창의 모습을 이 파일에서 읽는다(시험용)
var pictures = 0          // 화면에서 새로 온 그림의 수. 캡처 큐에서만 바꾼다

/// 전체 목록에서 읽는다. 창 번호로 묻는 목록(optionIncludingWindow)은 최소화한 창도 빼고 주므로 닫힌 것과 구별되지 않는다.
/// nil: 지금은 읽을 수 없다
func lookAt(_ window: UInt32) -> Look? {
    if let windowFile {
        guard let data = FileManager.default.contents(atPath: windowFile),
              let now = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        if now["moving"] as? Bool == true { pictures += 1 }
        return Look(known: now["known"] as? Bool ?? true, shown: now["shown"] as? Bool ?? true, alpha: now["alpha"] as? Double ?? 1)
    }
    guard let all = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as? [[String: Any]], !all.isEmpty else { return nil }
    guard let one = all.first(where: { $0[kCGWindowNumber as String] as? UInt32 == window }) else { return Look(known: false, shown: false, alpha: 0) }
    return Look(known: true, shown: one[kCGWindowIsOnscreen as String] as? Bool ?? false, alpha: one[kCGWindowAlpha as String] as? Double ?? 1)
}

/// 찍는 창이 닫혔는지, 최소화됐는지, 찍는 앱이 끝났는지 2초마다 본다. 스트림은 오류를 내지 않고 그림만 끊는다.
/// 닫힘은 두 번 이어서 그럴 때만 말한다: 잘못 말하면 서버가 회의 녹화를 끝낸다.
/// 앱이 닫은 창을 버리지 않고 쥐고 있으면 최소화와 구별되지 않아 hidden이라고 한다. 녹화가 끝나지 않는 쪽으로 틀린다.
var screenTimer: DispatchSourceTimer?
func watchScreen(window: UInt32?, pid: pid_t?, on queue: DispatchQueue, every: Double = 2) {
    var hidden = false, missing = 0, seen = pictures
    let timer = DispatchSource.makeTimerSource(queue: queue)
    timer.schedule(deadline: .now() + every, repeating: every)
    timer.setEventHandler {
        if let window, let look = lookAt(window) {
            let moving = pictures != seen
            seen = pictures
            missing = !look.known || (!look.shown && look.alpha == 0) ? missing + 1 : 0
            if missing >= 2 {
                screenGone("찍던 창이 닫혔습니다")
            } else if missing == 0, look.shown == hidden, look.shown || !moving {   // 보이던 것이 안 보이고 그림도 멈췄거나, 다시 보인다
                hidden = !look.shown
                say(hidden ? "[화면 멈춤] 찍던 창이 화면에 없어 그림이 멈췄습니다(최소화, 숨김, 다른 데스크톱) — 소리는 계속 녹음합니다."
                           : "[화면] 찍던 창이 다시 보입니다 — 그림을 이어 찍습니다.")
                say("@screen {\"state\": \"\(hidden ? "hidden" : "on")\"}")
            }
        }
        if let pid, kill(pid, 0) != 0, errno == ESRCH { screenGone("찍던 앱이 끝났습니다") }
        if screenToldGone { screenTimer?.cancel() }
    }
    timer.resume()
    screenTimer = timer
}

/// 끝내라는 신호(Ctrl-C, 종료 요청, 터미널 창 닫힘)가 오거나 limit초가 지나면 stop을 한 번 부른다.
/// 기다리는 일은 맨 아래 주 스레드의 dispatchMain()이 한다. 여기서 dispatchMain()을 부르면 안 된다
/// (async 함수는 주 스레드가 아닌 곳에서 돌고, 그곳에서 부르면 프로세스가 죽는다).
var stopSources: [DispatchSourceSignal] = []
var stopReady = false  // 끝내라는 신호를 받을 준비가 됐는가
func onStop(after limit: Double? = nil, _ stop: @escaping () -> Void) {
    var stopping = false
    for sig in [SIGINT, SIGTERM, SIGHUP] {
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        source.setEventHandler {
            if stopping { return }
            stopping = true
            stop()
        }
        source.resume()
        stopSources.append(source)
    }
    if let limit, limit > 0 {
        DispatchQueue.main.asyncAfter(deadline: .now() + limit) { kill(getpid(), SIGINT) }
    }
    stopReady = true
}

/// 표준 입력이 닫히면 끝낸다(--stop-on-eof). 녹화를 시킨 프로그램이 죽으면 이어진 입력이 닫히므로, 혼자 남아 계속 녹화하지 않는다.
/// 닫히기 전에 오는 줄로는 트랙을 끄고 켠다(`mute mic`, `unmute system` …). 줄마다 지금 상태를 @mute 한 줄로 답한다(모르는 줄에도).
func stopOnEOF() {
    listening = true
    Thread {
        while let line = readLine() {
            let words = line.split(separator: " ").map(String.init)
            if words.isEmpty { continue }
            if words[0] == "mic", words.count >= 2, let choose = micChoice {   // 기기 ID에는 빈칸이 들어갈 수 있다
                choose(String(line.drop(while: { $0 == " " }).dropFirst(3)).trimmingCharacters(in: .whitespaces))
                continue
            }
            if words.count == 2, words[0] == "mute" || words[0] == "unmute", let kind = Kind(rawValue: words[1]), kind != .video {
                mutes.set(kind, off: words[0] == "mute")
            }
            say(mutes.line())
        }
        for _ in 0..<100 where !stopReady { usleep(100_000) }  // 녹화가 막 시작되는 중이면 마무리할 수 있을 때까지 기다린다
        kill(getpid(), SIGINT)
    }.start()
}

func micStatus() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: return "허용됨"
    case .denied, .restricted: return "거부됨"
    default: return "아직 묻지 않음"
    }
}

let permissionHelp = """
  시스템 설정 → 개인정보 보호 및 보안 → 「화면 및 시스템 오디오 녹음」에서 이 명령을 실행한 앱(터미널 등)을 켜세요.
  켠 뒤에는 그 앱을 완전히 끝냈다가 다시 열어야 적용됩니다. (소리만 녹음할 때도 이 권한이 필요합니다.)
"""

/// 기계가 읽는 한 줄. 안내 흐름(scribe/permissions.py)과 앱이 이 줄로 판정한다.
func permissionsLine(screen: Bool? = nil) -> String {
    var mic: String
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: mic = "granted"
    case .denied, .restricted: mic = "denied"
    default: mic = "unasked"
    }
    if mic != "denied", readInputs()?.list.isEmpty == true { mic = "nodevice" }   // 연결된 마이크가 없다(Windows와 같은 값)
    return "screen=\((screen ?? CGPreflightScreenCaptureAccess()) ? "granted" : "missing") mic=\(mic)"
}

func check() -> Never {
    say("[권한] 화면 및 시스템 오디오 녹음: \(CGPreflightScreenCaptureAccess() ? "허용됨" : "허용 안 됨")")
    say("[권한] 마이크: \(micStatus())")
    let now = readInputs() ?? Inputs()
    say("[입력] " + (now.list.isEmpty ? "연결된 마이크가 없습니다. 마이크 없이 녹화하면 PC 소리만 담깁니다."
        : now.list.map { $0.name + ($0.id == now.defaultID ? " (기본)" : "") + ($0.virtual ? " (가상 장치)" : "") }.joined(separator: ", ")))
    if !CGPreflightScreenCaptureAccess() { say(permissionHelp) }
    exit(CGPreflightScreenCaptureAccess() ? 0 : 2)
}

// MARK: - 고른 것 표시 (고르는 화면에서)

let flashUsage = "사용법: scribe-record --flash window <번호> | app <앱 식별자> | display [<번호>] [--dry-run]"

/// 고른 모니터·창·앱의 자리(CG 좌표: 주 화면의 왼쪽 위가 0, 아래로 +). 창은 위치만 읽고 내용은 읽지 않는다(권한이 필요 없다).
/// 화면에 보이는 것이 없으면(최소화, 다른 데스크톱, 없는 번호) 빈 목록.
func flashFrames(kind: String, id: String?) -> [CGRect] {
    switch kind {
    case "display":
        var display = CGMainDisplayID()
        if let id {
            guard let n = UInt32(id) else { fail(flashUsage, code: 64) }
            display = n
        }
        var ids = [CGDirectDisplayID](repeating: 0, count: 32)
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(32, &ids, &count) == .success, ids.prefix(Int(count)).contains(display) else { return [] }
        return [CGDisplayBounds(display)]
    case "window":
        guard let id, let n = UInt32(id) else { fail(flashUsage, code: 64) }
        return windowFrames(CGWindowListCopyWindowInfo([.optionIncludingWindow], CGWindowID(n))) {
            ($0[kCGWindowNumber as String] as? NSNumber)?.uint32Value == n
        }
    case "app":
        guard let id, !id.isEmpty else { fail(flashUsage, code: 64) }
        let owners = Set(NSRunningApplication.runningApplications(withBundleIdentifier: id).map(\.processIdentifier))
        if owners.isEmpty { return [] }
        return windowFrames(CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)) {
            guard let pid = ($0[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value, owners.contains(pid) else { return false }
            return ($0[kCGWindowLayer as String] as? NSNumber)?.intValue == 0
        }
    default:
        fail(flashUsage, code: 64)
    }
}

/// 창 목록에서 keep이 고른 것 가운데 화면에 보이고 너무 작지 않은 것의 자리 (고를 수 있는 창의 기준과 같다)
func windowFrames(_ list: CFArray?, _ keep: ([String: Any]) -> Bool) -> [CGRect] {
    ((list as? [[String: Any]]) ?? []).compactMap { info in
        guard keep(info), (info[kCGWindowIsOnscreen as String] as? NSNumber)?.boolValue == true,
              let bounds = info[kCGWindowBounds as String] as? NSDictionary,
              let rect = CGRect(dictionaryRepresentation: bounds as CFDictionary),
              rect.width >= 120, rect.height >= 90 else { return nil }
        return rect
    }
}

/// CG 좌표(주 화면의 왼쪽 위가 0, 아래로 +) → Cocoa 좌표(주 화면의 왼쪽 아래가 0, 위로 +)
func cocoa(_ rect: CGRect) -> CGRect {
    let top = CGDisplayBounds(CGMainDisplayID()).height
    return CGRect(x: rect.minX, y: top - rect.maxY, width: rect.width, height: rect.height)
}

/// 둘레에 테두리를 그리는 창 하나. 마우스를 받지 않고, 앞으로 나서지 않고(포커스를 뺏지 않는다), 화면 공유·녹화에는 빠진다.
@MainActor
func border(_ frame: CGRect) -> NSWindow {
    let window = NSWindow(contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
    window.isOpaque = false
    window.backgroundColor = .clear
    window.hasShadow = false
    window.ignoresMouseEvents = true
    window.level = .screenSaver
    window.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
    window.sharingType = .none
    window.isReleasedWhenClosed = false
    let view = NSView(frame: NSRect(origin: .zero, size: frame.size))
    view.wantsLayer = true
    view.layer?.borderWidth = 6
    view.layer?.cornerRadius = 8
    view.layer?.borderColor = NSColor.systemBlue.cgColor
    view.layer?.backgroundColor = NSColor.systemBlue.withAlphaComponent(0.12).cgColor
    window.contentView = view
    window.setFrame(frame, display: true)
    window.orderFrontRegardless()
    return window
}

/// 고른 것의 둘레에 테두리를 세 번 깜빡이고(약 1.8초) 끝낸다. 보이는 것이 없으면 그리지 않고 3으로 끝낸다.
@MainActor
func flash(kind: String, id: String?, dryRun: Bool) -> Never {
    let frames = flashFrames(kind: kind, id: id).map(cocoa)
    if frames.isEmpty { fail("화면에 보이는 것이 없어 표시하지 않았습니다.", code: 3) }
    if dryRun {
        say("@flash [" + frames.map { "[\(Int($0.minX)), \(Int($0.minY)), \(Int($0.width)), \(Int($0.height))]" }.joined(separator: ", ") + "]")
        exit(0)
    }
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)   // Dock에 나타나지 않는다
    let borders = frames.map(border)
    var step = 0
    Timer.scheduledTimer(withTimeInterval: 0.3, repeats: true) { _ in
        MainActor.assumeIsolated {
            step += 1
            if step >= 6 { exit(0) }
            borders.forEach { $0.alphaValue = step % 2 == 0 ? 1 : 0 }
        }
    }
    app.run()
    exit(0)
}

// MARK: - 녹화 대상

/// 화면에 담을 것과 소리의 범위. 아무것도 주지 않으면 주 화면 전체 + 이 Mac의 소리 전부.
struct Target {
    var display: UInt32?
    var window: UInt32?
    var app: String?
    var audioApp: String?
    var separate: Bool { window != nil || app != nil || audioApp != nil }  // 소리와 화면을 따로 잡아야 하는가
}

func targetsJSON(displays: [[String: Any]], apps: [[String: Any]], windows: [[String: Any]]) -> String {
    let data = try! JSONSerialization.data(withJSONObject: ["displays": displays, "apps": apps, "windows": windows,
                                                            "flash": true],   // 고른 것을 화면에 깜빡여 보일 수 있다 (--flash)
                                           options: [.sortedKeys])
    return String(data: data, encoding: .utf8)!
}

/// 고를 수 있는 창: 보통 창(layer 0)이고 제목이 있고 너무 작지 않은 것. 이 프로그램 자신의 것은 뺀다.
func listTargets() async -> Never {
    guard CGPreflightScreenCaptureAccess() else {
        fail("화면 및 시스템 오디오 녹음 권한이 없습니다.\n" + permissionHelp, code: 2)
    }
    do {
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
        let me = ProcessInfo.processInfo.processIdentifier
        var apps: [String: String] = [:]
        var windows: [[String: Any]] = []
        for w in content.windows {
            guard let app = w.owningApplication, app.processID != me, !app.bundleIdentifier.isEmpty,
                  w.windowLayer == 0, w.frame.width >= 120, w.frame.height >= 90,
                  let title = w.title, !title.isEmpty else { continue }
            apps[app.bundleIdentifier] = app.applicationName
            windows.append(["id": Int(w.windowID), "title": title, "bundle": app.bundleIdentifier, "app": app.applicationName,
                            "width": Int(w.frame.width), "height": Int(w.frame.height), "on_screen": w.isOnScreen])
        }
        let displays: [[String: Any]] = content.displays.map {
            ["id": Int($0.displayID), "width": $0.width, "height": $0.height, "main": $0.displayID == CGMainDisplayID()]
        }
        say(targetsJSON(displays: displays, apps: apps.keys.sorted().map { ["bundle": $0, "name": apps[$0]!] }, windows: windows))
        exit(0)
    } catch {
        fail("녹화 대상을 읽지 못했습니다: \(error.localizedDescription)")
    }
}

/// 가로 최대 1920, 짝수로 맞춘 크기 (점 단위 크기를 두 배 해서 본다)
func videoSize(width: Double, height: Double) -> (width: Int, height: Int) {
    let scale = min(1.0, 1920.0 / max(width * 2, 2))
    return (max(2, Int(width * 2 * scale) / 2 * 2), max(2, Int(height * 2 * scale) / 2 * 2))
}

/// 마이크만 받는 스트림. 고른 기기로 고정한다(기본 입력이 바뀌어도 따라가지 않는다). PC 소리 쪽과 설정을 같게 두고
/// 그 스트림이 같이 내는 PC 소리와 작은 그림은 버린다.
func makeMicStream(device: String, display: SCDisplay, capture: Capture) throws -> SCStream {
    let config = SCStreamConfiguration()
    config.capturesAudio = true
    config.excludesCurrentProcessAudio = true
    config.sampleRate = 48_000
    config.channelCount = 1
    config.captureMicrophone = true
    config.microphoneCaptureDeviceID = device
    config.width = 2
    config.height = 2
    config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
    config.queueDepth = 6
    let stream = SCStream(filter: SCContentFilter(display: display, excludingWindows: []), configuration: config, delegate: capture)
    try stream.addStreamOutput(capture, type: .screen, sampleHandlerQueue: capture.queue)
    try stream.addStreamOutput(capture, type: .audio, sampleHandlerQueue: capture.queue)
    try stream.addStreamOutput(capture, type: .microphone, sampleHandlerQueue: capture.queue)
    return stream
}

/// 끊긴 동안(또는 더 담지 않게 된 뒤) 마이크 트랙을 PC 소리가 끝난 곳까지 무음으로 채운다. 1초마다 부른다.
func fillQuietMic(_ w: TrackWriter) {
    guard let watch = micWatch, let end = w.end(.system) else { return }
    if watch.state != "on" { return w.fill(.mic, until: end) }
    // 켜져 있는데 첫 소리가 아직이다. 빈 트랙이 있으면 10초마다의 쓰기가 닫히지 않는다. 막 오는 소리와 겹치지 않게 1초 앞까지만 채운다
    if !w.hasHeard(.mic) { w.fill(.mic, until: end - CMTime(seconds: 1, preferredTimescale: 600)) }
}

func record(url: URL, video: Bool, mic wantMic: Bool, device: String?, limit: Double?, target: Target) async {
    if !CGPreflightScreenCaptureAccess() {
        CGRequestScreenCaptureAccess()  // macOS가 한 번 묻는다
        fail("화면 및 시스템 오디오 녹음 권한이 없습니다.\n" + permissionHelp, code: 2)
    }
    var mic = wantMic
    if mic, AVCaptureDevice.authorizationStatus(for: .audio) != .authorized {
        mic = await AVCaptureDevice.requestAccess(for: .audio)
        if !mic { say("[마이크] 권한이 없어 마이크 없이 녹화합니다. (시스템 설정 → 개인정보 보호 및 보안 → 마이크)") }
    }
    if mic {   // 녹음할 기기를 지금 정해 고정한다. 연결된 마이크가 없으면 PC 소리만 녹음한다
        let watch = MicWatch(now: readInputs() ?? Inputs(), chosen: device)
        micWatch = watch
        mic = watch.pinned != nil
        if mic, levels != nil {   // 다른 마이크의 크기도 잰다(그 뒤로는 1초마다 맞춘다)
            otherMics = OtherMics(pretend: false)
            otherMics?.follow(readInputs() ?? Inputs(), except: watch.pinned?.id)
        }
    }
    mutes.only(mic ? [.system, .mic] : [.system])
    do {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        guard let main = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else {
            fail("녹화할 화면을 찾지 못했습니다.")
        }
        var display = main
        if let id = target.display {
            guard let chosen = content.displays.first(where: { $0.displayID == id }) else { fail("그 모니터를 찾지 못했습니다: \(id)", code: 3) }
            display = chosen
        }
        func running(_ bundle: String) -> SCRunningApplication {
            guard let app = content.applications.first(where: { $0.bundleIdentifier == bundle }) else {
                fail("그 앱이 실행 중이 아닙니다: \(bundle)", code: 3)
            }
            return app
        }

        // 소리 쪽 설정. 화면을 따로 잡지 않을 때는 이 스트림이 화면도 낸다.
        let config = SCStreamConfiguration()
        config.capturesAudio = true
        config.excludesCurrentProcessAudio = true
        config.sampleRate = 48_000
        config.channelCount = 1
        config.queueDepth = 6
        var size = (width: 2, height: 2)
        var filter = SCContentFilter(display: display, excludingWindows: [])
        var videoFilter: SCContentFilter?
        var what = "화면"

        if target.separate {
            // 소리: 이 Mac의 소리 전부이거나 앱 하나. 작은 그림을 1초에 한 장만 받는다(쓰지 않는다)
            if let bundle = target.audioApp {
                filter = SCContentFilter(display: main, including: [running(bundle)], exceptingWindows: [])
            } else {
                filter = SCContentFilter(display: main, excludingWindows: [])
            }
            config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
            if video {
                if let id = target.window {
                    guard let window = content.windows.first(where: { $0.windowID == id }) else {
                        fail("그 창을 찾지 못했습니다(닫혔을 수 있습니다): \(id)", code: 3)
                    }
                    videoFilter = SCContentFilter(desktopIndependentWindow: window)
                    size = videoSize(width: Double(window.frame.width), height: Double(window.frame.height))
                    what = "창 하나"
                } else if let bundle = target.app {
                    videoFilter = SCContentFilter(display: display, including: [running(bundle)], exceptingWindows: [])
                    size = videoSize(width: Double(display.width), height: Double(display.height))
                    what = "앱 하나"
                } else {
                    videoFilter = SCContentFilter(display: display, excludingWindows: [])
                    size = videoSize(width: Double(display.width), height: Double(display.height))
                }
            }
        } else if video {
            size = videoSize(width: Double(display.width), height: Double(display.height))
            config.minimumFrameInterval = CMTime(value: 1, timescale: 5)
            config.showsCursor = true
        } else {
            config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        }
        config.width = videoFilter == nil ? size.width : 2
        config.height = videoFilter == nil ? size.height : 2

        var wanted: Set<Kind> = [.system]
        if video { wanted.insert(.video) }
        if mic { wanted.insert(.mic) }
        let capture = Capture(writer: try TrackWriter(url: url, wanted: wanted, videoSize: size))
        let stream = SCStream(filter: filter, configuration: config, delegate: capture)
        try stream.addStreamOutput(capture, type: .screen, sampleHandlerQueue: capture.queue)
        try stream.addStreamOutput(capture, type: .audio, sampleHandlerQueue: capture.queue)
        capture.stream = stream
        if mic, let watch = micWatch, let pinned = watch.pinned {
            capture.micStream = try makeMicStream(device: pinned.id, display: main, capture: capture)
            watch.halt = { [capture] in   // 캡처 큐에서 불린다
                guard let old = capture.micStream else { return }
                capture.micStream = nil
                Task { try? await old.stopCapture() }
            }
            watch.resume = { [capture] input in
                Task {
                    do {
                        let fresh = try makeMicStream(device: input.id, display: main, capture: capture)
                        capture.queue.sync { capture.micStream = fresh }
                        try await fresh.startCapture()
                    } catch {
                        capture.queue.async { if capture.micStream != nil { capture.micStream = nil; micWatch?.stopped(error.localizedDescription) } }
                    }
                }
            }
            // 녹음 중에 고른 기기로 바꾼다: 새 기기를 먼저 띄우고, 뜬 뒤에 옛 기기를 끈다. 못 띄우면 옛 기기로 그대로 녹음한다.
            // 새 스트림이 바꾸기 전에 낸 소리는 버려진다(micStream이 아니다). 사이의 빈 시간은 다음 소리를 쓸 때 무음으로 채운다.
            watch.swap = { [capture] input in   // 캡처 큐에서 불린다
                Task {
                    do {
                        let fresh = try makeMicStream(device: input.id, display: main, capture: capture)
                        try await fresh.startCapture()
                        let old = capture.queue.sync { () -> SCStream? in
                            let old = capture.micStream
                            capture.micStream = fresh
                            micWatch?.switched(to: input)
                            return old
                        }
                        try? await old?.stopCapture()
                    } catch {
                        capture.queue.async { micWatch?.switchFailed(input, error.localizedDescription) }
                    }
                }
            }
            micChoice = { [capture] id in capture.queue.async { micWatch?.choose(id) } }
        }

        var videoStream: SCStream?
        if let videoFilter {  // 화면은 소리와 따로: 창이 닫히거나 최소화돼도 소리 녹음이 끊기지 않게
            let picture = SCStreamConfiguration()
            picture.capturesAudio = false
            picture.width = size.width
            picture.height = size.height
            picture.scalesToFit = true
            picture.minimumFrameInterval = CMTime(value: 1, timescale: 5)
            picture.showsCursor = true
            picture.queueDepth = 6
            let second = SCStream(filter: videoFilter, configuration: picture, delegate: capture)
            try second.addStreamOutput(capture, type: .screen, sampleHandlerQueue: capture.queue)
            capture.videoStream = second
            videoStream = second
        }
        try await stream.startCapture()
        try await videoStream?.startCapture()
        if let micStream = capture.micStream {
            do {
                try await micStream.startCapture()
            } catch {   // 마이크만 못 띄웠다: PC 소리는 녹음한다. 기기가 남아 있으면 다음 확인 때 다시 띄운다
                capture.queue.sync {
                    capture.micStream = nil
                    micWatch?.stopped(error.localizedDescription)
                }
            }
        }

        levels?.start(on: capture.queue)
        if video, target.window != nil || target.app != nil {
            let pid = target.app.flatMap { bundle in content.applications.first { $0.bundleIdentifier == bundle }?.processID }
            watchScreen(window: target.window, pid: pid, on: capture.queue)
        }
        let sound = target.audioApp == nil ? "소리" : "앱 하나의 소리"
        say("[녹화 중] \(video ? "\(what) + \(sound)" : (target.audioApp == nil ? "소리만" : sound))\(mic ? " + 마이크" : "") — 끝내려면 Ctrl-C")
        say("  상대에게는 녹화 알림이 가지 않습니다. 녹음한다고 먼저 알리세요.")
        say("  \(url.path)")
        if listening { say(mutes.line()) }   // 녹음 중에 끄고 켤 수 있다는 것과 지금 상태

        onStop(after: limit) {
            Task {
                try? await videoStream?.stopCapture()
                try? await stream.stopCapture()
                let mic = capture.queue.sync { () -> SCStream? in
                    micWatch?.stop()
                    otherMics?.stop()
                    defer { capture.micStream = nil }
                    return capture.micStream
                }
                try? await mic?.stopCapture()
                capture.queue.async {
                    levels?.stop()
                    capture.writer.finish { conclude(capture.writer) }
                }
            }
        }
        capture.queue.async {   // 끝내라는 신호를 받을 준비를 한 뒤에
            micWatch?.announce(human: true)
            micWatch?.start(on: capture.queue) { fillQuietMic(capture.writer) }
        }
    } catch {
        fail("녹화를 시작하지 못했습니다: \(error.localizedDescription)")
    }
}

// MARK: - 녹화 전 소리 확인 (--listen)
// 파일을 만들지 않고 듣기만 한다. 0.2초마다 크기를 내고, 입력 줄 tone(시험 소리) · keep(마이크를 녹음해 들려준다)에 답한다.
// Windows(recorder/win/scribe_record.py의 listen)와 같은 약속이다. Mac은 기기와 상관없이 PC 소리를 다 담으므로 출력 기기를 고르지 않는다.
// 마이크 권한을 묻지 않는다: 이미 허용된 때만 마이크를 듣는다(서버도 허용됐을 때만 마이크를 듣게 한다).

let listenEvery = 0.2   // 크기를 내는 간격 (초)

/// 시험 소리: 두 음(660Hz, 880Hz) 0.8초. 끝을 부드럽게 줄여 딸깍 소리가 나지 않게 (Windows와 같다)
func chime(rate: Double) -> [Float] {
    (0..<Int(rate * 0.8)).map { i in
        let t = Double(i) / rate
        let local = t < 0.4 ? t : t - 0.4
        let fade = min(1, max(0, min(local / 0.01, (0.4 - local) / 0.08)))
        return Float(0.3 * sin(2 * Double.pi * (t < 0.4 ? 660 : 880) * t) * fade)
    }
}

/// 32비트 실수 PCM 샘플의 첫 채널 값들과 표본화 주파수. 다른 형식이면 nil
func floats(of sample: CMSampleBuffer) -> (values: [Float], rate: Double)? {
    guard let format = CMSampleBufferGetFormatDescription(sample),
          let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(format)?.pointee,
          asbd.mFormatID == kAudioFormatLinearPCM, asbd.mFormatFlags & kAudioFormatFlagIsFloat != 0, asbd.mBitsPerChannel == 32,
          let block = CMSampleBufferGetDataBuffer(sample) else { return nil }
    var length = 0
    var pointer: UnsafeMutablePointer<Int8>?
    guard CMBlockBufferGetDataPointer(block, atOffset: 0, lengthAtOffsetOut: &length, totalLengthOut: nil, dataPointerOut: &pointer) == kCMBlockBufferNoErr,
          let pointer, length >= 4 else { return nil }
    let interleaved = asbd.mFormatFlags & kAudioFormatFlagIsNonInterleaved == 0
    let step = interleaved ? max(1, Int(asbd.mChannelsPerFrame)) : 1
    let count = interleaved ? length / 4 / step : min(length / 4, CMSampleBufferGetNumSamples(sample))
    var values = [Float](repeating: 0, count: count)
    pointer.withMemoryRebound(to: Float.self, capacity: length / 4) { p in
        for i in 0..<count { values[i] = p[i * step] }
    }
    return (values, asbd.mSampleRate)
}

/// 소리를 내는 곳. 다 내면 done을 (아무 스레드에서) 부른다
protocol Speaker: AnyObject {
    func play(_ values: [Float], rate: Double, done: @escaping () -> Void) throws
}

/// 이 Mac의 기본 출력으로 낸다. 입력 쪽(inputNode)은 건드리지 않는다: 마이크 권한과 상관없다
final class MacSpeaker: Speaker {
    private let engine = AVAudioEngine()
    private let node = AVAudioPlayerNode()
    private var format: AVAudioFormat?

    func play(_ values: [Float], rate: Double, done: @escaping () -> Void) throws {
        guard let wanted = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1),
              let buffer = AVAudioPCMBuffer(pcmFormat: wanted, frameCapacity: AVAudioFrameCount(max(1, values.count))) else {
            throw NSError(domain: "scribe", code: 1, userInfo: [NSLocalizedDescriptionKey: "소리를 내지 못했습니다."])
        }
        if format != wanted {
            engine.stop()
            if format == nil { engine.attach(node) } else { engine.disconnectNodeOutput(node) }
            engine.connect(node, to: engine.mainMixerNode, format: wanted)
            format = wanted
        }
        if !engine.isRunning { try engine.start() }
        buffer.frameLength = AVAudioFrameCount(values.count)
        values.withUnsafeBufferPointer { src in
            if let base = src.baseAddress { buffer.floatChannelData![0].update(from: base, count: values.count) }
        }
        node.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { _ in done() }
        node.play()
    }
}

/// --dry-run: 장치를 열지 않는다. 마이크는 880Hz, PC 소리는 낸 소리만 들린다(Windows의 DryRoom과 같다)
final class DryRoom: Speaker {
    static let rate = 48_000.0
    private var waiting: [Float] = []
    private var done: [() -> Void] = []

    func play(_ values: [Float], rate: Double, done: @escaping () -> Void) throws {
        if rate == DryRoom.rate {
            waiting += values
        } else {   // 가장 가까운 표본으로 맞춘다 (시험에는 이것으로 넉넉하다)
            let n = Int((Double(values.count) * DryRoom.rate / rate).rounded())
            waiting += (0..<n).map { values[min(values.count - 1, Int(Double($0) * rate / DryRoom.rate))] }
        }
        self.done.append(done)
    }

    /// 지나간 frames만큼 PC 소리로 들린 것. 다 냈으면 done을 부른다
    func heard(frames: Int) -> [Float] {
        let take = min(frames, waiting.count)
        let out = Array(waiting.prefix(take)) + [Float](repeating: 0, count: frames - take)
        waiting.removeFirst(take)
        if waiting.isEmpty, !done.isEmpty {
            let finished = done
            done = []
            finished.forEach { $0() }
        }
        return out
    }
}

final class Listener: NSObject, SCStreamOutput, SCStreamDelegate, AVCaptureAudioDataOutputSampleBufferDelegate {
    let queue = DispatchQueue(label: "scribe-listen")
    private var names: [Kind: String] = [:]   // 듣는 쪽과 그 이름. 열지 못한 쪽은 없다
    private var tops: [Kind: Float] = [:]
    private var tick = 0
    private var state: String?          // tone | keep | playing
    private var kept: [Float] = []
    private var keptRate = DryRoom.rate
    private let keepSeconds: Double
    private var speaker: Speaker?
    private var dry: DryRoom?
    private var timers: [DispatchSourceTimer] = []
    private var stream: SCStream?
    private var session: AVCaptureSession?

    init(keepSeconds: Double) { self.keepSeconds = keepSeconds }

    func start(mic: Input?, dryRun: Bool) async {
        if dryRun {
            let room = DryRoom()
            dry = room
            speaker = room
            names[.system] = "자체 시험 스피커"
            if let mic { names[.mic] = mic.name }
        } else {
            speaker = MacSpeaker()
            if CGPreflightScreenCaptureAccess(), await openSystem() { names[.system] = "이 Mac의 소리" }   // 권한이 없으면 묻지 않고 빼 둔다
            if let mic, AVCaptureDevice.authorizationStatus(for: .audio) == .authorized, openMic(mic) { names[.mic] = mic.name }
        }
        queue.sync {
            let line: [String: Any] = ["mic": names[.mic] ?? NSNull(), "system": names[.system] ?? NSNull()]
            say("@listen " + String(data: try! JSONSerialization.data(withJSONObject: line, options: [.sortedKeys]), encoding: .utf8)!)
            every(listenEvery) { [self] in report() }
            if let room = dry {
                var phase = 0
                every(0.02) { [self] in   // 0.02초마다 흉내 낸 소리가 들어온다
                    let frames = Int(DryRoom.rate * 0.02)
                    if names[.mic] != nil {
                        let wave = (0..<frames).map { Float(0.3 * sin(2 * Double.pi * 880 * Double(phase + $0) / DryRoom.rate)) }
                        take(wave, kind: .mic, rate: DryRoom.rate)
                    }
                    phase += frames
                    take(room.heard(frames: frames), kind: .system, rate: DryRoom.rate)
                }
            }
        }
    }

    private func every(_ seconds: Double, _ work: @escaping () -> Void) {
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + seconds, repeating: seconds)
        timer.setEventHandler(handler: work)
        timer.resume()
        timers.append(timer)
    }

    private func openSystem() async -> Bool {
        guard let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false),
              let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else { return false }
        let config = SCStreamConfiguration()
        config.capturesAudio = true
        config.excludesCurrentProcessAudio = false   // 시험 소리가 PC 소리 막대에 잡히게 한다
        config.sampleRate = 48_000
        config.channelCount = 1
        config.width = 2
        config.height = 2
        config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        let stream = SCStream(filter: SCContentFilter(display: display, excludingWindows: []), configuration: config, delegate: self)
        do {
            try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
            try stream.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
            try await stream.startCapture()
        } catch {
            return false
        }
        self.stream = stream
        return true
    }

    private func openMic(_ input: Input) -> Bool {
        guard let device = AVCaptureDevice(uniqueID: input.id), let source = try? AVCaptureDeviceInput(device: device) else { return false }
        let session = AVCaptureSession()
        let output = AVCaptureAudioDataOutput()
        output.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVLinearPCMIsFloatKey: true, AVLinearPCMBitDepthKey: 32,
                                AVLinearPCMIsNonInterleaved: false, AVNumberOfChannelsKey: 1]
        output.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddInput(source), session.canAddOutput(output) else { return false }
        session.addInput(source)
        session.addOutput(output)
        session.startRunning()
        self.session = session
        return true
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, let got = floats(of: sample) else { return }
        take(got.values, kind: .system, rate: got.rate)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        queue.async { [self] in names[.system] = nil }   // PC 소리를 더 듣지 못한다: 막대를 비운다
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let got = floats(of: sample) else { return }
        take(got.values, kind: .mic, rate: got.rate)
    }

    /// 들어온 소리 (큐에서만)
    private func take(_ values: [Float], kind: Kind, rate: Double) {
        var top: Float = 0
        values.withUnsafeBufferPointer { if let base = $0.baseAddress { vDSP_maxmgv(base, 1, &top, vDSP_Length(values.count)) } }
        tops[kind] = max(tops[kind] ?? 0, top)
        if kind == .mic, state == "keep" {
            kept += values
            keptRate = rate
        }
    }

    private func report() {
        tick += 1
        func db(_ kind: Kind) -> String {
            guard names[kind] != nil else { return "null" }   // 듣지 않는 쪽
            return String(format: "%.1f", max(-120, 20 * log10(Double(max(tops[kind] ?? 0, 1e-6)))))
        }
        say("@level {\"t\": \(String(format: "%.1f", Double(tick) * listenEvery)), \"system\": \(db(.system)), \"mic\": \(db(.mic))}")
        tops = [:]
    }

    private func told(_ state: String, error: String? = nil) {
        var line: [String: Any] = ["state": state]
        if let error { line["error"] = error }
        say("@play " + String(data: try! JSONSerialization.data(withJSONObject: line, options: [.sortedKeys]), encoding: .utf8)!)
    }

    /// 입력 줄 tone · keep
    func ask(_ what: String) {
        queue.async { [self] in
            if let state { return told(state, error: "이미 하는 중입니다.") }
            if what == "keep", names[.mic] == nil { return told("done", error: "마이크가 없습니다.") }
            if what == "tone" {
                state = "tone"
                guard play(chime(rate: DryRoom.rate), rate: DryRoom.rate) else { return }
                told("tone")
                return
            }
            state = "keep"
            kept = []
            told("keep")
            queue.asyncAfter(deadline: .now() + keepSeconds) { [self] in
                guard state == "keep" else { return }
                state = "playing"
                told("playing")
                if kept.isEmpty { state = nil; return told("done") }
                _ = play(kept, rate: keptRate)
            }
        }
    }

    /// 소리를 낸다. 다 내면 done을 알린다. 내지 못하면 알리고 false (큐에서만)
    private func play(_ values: [Float], rate: Double) -> Bool {
        do {
            try speaker?.play(values, rate: rate) { [self] in
                queue.async { [self] in
                    state = nil
                    told("done")
                }
            }
            return true
        } catch {
            state = nil
            told("done", error: error.localizedDescription.isEmpty ? "소리를 내지 못했습니다." : error.localizedDescription)
            return false
        }
    }
}

let listenUsage = "사용법: scribe-record --listen [--no-mic | --mic-device 기기ID] [--keep-seconds N] [--dry-run]"

func listen(mic wantMic: Bool, device: String?, dryRun: Bool, keepSeconds: Double) async {
    if dryRun, inputsFile == nil {   // 이 Mac의 기기와 상관없이 늘 같게 돈다
        builtinInputs = Inputs(list: [Input(id: "selftest", name: "자체 시험 마이크", virtual: false)], defaultID: "selftest")
    }
    let now = readInputs() ?? Inputs()
    let mic = wantMic ? (now.find(device) ?? now.defaultInput ?? now.list.first) : nil
    let listener = Listener(keepSeconds: keepSeconds)
    await listener.start(mic: mic, dryRun: dryRun)
    Thread {
        while let line = readLine() {
            let word = line.trimmingCharacters(in: .whitespaces)
            if word == "tone" || word == "keep" { listener.ask(word) }
        }
        exit(0)   // 입력이 닫히면 끝난다
    }.start()
    activeListener = listener
}

var activeListener: Listener?   // 듣는 동안 붙들어 둔다

// MARK: - 자체 시험 (캡처 권한 없이 파일 쓰기만)

func tone(rate: Double, frames: Int, from startFrame: Int64, freq: Double, offset: CMTime) -> CMSampleBuffer {
    let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)!
    let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames))!
    pcm.frameLength = AVAudioFrameCount(frames)
    let p = pcm.floatChannelData![0]
    for i in 0..<frames { p[i] = Float(0.3 * sin(2 * Double.pi * freq * Double(startFrame + Int64(i)) / rate)) }
    var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: CMTimeScale(rate)),
                                    presentationTimeStamp: offset + CMTime(value: startFrame, timescale: CMTimeScale(rate)),
                                    decodeTimeStamp: .invalid)
    var sample: CMSampleBuffer?
    CMSampleBufferCreate(allocator: kCFAllocatorDefault, dataBuffer: nil, dataReady: false, makeDataReadyCallback: nil,
                         refcon: nil, formatDescription: format.formatDescription, sampleCount: frames,
                         sampleTimingEntryCount: 1, sampleTimingArray: &timing, sampleSizeEntryCount: 0,
                         sampleSizeArray: nil, sampleBufferOut: &sample)
    CMSampleBufferSetDataBufferFromAudioBufferList(sample!, blockBufferAllocator: kCFAllocatorDefault,
                                                   blockBufferMemoryAllocator: kCFAllocatorDefault, flags: 0,
                                                   bufferList: pcm.audioBufferList)
    return sample!
}

func picture(width: Int, height: Int, shade: UInt8, at time: CMTime) -> CMSampleBuffer {
    var pixels: CVPixelBuffer?
    CVPixelBufferCreate(kCFAllocatorDefault, width, height, kCVPixelFormatType_32BGRA,
                        [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &pixels)
    CVPixelBufferLockBaseAddress(pixels!, [])
    memset(CVPixelBufferGetBaseAddress(pixels!), Int32(shade), CVPixelBufferGetDataSize(pixels!))
    CVPixelBufferUnlockBaseAddress(pixels!, [])
    var format: CMVideoFormatDescription?
    CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: pixels!, formatDescriptionOut: &format)
    var timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 5), presentationTimeStamp: time, decodeTimeStamp: .invalid)
    var sample: CMSampleBuffer?
    CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: pixels!, formatDescription: format!,
                                             sampleTiming: &timing, sampleBufferOut: &sample)
    return sample!
}

/// 자체 시험의 0.1초 분량을 넣는다.
func feed(_ w: TrackWriter, tick: Int, video: Bool, size: (width: Int, height: Int), base: CMTime) {
    let t = Double(tick) / 10
    if video, tick % 2 == 0, t < stillAfter { w.append(picture(width: size.width, height: size.height, shade: UInt8(tick * 4 % 256), at: base + CMTime(seconds: t, preferredTimescale: 600)), kind: .video) }
    let system = tone(rate: 48_000, frames: 4800, from: Int64(tick) * 4800, freq: (silentSystem || t >= 3) ? 0 : 440, offset: base)
    write(system, kind: .system, to: w)
    let per = Int(micRate / 10)
    if selftestMic, t >= micFrom {
        write(tone(rate: micRate, frames: per, from: Int64(tick) * Int64(per), freq: 880, offset: base), kind: .mic, to: w)
    }
}

final class Counter { var value = 0 }
var micRate = 44_100.0  // 자체 시험의 마이크 표본화 주파수 (--mic-rate)
var silentSystem = false  // 자체 시험에서 PC 소리를 무음으로 (--silent-system)
var stillAfter = Double.infinity  // 자체 시험에서 이 초부터 화면이 멈춘 것처럼: 새 그림이 오지 않는다 (--still-after)
var micFrom = 0.5         // 자체 시험에서 마이크의 첫 소리가 오는 때(초) (--mic-from)
var selftestMic = true    // 자체 시험에서 마이크 트랙을 넣을지 (--no-mic이면 뺀다)

/// 만든 소리를 실제 시간으로 넣다가, 끝내라는 신호가 오면 실제 녹화와 같은 길로 마무리한다. (캡처만 빼고 녹화와 같다)
func selftestLive(url: URL, video: Bool, device: String?, limit: Double?) async {
    let size = (width: 640, height: 360)
    if selftestMic {   // 실제 녹화처럼 기기를 정해 고정하고 지켜본다. 빠지면 마이크 소리를 멈추고, 돌아오면 그 기기의 주파수로 잇는다
        let watch = MicWatch(now: readInputs() ?? Inputs(), chosen: device)
        let rate = micRate
        micWatch = watch
        selftestMic = watch.pinned != nil
        if let pinned = watch.pinned { micRate = pinned.rate ?? rate }
        if watch.pinned != nil, levels != nil {
            otherMics = OtherMics(pretend: true)
            otherMics?.follow(readInputs() ?? Inputs(), except: watch.pinned?.id)
        }
        watch.halt = { selftestMic = false }
        watch.resume = { input in
            micRate = input.rate ?? rate
            selftestMic = true
        }
        watch.swap = { input in   // 자체 시험의 큐에서 불린다
            if input.fails { return watch.switchFailed(input, "자체 시험: 이 기기로는 바꾸지 못하게 해 두었습니다.") }
            micRate = input.rate ?? rate
            selftestMic = true
            watch.switched(to: input)
        }
    }
    var wanted: Set<Kind> = selftestMic ? [.system, .mic] : [.system]
    if video { wanted.insert(.video) }
    guard let w = try? TrackWriter(url: url, wanted: wanted, videoSize: size) else { fail("파일을 만들지 못했습니다: \(url.path)") }
    let queue = DispatchQueue(label: "scribe-record")
    let base = CMTime(seconds: 1000, preferredTimescale: 48_000)
    let tick = Counter()
    let timer = DispatchSource.makeTimerSource(queue: queue)
    timer.schedule(deadline: .now(), repeating: .milliseconds(100))
    timer.setEventHandler {
        feed(w, tick: tick.value, video: video, size: size, base: base)
        tick.value += 1
    }
    mutes.only(selftestMic ? [.system, .mic] : [.system])
    if micWatch != nil { micChoice = { id in queue.async { micWatch?.choose(id) } } }
    timer.resume()
    levels?.start(on: queue)
    say("[녹화 중] 자체 시험 — 끝내려면 Ctrl-C")
    if listening { say(mutes.line()) }
    if let after = selftestScreenGone {   // 시험용: 찍던 창이 닫힌 것처럼
        queue.asyncAfter(deadline: .now() + after) { screenGone("자체 시험: 창이 닫힌 것처럼") }
    }
    if windowFile != nil { watchScreen(window: 1, pid: nil, on: queue, every: 0.2) }
    onStop(after: limit) {
        timer.cancel()
        levels?.stop()
        queue.sync { micWatch?.stop() }
        queue.async { w.finish { conclude(w) } }
    }
    queue.async {   // 끝내라는 신호를 받을 준비를 한 뒤에: 그 사이에 온 Ctrl-C에 그냥 죽지 않게
        micWatch?.announce(human: false)
        micWatch?.start(on: queue) { fillQuietMic(w) }
    }
}

/// 기본 6초 분량: PC 소리(48kHz, 440Hz)는 앞 3초, 마이크(44.1kHz, 880Hz)는 0.5초 늦게 시작해 끝까지. 실제 시간으로 보낸다.
func selftest(url: URL, video: Bool, seconds: Int) {
    let size = (width: 640, height: 360)
    var wanted: Set<Kind> = selftestMic ? [.system, .mic] : [.system]
    if video { wanted.insert(.video) }
    guard let w = try? TrackWriter(url: url, wanted: wanted, videoSize: size) else { fail("파일을 만들지 못했습니다: \(url.path)") }
    let base = CMTime(seconds: 1000, preferredTimescale: 48_000)  // 캡처처럼 0이 아닌 시각에서 시작
    for tick in 0..<(seconds * 10) {  // 0.1초마다
        feed(w, tick: tick, video: video, size: size, base: base)
        usleep(100_000)
    }
    let done = DispatchSemaphore(value: 0)
    w.finish { done.signal() }
    done.wait()
    if w.writer.status != .completed { fail("자체 시험 실패: \(w.writer.error?.localizedDescription ?? "알 수 없는 오류")") }
    summary(w, url: url)
}

// MARK: - 시작

var args = Array(CommandLine.arguments.dropFirst())
func flag(_ name: String) -> Bool {
    guard let i = args.firstIndex(of: name) else { return false }
    args.remove(at: i)
    return true
}
func value(_ name: String) -> String? {
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    let v = args[i + 1]
    args.removeSubrange(i...i + 1)
    return v
}

let video = flag("--video")
let noMic = flag("--no-mic")
inputsFile = value("--inputs-file")
windowFile = value("--window-file")
let micDevice = value("--mic-device")
if flag("--inputs") { say((readInputs() ?? Inputs()).json); exit(0) }
if flag("--check") { check() }
if flag("--permissions") { say(permissionsLine()); exit(0) }
if flag("--outputs") {   // 녹음할 출력 기기를 고르지 않는다(PC 소리를 다 담는다). 듣기(--listen)는 한다
    say("{\"default\": null, \"listen\": true, \"outputs\": []}")
    exit(0)
}
if flag("--listen") {
    let dryRun = flag("--dry-run")
    var keepSeconds = 5.0
    if let raw = value("--keep-seconds") {
        guard let n = Double(raw), n > 0 else { fail(listenUsage, code: 64) }
        keepSeconds = n
    }
    guard args.isEmpty, !video else { fail(listenUsage, code: 64) }
    Task { await listen(mic: !noMic, device: micDevice, dryRun: dryRun, keepSeconds: keepSeconds) }
    dispatchMain()
}
if flag("--targets") {
    Task { await listTargets() }
    dispatchMain()
}
if flag("--targets-sample") {  // 권한 없이 형식만 본다 (시험용)
    say(targetsJSON(displays: [["id": 1, "width": 1920, "height": 1080, "main": true]],
                    apps: [["bundle": "com.example.meet", "name": "Example Meet"]],
                    windows: [["id": 42, "title": "회의 \"주간\" | Example Meet", "bundle": "com.example.meet", "app": "Example Meet",
                               "width": 1280, "height": 720, "on_screen": true]]))
    exit(0)
}
if args.contains("--flash") {
    let dryRun = flag("--dry-run")
    guard let kind = value("--flash"), args.count <= 1 else { fail(flashUsage, code: 64) }
    let id = args.first
    MainActor.assumeIsolated { flash(kind: kind, id: id, dryRun: dryRun) }   // 맨 위의 코드는 주 스레드에서 돈다
}
if let what = value("--ask") {  // macOS에 요청한다. 처음이면 묻는 창이 뜬다
    if what == "screen" {
        say(permissionsLine(screen: CGRequestScreenCaptureAccess()))
        exit(0)
    }
    if what == "mic" {
        AVCaptureDevice.requestAccess(for: .audio) { _ in say(permissionsLine()); exit(0) }
        dispatchMain()
    }
    fail("사용법: scribe-record --ask screen|mic", code: 64)
}
let untilSignal = flag("--until-signal")
let selftestScreenGone = Double(value("--screen-gone-after") ?? "")   // 시험용(--selftest --until-signal): N초 뒤 찍던 창이 닫힌 것처럼
if flag("--levels") { levels = Levels() }
if flag("--stop-on-eof") { stopOnEOF() }
let limit = Double(value("--seconds") ?? "")
if let rate = Double(value("--mic-rate") ?? "") { micRate = rate }
silentSystem = flag("--silent-system")
if let after = Double(value("--still-after") ?? "") { stillAfter = after }
if let from = Double(value("--mic-from") ?? "") { micFrom = from }
selftestMic = !noMic
if let path = value("--selftest") {
    try? FileManager.default.removeItem(atPath: path)
    if untilSignal {
        if inputsFile == nil {   // 이 Mac의 기기와 상관없이 늘 같게 돈다
            builtinInputs = Inputs(list: [Input(id: "selftest", name: "자체 시험 마이크", virtual: false)], defaultID: "selftest")
        }
        Task { await selftestLive(url: URL(fileURLWithPath: path), video: video, device: micDevice, limit: limit) }
        dispatchMain()
    }
    selftest(url: URL(fileURLWithPath: path), video: video, seconds: Int(limit ?? 6))
    exit(0)
}
func number(_ name: String) -> UInt32? {
    guard let raw = value(name) else { return nil }
    guard let n = UInt32(raw) else { fail("\(name) 뒤에는 번호를 적습니다: \(raw)", code: 64) }
    return n
}
let target = Target(display: number("--display"), window: number("--window"), app: value("--app"), audioApp: value("--audio-app"))
let screenChoices = [target.display != nil, target.window != nil, target.app != nil].filter { $0 }.count
if screenChoices > 1 { fail("--display, --window, --app 은 하나만 줍니다.", code: 64) }
if screenChoices == 1, !video { fail("--display, --window, --app 은 --video 와 함께 씁니다.", code: 64) }
guard let out = value("--out"), args.isEmpty else {
    fail("사용법: scribe-record --out <파일.mov> [--video [--display N | --window N | --app 식별자]] [--audio-app 식별자] [--no-mic | --mic-device 기기ID] [--seconds N] [--levels] [--stop-on-eof] | --check | --targets | --selftest <파일.mov> [--video] [--until-signal] [--seconds N]", code: 64)
}
if FileManager.default.fileExists(atPath: out) { fail("이미 있는 파일입니다: \(out)") }
Task { await record(url: URL(fileURLWithPath: out), video: video, mic: !noMic, device: micDevice, limit: limit, target: target) }
dispatchMain()
