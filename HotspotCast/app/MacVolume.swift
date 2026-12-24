// Couples the speakers to the Mac's own volume while streaming. The Mac is muted then, so its volume
// is free to use: the volume keys, the Control Center and the macOS display work without a permission.
import CoreAudio
import AudioToolbox

final class MacVolume {
    private let device: AudioObjectID
    private let onChange: (Int) -> Void
    private var listener: AudioObjectPropertyListenerBlock?
    private let originalVolume: Float32
    private let originalMute: UInt32?
    /// Last volume sent or received, so that our own changes are not reported back
    private var known: Int

    /// Remembers the volume of the current output device and sets it to `volume` (0-100).
    /// Returns nil if the device has no adjustable volume, for example many HDMI displays.
    /// `onChange` receives the new volume when it is changed on the Mac, 0 when muted.
    init?(volume: Int, onChange: @escaping (Int) -> Void) {
        guard let device = try? readProperty(AudioObjectID(kAudioObjectSystemObject),
                                             kAudioHardwarePropertyDefaultOutputDevice,
                                             AudioObjectID(kAudioObjectUnknown)),
              Self.isSettable(device, Self.volumeSelector),
              let original: Float32 = Self.read(device, Self.volumeSelector) else { return nil }
        self.device = device
        self.onChange = onChange
        originalVolume = original
        originalMute = Self.isSettable(device, kAudioDevicePropertyMute) ? Self.read(device, kAudioDevicePropertyMute) : nil
        known = volume
        set(volume)
        let listener: AudioObjectPropertyListenerBlock = { [weak self] _, _ in self?.changed() }
        self.listener = listener
        for selector in Self.observed {
            var address = Self.address(selector)
            AudioObjectAddPropertyListenerBlock(device, &address, .main, listener)
        }
    }

    func set(_ volume: Int) {
        Self.write(device, Self.volumeSelector, Float32(volume) / 100)
        if originalMute != nil, volume > 0 { Self.write(device, kAudioDevicePropertyMute, UInt32(0)) }
        known = current ?? volume  // some devices only have coarse steps
    }

    /// Gives the Mac its own volume back.
    func restore() {
        guard let listener else { return }
        self.listener = nil
        for selector in Self.observed {
            var address = Self.address(selector)
            AudioObjectRemovePropertyListenerBlock(device, &address, .main, listener)
        }
        Self.write(device, Self.volumeSelector, originalVolume)
        if let originalMute { Self.write(device, kAudioDevicePropertyMute, originalMute) }
    }

    private var current: Int? {
        if originalMute != nil, let mute: UInt32 = Self.read(device, kAudioDevicePropertyMute), mute != 0 { return 0 }
        guard let volume: Float32 = Self.read(device, Self.volumeSelector) else { return nil }
        return Int((volume * 100).rounded())
    }

    private func changed() {
        guard listener != nil, let current, current != known else { return }
        known = current
        onChange(current)
    }

    // MARK: Core Audio

    private static let volumeSelector = kAudioHardwareServiceDeviceProperty_VirtualMainVolume
    private static let observed = [volumeSelector, kAudioDevicePropertyMute]

    private static func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeOutput,
                                   mElement: kAudioObjectPropertyElementMain)
    }

    private static func isSettable(_ device: AudioObjectID, _ selector: AudioObjectPropertySelector) -> Bool {
        var address = address(selector)
        var settable = DarwinBoolean(false)
        return AudioObjectHasProperty(device, &address)
            && AudioObjectIsPropertySettable(device, &address, &settable) == noErr && settable.boolValue
    }

    private static func read<T: Numeric>(_ device: AudioObjectID, _ selector: AudioObjectPropertySelector) -> T? {
        var address = address(selector)
        var value = T.zero
        var size = UInt32(MemoryLayout<T>.size)
        return AudioObjectGetPropertyData(device, &address, 0, nil, &size, &value) == noErr ? value : nil
    }

    private static func write<T: Numeric>(_ device: AudioObjectID, _ selector: AudioObjectPropertySelector, _ value: T) {
        var address = address(selector)
        var value = value
        let status = AudioObjectSetPropertyData(device, &address, 0, nil, UInt32(MemoryLayout<T>.size), &value)
        if status != noErr { logMessage("Setting property \(selector) failed: \(status)") }
    }
}
