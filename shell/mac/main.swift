// Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
// SPDX-License-Identifier: GPL-3.0-or-later
// Meeting Scribe.app — 화면(로컬 웹 서버)을 창 하나에 보여 주고 메뉴 막대 항목을 두는 껍데기. macOS 기본 기능만 쓴다.
//
// 하는 일
//   1. 서버(scribe/cli.py app)를 자식으로 띄운다. 녹화 실행 파일도 그 아래에서 돌므로 macOS 권한은 이 앱 이름으로 붙는다.
//   2. 서버가 알려 준 주소를 웹뷰에 연다. 화면과 로직은 서버에 있고, 여기에는 창·메뉴·끝내기만 있다.
//   3. 메뉴 막대: 창 열기, 소리만 녹음 시작 / 녹화 끝내기, 끝내기. 녹화 중에는 경과 시간을 보여 준다.
//   4. 끝낼 때는 화면에 끝내 달라고 하고(녹화·처리 중이면 화면이 묻는다) 서버가 녹화를 마무리하고 끝나기를 기다린다.
//
//   5. 프로그램이 아직 없으면(DMG로 받아 처음 연 경우) 설치 화면을 띄운다: 품고 있는 get.sh를 돌려 받고, 진행을 보여 주고, 끝나면 1로 간다.
//
// --selftest: 창과 메뉴 막대 항목을 보이지 않고 위의 길을 한 번 탄 뒤, 한 일을 `@shell …` 줄로 알리고 끝낸다(tests/test_shell_mac.py).
//   SCRIBE_SELFTEST_QUIT=logout: 끝낼 때 로그아웃처럼 묻는다. SCRIBE_SELFTEST_STOPPED=update: 서버가 멈췄다는 알림에서 업데이트를 누른 것처럼 한다.
//   SCRIBE_SELFTEST_JS가 있으면 그 조각을 화면에서 먼저 돌리고 답을 `@shell probe <JSON>`으로 알린다. --selftest일 때만 본다.
//   설치 화면이 뜨면 `@shell setup shown <install|repair|update>`와 화면의 글(`setup text`)을 알리고 끝낸다.
//   SCRIBE_SELFTEST_SETUP=go면 그 화면의 첫 단추를 누른 것처럼 이어 간다("go go": 실패하면 「다시 시도」까지). 시험에서는 앱을 다시 열지 않고 그 말(`relaunch …`)만 한다.
//
// 받은 디스크 이미지 안에서 바로 연 앱(또는 macOS가 임시 자리에서 돌리는 앱)은 그 자리에서 일하지 않는다:
// 설치가 ~/Applications 에 놓아 둔 같은 앱으로 넘어간다. macOS 권한이 앱이 놓인 자리에 묶이기 때문이다.
// --update: 서버를 띄우기 전에 업데이트 화면부터 연다 (메뉴의 「업데이트…」가 이 인자로 앱을 다시 연다).
import AppKit
import WebKit

enum Text {   // 이 앱이 직접 보여 주는 글 (화면의 글은 scribe/app/static/text.ko.js)
    static let name = "Meeting Scribe"
    static let starting = "시작하는 중입니다…"
    static let open = "창 열기"
    static let startAudio = "소리만 녹음 시작"
    static let stop = "녹화 끝내기"
    static let quit = "Meeting Scribe 끝내기"
    static let hide = "Meeting Scribe 가리기"
    static let reload = "화면 다시 읽기"
    static let edit = "편집", view = "보기", windowMenu = "윈도우"
    static let undo = "실행 취소", redo = "실행 복귀", cut = "오려두기", copy = "복사하기", paste = "붙여넣기", selectAll = "전체 선택"
    static let minimize = "최소화", close = "창 닫기"
    static let problem = "Meeting Scribe를 시작하지 못했습니다"
    static let stopped = "Meeting Scribe의 서버가 멈췄습니다"
    static func noRepo(_ usual: String) -> String {
        "Meeting Scribe의 프로그램을 찾지 못했습니다.\n설치를 다시 실행하세요(설치할 때 쓴 한 줄 명령, 또는 받은 폴더의 install.sh). 보통 있는 곳: \(usual)"
    }
    static func noProgram(_ path: String) -> String {
        "설치가 끝나지 않았습니다: \(path)\n그 폴더의 install.sh 를 실행하세요. 폴더를 옮겼다면 옮긴 곳에서 다시 실행합니다."
    }
    static let stoppedUpdate = "업데이트 · 다시 설치…"   // 켜지지 않는 앱에서 업데이트 화면으로 가는 길
    static func exited(_ code: Int32) -> String { "서버가 스스로 끝났습니다 (종료 코드 \(code)). 마지막으로 한 말:" }

