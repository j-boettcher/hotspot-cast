// MacTon: greift den Systemton des Mac ab und schickt ihn als PCM
// (44,1 kHz, 16 Bit, Stereo, little endian) an einen lokalen Unix-Socket.
// Ohne Argumente: Menüleisten-App (Menueleiste.swift), die den Sender selbst startet.
// Aufruf durch macton.py im Terminal: MacTon <Socket-Pfad> [--lokal]
//   --lokal  Ton zusätzlich auf dem Mac ausgeben (sonst dort stumm)
// Beendet sich, sobald der Empfänger die Verbindung schließt.
import AppKit
import AVFoundation
import CoreAudio

func melde(_ s: String) { FileHandle.standardError.write((s + "\n").data(using: .utf8)!) }

struct Fehler: Error, CustomStringConvertible { let description: String }

func pruefe(_ status: OSStatus, _ was: String) throws {
    if status != noErr { throw Fehler(description: "\(was): Fehler \(status)") }
}

func lies<T>(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector, _ start: T) throws -> T {
    var adr = AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal,
                                         mElement: kAudioObjectPropertyElementMain)
    var wert = start
    var n = UInt32(MemoryLayout<T>.size)
    try withUnsafeMutablePointer(to: &wert) {
        try pruefe(AudioObjectGetPropertyData(obj, &adr, 0, nil, &n, $0), "Eigenschaft \(sel)")
    }
    return wert
}

final class Aufnahme {
    private let fd: Int32
    private let lokal: Bool
    private let queue = DispatchQueue(label: "macton.audio", qos: .userInteractive)
    private var tap = AudioObjectID(kAudioObjectUnknown)
    private var geraet = AudioObjectID(kAudioObjectUnknown)
    private var proc: AudioDeviceIOProcID?
    private let ziel = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 44100,
                                     channels: 2, interleaved: true)!

    private let abbruch: () -> Void

    init(fd: Int32, lokal: Bool, abbruch: @escaping () -> Void) {
        self.fd = fd; self.lokal = lokal; self.abbruch = abbruch
    }

    /// Aufnahme endgültig beenden. shutdown löst einen eventuell blockierten Schreibvorgang.
    func schliesse() {
        shutdown(fd, SHUT_RDWR)
        stoppe()
        queue.sync {}
        close(fd)
    }

    func starte() throws {
        let ausgang: AudioObjectID = try lies(AudioObjectID(kAudioObjectSystemObject),
            kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID(kAudioObjectUnknown))
        let uid = try lies(ausgang, kAudioDevicePropertyDeviceUID, "" as CFString) as String

        let b = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        b.name = "MacTon"
        b.isPrivate = true
        b.muteBehavior = lokal ? .unmuted : .mutedWhenTapped
        try pruefe(AudioHardwareCreateProcessTap(b, &tap), "Tonabgriff anlegen")

        var asbd = try lies(tap, kAudioTapPropertyFormat, AudioStreamBasicDescription())
        guard let quelle = AVAudioFormat(streamDescription: &asbd),
              let wandler = AVAudioConverter(from: quelle, to: ziel)
        else { throw Fehler(description: "Tonformat nicht unterstützt") }

        let conf: [String: Any] = [
            kAudioAggregateDeviceNameKey: "MacTon",
            kAudioAggregateDeviceUIDKey: "macton-" + UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: uid,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: uid]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: b.uuid.uuidString,
                                               kAudioSubTapDriftCompensationKey: true]],
        ]
        try pruefe(AudioHardwareCreateAggregateDevice(conf as CFDictionary, &geraet), "Aufnahmegerät anlegen")

        try pruefe(AudioDeviceCreateIOProcIDWithBlock(&proc, geraet, queue) { [weak self] _, ein, _, _, _ in
            self?.verarbeite(ein, quelle, wandler)
        }, "Aufnahme vorbereiten")
        try pruefe(AudioDeviceStart(geraet, proc), "Aufnahme starten")
        melde("Aufnahme läuft: \(uid), \(Int(quelle.sampleRate)) Hz, \(quelle.channelCount) Kanäle")
    }

    func stoppe() {
        if geraet != kAudioObjectUnknown {
            AudioDeviceStop(geraet, proc)
            if let p = proc { AudioDeviceDestroyIOProcID(geraet, p) }
            AudioHardwareDestroyAggregateDevice(geraet)
        }
        if tap != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tap) }
        proc = nil
        geraet = AudioObjectID(kAudioObjectUnknown)
        tap = AudioObjectID(kAudioObjectUnknown)
    }

    private func verarbeite(_ liste: UnsafePointer<AudioBufferList>, _ quelle: AVAudioFormat,
                            _ wandler: AVAudioConverter) {
        // Hat das Ausgabegerät eigene Eingänge, stehen diese vor dem Tonabgriff
        let alle = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: liste))
        let noetig = quelle.isInterleaved ? 1 : Int(quelle.channelCount)
        guard alle.count >= noetig else { return }
        let eigene = AudioBufferList.allocate(maximumBuffers: noetig)
        defer { free(eigene.unsafeMutablePointer) }
        for i in 0..<noetig { eigene[i] = alle[alle.count - noetig + i] }

        guard let ein = AVAudioPCMBuffer(pcmFormat: quelle, bufferListNoCopy: eigene.unsafePointer),
              ein.frameLength > 0 else { return }
        let platz = AVAudioFrameCount(Double(ein.frameLength) * 44100 / quelle.sampleRate) + 64
        guard let aus = AVAudioPCMBuffer(pcmFormat: ziel, frameCapacity: platz) else { return }
        var geliefert = false
        var fehler: NSError?
        wandler.convert(to: aus, error: &fehler) { _, status in
            if geliefert { status.pointee = .noDataNow; return nil }
            geliefert = true
            status.pointee = .haveData
            return ein
        }
        if let f = fehler { melde("Umwandlung: \(f)"); return }
        sende(aus.int16ChannelData![0], Int(aus.frameLength) * 4)
    }

    private func sende(_ daten: UnsafePointer<Int16>, _ anzahl: Int) {
        var rest = anzahl
        var p = UnsafeRawPointer(daten)
        while rest > 0 {
            let n = write(fd, p, rest)
            if n < 0 && errno == EINTR { continue }
            if n <= 0 { DispatchQueue.main.async(execute: abbruch); return }
            rest -= n
            p += n
        }
    }
}

