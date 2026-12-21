// Menu bar button for Supernote. Click: sync. Right-click: menu. Drop PDF or EPUB files on it, or use Send File…,
// to send them to the tablet's INBOX. The work lives in sync.sh.
import AppKit
import ServiceManagement
import UniformTypeIdentifiers

let home = FileManager.default.homeDirectoryForCurrentUser
let logURL = home.appending(path: "Library/Logs/Sync Supernote.log")
let script = Bundle.main.path(forResource: "sync", ofType: "sh")

enum Job { case sync, send }

enum Phase: Equatable {
    case idle, working(Job), done(Job), failed(String)

    var symbol: String {
        switch self {
        case .idle: "pencil.and.scribble"
        case .working: "arrow.triangle.2.circlepath"
        case .done: "checkmark"
        case .failed: "exclamationmark.triangle"
        }
    }
    var label: String {
        switch self {
        case .idle: "Sync Supernote"
        case .working(.sync): "Syncing Supernote"
        case .working(.send): "Sending to Supernote"
        case .done(.sync): "Supernote synced"
        case .done(.send): "Sent to Supernote"
        case .failed(let why): why
        }
    }
}

/// The script's last line carries the outcome, behind a ✅, ⚠️ or ❌.
func outcome(exit code: Int32, log: String, job: Job) -> Phase {
    if code == 0 { return .done(job) }
    let last = log.split(separator: "\n").last { $0.hasPrefix("❌ ") }
    return .failed(last.map { String($0.dropFirst(2)) } ?? "The \(job == .sync ? "sync" : "send") stopped early. The log has the details.")
}

/// Only PDF and EPUB go to the tablet.
func sendable(_ url: URL) -> Bool { ["pdf", "epub"].contains(url.pathExtension.lowercased()) }

/// What the "Open at Login" item does, from the live status.
enum LoginAction { case register, unregister, openSettings }
func loginAction(_ status: SMAppService.Status) -> LoginAction {
    switch status {
    case .enabled: .unregister
    case .requiresApproval: .openSettings
    default: .register
    }
}

/// Register at login on the very first launch only, so turning it off later sticks.
/// A never-registered app reports `.notFound`, not `.notRegistered`.
func shouldRegisterOnFirstLaunch(offered: Bool, status: SMAppService.Status) -> Bool {
    !offered && status != .enabled && status != .requiresApproval
}

/// Where the dated notes land, as `sync.sh --notes-dir` reports it.
func notesDir() -> URL? {
    guard let script else { return nil }
    let run = Process()
    run.executableURL = URL(fileURLWithPath: "/bin/bash")
    run.arguments = [script, "--notes-dir"]
    let out = Pipe()
    run.standardOutput = out
    guard (try? run.run()) != nil else { return nil }
    let path = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        .trimmingCharacters(in: .whitespacesAndNewlines)
    run.waitUntilExit()
    return run.terminationStatus == 0 && !path.isEmpty ? URL(fileURLWithPath: path) : nil
}

/// Lets clicks through to the status button underneath.
final class Icon: NSImageView {
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

/// Covers the status button and takes file drops. It doesn't handle mouse events, so clicks
/// travel up the responder chain to the button, which behaves as if nothing were on top.
final class DropTarget: NSView {
    var onDrop: ([URL]) -> Void = { _ in }

    override init(frame: NSRect) {
        super.init(frame: frame)
        registerForDraggedTypes([.fileURL])
    }
    required init?(coder: NSCoder) { fatalError() }

    private func files(_ info: NSDraggingInfo) -> [URL] {
        info.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
    }
    private func light(_ on: Bool) { (superview as? NSButton)?.highlight(on) }