    // 설치 화면 (프로그램이 아직 없을 때)
    static let setupTitle = "Meeting Scribe를 준비합니다"
    static let setupIntro = "처음 한 번, 프로그램과 받아쓰기 모델을 이 Mac에 내려받습니다. 받는 양은 약 3.5GB이고, 인터넷 속도에 따라 몇 분에서 수십 분 걸립니다."
    static let setupPrivacy = "받은 뒤에는 녹음, 받아쓰기, 화자 구분을 모두 이 Mac 안에서 처리합니다. 로컬 LLM이 아닌 외부 AI를 사용하면 회의 내용이 해당 서버를 거칩니다."
    static let setupNext = "설치가 끝나면 녹화에 필요한 macOS 권한을 차례로 안내합니다."
    static func setupWhere(_ program: String) -> String { "두는 곳: 프로그램 \(program) · 모델 ~/.cache/huggingface · 관리자 암호는 묻지 않습니다." }
    static func repairIntro(_ path: String) -> String { "설치가 끝나지 않은 프로그램이 있습니다. 이어서 설치합니다: \(path)" }
    static let setupStart = "설치 시작"
    static let setupSteps = ["프로그램 받기", "Python 환경", "패키지 (몇 분 걸립니다)", "녹화 도구와 앱", "모델 (약 3.1GB)", "마무리"]
    static let setupRunning = "설치하는 중입니다. 끝날 때까지 이 창을 열어 두세요. 끝내도 받은 것은 남아, 다시 열면 이어서 합니다."
    static let setupStop = "그만두고 끝내기"
    static let setupDone = "준비됐습니다. 화면을 엽니다…"
    static let setupFailed = "설치를 끝내지 못했습니다"
    static let setupFailedHelp = "네트워크를 확인하고 다시 시도하세요. 받은 것은 남아 있어 이어서 합니다."
    static let setupNoProgram = "설치는 끝났다고 하는데 프로그램을 찾지 못했습니다."
    static let setupNoInstaller = "이 앱 안에 설치 스크립트가 없습니다. 앱을 다시 받아 주세요."
    static let retry = "다시 시도"
    static let details = "자세히"
    static let quitShort = "끝내기"
    static let setupAway = "지금은 받은 디스크 이미지(또는 macOS의 임시 자리)에서 열려 있습니다. 설치하면서 앱을 ~/Applications 에 두고, 끝나면 거기서 다시 엽니다. 그 뒤에는 디스크 이미지를 꺼내고 지워도 됩니다."
    static let updateTitle = "Meeting Scribe 업데이트"
    static let updateIntro = "업데이트를 시작하면 최신 버전을 내려받아 설치합니다. 보통 1분 안에 끝납니다. 회의 자료와 설정은 유지됩니다."
    static let updateNote = "버전에 따라 업데이트 후 macOS에서 녹화 권한을 다시 켜야 할 수 있습니다."
    static func updateFromSource(_ path: String) -> String { "이 프로그램은 git 저장소입니다(\(path)). 새로 받지 않고 지금 있는 소스로 다시 설치합니다. 최신으로 하려면 먼저 git pull 하세요." }
    static let updateStart = "업데이트 시작"
    static let updateChecking = "업데이트를 확인하는 중입니다…"
    static func updateNewer(_ latest: String, _ have: String?) -> String {
        "새 버전(\(latest))이 있습니다." + (have.map { " 현재 버전은 \($0)입니다." } ?? "")
    }
    static func updateCurrent(_ have: String) -> String { "최신 버전을 사용하고 있습니다(\(have))." }
    static let updateAgain = "앱이 정상적으로 작동하지 않으면 「다시 설치」를 눌러 같은 버전을 다시 설치할 수 있습니다. 회의 자료와 설정은 유지됩니다."
    static let updateUnknown = "업데이트를 확인할 수 없습니다. 인터넷 연결을 확인하거나, GitHub에서 최신 버전을 확인하세요."
    static func updateHave(_ have: String) -> String { "현재 버전은 \(have)입니다." }
    static let updatePage = "GitHub에서 확인"
    static let reinstall = "다시 설치"
    static let closeShort = "닫기"
    static let update = "업데이트…"
    static let cancel = "취소"
}

// 설치 화면. 글과 상태는 앱이 setupState(…)로 넣어 주고, 단추는 scribeSetup 메시지로 답한다.
let setupPage = """
<!doctype html><meta charset=utf-8><meta name=color-scheme content="light dark">
<style>
  body { font: 15px -apple-system, sans-serif; margin: 0; display: grid; place-items: center; min-height: 100vh; }
  main { width: min(560px, 86vw); padding: 24px 0; }
  h1 { font-size: 22px; margin: 0 0 10px; }
  p { line-height: 1.6; margin: 8px 0; }
  .soft { opacity: .62; font-size: 13px; }
  .line { min-height: 1.6em; overflow-wrap: anywhere; }
  .bad { color: #c2410c; white-space: pre-wrap; overflow-wrap: anywhere; }
  ol { list-style: none; padding: 0; margin: 18px 0 14px; }
  li { padding: 6px 0 6px 28px; position: relative; opacity: .45; }
  li::before { content: ""; position: absolute; left: 5px; top: 12px; width: 9px; height: 9px; border-radius: 50%; border: 1.5px solid currentColor; }
  li.now { opacity: 1; font-weight: 600; }
  li.done { opacity: .8; }
  li.done::before { background: currentColor; }
  progress { width: 100%; height: 8px; }
  .buttons { display: flex; gap: 10px; margin-top: 20px; flex-wrap: wrap; }
  button { font: inherit; padding: 7px 16px; border-radius: 8px; border: 1px solid #8887; background: transparent; color: inherit; }
  button.primary { background: #2563eb; border-color: #2563eb; color: #fff; }
  details { margin-top: 12px; }
  summary { cursor: default; opacity: .62; font-size: 13px; }
  pre { font: 12px ui-monospace, Menlo, monospace; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 180px; overflow: auto; opacity: .75; margin: 8px 0 0; }
</style>
<main id=main></main>
<script>
  const make = (tag, attrs = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) { if (k === "class") e.className = v; else if (k === "onclick") e.onclick = v; else e.setAttribute(k, v); }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false && kid !== "") e.append(kid);
    return e;
  };
  let opened = false;
  function setupState(s) {
    const main = document.getElementById("main"), was = main.querySelector("details");
    if (was) opened = was.open;
    const log = s.log && make("details", {}, make("summary", {}, s.details), make("pre", {}, s.log));
    if (log) log.open = opened;
    main.replaceChildren(
      make("h1", {}, s.title),
      ...(s.paras || []).map((t) => make("p", {}, t)),
      s.bad ? make("p", { class: "bad", role: "alert" }, s.bad) : "",
      s.steps ? make("ol", {}, s.steps.map((t, i) => make("li", { class: i < s.step ? "done" : i === s.step ? "now" : "" }, t))) : "",
      s.running ? (s.percent === null || s.percent === undefined ? make("progress", {}) : make("progress", { max: "100", value: String(s.percent) })) : "",
      s.running ? make("p", { class: "soft line", role: "status" }, s.line || "") : "",
      ...(s.soft || []).map((t) => make("p", { class: "soft" }, t)),
      log || "",
      make("div", { class: "buttons" }, (s.buttons || []).map(([id, label, primary]) =>
        make("button", { type: "button", class: primary ? "primary" : "", onclick: () => window.webkit.messageHandlers.scribeSetup.postMessage(id) }, label))));
    const pre = main.querySelector("pre");
    if (pre) pre.scrollTop = pre.scrollHeight;
  }
</script>
"""

let selftest = CommandLine.arguments.contains("--selftest")

func say(_ text: String) {
    print("@shell " + text)
    fflush(stdout)
}

func clock(_ t: Int) -> String {
    let h = t / 3600, m = (t % 3600) / 60, s = t % 60
    return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
}

// 이 앱이 쓸 프로그램 폴더. 앱은 만든 PC의 경로를 품지 않고 실행할 때 찾는다(어디에 놓여도, 누가 만들었어도 같은 앱).
//   1. SCRIBE_REPO (시험과 개발용)
//   2. 앱이 프로그램 폴더 안(<폴더>/shell/mac/)에 있으면 그 폴더
//   3. 설치가 적어 둔 쪽지: <설정 폴더>/program-path
//   4. 보통 설치되는 곳: ~/.local/share/local-meeting-scribe
let userHome: String = {
    if let home = ProcessInfo.processInfo.environment["HOME"], !home.isEmpty { return home }   // 서버(Python)와 같은 기준
    return NSHomeDirectory()
}()
let usualProgram = userHome + "/.local/share/local-meeting-scribe"
let releasePage = "https://github.com/Jihun-s/local-meeting-scribe/releases/latest"   // get.sh가 보는 곳과 같다