func verbinde(_ pfad: String) throws -> Int32 {
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    var adr = sockaddr_un()
    adr.sun_family = sa_family_t(AF_UNIX)
    let bytes = Array(pfad.utf8)
    guard fd >= 0, bytes.count < MemoryLayout.size(ofValue: adr.sun_path) else {
        throw Fehler(description: "Socket-Pfad ungültig")
    }
    withUnsafeMutableBytes(of: &adr.sun_path) { $0.copyBytes(from: bytes) }
    let r = withUnsafePointer(to: &adr) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
        }
    }
    guard r == 0 else { throw Fehler(description: "Keine Verbindung zum Sender (\(errno))") }
    return fd
}

/// Ruft `aktion` auf, wenn am Mac ein anderes Ausgabegerät gewählt wird.
func beobachteAusgabe(_ aktion: @escaping () -> Void) {
    var adr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
        mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &adr, .main) { _, _ in aktion() }
}

/// Reiner Aufnahmebetrieb für den Start aus dem Terminal.
final class AufnahmeApp: NSObject, NSApplicationDelegate {
    private var aufnahme: Aufnahme?
    private var ende: DispatchSourceRead?

    func applicationDidFinishLaunching(_ n: Notification) {
        let args = CommandLine.arguments
        do {
            let fd = try verbinde(args[1])
            // Der Sender schickt nie etwas: lesbar bedeutet, dass er beendet wurde
            let q = DispatchSource.makeReadSource(fileDescriptor: fd, queue: .main)
            q.setEventHandler { NSApp.terminate(nil) }
            q.resume()
            ende = q
            let a = Aufnahme(fd: fd, lokal: args.contains("--lokal")) { NSApp.terminate(nil) }
            aufnahme = a
            try a.starte()
        } catch { melde("Fehler: \(error)"); aufnahme?.stoppe(); exit(1) }

        beobachteAusgabe { [weak self] in
            melde("Ausgabegerät gewechselt")
            self?.aufnahme?.stoppe()
            do { try self?.aufnahme?.starte() } catch { melde("Fehler: \(error)"); NSApp.terminate(nil) }
        }
    }

    func applicationWillTerminate(_ n: Notification) { aufnahme?.stoppe(); melde("Aufnahme beendet") }
}
