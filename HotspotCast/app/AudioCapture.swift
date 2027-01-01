// Captures the Mac's system audio and sends it as PCM (44.1 kHz, 16 bit, stereo,
// little endian) to a local Unix socket.
//
// Without arguments HotspotCast is a menu bar app (MenuBar.swift) that starts the sender itself.
// Started by hotspotcast.py in Terminal: HotspotCast <socket path> [--local] [--exclude=<bundle IDs>]
//   --local    also play the audio on the Mac (muted there otherwise)
//   --exclude  apps that keep playing on the Mac, separated by commas
import AppKit
import AVFoundation
import CoreAudio

/// Receives the messages as well while streaming, to put them into the log of hotspotcast.py. Main thread only.
var logReceiver: ((String) -> Void)?

func logMessage(_ text: String) {
    FileHandle.standardError.write(Data((text + "\n").utf8))
    if Thread.isMainThread { logReceiver?(text) } else { DispatchQueue.main.async { logReceiver?(text) } }
}

/// Error with a message that is shown to the user.
struct HotspotCastError: Error, CustomStringConvertible { let description: String }

func check(_ status: OSStatus, _ step: String) throws {
    guard status != noErr else { return }
    logMessage("\(step) failed: \(status)")
    throw HotspotCastError(description: L("Audio capture could not start (error %d)", Int(status)))
}

func readProperty<T>(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ initial: T) throws -> T {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    var value = initial
    var size = UInt32(MemoryLayout<T>.size)
    try withUnsafeMutablePointer(to: &value) {
        try check(AudioObjectGetPropertyData(object, &address, 0, nil, &size, $0), "Reading property \(selector)")
    }
    return value
}