func isProgram(_ path: String) -> Bool { FileManager.default.fileExists(atPath: path + "/scribe/cli.py") }

func hasPython(_ program: String) -> Bool { FileManager.default.isExecutableFile(atPath: program + "/.venv/bin/python") }

// 이 앱이 어떤 소스로 만든 것인지 (build.sh가 적는다). 설치가 이 앱을 새 판으로 바꿔 놓았는지 알아채는 데 쓴다.
func bundleStamp() -> String { (try? String(contentsOfFile: Bundle.main.bundlePath + "/Contents/Resources/build-stamp", encoding: .utf8)) ?? "" }

// 판 번호 "0.4.0"을 견줄 수 있게 수의 줄로. 읽지 못하면 nil
func versionParts(_ text: String?) -> [Int]? {
    guard let text = text?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
    let parts = text.split(separator: ".").map { Int($0) }
    return parts.contains(nil) ? nil : parts.compactMap { $0 }
}

func isNewer(_ a: [Int], than b: [Int]) -> Bool {
    for i in 0..<max(a.count, b.count) {
        let x = i < a.count ? a[i] : 0, y = i < b.count ? b[i] : 0
        if x != y { return x > y }
    }
    return false
}

// 붙어 있는 이 앱의 디스크 이미지 가운데 가장 새 판 (make-release.sh가 볼륨 맨 위에 .version 쪽지를 둔다).
// 앱은 판마다 바뀌지 않으므로(바뀌면 macOS 녹화 권한을 다시 켜야 한다) 판 번호는 앱이 아니라 디스크 이미지가 갖는다.
// 디스크 이미지 안에서 열었든, 끌어다 놓은 뒤 열었든 이미지가 붙어 있는 동안은 알아챈다.
func newestDiskImage() -> [Int]? {
    let root = ProcessInfo.processInfo.environment["SCRIBE_VOLUMES"].flatMap { $0.isEmpty ? nil : $0 } ?? "/Volumes"   // 시험용
    let fm = FileManager.default
    var best: [Int]?
    for name in (try? fm.contentsOfDirectory(atPath: root)) ?? [] {
        let vol = root + "/" + name
        guard fm.fileExists(atPath: vol + "/" + Bundle.main.bundleURL.lastPathComponent),
              let v = versionParts(try? String(contentsOfFile: vol + "/.version", encoding: .utf8)) else { continue }
        if best == nil || isNewer(v, than: best!) { best = v }
    }
    return best
}

func programVersion(_ program: String) -> [Int]? { versionParts(try? String(contentsOfFile: program + "/VERSION", encoding: .utf8)) }

