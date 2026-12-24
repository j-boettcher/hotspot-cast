// Menu bar icon with on/off switch, volume slider and output selection.
import AppKit
import ServiceManagement

final class MenuBar: NSObject, NSApplicationDelegate, NSMenuDelegate, NSMenuItemValidation {
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let toggle = NSSwitch()
    private let statusLabel = NSTextField(wrappingLabelWithString: "")
    private let slider = NSSlider(value: 30, minValue: 0, maxValue: 100, target: nil, action: nil)
    private let percentLabel = NSTextField(labelWithString: "")
    private let outputItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let outputMenu = NSMenu()
    private let excludeItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let excludeMenu = NSMenu()
    private let delayMenu = NSMenu()
    private let loginItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let autoStartItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let updateItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let checkItem = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let updates = UpdateCheck(current: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0")
    private var stream: Stream?
    private var outputs: [Output] = []
    private var isSearching = false
    private var startAfterSearch = false
    private let defaults = UserDefaults.standard

    private var target: String? {
        get { defaults.string(forKey: "target") }
        set { defaults.set(newValue, forKey: "target") }
    }
    /// Names of the pairs whose left and right sides are swapped
    private var swappedPairs: [String] {
        get { defaults.stringArray(forKey: "swappedPairs") ?? [] }
        set { defaults.set(newValue, forKey: "swappedPairs") }
    }

    /// Bundle IDs of the apps that keep playing on the Mac
    private var excludedApps: [String] {
        get { defaults.stringArray(forKey: "excludedApps") ?? [] }
        set { defaults.set(newValue, forKey: "excludedApps") }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        defaults.register(defaults: ["volume": 30, "latency": Self.normalLatency])
        slider.integerValue = defaults.integer(forKey: "volume")
        statusItem.autosaveName = "HotspotCast"
        statusItem.menu = makeMenu()
        show(L("Off, audio plays on the Mac"), on: false)
        updateOutputMenu()
        updates.start()
        search()
        observeOutputDevice { [weak self] in self?.stream?.outputDeviceChanged() }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil,
                                                          queue: .main) { [weak self] _ in self?.stream?.macDidWake() }
        if CommandLine.arguments.contains("--on") || defaults.bool(forKey: "autoStart") { turn(on: true) }
    }

    func applicationWillTerminate(_ notification: Notification) { stream?.stop() }

    // MARK: Controls

    @objc private func toggled() { turn(on: toggle.state == .on) }

    @objc private func volumeChanged() {
        updatePercentLabel()
        defaults.set(slider.integerValue, forKey: "volume")
        stream?.setVolume(slider.integerValue)
    }

    private func turn(on: Bool) {
        stream?.stop()
        stream = nil
        startAfterSearch = false
        guard on else { show(L("Off, audio plays on the Mac"), on: false); return }
        guard let target else {
            // Nothing chosen yet: if there is only one output, use it after the search
            startAfterSearch = true
            show(L("Searching for speakers …"), on: true)
            search()
            return
        }
        show(L("Connecting …"), on: true)
        do {
            stream = try Stream(target: target, swapSides: swappedPairs.contains(target),
                                latency: defaults.integer(forKey: "latency"), volume: slider.integerValue,
                                excludedApps: Set(excludedApps)) { [weak self] in self?.handle($0) }
        } catch { show("\(error)", on: false) }
    }

    private func handle(_ event: Stream.Event) {
        let name = target ?? ""
        switch event {
        case .searching: show(L("Searching for “%@”. Allow network access if macOS asks.", name), on: true)
        case .waiting(let forSecond):
            show(forSecond ? L("Waiting for the second speaker …") : L("Waiting until “%@” is reachable …", name), on: true)
        case .connecting: show(L("Connecting …"), on: true)
        case .paused: show(L("Paused, continues when audio plays"), on: true)
        case .playing: show(L("Playing on %@", name), on: true)
        case .interrupted: show(L("Interrupted, reconnecting …"), on: true)
        case .silence: show(L("Connected, but there is no audio"), on: true)
        case .volume(let volume):
            slider.integerValue = volume
            updatePercentLabel()
            // Muted on the Mac: keep the volume for the next start
            if volume > 0 { defaults.set(volume, forKey: "volume") }
        case .ended(let error):
            stream = nil
            show(error ?? L("Off, audio plays on the Mac"), on: false)
        }
    }

    // MARK: Automatic start

