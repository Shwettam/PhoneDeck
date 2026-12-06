// PhoneDeck menu-bar app: runs the PhoneDeck server (server.py) in the background and
// shows its QR code and link, an on/off switch and Quit in the menu bar. No Dock icon.
import AppKit
import ApplicationServices
import CoreImage.CIFilterBuiltins

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    let bundled = Bundle.main.resourceURL!.appendingPathComponent("deck")  // server.py, web/, defaults
    let data = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("PhoneDeck")  // your config.json, PIN, log
    var server: Process?
    var url: String?
    var status = "Off"
    var wantOn = false

    // The server runs from a copy outside the app, so updating it doesn't change the app's
    // signature (macOS would then ask for the Accessibility permission again).
    var deck: URL { data.appendingPathComponent("deck") }
    let python = Bundle.main.resourceURL!.appendingPathComponent("python/bin/python3")  // bundled: nothing to install
    var logFile: URL { data.appendingPathComponent("phonedeck.log") }

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem.button?.image = NSImage(systemSymbolName: "square.grid.3x3.square",
                                           accessibilityDescription: "PhoneDeck")
        let menu = NSMenu()
        menu.delegate = self
        statusItem.menu = menu
        askForAccessibility()
        turnOn()
        if firewallBlocksPhones() { DispatchQueue.main.async { self.allowThroughFirewall() } }
    }

    func applicationWillTerminate(_ notification: Notification) {
        server?.terminate()
        server?.waitUntilExit()
    }

    // MARK: menu

    func menuNeedsUpdate(_ menu: NSMenu) { build(menu) }

    func refresh() {
        DispatchQueue.main.async { if let menu = self.statusItem.menu { self.build(menu) } }
    }

    let menuWidth: CGFloat = 300  // the menu keeps this width whatever it shows

    func build(_ menu: NSMenu) {
        menu.removeAllItems()
        menu.minimumWidth = menuWidth
        menu.addItem(viewItem(header()))
        if !AXIsProcessTrusted() {
            let warn = item("Allow control of your Mac…", #selector(openAccessibility))
            warn.image = NSImage(systemSymbolName: "exclamationmark.triangle.fill", accessibilityDescription: "Needs permission")
            warn.toolTip = "Buttons on the phone can't press keys until this is allowed"
            menu.addItem(warn)
        }
        if firewallBlocksPhones() {
            let warn = item("Allow phones to connect…", #selector(allowThroughFirewall))
            warn.image = NSImage(systemSymbolName: "exclamationmark.triangle.fill", accessibilityDescription: "Needs permission")
            warn.toolTip = "The macOS firewall is blocking phones until PhoneDeck is allowed"
            menu.addItem(warn)
        }
        if let url = url, server != nil {
            menu.addItem(viewItem(qrView(url)))
            menu.addItem(NSMenuItem(title: "Scan with your phone's camera", action: nil, keyEquivalent: ""))
            let link = item("Copy link", #selector(copyLink), key: "c")  // the link itself isn't shown
            link.toolTip = "Copies the link to open on your phone"
            menu.addItem(link)
            menu.addItem(.separator())
            let phones = connectedPhones()
            menu.addItem(NSMenuItem(title: phones.isEmpty ? "No phone connected" : "Connected phones",
                                    action: nil, keyEquivalent: ""))
            for phone in phones {
                let name = String((phone["name"] ?? "Phone").prefix(22))  // long names would widen the menu
                let row = NSMenuItem(title: "\(name) · since \(phone["since"] ?? "")", action: nil, keyEquivalent: "")
                row.toolTip = phone["ip"]
                row.image = NSImage(systemSymbolName: "iphone", accessibilityDescription: "Phone")
                menu.addItem(row)
                let kick = item("Disconnect", #selector(disconnect(_:)))
                kick.indentationLevel = 1
                kick.representedObject = phone["id"]
                kick.toolTip = "Disconnects this phone and changes the PIN, so it can't reconnect by itself"
                menu.addItem(kick)
            }
        } else if status.hasPrefix("Couldn") || status.hasPrefix("Stopped") {
            menu.addItem(item("Show log…", #selector(showLog)))
        }
        menu.addItem(.separator())
        menu.addItem(item("Edit buttons (config.json)…", #selector(showConfig)))
        menu.addItem(.separator())
        menu.addItem(item("Quit PhoneDeck", #selector(quit), key: "q"))
    }

    func item(_ title: String, _ action: Selector, key: String = "") -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.target = self
        return i
    }

    func viewItem(_ view: NSView) -> NSMenuItem {
        let i = NSMenuItem()
        i.view = view
        return i
    }

    func header() -> NSView {
        let box = NSView(frame: NSRect(x: 0, y: 0, width: menuWidth, height: 46))
        let title = NSTextField(labelWithString: "PhoneDeck")
        title.font = .boldSystemFont(ofSize: 14)
        title.frame = NSRect(x: 14, y: 22, width: menuWidth - 90, height: 18)
        let sub = NSTextField(labelWithString: status)
        sub.font = .systemFont(ofSize: 11)
        sub.textColor = .secondaryLabelColor
        sub.frame = NSRect(x: 14, y: 5, width: menuWidth - 80, height: 16)
        sub.lineBreakMode = .byTruncatingTail
        let toggle = NSSwitch(frame: NSRect(x: menuWidth - 60, y: 11, width: 46, height: 24))
        toggle.state = wantOn ? .on : .off
        toggle.target = self
        toggle.action = #selector(toggled(_:))
        toggle.setAccessibilityLabel("PhoneDeck on or off")
        [title, sub, toggle].forEach(box.addSubview)
        return box
    }

    func qrView(_ text: String) -> NSView {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        filter.correctionLevel = "M"
        let box = NSView(frame: NSRect(x: 0, y: 0, width: menuWidth, height: 212))
        if let ci = filter.outputImage?.transformed(by: CGAffineTransform(scaleX: 7, y: 7)) {
            let rep = NSCIImageRep(ciImage: ci)
            let image = NSImage(size: rep.size)
            image.addRepresentation(rep)
            let view = NSImageView(frame: NSRect(x: (menuWidth - 200) / 2, y: 6, width: 200, height: 200))
            view.image = image
            view.imageScaling = .scaleProportionallyUpOrDown
            view.wantsLayer = true
            view.layer?.backgroundColor = NSColor.white.cgColor  // QR codes need a light background
            view.layer?.cornerRadius = 8
            view.setAccessibilityLabel("QR code for \(text)")
            box.addSubview(view)
        }
        return box
    }

    @objc func toggled(_ sender: NSSwitch) { sender.state == .on ? turnOn() : turnOff() }

    @objc func copyLink() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(url ?? "", forType: .string)
    }

    // The server only answers these on 127.0.0.1 (this Mac), never to phones.
    func adminRequest(_ path: String, post: Bool = false) -> Data? {
        var req = URLRequest(url: URL(string: "http://127.0.0.1:8765/admin/\(path)")!, timeoutInterval: 1)
        if post {
            req.httpMethod = "POST"
            req.setValue("1", forHTTPHeaderField: "X-PhoneDeck")
        }
        var result: Data?
        let done = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: req) { data, _, _ in result = data; done.signal() }.resume()
        _ = done.wait(timeout: .now() + 1.5)
        return result
    }

    func connectedPhones() -> [[String: String]] {
        guard let data = adminRequest("clients"),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let phones = json["phones"] as? [[String: String]] else { return [] }
        return phones
    }

    @objc func disconnect(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String else { return }
        DispatchQueue.global().async { _ = self.adminRequest("disconnect?id=\(id)", post: true) }
    }

    /// Shows macOS's own "PhoneDeck would like to control this computer" prompt (only if not allowed yet).
    /// macOS ties the permission to this exact build, so an updated PhoneDeck asks again.
    func askForAccessibility() {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
    }

    // MARK: firewall
    // The macOS firewall silently drops the phone's connection unless the server's own Python is on its allowed
    // list. (Allowing PhoneDeck.app doesn't cover it, and ad-hoc signed apps aren't allowed automatically.)
    let firewallTool = "/usr/libexec/ApplicationFirewall/socketfilterfw"
    var serverBinary: String { python.resolvingSymlinksInPath().path }

    func firewallBlocksPhones() -> Bool {
        guard output(firewallTool, ["--getglobalstate"]).contains("enabled") else { return false }
        // --getappblocked says "permitted" even for unknown programs, so read the real allowed list.
        let list = output(firewallTool, ["--listapps"])
        guard let r = list.range(of: serverBinary + " ") ?? list.range(of: serverBinary + "\n") else { return true }
        return !list[r.upperBound...].prefix(60).contains("Allow incoming")
    }

    /// Shows macOS's password dialog once, then adds the server to the firewall's allowed list.
    @objc func allowThroughFirewall() {
        let p = serverBinary.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"")
        let script = """
            set p to quoted form of "\(p)"
            do shell script "\(firewallTool) --add " & p & " && \(firewallTool) --unblockapp " & p ¬
                with administrator privileges with prompt "PhoneDeck needs to let your phone connect through the macOS firewall."
            """
        var error: NSDictionary?
        NSAppleScript(source: script)?.executeAndReturnError(&error)
        refresh()
    }

    func output(_ path: String, _ args: [String]) -> String {
        let p = Process(), pipe = Pipe()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return "" }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return String(decoding: data, as: UTF8.self)
    }

    @objc func openAccessibility() {
        askForAccessibility()
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
    }

    @objc func showConfig() {
        NSWorkspace.shared.activateFileViewerSelecting([data.appendingPathComponent("config.json")])
    }

    @objc func showLog() { NSWorkspace.shared.open(logFile) }

    @objc func quit() {
        turnOff()
        NSApp.terminate(nil)
    }

    // MARK: server

    func set(_ text: String) {
        status = text
        refresh()
    }

    func turnOn() {
        guard server == nil else { return }
        wantOn = true
        set("Starting…")
        DispatchQueue.global().async {
            do {
                try self.setUp()
                try self.launch()
            } catch {
                self.wantOn = false
                self.set("Couldn't start: \(error.localizedDescription)")
            }
        }
    }

    func turnOff() {
        wantOn = false
        server?.terminate()
        set("Off")
    }

    /// First run: copy the default buttons.
    func setUp() throws {
        let fm = FileManager.default
        try fm.createDirectory(at: data, withIntermediateDirectories: true)
        let stamp = { (dir: URL) in try? String(contentsOf: dir.appendingPathComponent("VERSION"), encoding: .utf8) }
        let config = data.appendingPathComponent("config.json")
        if stamp(deck) == nil || stamp(deck) != stamp(bundled) {  // first run, or a newer PhoneDeck was installed
            // Buttons the user never edited follow the new version's defaults; edited ones are kept.
            let untouched = fm.contentsEqual(atPath: config.path, andPath: deck.appendingPathComponent("config.json").path)
            try? fm.removeItem(at: deck)
            try fm.copyItem(at: bundled, to: deck)
            if untouched { try? fm.removeItem(at: config) }
        }
        if !fm.fileExists(atPath: config.path) {
            try fm.copyItem(at: deck.appendingPathComponent("config.json"), to: config)
        }
    }

    func launch() throws {
        FileManager.default.createFile(atPath: logFile.path, contents: nil)
        let log = try FileHandle(forWritingTo: logFile)
        log.write("PhoneDeck accessibility: \(AXIsProcessTrusted() ? "allowed" : "NOT allowed")\n".data(using: .utf8)!)
        let p = Process()
        p.executableURL = python
        p.arguments = [deck.appendingPathComponent("server.py").path]
        p.currentDirectoryURL = data
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        env["DECK_DATA"] = data.path
        env["DECK_HOST_APP"] = "PhoneDeck"
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { h in
            let chunk = h.availableData
            log.write(chunk)
            if let text = String(data: chunk, encoding: .utf8),
               let r = text.range(of: #"open:\s+(http\S+)"#, options: .regularExpression) {
                self.url = String(text[r]).components(separatedBy: CharacterSet.whitespaces).last
                self.set("On: connect your phone")
            } else if let text = String(data: chunk, encoding: .utf8), text.contains("Phone ") {
                self.refresh()  // a phone connected or disconnected: update the list
            }
        }
        p.terminationHandler = { _ in
            pipe.fileHandleForReading.readabilityHandler = nil
            DispatchQueue.main.async {
                self.server = nil
                self.url = nil
                self.set(self.wantOn ? "Stopped unexpectedly" : "Off")
                self.wantOn = false
            }
        }
        try p.run()
        DispatchQueue.main.sync { self.server = p }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)  // menu bar only, no Dock icon
app.run()