func programFolder() -> String? {
    let env = ProcessInfo.processInfo.environment
    if let forced = env["SCRIBE_REPO"], !forced.isEmpty { return forced }
    let around = Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().path
    if isProgram(around) { return around }
    let config = (env["XDG_CONFIG_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? userHome + "/.config") + "/local-meeting-scribe"
    if let note = try? String(contentsOfFile: config + "/program-path", encoding: .utf8) {
        let path = note.trimmingCharacters(in: .whitespacesAndNewlines)
        if !path.isEmpty, isProgram(path) { return path }
    }
    return isProgram(usualProgram) ? usualProgram : nil
}

final class Shell: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var web: WKWebView!
    var item: NSStatusItem?
    var startItem: NSMenuItem?, stopItem: NSMenuItem?
    var server: Process?
    var base: URL?                 // 서버 주소 (열쇠 없이)
    let lifeline = Pipe()
    var pending = Data()           // 서버가 하다 만 줄
    var tail: [String] = []        // 서버가 마지막으로 한 말. 문제가 났을 때 보여 준다
    var loaded = false, ready = false
    var state = "idle", seconds = 0, available = false
    var step = 0                   // --selftest가 어디까지 갔는지

    // 설치 화면 (프로그램이 아직 없을 때)
    var setupMode: String?         // nil | install | repair | update
    var setupPhase = "ask"         // ask | running | failed | done
    var setupFolder: String?       // repair: 마저 설치할 프로그램 폴더
    var setupLatest: String?       // 업데이트: 릴리스의 최신 판 (get.sh --latest). 모르면 nil
    var setupPageReady = false
    var installer: Process?
    var setupStep = -1, setupPercent: Int?, setupLine = ""
    var setupLog: [String] = [], setupBad: String?
    var setupPending = Data()
    var leaving = false            // 로그아웃·재시동이 이 앱의 답을 기다린다
    var attempt = 0                // 몇 번째 로그아웃 시도인지
    var toPress: [String] = []     // --selftest가 설치 화면에서 누를 단추들
    let stampAtStart = bundleStamp()
    var reopenPath: String?        // 끝날 때 이 앱(또는 설치가 놓아 둔 앱)을 다시 연다
    var reopenUpdate = false       // 다시 열 때 업데이트 화면부터

    // --- 시작 ---

    func applicationDidFinishLaunching(_ note: Notification) {
        NSApp.setActivationPolicy(selftest ? .accessory : .regular)
        buildMenu()
        buildWindow()
        if selftest {
            DispatchQueue.main.asyncAfter(deadline: .now() + 60) { [weak self] in self?.fail("timeout at step \(self?.step ?? -1)") }
        } else {
            buildStatusItem()
            showWindow()
        }
        begin()
    }

    func begin() {   // 프로그램이 있으면 서버를, 없으면 설치 화면을
        if !(ProcessInfo.processInfo.environment["SCRIBE_REPO"] ?? "").isEmpty { return startServer() }   // 개발·시험용: 못 쓰는 폴더면 오류로 끝낸다
        guard let repo = programFolder() else { return showSetup("install") }
        guard hasPython(repo) else { return showSetup("repair", folder: repo) }
        if CommandLine.arguments.contains("--update") { return showSetup("update", folder: repo) }
        if let disk = newestDiskImage(), let have = programVersion(repo), isNewer(disk, than: have) {   // 새 판의 디스크 이미지를 받아 열었다
            return showSetup("update", folder: repo)
        }
        if away() {   // 디스크 이미지에서 연 앱: 놓아 둔 앱이 같은 것이면 그리로 넘어가고, 아니면 설치를 맞춘 뒤 넘어간다
            if let other = placedApp(), stamp(of: other) == stampAtStart { return hop(other) }
            return showSetup("update", folder: repo)
        }
        startServer()
    }

    func buildWindow() {
        let conf = WKWebViewConfiguration()
        conf.websiteDataStore = .nonPersistent()                 // 열쇠 쿠키를 앱을 끈 뒤까지 남기지 않는다
        conf.mediaTypesRequiringUserActionForPlayback = []
        conf.preferences.inactiveSchedulingPolicy = .none        // 창을 닫아도 화면이 돈다. 기본값이면 macOS가 보이지 않는 웹뷰를 몇 초 뒤 멈춰, 메뉴 막대의 녹화 시계가 서고 녹화가 끝난 것을 듣지 못한다
        conf.userContentController.add(self, name: "scribe")     // 화면이 녹화 상태를 알려 주는 길
        conf.userContentController.add(self, name: "scribeSetup")   // 설치 화면의 단추
        web = WKWebView(frame: .zero, configuration: conf)
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 780),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = Text.name
        window.contentView = web
        window.delegate = self
        window.isReleasedWhenClosed = false                      // 창을 닫아도 앱은 메뉴 막대에 남는다(녹화가 이어진다)
        window.minSize = NSSize(width: 560, height: 420)
        if selftest || !window.setFrameUsingName("main") { window.center() }
        if !selftest { window.setFrameAutosaveName("main") }   // 창의 자리와 크기를 기억한다
    }

    func showStarting() {
        let page = "<!doctype html><meta charset=utf-8><meta name=color-scheme content='light dark'>"
            + "<body style='font: 15px -apple-system; display: grid; place-items: center; height: 100vh; margin: 0; opacity: .6'>\(Text.starting)</body>"
        web.loadHTMLString(page, baseURL: nil)
    }

    func buildMenu() {
        let main = NSMenu()
        func menu(_ title: String, _ fill: (NSMenu) -> Void) {
            let top = NSMenuItem(), sub = NSMenu(title: title)
            fill(sub)
            top.submenu = sub
            main.addItem(top)
        }
        func add(_ m: NSMenu, _ title: String, _ action: Selector?, _ key: String = "", mine: Bool = false) {
            let it = m.addItem(withTitle: title, action: action, keyEquivalent: key)
            if mine { it.target = self }
        }
        menu(Text.name) { m in
            add(m, Text.open, #selector(showWindow), "0", mine: true)
            add(m, Text.update, #selector(askUpdate), mine: true)
            m.addItem(.separator())
            add(m, Text.hide, #selector(NSApplication.hide(_:)), "h")
            m.addItem(.separator())
            add(m, Text.quit, #selector(NSApplication.terminate(_:)), "q")
        }
        menu(Text.edit) { m in   // 글 상자에서 복사·붙여넣기 단축키가 듣게 한다
            add(m, Text.undo, Selector(("undo:")), "z")
            add(m, Text.redo, Selector(("redo:")), "Z")
            m.addItem(.separator())
            add(m, Text.cut, #selector(NSText.cut(_:)), "x")
            add(m, Text.copy, #selector(NSText.copy(_:)), "c")
            add(m, Text.paste, #selector(NSText.paste(_:)), "v")
            add(m, Text.selectAll, #selector(NSText.selectAll(_:)), "a")
        }
        menu(Text.view) { m in add(m, Text.reload, #selector(reloadPage), "r", mine: true) }
        menu(Text.windowMenu) { m in
            add(m, Text.minimize, #selector(NSWindow.performMiniaturize(_:)), "m")
            add(m, Text.close, #selector(NSWindow.performClose(_:)), "w")
        }
        NSApp.mainMenu = main
    }

    func buildStatusItem() {
        let it = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        it.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: Text.name)
        it.button?.imagePosition = .imageLeading
        let m = NSMenu()
        m.autoenablesItems = false
        m.addItem(withTitle: Text.open, action: #selector(showWindow), keyEquivalent: "").target = self
        m.addItem(.separator())
        let start = m.addItem(withTitle: Text.startAudio, action: #selector(startAudio), keyEquivalent: "")
        start.target = self
        let stop = m.addItem(withTitle: Text.stop, action: #selector(stopRecording), keyEquivalent: "")
        stop.target = self
        m.addItem(.separator())
        m.addItem(withTitle: Text.quit, action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        it.menu = m
        (item, startItem, stopItem) = (it, start, stop)
        refreshStatus()
    }

    func refreshStatus() {
        let live = state != "idle"
        if let button = item?.button {
            let title = NSMutableAttributedString(string: live ? " ● " : "", attributes: [.foregroundColor: NSColor.systemRed])
            if live { title.append(NSAttributedString(string: clock(seconds))) }
            button.attributedTitle = title
        }
        startItem?.isHidden = live
        startItem?.isEnabled = ready && available
        stopItem?.isHidden = !live
        stopItem?.isEnabled = state == "recording"
    }

    // --- 서버 ---

    func childEnvironment() -> [String: String] {   // 서버와 설치가 같이 쓰는 환경
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUTF8"] = "1"
        env["HF_HUB_VERBOSITY"] = "error"
        env["PYTHONUNBUFFERED"] = "1"
        let path = (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin").split(separator: ":").map(String.init)
        // Finder에서 연 앱은 PATH가 짧다. Homebrew로 깐 것(python, ollama 등)을 찾을 수 있게 한다
        env["PATH"] = (path + ["/opt/homebrew/bin", "/usr/local/bin"].filter { !path.contains($0) }).joined(separator: ":")
        return env
    }

    func startServer() {
        if web.url == nil { showStarting() }
        guard let repo = programFolder() else { return fail(Text.noRepo(usualProgram)) }
        let python = repo + "/.venv/bin/python", cli = repo + "/scribe/cli.py"
        guard FileManager.default.isExecutableFile(atPath: python), FileManager.default.fileExists(atPath: cli) else {
            return fail(Text.noProgram(repo))
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = [cli, "app", "--no-browser", "--stop-on-eof"]
        p.currentDirectoryURL = URL(fileURLWithPath: repo)
        p.environment = childEnvironment()
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        p.standardInput = lifeline   // 아무것도 쓰지 않는다. 이 앱이 어떻게 끝나든 닫히고, 서버는 그것을 보고 녹화를 마무리한 뒤 끝난다
        for pipe in [out, err] {
            pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
                let data = handle.availableData
                if data.isEmpty { handle.readabilityHandler = nil } else { DispatchQueue.main.async { self?.heard(data) } }
            }
        }
        p.terminationHandler = { [weak self] done in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { self?.serverEnded(done.terminationStatus) }   // 마지막 말을 먼저 읽는다
        }
        do { try p.run() } catch { return fail(error.localizedDescription) }
        server = p
    }

    func heard(_ data: Data) {
        pending.append(data)
        while let end = pending.firstIndex(of: 0x0A) {
            let line = String(decoding: pending[pending.startIndex..<end], as: UTF8.self)
            pending.removeSubrange(pending.startIndex...end)
            if base == nil, line.hasPrefix("[앱] http"), let url = URL(string: String(line.dropFirst(4))), let port = url.port {
                base = URL(string: "http://127.0.0.1:\(port)/")
                if selftest { say("server started"); step = 1 }
                web.load(URLRequest(url: url))   // 열쇠가 든 주소. 어디에도 적지 않는다
                continue
            }
            if !line.contains("key=") { tail = Array((tail + [line]).suffix(12)) }
        }
    }

    func serverEnded(_ code: Int32) {
        server = nil
        if leaving {   // 로그아웃이 기다린다: 알림을 띄우지 않고 보낸다
            leaving = false
            if selftest { say("server exited \(code)") }
            return NSApp.reply(toApplicationShouldTerminate: true)
        }
        if selftest {
            for line in tail { print(line) }
            say("server exited \(code)")
            if code != 0, ProcessInfo.processInfo.environment["SCRIBE_SELFTEST_STOPPED"] == "update" { relaunch(update: true) }
            exit(step == 5 && code == 0 ? 0 : 1)
        }
        if code == 0 { return NSApp.terminate(nil) }   // 화면이나 메뉴에서 끝낸 것
        if alert(Text.stopped, ([Text.exited(code)] + tail).joined(separator: "\n"), other: Text.stoppedUpdate) {
            state = "idle"   // 녹화 중에 멈췄어도 이제 녹화는 없다. 남아 있으면 relaunch가 하지 않는다
            return relaunch(update: true)
        }
        NSApp.terminate(nil)
    }

    func fail(_ text: String) {
        if selftest {
            for line in tail { print(line) }
            say("failed: " + text.replacingOccurrences(of: "\n", with: " "))
            server?.terminate()
            exit(1)
        }
        alert(Text.problem, text)
        NSApp.terminate(nil)
    }

    @discardableResult
    func alert(_ title: String, _ text: String, other: String? = nil) -> Bool {   // other를 눌렀으면 true
        let box = NSAlert()
        box.messageText = title
        box.informativeText = text
        if let other = other {
            box.addButton(withTitle: Text.quitShort)
            box.addButton(withTitle: other)
        }
        return box.runModal() == .alertSecondButtonReturn
    }

    // --- 화면과 주고받는 말 ---

    func command(_ name: String) {   // 화면의 shellCommand(start | stop | quit). 로직은 화면과 서버에 있다
        web.evaluateJavaScript("void shellCommand('\(name)')") { [weak self] _, error in
            if error != nil, name == "quit" { self?.interruptServer() }
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.name == "scribeSetup" {   // 설치 화면의 단추. 그 화면은 서버가 뜨기 전에만 있다
            guard message.frameInfo.isMainFrame, base == nil, setupMode != nil, let what = message.body as? String else { return }
            return setupCommand(what)
        }
        let origin = message.frameInfo.securityOrigin
        guard message.frameInfo.isMainFrame, origin.host == "127.0.0.1", origin.port == base?.port,
              let body = message.body as? [String: Any] else { return }
        if let asked = body["command"] as? String {   // 화면이 앱에 시키는 일
            if asked == "relaunch" { relaunch() }
            if asked == "update" { askUpdate() }
            return
        }
        state = body["state"] as? String ?? "idle"
        seconds = body["seconds"] as? Int ?? 0
        available = body["available"] as? Bool ?? false
        if !ready {
            ready = true
            if selftest { say("page ready") }
        }
        refreshStatus()
        if selftest { advance(ok: body["ok"] as? Bool) }
    }

    func advance(ok: Bool?) {
        if step == 1, loaded, ready {
            guard let probe = ProcessInfo.processInfo.environment["SCRIBE_SELFTEST_JS"], !probe.isEmpty else {
                step = 3
                return command("start")
            }
            step = 2   // 시험이 준 조각을 이 웹뷰에서 돌려 그 답을 알린다 (웹뷰에서만 확인할 수 있는 것: 소리 구간 재생 등)
            web.callAsyncJavaScript(probe, arguments: [:], in: nil, in: .page) { [weak self] result in
                switch result {
                case .failure(let error): self?.fail("probe: " + error.localizedDescription)
                case .success(let value):
                    let data = (try? JSONSerialization.data(withJSONObject: value, options: [.fragmentsAllowed])) ?? Data("null".utf8)
                    say("probe " + String(decoding: data, as: UTF8.self))
                    self?.step = 3
                    self?.command("start")
                }
            }
        } else if step == 3, state == "recording" {
            say("recording")
            step = 4
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in self?.command("stop") }
        } else if step == 4, state == "idle", let ok = ok {
            if !ok { return fail("the recording did not end well") }
            say("stopped ok")
            step = 5
            if ProcessInfo.processInfo.environment["SCRIBE_SELFTEST_QUIT"] == "logout" { return askLikeLogout() }
            command("quit")
        }
    }

    func askLikeLogout() {   // --selftest: 로그아웃할 때 macOS가 보내는 것과 같은 끝내기(까닭이 붙은 quit 이벤트)를 자신에게 보낸다
        let event = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: AEEventID(kAEQuitApplication),
                                           targetDescriptor: .currentProcess(), returnID: AEReturnID(kAutoGenerateReturnID),
                                           transactionID: AETransactionID(kAnyTransactionID))
        event.setAttribute(NSAppleEventDescriptor(enumCode: OSType(kAEReallyLogOut)), forKeyword: AEKeyword(kAEQuitReason))
        DispatchQueue.main.asyncAfter(deadline: .now() + 45) { say("logout unanswered"); exit(3) }
        let reply = try? event.sendEvent(options: [.waitForReply], timeout: 40)
        let refused = (reply?.paramDescriptor(forKeyword: AEKeyword(keyErrorNumber))?.int32Value ?? 0) != 0
        if refused { say("logout refused"); server?.terminate() }   // 허락한 것은 applicationWillTerminate가 말한다
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if base == nil, setupMode != nil { return setupPageLoaded() }
        guard let base = base, webView.url?.port == base.port, !loaded else { return }
        loaded = true
        if selftest {
            say("page loaded")
            advance(ok: nil)
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        pageFailed(error)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        pageFailed(error)
    }

    func pageFailed(_ error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }   // 「시작하는 중」 화면을 열다가 진짜 화면으로 넘어간 것
        if selftest { return fail("page: " + error.localizedDescription) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in   // 서버가 아직 듣기 전이었으면 다시 연다
            if let base = self?.base, self?.server?.isRunning == true, self?.loaded == false { self?.web.load(URLRequest(url: base)) }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if url.scheme == "about" { return decisionHandler(.allow) }
        if let base = base, url.scheme == "http", url.host == "127.0.0.1", url.port == base.port { return decisionHandler(.allow) }
        if action.navigationType == .linkActivated, url.scheme == "https" || url.scheme == "http" { openOutside(url) }   // 다른 곳의 링크는 브라우저로
        decisionHandler(.cancel)
    }

    func openOutside(_ url: URL) {   // 브라우저로 연다. --selftest는 열지 않고 주소만 알린다
        if selftest { return say("outside \(url.absoluteString)") }
        NSWorkspace.shared.open(url)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if let base = base { webView.load(URLRequest(url: base)) }   // 화면을 그리던 프로세스가 죽었으면 다시 연다
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {   // 「파일 가져오기」
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { answer in completionHandler(answer == .OK ? panel.urls : nil) }
    }

    // --- 설치 화면 ---

    func appFolder() -> String { Bundle.main.bundleURL.deletingLastPathComponent().path }

    func away() -> Bool {   // 받은 디스크 이미지 안이거나, macOS가 받은 앱을 임시 자리에서 돌리는 중인가
        let path = Bundle.main.bundlePath
        if path.contains("/AppTranslocation/") { return true }
        // 받은 디스크 이미지는 읽기 전용이다. 쓸 수 있으면 외장 디스크이고(홈 폴더를 거기 둔 사람도 있다) 제자리다
        return path.hasPrefix("/Volumes/") && (try? Bundle.main.bundleURL.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly != false
    }

    func stamp(of app: String) -> String { (try? String(contentsOfFile: app + "/Contents/Resources/build-stamp", encoding: .utf8)) ?? "" }

    func placedApp() -> String? {   // 설치가 놓아 둔 앱 (이 앱 자신이면 nil). 설치가 적은 쪽지(app-dir) → ~/Applications
        let env = ProcessInfo.processInfo.environment
        let config = (env["XDG_CONFIG_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? userHome + "/.config") + "/local-meeting-scribe"
        let noted = ((try? String(contentsOfFile: config + "/app-dir", encoding: .utf8)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let me = Bundle.main.bundleURL.resolvingSymlinksInPath().path
        for dir in [noted, userHome + "/Applications"] where !dir.isEmpty {
            let path = dir + "/" + Bundle.main.bundleURL.lastPathComponent
            guard (NSDictionary(contentsOfFile: path + "/Contents/Info.plist")?["CFBundleIdentifier"] as? String) == Bundle.main.bundleIdentifier,
                  URL(fileURLWithPath: path).resolvingSymlinksInPath().path != me else { continue }
            return path
        }
        return nil
    }

    func hop(_ app: String) {   // 놓아 둔 앱으로 넘어간다
        if selftest { say("relaunch " + app); exit(0) }
        relaunch(app)
    }

    func fromSource() -> Bool {   // 업데이트할 프로그램이 git 저장소인가: 받아서 덮어쓰지 않는다
        setupMode == "update" && FileManager.default.fileExists(atPath: (setupFolder ?? "") + "/.git")
    }

    func showSetup(_ mode: String, folder: String? = nil) {
        (setupMode, setupFolder, setupPhase, setupLatest, setupPageReady) = (mode, folder, "ask", nil, false)
        if mode == "update", !fromSource() { checkLatest() }   // 받기 전에 새 판이 있는지 묻는다
        web.loadHTMLString(setupPage, baseURL: nil)
    }

    func checkLatest() {   // get.sh --latest (릴리스의 최신 판 번호만 알린다). 사용자가 업데이트를 열었을 때만 묻는다
        guard let script = Bundle.main.path(forResource: "get", ofType: "sh") else { return }
        setupPhase = "checking"
        let p = Process(), out = Pipe()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [script, "--latest"]
        p.environment = childEnvironment()
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        p.terminationHandler = { [weak self] _ in
            let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async { self?.checkedLatest(versionParts(text) == nil ? nil : text) }
        }
        do { try p.run() } catch { setupPhase = "ask" }
    }

    func checkedLatest(_ latest: String?) {
        guard setupMode == "update", setupPhase == "checking" else { return }   // 그 사이 취소했으면 버린다
        (setupLatest, setupPhase) = (latest, "ask")
        if setupPageReady { pushSetup(); reportSetup() }
    }

    func installedVersion() -> String? {
        let text = (try? String(contentsOfFile: (setupFolder ?? "") + "/VERSION", encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines)
        return versionParts(text) == nil ? nil : text
    }

    func nothingNewer() -> Bool {   // 최신 판을 알고, 깔린 판이 그보다 옛 판이 아니다
        guard setupMode == "update", let latest = versionParts(setupLatest), let have = versionParts(installedVersion()) else { return false }
        return !isNewer(latest, than: have)
    }

    func upToDate() -> Bool { nothingNewer() && !away() }   // 디스크 이미지에서 연 앱은 프로그램이 최신이어도 앱을 놓아야 한다

    func setupPageLoaded() {
        setupPageReady = true
        pushSetup()
        reportSetup()
    }

    func reportSetup() {   // --selftest: 묻는 화면이 다 갖춰지면 알린다
        guard selftest, setupPhase == "ask" else { return }
        say("setup shown \(setupMode ?? "")")
        if setupMode == "update", !fromSource() { say("update latest \(setupLatest ?? "unknown") have \(installedVersion() ?? "unknown")") }
        sayText { [weak self] in
            self?.toPress = (ProcessInfo.processInfo.environment["SCRIBE_SELFTEST_SETUP"] ?? "").split(separator: " ").map(String.init)
            if self?.pressNext() != true { exit(0) }
        }
    }

    func pressNext() -> Bool {   // --selftest: 시험이 적어 준 다음 단추를 누른다. 없으면 false
        guard !toPress.isEmpty else { return false }
        setupCommand(toPress.removeFirst())
        return true
    }

    func sayText(_ then: @escaping () -> Void) {   // --selftest: 화면에 보이는 글을 알린다
        web.evaluateJavaScript("document.body.innerText") { value, _ in
            let data = (try? JSONSerialization.data(withJSONObject: value as? String ?? "", options: [.fragmentsAllowed])) ?? Data("\"\"".utf8)
            say("setup text " + String(decoding: data, as: UTF8.self))
            then()
        }
    }

    func pushSetup() {
        var s: [String: Any] = ["details": Text.details]
        let quit: [Any] = ["quit", Text.quitShort, false]
        let update = setupMode == "update"
        if setupPhase == "checking" {
            s["title"] = Text.updateTitle
            s["paras"] = [Text.updateChecking]
            s["buttons"] = [away() ? quit : ["cancel", Text.cancel, false]]
        } else if setupPhase == "ask" && upToDate() {
            s["title"] = Text.updateTitle
            s["paras"] = [Text.updateCurrent(installedVersion() ?? "")]
            s["soft"] = [Text.updateAgain]
            s["buttons"] = [["cancel", Text.closeShort, true], ["go", Text.reinstall, false]]
        } else if setupPhase == "ask" && update && !fromSource() && setupLatest == nil {   // 모르는 채로 설치하지 않는다: 릴리스 페이지에서 보게 한다
            s["title"] = Text.updateTitle
            s["paras"] = [Text.updateUnknown] + (installedVersion().map { [Text.updateHave($0)] } ?? [])
            s["buttons"] = [["page", Text.updatePage, true], away() ? quit : ["cancel", Text.closeShort, false]]
        } else if setupPhase == "ask" {
            let program = ProcessInfo.processInfo.environment["SCRIBE_DIR"].flatMap { $0.isEmpty ? nil : $0 } ?? usualProgram
            s["title"] = update ? Text.updateTitle : Text.setupTitle
            let news = !update || fromSource() || nothingNewer() ? [] : setupLatest.map { [Text.updateNewer($0, installedVersion())] } ?? []
            s["paras"] = fromSource() ? [Text.updateFromSource(setupFolder ?? "")] : update ? news + [Text.updateIntro]
                : setupMode == "repair" ? [Text.repairIntro(setupFolder ?? "")] : [Text.setupIntro, Text.setupPrivacy, Text.setupNext]
            s["soft"] = [update ? Text.updateNote : Text.setupWhere(setupFolder ?? program)] + (away() ? [Text.setupAway] : [])
            s["buttons"] = [["go", update ? Text.updateStart : Text.setupStart, true], update && !away() ? ["cancel", Text.cancel, false] : quit]
        } else if setupPhase == "failed" {
            s["title"] = Text.setupFailed
            s["paras"] = [Text.setupFailedHelp]
            s["buttons"] = [["go", Text.retry, true], quit]
        } else {
            s["title"] = update ? Text.updateTitle : Text.setupTitle
            s["paras"] = [setupPhase == "done" ? Text.setupDone : Text.setupRunning]
            s["steps"] = Text.setupSteps
            s["step"] = setupPhase == "done" ? Text.setupSteps.count : setupStep
            s["running"] = setupPhase == "running"
            if let percent = setupPercent { s["percent"] = percent }
            s["line"] = setupLine
            if setupPhase == "running" { s["buttons"] = [["quit", Text.setupStop, false]] }
        }
        if let bad = setupBad { s["bad"] = bad }
        if !setupLog.isEmpty { s["log"] = setupLog.suffix(200).joined(separator: "\n") }
        guard let data = try? JSONSerialization.data(withJSONObject: s) else { return }
        web.evaluateJavaScript("setupState(" + String(decoding: data, as: UTF8.self) + ")", completionHandler: nil)
    }

    func setupCommand(_ what: String) {
        switch what {
        case "quit":
            NSApp.terminate(nil)
        case "cancel" where setupMode == "update" && (setupPhase == "ask" || setupPhase == "checking"):   // 업데이트하지 않고 평소대로
            setupMode = nil
            showStarting()
            startServer()
        case "page" where setupPhase == "ask":   // 화면은 그대로 둔다: 보고 돌아와 닫는다
            if let url = URL(string: releasePage) { openOutside(url) }
            if selftest { exit(0) }
        case "go" where setupPhase == "ask" || setupPhase == "failed":   // 최신 판이어도 「다시 설치」는 받아서 다시 설치한다
            startInstall()
        default:
            break
        }
    }

    func startInstall() {
        // 있는 프로그램으로 마저(다시) 설치하는가. 끊긴 설치를 그 폴더의 것으로 해 보고 안 되면 「다시 시도」부터는 최신 릴리스를 받는다
        // (그 폴더의 install.sh가 이 Mac에서 안 되는 것이면, 되풀이해도 고친 릴리스가 닿지 못한다). git 저장소는 받아서 덮어쓰지 않는다
        let git = FileManager.default.fileExists(atPath: (setupFolder ?? "") + "/.git")
        let here = setupFolder != nil && (git || (setupMode == "repair" && setupPhase == "ask"))
        let p = Process()
        var env = childEnvironment()
        env["SCRIBE_FROM_APP"] = "1"                  // 앱이 부른 설치: 이 앱이 켜져 있다고 멈추지 않고, 끝에 앱을 열지 않는다
        env["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"     // 진행은 [모델] 줄로 받는다
        // 이 앱이 있는 폴더를 알려, 다른 곳에 앱을 하나 더 두지 않게 한다. 임시 자리이거나 프로그램 폴더 안에서 만든 앱(개발용)이면 알리지 않는다
        if !away(), !(setupFolder.map { Bundle.main.bundlePath.hasPrefix($0 + "/") } ?? false) { env["SCRIBE_APP_DIR"] = appFolder() }
        if let folder = setupFolder, here {
            p.executableURL = URL(fileURLWithPath: "/bin/zsh")
            p.arguments = [folder + "/install.sh", "--no-open"]
        } else {
            guard let script = Bundle.main.path(forResource: "get", ofType: "sh") else { return setupFailed([Text.setupNoInstaller]) }
            if let folder = setupFolder { env["SCRIBE_DIR"] = folder }   // 지금 있는 프로그램 폴더를 그대로 맞춘다
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = [script, "--no-open"]
        }
        p.environment = env
        p.standardInput = FileHandle.nullDevice
        let out = Pipe()
        p.standardOutput = out
        p.standardError = out
        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil } else { DispatchQueue.main.async { self?.setupHeard(data) } }
        }
        p.terminationHandler = { [weak self] done in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self?.installEnded(done.terminationStatus) }   // 마지막 말을 먼저 읽는다
        }
        (setupPhase, setupStep, setupPercent, setupLine, setupLog, setupBad, setupPending) = ("running", -1, nil, "", [], nil, Data())
        do { try p.run() } catch { return setupFailed([error.localizedDescription]) }
        installer = p
        setStep(here ? 1 : 0)
        pushSetup()
    }

    func setStep(_ n: Int) {
        guard n != setupStep else { return }
        (setupStep, setupPercent) = (n, nil)
        if selftest { say("setup step \(n)") }
    }

    func setupHeard(_ data: Data) {   // 설치가 한 말. `[설치] n/5 …`가 단계, `[모델] … (NN%)`가 모델 진행률
        setupPending.append(data)
        while let end = setupPending.firstIndex(where: { $0 == 0x0A || $0 == 0x0D }) {
            let line = String(decoding: setupPending[setupPending.startIndex..<end], as: UTF8.self).trimmingCharacters(in: .whitespaces)
            setupPending.removeSubrange(setupPending.startIndex...end)
            if line.isEmpty { continue }
            setupLog = Array((setupLog + [line]).suffix(400))
            setupLine = String(line.prefix(160))
            let parts = line.split(separator: " ")
            if line.hasPrefix("[설치] "), parts.count > 1, parts[1].hasSuffix("/5"), let n = Int(parts[1].dropLast(2)) { setStep(n) }
            if line.hasPrefix("[모델]"), line.hasSuffix("%)"), let open = line.lastIndex(of: "("), let n = Int(line[line.index(after: open)...].dropLast(2)),
               n != setupPercent {
                setupPercent = n
                if selftest { say("setup percent \(n)") }
            }
        }
        pushSetup()
    }

    func installEnded(_ status: Int32) {
        installer = nil
        guard setupPhase == "running" else { return }
        guard status == 0 else { return setupFailed(Array(setupLog.suffix(6))) }
        guard let repo = programFolder(), hasPython(repo) else { return setupFailed([Text.setupNoProgram]) }
        if selftest { say("setup done") }
        if away(), let other = placedApp() { return hop(other) }   // 디스크 이미지에서 열었다: 놓아 둔 앱으로 넘어간다
        if bundleStamp() != stampAtStart {   // 설치가 이 앱을 새 판으로 바꿔 놓았다: 새 앱으로 다시 연다
            if selftest { say("relaunch"); exit(0) }
            return relaunch()
        }
        setupPhase = "done"
        pushSetup()
        DispatchQueue.main.asyncAfter(deadline: .now() + (selftest ? 0 : 0.8)) { [weak self] in
            self?.setupMode = nil
            self?.startServer()
        }
    }

    func setupFailed(_ why: [String]) {
        (setupPhase, setupBad) = ("failed", why.joined(separator: "\n"))
        pushSetup()
        guard selftest else { return }
        say("setup failed: " + (why.last ?? ""))
        sayText { [weak self] in if self?.pressNext() != true { exit(1) } }
    }

    func stopInstaller() {   // 설치와 그것이 띄운 것들을 멈춘다 (받은 것은 남는다)
        guard let p = installer, p.isRunning else { return }
        var children: [Int32: [Int32]] = [:]
        let ps = Process(), out = Pipe()
        ps.executableURL = URL(fileURLWithPath: "/bin/ps")
        ps.arguments = ["-axo", "pid=,ppid="]
        ps.standardOutput = out
        if (try? ps.run()) != nil {
            let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            ps.waitUntilExit()
            for line in text.split(separator: "\n") {
                let pair = line.split(separator: " ").compactMap { Int32($0) }
                if pair.count == 2 { children[pair[1], default: []].append(pair[0]) }
            }
        }
        var found = [p.processIdentifier], next = [p.processIdentifier]
        while let pid = next.popLast() {
            for child in children[pid] ?? [] where !found.contains(child) { found.append(child); next.append(child) }
        }
        for pid in found.reversed() { kill(pid, SIGTERM) }
    }

    // --- 다시 열기 ---

    func relaunch(_ path: String? = nil, update: Bool = false) {   // 이 앱(또는 놓아 둔 앱)을 끝낸 뒤 다시 연다. 녹화 중에는 하지 않는다
        if selftest { return say(update ? "relaunch update" : "relaunch") }
        guard state == "idle" else { return NSSound.beep() }
        (reopenPath, reopenUpdate) = (path ?? Bundle.main.bundlePath, update)
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { [weak self] in self?.reopenPath = nil }   // 끝내기를 그만뒀으면 나중의 끝내기가 다시 열지 않게
        NSApp.terminate(nil)
    }

    @objc func askUpdate() {   // 메뉴의 「업데이트…」: 서버를 끝낸 뒤 업데이트 화면으로 다시 연다
        if setupMode == nil { relaunch(update: true) }
    }

    func applicationWillTerminate(_ note: Notification) {
        stopInstaller()
        if selftest, step == 5 { say("logout allowed") }
        guard let path = reopenPath, !selftest else { return }
        let p = Process()   // 이 앱이 완전히 끝난 뒤에 연다
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", "while kill -0 \"$1\" 2>/dev/null; do sleep 0.2; done; if [ -n \"$3\" ]; then exec /usr/bin/open \"$2\" --args \"$3\"; fi; exec /usr/bin/open \"$2\"",
                       "sh", String(ProcessInfo.processInfo.processIdentifier), path, reopenUpdate ? "--update" : ""]
        try? p.run()
    }

    // --- 메뉴 ---

    @objc func showWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func reloadPage() {
        if let base = base { web.load(URLRequest(url: base)) }
    }

    @objc func startAudio() { command("start") }

    @objc func stopRecording() { command("stop") }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // --- 끝내기 ---

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let p = server, p.isRunning else { return .terminateNow }
        if state == "idle", loggingOut() {   // 취소라고 답하면 macOS가 로그아웃·재시동을 그만둔다. 서버가 끝날 때까지만 기다리게 한다
            leaving = true
            attempt += 1
            let mine = attempt
            DispatchQueue.main.asyncAfter(deadline: .now() + 30) { [weak self] in
                if self?.attempt == mine { self?.stay() }   // 앞선 시도의 것이 다음 시도를 그만두게 하지 않는다
            }
            if ready {
                web.evaluateJavaScript("shellCommand('quit') === true") { [weak self] quitting, error in
                    if error != nil { self?.interruptServer() }                 // 화면이 답하지 못한다
                    else if quitting as? Bool != true { self?.stay() }          // 화면이 묻는다(처리 중인 작업, 앱이 띄운 Ollama)
                }
            } else {
                interruptServer()
            }
            return .terminateLater
        }
        if ready {
            showWindow()        // 녹화·처리 중이거나 앱이 띄운 Ollama가 있으면 화면이 묻는다
            command("quit")     // 서버가 녹화를 마무리하고 끝나면 serverEnded가 앱을 끝낸다
        } else {
            interruptServer()
        }
        return .terminateCancel
    }

    func loggingOut() -> Bool {   // 로그아웃·재시동·종료 때 macOS가 보내는 끝내기에는 까닭이 붙어 있다. Cmd-Q에는 없다
        guard let event = NSAppleEventManager.shared().currentAppleEvent, event.eventID == AEEventID(kAEQuitApplication) else { return false }
        return event.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason)) != nil
    }

    func stay() {   // 로그아웃을 기다리게 했지만 끝낼 수 없다
        guard leaving else { return }
        leaving = false
        NSApp.reply(toApplicationShouldTerminate: false)
        showWindow()
    }

    func interruptServer() {   // 화면에 말할 수 없을 때: 터미널의 Ctrl-C와 같은 신호. 서버가 녹화를 마무리하고 끝난다
        guard let p = server, p.isRunning else { return }
        p.interrupt()
        DispatchQueue.main.asyncAfter(deadline: .now() + 40) { [weak self] in
            if let p = self?.server, p.isRunning { p.terminate() }
        }
    }
}

let shell = Shell()
NSApplication.shared.delegate = shell
NSApplication.shared.run()