    @objc private func toggleLogin() {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled { try service.unregister() } else { try service.register() }
        } catch { logMessage("Login item: \(error)") }
        // The user has switched it off in System Settings before: only possible there again
        if service.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
        updateStartItems()
    }

    @objc private func toggleAutoStart() {
        defaults.set(!defaults.bool(forKey: "autoStart"), forKey: "autoStart")
        updateStartItems()
    }

    private func updateStartItems() {
        loginItem.state = SMAppService.mainApp.status == .enabled ? .on : .off
        autoStartItem.state = defaults.bool(forKey: "autoStart") ? .on : .off
    }

    // MARK: Excluded apps

    @objc private func toggleExcluded(_ item: NSMenuItem) {
        guard let app = item.representedObject as? String else { return }
        if excludedApps.contains(app) { excludedApps.removeAll { $0 == app } } else { excludedApps.append(app) }
        stream?.excludedApps = Set(excludedApps)
        updateExcludeMenu()
    }

    func updateExcludeMenu() {
        excludeMenu.removeAllItems()
        excludeMenu.autoenablesItems = false
        func addNote(_ text: String) {
            let item = NSMenuItem(title: text, action: nil, keyEquivalent: "")
            item.isEnabled = false
            excludeMenu.addItem(item)
        }
        func add(_ app: String, _ name: String) {
            let item = NSMenuItem(title: name, action: #selector(toggleExcluded(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = app
            item.state = excludedApps.contains(app) ? .on : .off
            excludeMenu.addItem(item)
        }
        addNote(L("Checked apps play on the Mac"))
        add(AudioApps.systemSounds, L("System Sounds"))
        // Apps with a Dock icon that have used audio, and those already excluded
        var apps = Set(excludedApps)
        for app in AudioApps.processes().map(\.app) where NSRunningApplication
            .runningApplications(withBundleIdentifier: app).contains(where: { $0.activationPolicy == .regular }) {
            apps.insert(app)
        }
        apps.insert("com.apple.FaceTime")
        apps.remove(AudioApps.systemSounds)
        let named = apps.map { app -> (app: String, name: String) in
            guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: app) else { return (app, app) }
            return (app, FileManager.default.displayName(atPath: url.path).replacingOccurrences(of: ".app", with: ""))
        }
        for entry in named.sorted(by: { $0.name.localizedStandardCompare($1.name) == .orderedAscending }) {
            add(entry.app, entry.name)
        }
        addNote(L("Apps appear here once they use audio"))
    }

    // MARK: Delay

    /// Milliseconds from sending to playing. The more, the more time to replace lost Wi-Fi packets.
    /// The buffer of hotspotcast.py adds another 250 ms.
    private static let shortLatency = 500, normalLatency = 750, stableLatency = 1500

    @objc private func delaySelected(_ item: NSMenuItem) {
        guard item.tag != defaults.integer(forKey: "latency") else { return }
        defaults.set(item.tag, forKey: "latency")
        updateDelayMenu()
        if stream != nil { turn(on: true) }  // applies to new connections only
    }

    func updateDelayMenu() {
        delayMenu.removeAllItems()
        for (title, latency) in [(L("Short (good Wi-Fi only)"), Self.shortLatency), (L("Normal"), Self.normalLatency),
                                 (L("Stable (weak Wi-Fi)"), Self.stableLatency)] {
            let item = NSMenuItem(title: title, action: #selector(delaySelected(_:)), keyEquivalent: "")
            item.target = self
            item.tag = latency
            item.state = latency == defaults.integer(forKey: "latency") ? .on : .off
            delayMenu.addItem(item)
        }
    }

    // MARK: New versions

    @objc private func showUpdate() { NSWorkspace.shared.open(UpdateCheck.page) }

    @objc private func toggleUpdateCheck() {
        updates.isEnabled.toggle()
        updateUpdateItems()
    }

    func updateUpdateItems() {
        checkItem.state = updates.isEnabled ? .on : .off
        updateItem.isHidden = updates.newerVersion == nil
        updateItem.title = L("Version %@ Is Available …", updates.newerVersion ?? "")
    }

    // MARK: Log

    /// Written by hotspotcast.py
    private let logFile = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/HotspotCast/hotspotcast.log")

    @objc private func showLog() { NSWorkspace.shared.open(logFile) }

    /// There is no log before the first start of the sender.
    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        item.action != #selector(showLog) || FileManager.default.fileExists(atPath: logFile.path)
    }

    // MARK: Output selection

    func menuWillOpen(_ menu: NSMenu) {
        updateStartItems()
        updateExcludeMenu()
        updateDelayMenu()
        updateUpdateItems()
        search()
    }

    private func search() {
        guard !isSearching else { return }
        isSearching = true
        updateOutputMenu()
        searchOutputs { [weak self] found in
            guard let self else { return }
            isSearching = false
            if let found { outputs = found }
            updateOutputMenu()
            guard startAfterSearch else { return }
            startAfterSearch = false
            if outputs.count == 1 {
                select(outputs[0].name, start: true)
            } else if outputs.isEmpty {
                show(L("No speakers found. Is local network access allowed for HotspotCast?"), on: false)
            } else {
                show(L("Please choose a speaker under “Output”"), on: false)
            }
        }
    }

    private func select(_ name: String, start: Bool) {
        target = name
        updateOutputMenu()
        if start || stream != nil || startAfterSearch { turn(on: true) }
    }

    @objc private func outputSelected(_ item: NSMenuItem) {
        guard let name = item.representedObject as? String, name != target else { return }
        select(name, start: false)
    }

    @objc private func swapSides() {
        guard let target else { return }
        if swappedPairs.contains(target) {
            swappedPairs.removeAll { $0 == target }
        } else {
            swappedPairs.append(target)
        }
        updateOutputMenu()
        if stream != nil { turn(on: true) }
    }

    func updateOutputMenu() {
        outputItem.title = target.map { L("Output: %@", $0) } ?? L("Output: not selected")
        outputMenu.removeAllItems()
        outputMenu.autoenablesItems = false
        for output in outputs {
            let item = NSMenuItem(title: output.isPair ? L("%@ (stereo pair)", output.name) : output.name,
                                  action: #selector(outputSelected(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = output.name
            item.state = output.name == target ? .on : .off
            outputMenu.addItem(item)
        }
        func addNote(_ text: String) {
            let item = NSMenuItem(title: text, action: nil, keyEquivalent: "")
            item.isEnabled = false
            outputMenu.addItem(item)
        }
        if let target, !isSearching, !outputs.contains(where: { $0.name == target }) {
            addNote(L("%@ (not found)", target))
        }
        if isSearching {
            addNote(L("Searching …"))
        } else if outputs.isEmpty {
            addNote(L("No speakers found"))
        }
        outputMenu.addItem(.separator())
        let swap = NSMenuItem(title: L("Swap Left and Right"), action: #selector(swapSides), keyEquivalent: "")
        swap.target = self
        swap.isEnabled = outputs.contains { $0.name == target && $0.isPair }
        swap.state = target.map(swappedPairs.contains) == true ? .on : .off
        outputMenu.addItem(swap)
    }

    // MARK: Appearance

    func show(_ text: String, on: Bool) {
        statusLabel.stringValue = text
        toggle.state = on ? .on : .off
        statusItem.button?.image = icon(on: on)
        statusItem.button?.toolTip = "HotspotCast: " + text
    }

    private func updatePercentLabel() { percentLabel.stringValue = L("%d%%", slider.integerValue) }

    func icon(on: Bool) -> NSImage? {
        let configuration = NSImage.SymbolConfiguration(pointSize: 14, weight: .regular)
        guard let speaker = NSImage(systemSymbolName: on ? "hifispeaker.fill" : "hifispeaker",
                                    accessibilityDescription: nil)?.withSymbolConfiguration(configuration)
        else { return nil }
        let image = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { rect in
            speaker.draw(at: NSPoint(x: (rect.width - speaker.size.width) / 2,
                                     y: (rect.height - speaker.size.height) / 2),
                         from: .zero, operation: .sourceOver, fraction: 1)
            if !on {
                let slash = NSBezierPath()
                slash.move(to: NSPoint(x: 2, y: 16))
                slash.line(to: NSPoint(x: 16, y: 2))
                slash.lineCapStyle = .round
                NSGraphicsContext.current?.compositingOperation = .destinationOut
                slash.lineWidth = 4
                slash.stroke()
                NSGraphicsContext.current?.compositingOperation = .sourceOver
                slash.lineWidth = 1.5
                slash.stroke()
            }
            return true
        }
        image.isTemplate = true
        image.accessibilityDescription = on ? L("HotspotCast, on") : L("HotspotCast, off")
        return image
    }

    func makeMenu() -> NSMenu {
        let title = NSTextField(labelWithString: "HotspotCast")
        title.font = .systemFont(ofSize: 13, weight: .semibold)
        statusLabel.font = .systemFont(ofSize: 11)
        statusLabel.textColor = .secondaryLabelColor
        statusLabel.preferredMaxLayoutWidth = 178  // up to the switch
        let volumeLabel = NSTextField(labelWithString: L("Volume"))
        volumeLabel.font = .systemFont(ofSize: 11)
        volumeLabel.textColor = .secondaryLabelColor
        percentLabel.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        percentLabel.alignment = layoutDirection == .rightToLeft ? .left : .right
        statusLabel.alignment = layoutDirection == .rightToLeft ? .right : .left
        updatePercentLabel()
        toggle.target = self
        toggle.action = #selector(toggled)
        toggle.setAccessibilityLabel(L("Stream to the speakers"))
        slider.target = self
        slider.action = #selector(volumeChanged)
        slider.isContinuous = true
        slider.setAccessibilityLabel(L("Speaker volume"))

        let view = NSView(frame: NSRect(x: 0, y: 0, width: 270, height: 112))
        view.autoresizingMask = .width  // the menu gets wider if an item needs it
        view.userInterfaceLayoutDirection = layoutDirection
        for subview in [title, statusLabel, toggle, volumeLabel, slider, percentLabel] {
            subview.translatesAutoresizingMaskIntoConstraints = false
            subview.userInterfaceLayoutDirection = layoutDirection
            view.addSubview(subview)
        }
        NSLayoutConstraint.activate([
            title.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 14),
            title.topAnchor.constraint(equalTo: view.topAnchor, constant: 8),
            toggle.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -14),
            toggle.topAnchor.constraint(equalTo: view.topAnchor, constant: 10),
            statusLabel.leadingAnchor.constraint(equalTo: title.leadingAnchor),
            statusLabel.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 2),
            statusLabel.trailingAnchor.constraint(lessThanOrEqualTo: toggle.leadingAnchor, constant: -8),
            volumeLabel.leadingAnchor.constraint(equalTo: title.leadingAnchor),
            volumeLabel.bottomAnchor.constraint(equalTo: slider.topAnchor, constant: -3),
            slider.leadingAnchor.constraint(equalTo: title.leadingAnchor),
            slider.bottomAnchor.constraint(equalTo: view.bottomAnchor, constant: -8),
            slider.trailingAnchor.constraint(equalTo: percentLabel.leadingAnchor, constant: -8),
            percentLabel.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -14),
            percentLabel.centerYAnchor.constraint(equalTo: slider.centerYAnchor),
            percentLabel.widthAnchor.constraint(equalToConstant: 44),
        ])
        let header = NSMenuItem()
        header.view = view
        let menu = NSMenu()
        menu.delegate = self
        menu.userInterfaceLayoutDirection = layoutDirection
        outputMenu.userInterfaceLayoutDirection = layoutDirection
        menu.addItem(header)
        menu.addItem(.separator())
        outputItem.submenu = outputMenu
        menu.addItem(outputItem)
        excludeItem.title = L("Exclude Apps")
        excludeItem.submenu = excludeMenu
        excludeMenu.userInterfaceLayoutDirection = layoutDirection
        updateExcludeMenu()
        menu.addItem(excludeItem)
        delayMenu.userInterfaceLayoutDirection = layoutDirection
        updateDelayMenu()
        menu.addItem(withTitle: L("Delay"), action: nil, keyEquivalent: "").submenu = delayMenu
        menu.addItem(.separator())
        loginItem.title = L("Open at Login")
        loginItem.action = #selector(toggleLogin)
        autoStartItem.title = L("Start Streaming When Opened")
        autoStartItem.action = #selector(toggleAutoStart)
        checkItem.title = L("Check for New Versions")
        checkItem.action = #selector(toggleUpdateCheck)
        updateItem.action = #selector(showUpdate)
        for item in [loginItem, autoStartItem, checkItem] {
            item.target = self
            menu.addItem(item)
        }
        updateStartItems()
        menu.addItem(.separator())
        updateItem.target = self
        menu.addItem(updateItem)
        updateUpdateItems()
        menu.addItem(withTitle: L("Show Log"), action: #selector(showLog), keyEquivalent: "").target = self
        menu.addItem(withTitle: L("Quit HotspotCast"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        return menu
    }
}