    override func draggingEntered(_ info: NSDraggingInfo) -> NSDragOperation {
        let urls = files(info)
        guard !urls.isEmpty, urls.allSatisfy(sendable) else { return [] }
        light(true)
        return .copy
    }
    override func draggingExited(_ info: NSDraggingInfo?) { light(false) }
    override func draggingEnded(_ info: NSDraggingInfo) { light(false) }
    override func performDragOperation(_ info: NSDraggingInfo) -> Bool {
        light(false)
        onDrop(files(info))
        return true
    }
}

final class App: NSObject, NSApplicationDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: 28)
    private let icon = Icon()
    private let popover = NSPopover()
    private var process: Process?
    private var sending: [URL] = []  // the copies being sent now
    private var waiting: [[URL]] = []  // batches that arrived while busy, in order
    private var phase = Phase.idle { didSet { render() } }
    private var lastSync: Date? {
        get { UserDefaults.standard.object(forKey: "lastSync") as? Date }
        set { UserDefaults.standard.set(newValue, forKey: "lastSync") }
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        guard let button = item.button else { return }
        icon.frame = button.bounds
        icon.autoresizingMask = [.width, .height]
        icon.symbolConfiguration = .init(pointSize: 14, weight: .medium)
        button.addSubview(icon)
        let drop = DropTarget(frame: button.bounds)
        drop.autoresizingMask = [.width, .height]
        drop.onDrop = { [weak self] in self?.enqueue($0) }
        button.addSubview(drop)
        button.target = self
        button.action = #selector(clicked)
        button.sendAction(on: [.leftMouseUp, .rightMouseUp])
        popover.behavior = .transient
        render()
        offerLoginItem()
    }

    func application(_ app: NSApplication, open urls: [URL]) { enqueue(urls) }

    /// The app is meant to stay running: ask macOS to open it at login, once.
    private func offerLoginItem() {
        let defaults = UserDefaults.standard
        guard !defaults.bool(forKey: "loginItemOffered") else { return }
        if shouldRegisterOnFirstLaunch(offered: false, status: SMAppService.mainApp.status) {
            // Not remembered on failure, so the next launch tries again.
            do { try SMAppService.mainApp.register() } catch { return NSLog("Open at Login: %@", error.localizedDescription) }
        }
        defaults.set(true, forKey: "loginItemOffered")
    }

    @objc private func toggleLogin() {
        do {
            switch loginAction(SMAppService.mainApp.status) {
            case .register: try SMAppService.mainApp.register()
            case .unregister: try SMAppService.mainApp.unregister()
            case .openSettings: SMAppService.openSystemSettingsLoginItems()
            }
        } catch { fail(error.localizedDescription) }
    }

    func applicationWillTerminate(_ note: Notification) { process?.terminate() }

    private func render() {
        let image = NSImage(systemSymbolName: phase.symbol, accessibilityDescription: nil)!
        icon.removeAllSymbolEffects()
        icon.setSymbolImage(image, contentTransition: .replace)
        if case .working = phase, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            icon.addSymbolEffect(.rotate, options: .repeat(.continuous))
        }
        item.button?.toolTip = phase.label
        item.button?.setAccessibilityLabel(phase.label)
    }

    @objc private func clicked() {
        let event = NSApp.currentEvent
        if event?.type == .rightMouseUp || event?.modifierFlags.contains(.control) == true { showMenu() } else { sync() }
    }

    @objc private func sync() { if let script { start(.sync, [script]) } }

    private func start(_ job: Job, _ arguments: [String]) {
        guard process == nil else { return }
        if job == .sync { popover.close() }
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        guard let log = try? FileHandle(forWritingTo: logURL) else { return fail("Can’t write the sync log.") }
        let run = Process()
        run.executableURL = URL(fileURLWithPath: "/bin/bash")
        run.arguments = arguments
        run.standardOutput = log
        run.standardError = log
        run.terminationHandler = { [weak self] ended in
            DispatchQueue.main.async { self?.finish(ended.terminationStatus, job) }
        }
        do { try run.run() } catch { return fail("Couldn’t start the \(job == .sync ? "sync" : "send").") }
        process = run
        phase = .working(job)
    }

    /// Files come from a drop, Send File…, or Open With. Copy first: a print dialog deletes its file
    /// once the handler returns. Sent one batch at a time; anything that arrives while busy waits.
    private func enqueue(_ urls: [URL]) {
        guard !urls.isEmpty else { return }
        guard urls.allSatisfy(sendable) else { return fail("Only PDF and EPUB files can be sent.") }
        var copies: [URL] = []
        for url in urls {
            let dir = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
            let copy = dir.appending(path: url.lastPathComponent)
            do {
                try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
                try FileManager.default.copyItem(at: url, to: copy)
                copies.append(copy)
            } catch {
                try? FileManager.default.removeItem(at: dir)
                fail("Can’t read \(url.lastPathComponent).")
            }
        }
        guard !copies.isEmpty else { return }
        waiting.append(copies)
        sendNext()
    }

    private func sendNext() {
        guard process == nil, let script, !waiting.isEmpty else { return }
        sending = waiting.removeFirst()
        start(.send, [script, "--send"] + sending.map(\.path))
    }

    private func finish(_ code: Int32, _ job: Job) {
        process = nil
        for copy in sending { try? FileManager.default.removeItem(at: copy.deletingLastPathComponent()) }
        sending = []
        switch outcome(exit: code, log: (try? String(contentsOf: logURL, encoding: .utf8)) ?? "", job: job) {
        case .failed(let why): fail(why)
        default:
            if job == .sync { lastSync = .now }
            phase = .done(job)
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
                if self?.phase == .done(job) { self?.phase = .idle }
            }
        }
        sendNext()
    }

    private func fail(_ why: String) {
        phase = .failed(why)
        guard let button = item.button else { return }
        let text = NSTextField(wrappingLabelWithString: why)
        text.font = .systemFont(ofSize: 13)
        text.preferredMaxLayoutWidth = 240
        text.translatesAutoresizingMaskIntoConstraints = false
        let view = NSView()
        view.addSubview(text)
        NSLayoutConstraint.activate([
            text.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 16),
            text.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16),
            text.topAnchor.constraint(equalTo: view.topAnchor, constant: 12),
            text.bottomAnchor.constraint(equalTo: view.bottomAnchor, constant: -12),
            text.widthAnchor.constraint(equalToConstant: 240),
        ])
        let controller = NSViewController()
        controller.view = view
        popover.contentViewController = controller
        popover.contentSize = view.fittingSize
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
    }

    private func showMenu() {
        let menu = NSMenu()
        menu.autoenablesItems = false
        let synced = lastSync.map { "Last synced \($0.formatted(.relative(presentation: .named)))" } ?? "Not synced yet"
        menu.addItem(withTitle: phase == .working(.sync) ? "Syncing…" : phase == .working(.send) ? "Sending…" : synced, action: nil, keyEquivalent: "").isEnabled = false
        menu.addItem(.separator())
        for (title, action) in [("Send File…", #selector(chooseFiles)), ("Open Latest Note", #selector(openLatest)), ("Show Log", #selector(showLog))] {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        let login = menu.addItem(withTitle: "Open at Login", action: #selector(toggleLogin), keyEquivalent: "")
        login.target = self
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        menu.addItem(withTitle: "Quit", action: #selector(NSApplication.terminate), keyEquivalent: "q").target = NSApp
        item.menu = menu
        item.button?.performClick(nil)
        item.menu = nil
    }

    @objc private func openLatest() {
        guard let journals = notesDir() else { return fail("Can’t tell where your notes are saved.") }
        let names = (try? FileManager.default.contentsOfDirectory(atPath: journals.path)) ?? []
        let dated = names.filter { $0.wholeMatch(of: #/\d{4}-\d{2}-\d{2}\.md/#) != nil }
        guard let latest = dated.max() else { return fail("No dated notes in your notes folder yet.") }
        NSWorkspace.shared.open(journals.appending(path: latest))
    }

    @objc private func chooseFiles() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.pdf, .epub]
        panel.allowsMultipleSelection = true
        NSApp.activate()
        if panel.runModal() == .OK { enqueue(panel.urls) }
    }

    @objc private func showLog() { NSWorkspace.shared.open(logURL) }
}

if CommandLine.arguments.contains("--self-check") {
    assert(outcome(exit: 0, log: "❌ a retried step\n✅ Synced.", job: .sync) == .done(.sync))
    assert(outcome(exit: 1, log: "noise\n\n❌ Can’t find it.\n", job: .send) == .failed("Can’t find it."))
    assert(outcome(exit: 15, log: "", job: .sync) == .failed("The sync stopped early. The log has the details."))
    assert(outcome(exit: 15, log: "", job: .send) == .failed("The send stopped early. The log has the details."))
    assert(Phase.working(.send).label == "Sending to Supernote" && Phase.done(.send).label == "Sent to Supernote")
    assert(sendable(URL(fileURLWithPath: "/a/B.PDF")) && sendable(URL(fileURLWithPath: "/a/b.epub")))
    assert(!sendable(URL(fileURLWithPath: "/a/b.txt")) && !sendable(URL(fileURLWithPath: "/a/pdf")))
    assert(loginAction(.enabled) == .unregister && loginAction(.requiresApproval) == .openSettings)
    assert(loginAction(.notRegistered) == .register && loginAction(.notFound) == .register)
    assert(shouldRegisterOnFirstLaunch(offered: false, status: .notRegistered))
    assert(shouldRegisterOnFirstLaunch(offered: false, status: .notFound))
    assert(!shouldRegisterOnFirstLaunch(offered: true, status: .notRegistered))
    assert(!shouldRegisterOnFirstLaunch(offered: false, status: .enabled))
    assert(!shouldRegisterOnFirstLaunch(offered: false, status: .requiresApproval))
    print("ok")
} else {
    let app = NSApplication.shared
    let delegate = App()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    app.run()
}
