// Menu bar button for Supernote sync. Click: sync. Right-click: menu. The work lives in sync.sh.
import AppKit

let home = FileManager.default.homeDirectoryForCurrentUser
let logURL = home.appending(path: "Library/Logs/Sync Supernote.log")
let script = Bundle.main.path(forResource: "sync", ofType: "sh")

enum Phase: Equatable {
    case idle, working, done, failed(String)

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
        case .working: "Syncing Supernote"
        case .done: "Supernote synced"
        case .failed(let why): why
        }
    }
}

/// The script's last line carries the outcome, behind a ✅, ⚠️ or ❌.
func outcome(exit code: Int32, log: String) -> Phase {
    if code == 0 { return .done }
    let last = log.split(separator: "\n").last { $0.hasPrefix("❌ ") }
    return .failed(last.map { String($0.dropFirst(2)) } ?? "The sync stopped early. The log has the details.")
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

final class App: NSObject, NSApplicationDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: 28)
    private let icon = Icon()
    private let popover = NSPopover()
    private var process: Process?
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
        button.target = self
        button.action = #selector(clicked)
        button.sendAction(on: [.leftMouseUp, .rightMouseUp])
        popover.behavior = .transient
        render()
    }

    func applicationWillTerminate(_ note: Notification) { process?.terminate() }

    private func render() {
        let image = NSImage(systemSymbolName: phase.symbol, accessibilityDescription: nil)!
        icon.removeAllSymbolEffects()
        icon.setSymbolImage(image, contentTransition: .replace)
        if phase == .working, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            icon.addSymbolEffect(.rotate, options: .repeat(.continuous))
        }
        item.button?.toolTip = phase.label
        item.button?.setAccessibilityLabel(phase.label)
    }

    @objc private func clicked() {
        let event = NSApp.currentEvent
        if event?.type == .rightMouseUp || event?.modifierFlags.contains(.control) == true { showMenu() } else { sync() }
    }

    @objc private func sync() {
        guard process == nil, let script else { return }
        popover.close()
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        guard let log = try? FileHandle(forWritingTo: logURL) else { return fail("Can’t write the sync log.") }
        let run = Process()
        run.executableURL = URL(fileURLWithPath: "/bin/bash")
        run.arguments = [script]
        run.standardOutput = log
        run.standardError = log
        run.terminationHandler = { [weak self] ended in
            DispatchQueue.main.async { self?.finish(ended.terminationStatus) }
        }
        do { try run.run() } catch { return fail("Couldn’t start the sync.") }
        process = run
        phase = .working
    }

    private func finish(_ code: Int32) {
        process = nil
        switch outcome(exit: code, log: (try? String(contentsOf: logURL, encoding: .utf8)) ?? "") {
        case .failed(let why): fail(why)
        default:
            lastSync = .now
            phase = .done
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
                if self?.phase == .done { self?.phase = .idle }
            }
        }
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
        menu.addItem(withTitle: phase == .working ? "Syncing…" : synced, action: nil, keyEquivalent: "").isEnabled = false
        menu.addItem(.separator())
        for (title, action) in [("Open Latest Note", #selector(openLatest)), ("Show Log", #selector(showLog))] {
            menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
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

    @objc private func showLog() { NSWorkspace.shared.open(logURL) }
}

if CommandLine.arguments.contains("--self-check") {
    assert(outcome(exit: 0, log: "❌ a retried step\n✅ Synced.") == .done)
    assert(outcome(exit: 1, log: "noise\n\n❌ Can’t find it.\n") == .failed("Can’t find it."))
    assert(outcome(exit: 15, log: "") == .failed("The sync stopped early. The log has the details."))
    print("ok")
} else {
    let app = NSApplication.shared
    let delegate = App()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    app.run()
}
