// Runs the bundled hotspotcast.py and feeds it with the captured audio.
import Foundation

struct Output: Equatable {
    let name: String
    let isPair: Bool
}

/// Prepares a call of hotspotcast.py with the bundled Python.
func senderProcess(_ arguments: [String]) throws -> Process {
    let resources = Bundle.main.resourcePath ?? ""
    let python = resources + "/python/bin/python3.12"
    guard FileManager.default.isExecutableFile(atPath: python) else {
        throw HotspotCastError(description: L("The app is damaged, please download it again"))
    }
    let process = Process()
    process.executableURL = URL(fileURLWithPath: python)
    // -I: ignore the user's Python settings, -B: do not write into the app
    process.arguments = ["-I", "-B", "-u", resources + "/hotspotcast.py", "--app"] + arguments
    process.standardError = FileHandle.nullDevice
    return process
}

/// Searches for outputs in the background. nil means that the search failed.
func searchOutputs(_ completion: @escaping ([Output]?) -> Void) {
    DispatchQueue.global().async {
        var found: [Output]?
        if let process = try? senderProcess(["--list"]) {
            let pipe = Pipe()
            process.standardInput = FileHandle.nullDevice
            process.standardOutput = pipe
            if (try? process.run()) != nil {
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                if process.terminationStatus == 0 {
                    found = data.split(separator: 10).compactMap {
                        guard let json = try? JSONSerialization.jsonObject(with: $0) as? [String: Any],
                              let name = json["name"] as? String else { return nil }
                        return Output(name: name, isPair: json["pair"] as? Bool ?? false)
                    }
                }
            }
        }
        DispatchQueue.main.async { completion(found) }
    }
}

/// Repeats `action` every `delay` seconds until it succeeds. Calls `failed` after the last attempt.
/// `isCurrent` ends the attempts early when they are no longer needed.
func retry(attempts: Int, delay: Double, isCurrent: @escaping () -> Bool, action: @escaping () throws -> Void,
           failed: @escaping (Error) -> Void) {
    guard isCurrent() else { return }
    do { try action() } catch {
        guard attempts > 1 else { failed(error); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + delay) {
            retry(attempts: attempts - 1, delay: delay, isCurrent: isCurrent, action: action, failed: failed)
        }
    }
}

/// A running stream: sender (hotspotcast.py) plus audio capture.
final class Stream {
    enum Event { case searching, waiting(forSecond: Bool), connecting, playing, interrupted, silence, paused, volume(Int), ended(error: String?) }

    private let target: String
    private let process: Process
    private let input = Pipe()
    private let output = Pipe()
    private var unread = Data()
    private var capture: AudioCapture?
    private var captureRestarts = 0
    private var volume: Int
    private var macVolume: MacVolume?  // while the Mac is muted
    private var errorText: String?
    private var stopped = false
    var excludedApps: Set<String> { didSet { capture?.excludedApps = excludedApps } }
    private let onEvent: (Event) -> Void

    init(target: String, swapSides: Bool, latency: Int, volume: Int, excludedApps: Set<String>,
         onEvent: @escaping (Event) -> Void) throws {
        self.target = target
        self.volume = volume
        self.excludedApps = excludedApps
        self.onEvent = onEvent
        process = try senderProcess(["--name=" + target, "--volume", String(volume),
                                      "--latency", String(latency)] + (swapSides ? ["--swap"] : []))
        process.standardInput = input
        process.standardOutput = output
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { self?.read(data) }
        }
        try process.run()
        logReceiver = { [weak self] in self?.log($0) }
    }

    /// Adds a message of the app to the log of hotspotcast.py.
    private func log(_ text: String) {
        guard !stopped else { return }
        let line = text.replacingOccurrences(of: "\n", with: " ")
        try? input.fileHandleForWriting.write(contentsOf: Data("log \(line)\n".utf8))
    }

    func setVolume(_ volume: Int) {
        macVolume?.set(volume)
        sendVolume(volume)
    }

    private func sendVolume(_ volume: Int) {
        self.volume = volume
        try? input.fileHandleForWriting.write(contentsOf: Data("volume \(volume)\n".utf8))
    }

    /// Only while capturing: before and after that, the Mac itself is audible.
    private func startCapture() throws {
        try capture?.start()
        macVolume = MacVolume(volume: volume) { [weak self] in
            self?.sendVolume($0)
            self?.onEvent(.volume($0))
        }
    }

    private func restoreMacVolume() {
        macVolume?.restore()
        macVolume = nil
    }

    /// After sleep, the connections and the capture may be dead without an error.
    func macDidWake() {
        try? input.fileHandleForWriting.write(contentsOf: Data("wake\n".utf8))
        restartCapture()
    }

    /// Hands the audio back to the Mac at once. The sender quits when its input closes.
    func stop() {
        guard !stopped else { return }
        stopped = true
        restoreMacVolume()
        capture?.close()
        capture = nil
        try? input.fileHandleForWriting.close()
        let process = self.process
        DispatchQueue.global().asyncAfter(deadline: .now() + 8) { if process.isRunning { process.terminate() } }
    }

    /// After a change of the output device or its sample rate.
    func restartCapture() {
        captureRestarts += 1
        let restart = captureRestarts
        // Right after waking up or switching, the output device may not be ready yet
        retry(attempts: 15, delay: 1, isCurrent: { [weak self] in
            self?.capture != nil && self?.captureRestarts == restart
        }, action: { [weak self] in
            self?.restoreMacVolume()
            self?.capture?.stop()
            try self?.startCapture()
        }, failed: { [weak self] in self?.end("\($0)") })
    }

    private func end(_ error: String?) {
        guard !stopped else { return }
        if let error { log(error) }
        stop()
        onEvent(.ended(error: error))
    }

    private func read(_ data: Data) {
        if data.isEmpty { end(errorText ?? L("The sender has quit")); return }
        unread += data
        while let newline = unread.firstIndex(of: 10) {
            let line = unread[unread.startIndex..<newline]
            unread = Data(unread[unread.index(after: newline)...])
            if let message = try? JSONSerialization.jsonObject(with: line) as? [String: String], !stopped {
                handle(message)
            }
        }
    }

    private func handle(_ message: [String: String]) {
        switch message["event"] {
        case "socket":
            do {
                let capture = AudioCapture(socket: try connectToSender(message["text"] ?? ""),
                                           playLocally: false, excludedApps: excludedApps) { [weak self] in
                    self?.end(L("No connection to the sender"))
                }
                capture.onRateChange = { [weak self] in self?.restartCapture() }
                self.capture = capture
                try startCapture()
            } catch { end("\(error)") }
        case "searching": onEvent(.searching)
        case "waiting": onEvent(.waiting(forSecond: message["code"] == "pair_incomplete"))
        case "playing": onEvent(.playing)
        case "interrupted": onEvent(.interrupted)
        case "silence": onEvent(.silence)
        case "connecting": onEvent(.connecting)
        case "paused": onEvent(.paused)
        case "error":
            switch message["code"] {
            case "not_found": errorText = L("“%@” not found. Is local network access allowed for HotspotCast?", target)
            case "pair_incomplete": errorText = L("Only one speaker of the stereo pair is reachable")
            case "capture": errorText = L("The audio capture has failed")
            default: errorText = L("Streaming has failed, see the log")
            }
        default: break
        }
    }
}
