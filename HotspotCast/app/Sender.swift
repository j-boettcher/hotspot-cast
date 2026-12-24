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

/// A running stream: sender (hotspotcast.py) plus audio capture.
final class Stream {
    enum Event { case searching, connecting, playing, interrupted, silence, paused, ended(error: String?) }

    private let target: String
    private let process: Process
    private let input = Pipe()
    private let output = Pipe()
    private var unread = Data()
    private var capture: AudioCapture?
    private var errorText: String?
    private var stopped = false
    private let onEvent: (Event) -> Void

    init(target: String, swapSides: Bool, volume: Int, onEvent: @escaping (Event) -> Void) throws {
        self.target = target
        self.onEvent = onEvent
        process = try senderProcess(["--name=" + target, "--volume", String(volume)] + (swapSides ? ["--swap"] : []))
        process.standardInput = input
        process.standardOutput = output
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { self?.read(data) }
        }
        try process.run()
    }

    func setVolume(_ volume: Int) {
        try? input.fileHandleForWriting.write(contentsOf: Data("volume \(volume)\n".utf8))
    }

    /// After sleep, the connections and the capture may be dead without an error.
    func macDidWake() {
        try? input.fileHandleForWriting.write(contentsOf: Data("wake\n".utf8))
        outputDeviceChanged()
    }

    /// Hands the audio back to the Mac at once. The sender quits when its input closes.
    func stop() {
        guard !stopped else { return }
        stopped = true
        capture?.close()
        capture = nil
        try? input.fileHandleForWriting.close()
        let process = self.process
        DispatchQueue.global().asyncAfter(deadline: .now() + 8) { if process.isRunning { process.terminate() } }
    }

    func outputDeviceChanged() {
        guard let capture else { return }
        capture.stop()
        do { try capture.start() } catch { end("\(error)") }
    }

    private func end(_ error: String?) {
        guard !stopped else { return }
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
                                           playLocally: false) { [weak self] in
                    self?.end(L("No connection to the sender"))
                }
                self.capture = capture
                try capture.start()
            } catch { end("\(error)") }
        case "searching": onEvent(.searching)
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
