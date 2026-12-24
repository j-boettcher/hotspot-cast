// Finds out which apps the audio processes of the Mac belong to.
import AppKit
import CoreAudio

enum AudioApps {
    /// Plays the alert and notification sounds
    static let systemSounds = "systemsoundserverd"

    /// Background processes that play audio for an app
    private static let services = ["com.apple.avconferenced": "com.apple.FaceTime",
                                   "com.apple.TelephonyUtilities": "com.apple.FaceTime"]

    /// All processes that have used audio, with the bundle ID of their app.
    static func processes() -> [(id: AudioObjectID, app: String)] {
        var address = listAddress
        var size = UInt32(0)
        let system = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &ids) == noErr else { return [] }
        return ids.prefix(Int(size) / MemoryLayout<AudioObjectID>.size).compactMap { id in
            app(of: id).map { (id, $0) }
        }
    }

    /// Calls `action` when a process starts or stops using audio. Keep the result for `stopObserving`.
    static func observe(_ action: @escaping () -> Void) -> AudioObjectPropertyListenerBlock {
        let listener: AudioObjectPropertyListenerBlock = { _, _ in action() }
        var address = listAddress
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, .main, listener)
        return listener
    }

    static func stopObserving(_ listener: @escaping AudioObjectPropertyListenerBlock) {
        var address = listAddress
        AudioObjectRemovePropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, .main, listener)
    }

    private static let listAddress = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyProcessObjectList,
        mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)

    private static func app(of process: AudioObjectID) -> String? {
        // The process may have quit in the meantime
        let bundleID = (try? readProperty(process, kAudioProcessPropertyBundleID, "" as CFString)) as String? ?? ""
        if bundleID == systemSounds { return bundleID }
        if let app = services[bundleID] { return app }
        // Browsers and others play audio in helper processes
        if let pid = try? readProperty(process, kAudioProcessPropertyPID, pid_t(-1)), pid > 0,
           let app = NSRunningApplication(processIdentifier: responsiblePID(pid))?.bundleIdentifier { return app }
        return bundleID.isEmpty ? nil : bundleID
    }

    /// The app that macOS holds responsible for a helper process. Not a public function, so do without it if it is missing.
    private static func responsiblePID(_ pid: pid_t) -> pid_t {
        typealias Function = @convention(c) (pid_t) -> pid_t
        guard let symbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "responsibility_get_pid_responsible_for_pid")
        else { return pid }
        let responsible = unsafeBitCast(symbol, to: Function.self)(pid)
        return responsible > 0 ? responsible : pid
    }
}