final class AudioCapture {
    private let socket: Int32
    private let playLocally: Bool
    private let onDisconnect: () -> Void
    /// Bundle IDs of the apps that are not captured and keep playing on the Mac
    var excludedApps: Set<String> { didSet { updateTap() } }
    private var description: CATapDescription?
    private var processListener: AudioObjectPropertyListenerBlock?
    /// Called on the main thread when the output device switches to another sample rate: restart the capture then
    var onRateChange: (() -> Void)?
    private var output = AudioObjectID(kAudioObjectUnknown)
    private var rateListener: AudioObjectPropertyListenerBlock?
    private static let rateAddress = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyNominalSampleRate,
        mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    private let queue = DispatchQueue(label: "hotspotcast.audio", qos: .userInteractive)
    /// Writes to the socket. The capture itself must never wait for the sender, or macOS discards audio.
    private let writer = DispatchQueue(label: "hotspotcast.writer", qos: .userInteractive)
    private let pendingLock = NSLock()
    private var pendingBytes = 0
    private static let maximumPending = 10 * 44100 * 4  // 10 s
    private var nextSampleTime: Float64?  // on `queue`
    private var tap = AudioObjectID(kAudioObjectUnknown)
    private var device = AudioObjectID(kAudioObjectUnknown)
    private var ioProc: AudioDeviceIOProcID?
    private let targetFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 44100,
                                             channels: 2, interleaved: true)!

    init(socket: Int32, playLocally: Bool, excludedApps: Set<String>, onDisconnect: @escaping () -> Void) {
        self.socket = socket
        self.playLocally = playLocally
        self.excludedApps = excludedApps
        self.onDisconnect = onDisconnect
    }

    func start() throws {
        output = try readProperty(AudioObjectID(kAudioObjectSystemObject),
            kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID(kAudioObjectUnknown))
        let uid = try readProperty(output, kAudioDevicePropertyDeviceUID, "" as CFString) as String

        let description = CATapDescription(stereoGlobalTapButExcludeProcesses: excludedProcesses)
        description.name = "HotspotCast"
        description.isPrivate = true
        description.muteBehavior = playLocally ? .unmuted : .mutedWhenTapped
        try check(AudioHardwareCreateProcessTap(description, &tap), "Creating the tap")
        self.description = description
        processListener = AudioApps.observe { [weak self] in self?.updateTap() }

        let configuration: [String: Any] = [
            kAudioAggregateDeviceNameKey: "HotspotCast",
            kAudioAggregateDeviceUIDKey: "hotspotcast-" + UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: uid,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: uid]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: description.uuid.uuidString,
                                               kAudioSubTapDriftCompensationKey: true]],
        ]
        try check(AudioHardwareCreateAggregateDevice(configuration as CFDictionary, &device),
                  "Creating the capture device")

        // Observe before reading the rate, so that no change is missed
        let outputRate = try readProperty(output, kAudioDevicePropertyNominalSampleRate, Float64(0))
        observeRate(outputRate)
        // The capture device runs at the rate of the output device. The tap may report a different one.
        var streamFormat = try readProperty(tap, kAudioTapPropertyFormat, AudioStreamBasicDescription())
        let tapRate = streamFormat.mSampleRate
        let deviceRate = try readProperty(device, kAudioDevicePropertyNominalSampleRate, Float64(0))
        if deviceRate > 0 { streamFormat.mSampleRate = deviceRate }
        guard let sourceFormat = AVAudioFormat(streamDescription: &streamFormat),
              let converter = AVAudioConverter(from: sourceFormat, to: targetFormat)
        else { throw HotspotCastError(description: L("Audio format not supported")) }

        try check(AudioDeviceCreateIOProcIDWithBlock(&ioProc, device, queue) { [weak self] _, input, time, _, _ in
            self?.checkForLoss(time.pointee, input, sourceFormat)
            self?.process(input, sourceFormat, converter)
        }, "Preparing the capture")
        try check(AudioDeviceStart(device, ioProc), "Starting the capture")
        logMessage("Capturing: \(uid), \(Int(sourceFormat.sampleRate)) Hz, \(sourceFormat.channelCount) channels "
                   + "(output \(Int(outputRate)) Hz, tap \(Int(tapRate)) Hz)")
    }

    private func observeRate(_ rate: Float64) {
        let output = self.output
        let listener: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
            guard let self, self.rateListener != nil, self.output == output,
                  let new = try? readProperty(output, kAudioDevicePropertyNominalSampleRate, rate), new != rate
            else { return }
            logMessage("Sample rate changed from \(Int(rate)) to \(Int(new)) Hz")
            self.onRateChange?()
        }
        rateListener = listener
        var address = Self.rateAddress
        AudioObjectAddPropertyListenerBlock(output, &address, .main, listener)
    }

    func stop() {
        if let processListener { AudioApps.stopObserving(processListener) }
        processListener = nil
        if let rateListener {
            var address = Self.rateAddress
            AudioObjectRemovePropertyListenerBlock(output, &address, .main, rateListener)
        }
        rateListener = nil
        description = nil
        if device != kAudioObjectUnknown {
            AudioDeviceStop(device, ioProc)
            if let ioProc { AudioDeviceDestroyIOProcID(device, ioProc) }
            AudioHardwareDestroyAggregateDevice(device)
        }
        if tap != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tap) }
        ioProc = nil
        queue.sync { nextSampleTime = nil }
        device = AudioObjectID(kAudioObjectUnknown)
        tap = AudioObjectID(kAudioObjectUnknown)
    }

    private var excludedProcesses: [AudioObjectID] {
        excludedApps.isEmpty ? [] : AudioApps.processes().filter { excludedApps.contains($0.app) }.map(\.id).sorted()
    }

    /// Changes the excluded processes while capturing: apps start and quit.
    private func updateTap() {
        guard var description, tap != kAudioObjectUnknown else { return }
        let processes = excludedProcesses
        guard processes != description.processes.sorted() else { return }
        description.processes = processes
        var address = AudioObjectPropertyAddress(mSelector: kAudioTapPropertyDescription,
            mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        let status = AudioObjectSetPropertyData(tap, &address, 0, nil, UInt32(MemoryLayout<CATapDescription>.size),
                                                &description)
        logMessage("Excluding \(processes.count) processes: \(status)")
    }

    /// Stops for good. The shutdown releases a write that may be blocked.
    func close() {
        shutdown(socket, SHUT_RDWR)
        stop()
        queue.sync {}
        writer.sync {}
        Darwin.close(socket)
    }

    /// The capture time continues without a jump unless macOS has skipped audio.
    private func checkForLoss(_ time: AudioTimeStamp, _ list: UnsafePointer<AudioBufferList>, _ format: AVAudioFormat) {
        guard time.mFlags.contains(.sampleTimeValid),
              let buffer = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: list)).last else { return }
        if let expected = nextSampleTime, abs(time.mSampleTime - expected) > 1 {
            let ms = Int(((time.mSampleTime - expected) * 1000 / format.sampleRate).rounded())
            logMessage("macOS skipped \(ms) ms of audio")
        }
        let bytesPerFrame = format.streamDescription.pointee.mBytesPerFrame
        nextSampleTime = time.mSampleTime + Float64(buffer.mDataByteSize / bytesPerFrame)
    }

    private func process(_ list: UnsafePointer<AudioBufferList>, _ sourceFormat: AVAudioFormat,
                         _ converter: AVAudioConverter) {
        // If the output device has inputs of its own, they come before the tap
        let all = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: list))
        let needed = sourceFormat.isInterleaved ? 1 : Int(sourceFormat.channelCount)
        guard all.count >= needed else { return }
        let tapped = AudioBufferList.allocate(maximumBuffers: needed)
        defer { free(tapped.unsafeMutablePointer) }
        for i in 0..<needed { tapped[i] = all[all.count - needed + i] }

        guard let input = AVAudioPCMBuffer(pcmFormat: sourceFormat, bufferListNoCopy: tapped.unsafePointer),
              input.frameLength > 0 else { return }
        let capacity = AVAudioFrameCount(Double(input.frameLength) * 44100 / sourceFormat.sampleRate) + 64
        guard let output = AVAudioPCMBuffer(pcmFormat: targetFormat, frameCapacity: capacity) else { return }
        var delivered = false
        var error: NSError?
        converter.convert(to: output, error: &error) { _, status in
            if delivered { status.pointee = .noDataNow; return nil }
            delivered = true
            status.pointee = .haveData
            return input
        }
        if let error { logMessage("Conversion failed: \(error)"); return }
        send(output.int16ChannelData![0], byteCount: Int(output.frameLength) * 4)
    }

    private func send(_ samples: UnsafePointer<Int16>, byteCount: Int) {
        guard byteCount > 0 else { return }
        let pending = pendingLock.withLock { pendingBytes }
        guard pending + byteCount <= Self.maximumPending else {
            logMessage("The sender does not respond, audio discarded")
            return
        }
        pendingLock.withLock { pendingBytes += byteCount }
        let data = Data(bytes: samples, count: byteCount)
        writer.async { [self] in
            data.withUnsafeBytes { write($0) }
            pendingLock.withLock { pendingBytes -= byteCount }
        }
    }

    private func write(_ data: UnsafeRawBufferPointer) {
        var remaining = data.count
        guard var pointer = data.baseAddress else { return }
        while remaining > 0 {
            let written = Darwin.write(socket, pointer, remaining)
            if written < 0 && errno == EINTR { continue }
            if written <= 0 { DispatchQueue.main.async(execute: onDisconnect); return }
            remaining -= written
            pointer += written
        }
    }
}

func connectToSender(_ path: String) throws -> Int32 {
    let failure = HotspotCastError(description: L("No connection to the sender"))
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    var address = sockaddr_un()
    address.sun_family = sa_family_t(AF_UNIX)
    let bytes = Array(path.utf8)
    guard fd >= 0, bytes.count < MemoryLayout.size(ofValue: address.sun_path) else { throw failure }
    withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: bytes) }
    let result = withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
        }
    }
    guard result == 0 else { throw failure }
    return fd
}

/// Calls `action` when a different output device is selected on the Mac.
func observeOutputDevice(_ action: @escaping () -> Void) {
    var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
        mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, .main) { _, _ in action() }
}

/// Capture only, for use from Terminal.
final class CaptureApp: NSObject, NSApplicationDelegate {
    private var capture: AudioCapture?
    private var disconnectSource: DispatchSourceRead?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let arguments = CommandLine.arguments
        do {
            let option = "--exclude="
            let excluded = Set(arguments.first { $0.hasPrefix(option) }?.dropFirst(option.count)
                .split(separator: ",").map(String.init) ?? [])
            let fd = try connectToSender(arguments[1])
            // The sender never writes anything: readable means that it has quit
            let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: .main)
            source.setEventHandler { NSApp.terminate(nil) }
            source.resume()
            disconnectSource = source
            let capture = AudioCapture(socket: fd, playLocally: arguments.contains("--local"),
                                       excludedApps: excluded) { NSApp.terminate(nil) }
            capture.onRateChange = { [weak self] in self?.restart() }
            self.capture = capture
            try capture.start()
        } catch {
            logMessage("Error: \(error)")
            capture?.stop()
            exit(1)
        }

        observeOutputDevice { [weak self] in
            logMessage("Output device changed")
            self?.restart()
        }
    }

    private func restart() {
        capture?.stop()
        do { try capture?.start() } catch { logMessage("Error: \(error)"); NSApp.terminate(nil) }
    }

    func applicationWillTerminate(_ notification: Notification) {
        capture?.stop()
        logMessage("Capture stopped")
    }
}
