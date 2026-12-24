// Symbol in der Menüleiste mit Ein/Aus und Lautstärke.
// Startet beim Einschalten macton.py und liefert ihm den aufgenommenen Ton.
import AppKit

struct Ausgabe: Equatable {
    let name: String
    let paar: Bool
}

/// Legt einen Aufruf von macton.py im Projektordner an.
func sender(_ argumente: [String]) throws -> Process {
    guard let ordner = Bundle.main.object(forInfoDictionaryKey: "MacTonOrdner") as? String,
          FileManager.default.isExecutableFile(atPath: ordner + "/.venv/bin/python"),
          FileManager.default.fileExists(atPath: ordner + "/macton.py")
    else { throw Fehler(description: "Projektordner nicht gefunden, bitte neu bauen") }
    let p = Process()
    p.executableURL = URL(fileURLWithPath: ordner + "/.venv/bin/python")
    p.arguments = ["-u", ordner + "/macton.py", "--app"] + argumente
    p.currentDirectoryURL = URL(fileURLWithPath: ordner)
    p.standardError = FileHandle.nullDevice
    return p
}

/// Sucht im Hintergrund nach Ausgaben. nil bedeutet, dass die Suche fehlschlug.
func sucheAusgaben(_ fertig: @escaping ([Ausgabe]?) -> Void) {
    DispatchQueue.global().async {
        var gefunden: [Ausgabe]?
        if let p = try? sender(["--liste"]) {
            let aus = Pipe()
            p.standardInput = FileHandle.nullDevice
            p.standardOutput = aus
            if (try? p.run()) != nil {
                let daten = aus.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                if p.terminationStatus == 0 {
                    gefunden = daten.split(separator: 10).compactMap {
                        guard let j = try? JSONSerialization.jsonObject(with: $0) as? [String: Any],
                              let name = j["name"] as? String else { return nil }
                        return Ausgabe(name: name, paar: j["paar"] as? Bool ?? false)
                    }
                }
            }
        }
        DispatchQueue.main.async { fertig(gefunden) }
    }
}

/// Eine laufende Übertragung: Sender (macton.py) plus Aufnahme.
final class Uebertragung {
    enum Ereignis { case suche, spielt, unterbrochen, stille, ende(fehler: String?) }

    private let prozess: Process
    private let eingang = Pipe()
    private let ausgang = Pipe()
    private var rest = Data()
    private var aufnahme: Aufnahme?
    private var fehler: String?
    private var gestoppt = false
    private let melder: (Ereignis) -> Void

    init(ziel: String, tauschen: Bool, lautstaerke: Int, melder: @escaping (Ereignis) -> Void) throws {
        self.melder = melder
        prozess = try sender(["--name=" + ziel, "--lautstaerke", String(lautstaerke)]
                             + (tauschen ? ["--tauschen"] : []))
        prozess.standardInput = eingang
        prozess.standardOutput = ausgang
        ausgang.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil }
            DispatchQueue.main.async { self?.lies(d) }
        }
        try prozess.run()
    }

    func setze(lautstaerke: Int) {
        try? eingang.fileHandleForWriting.write(contentsOf: Data("lautstaerke \(lautstaerke)\n".utf8))
    }

    /// Ton sofort an den Mac zurückgeben. Der Sender beendet sich, sobald seine Eingabe schließt.
    func stoppe() {
        guard !gestoppt else { return }
        gestoppt = true
        aufnahme?.schliesse()
        aufnahme = nil
        try? eingang.fileHandleForWriting.close()
        let p = prozess
        DispatchQueue.global().asyncAfter(deadline: .now() + 8) { if p.isRunning { p.terminate() } }
    }

    func ausgabeGewechselt() {
        guard let a = aufnahme else { return }
        a.stoppe()
        do { try a.starte() } catch { beende("\(error)") }
    }

    private func beende(_ grund: String?) {
        guard !gestoppt else { return }
        stoppe()
        melder(.ende(fehler: grund))
    }

    private func lies(_ d: Data) {
        if d.isEmpty { beende(fehler ?? "Sender wurde beendet"); return }
        rest += d
        while let i = rest.firstIndex(of: 10) {
            let zeile = rest[rest.startIndex..<i]
            rest = Data(rest[rest.index(after: i)...])
            if let m = try? JSONSerialization.jsonObject(with: zeile) as? [String: String], !gestoppt {
                verarbeite(m["art"] ?? "", m["text"] ?? "")
            }
        }
    }

    private func verarbeite(_ art: String, _ text: String) {
        switch art {
        case "socket":
            do {
                let a = Aufnahme(fd: try verbinde(text), lokal: false) { [weak self] in
                    self?.beende("Verbindung zum Sender verloren")
                }
                aufnahme = a
                try a.starte()
            } catch { beende("\(error)") }
        case "suche": melder(.suche)
        case "spielt": melder(.spielt)
        case "unterbrochen": melder(.unterbrochen)
        case "stille": melder(.stille)
        case "fehler": fehler = text.replacingOccurrences(of: "Fehler: ", with: "")
        default: break
        }
    }
}

final class Menueleiste: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let eintrag = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let schalter = NSSwitch()
    private let status = NSTextField(wrappingLabelWithString: "")
    private let regler = NSSlider(value: 30, minValue: 0, maxValue: 100, target: nil, action: nil)
    private let prozent = NSTextField(labelWithString: "")
    private var uebertragung: Uebertragung?
    private let ausgabeEintrag = NSMenuItem(title: "Ausgabe", action: nil, keyEquivalent: "")
    private let ausgabeMenue = NSMenu()
    private var ausgaben: [Ausgabe] = []
    private var sucht = false
    private var nachWahlEinschalten = false
    private let ablage = UserDefaults.standard

    private var ziel: String? {
        get { ablage.string(forKey: "ziel") }
        set { ablage.set(newValue, forKey: "ziel") }
    }
    /// Namen der Paare, bei denen links und rechts vertauscht sind
    private var getauscht: [String] {
        get { ablage.stringArray(forKey: "getauscht") ?? [] }
        set { ablage.set(newValue, forKey: "getauscht") }
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        UserDefaults.standard.register(defaults: ["lautstaerke": 30])
        regler.integerValue = UserDefaults.standard.integer(forKey: "lautstaerke")
        eintrag.autosaveName = "MacTon"
        eintrag.menu = baueMenue()
        zeige("Aus, Ton kommt vom Mac", an: false)
        lautstaerkeAnzeigen()
        zeigeAusgaben()
        sucheNeu()
        beobachteAusgabe { [weak self] in self?.uebertragung?.ausgabeGewechselt() }
        if CommandLine.arguments.contains("--an") { schalte(an: true) }
    }

    func applicationWillTerminate(_ n: Notification) { uebertragung?.stoppe() }

    // MARK: Bedienung

    @objc private func umgeschaltet() { schalte(an: schalter.state == .on) }

    @objc private func geregelt() {
        lautstaerkeAnzeigen()
        UserDefaults.standard.set(regler.integerValue, forKey: "lautstaerke")
        uebertragung?.setze(lautstaerke: regler.integerValue)
    }

    private func schalte(an: Bool) {
        uebertragung?.stoppe()
        uebertragung = nil
        nachWahlEinschalten = false
        guard an else { zeige("Aus, Ton kommt vom Mac", an: false); return }
        guard let ziel else {
            // Noch nichts gewählt: Gibt es nur eine Ausgabe, wird sie nach der Suche genommen
            nachWahlEinschalten = true
            zeige("Suche Ausgaben …", an: true)
            sucheNeu()
            return
        }
        zeige("Verbinde …", an: true)
        do {
            uebertragung = try Uebertragung(ziel: ziel, tauschen: getauscht.contains(ziel),
                                            lautstaerke: regler.integerValue) { [weak self] e in self?.melde(e) }
        } catch { zeige("\(error)", an: false) }
    }

    private func melde(_ e: Uebertragung.Ereignis) {
        switch e {
        case .suche: zeige("Suche „\(ziel ?? "")“. Netzwerkzugriff erlauben, falls macOS fragt.", an: true)
        case .spielt: zeige("Spielt auf \(ziel ?? "")", an: true)
        case .unterbrochen: zeige("Unterbrochen, verbinde neu …", an: true)
        case .stille: zeige("Verbunden, aber es kommt kein Ton an", an: true)
        case .ende(let fehler):
            uebertragung = nil
            zeige(fehler ?? "Aus, Ton kommt vom Mac", an: false)
        }
    }

    // MARK: Ausgabe wählen

    func menuWillOpen(_ menu: NSMenu) { sucheNeu() }

    private func sucheNeu() {
        guard !sucht else { return }
        sucht = true
        zeigeAusgaben()
        sucheAusgaben { [weak self] gefunden in
            guard let self else { return }
            sucht = false
            if let gefunden { ausgaben = gefunden }
            zeigeAusgaben()
            guard nachWahlEinschalten else { return }
            nachWahlEinschalten = false
            if ausgaben.count == 1 { waehle(ausgaben[0].name, einschalten: true) }
            else if ausgaben.isEmpty { zeige("Keine Ausgabe gefunden. Lokales Netzwerk für MacTon erlaubt?", an: false) }
            else { zeige("Bitte unter „Ausgabe“ ein Ziel wählen", an: false) }
        }
    }

    private func waehle(_ name: String, einschalten: Bool) {
        ziel = name
        zeigeAusgaben()
        if einschalten || uebertragung != nil || nachWahlEinschalten { schalte(an: true) }
    }

    @objc private func ausgabeGewaehlt(_ e: NSMenuItem) {
        guard let name = e.representedObject as? String, name != ziel else { return }
        waehle(name, einschalten: false)
    }

    @objc private func seitenTauschen() {
        guard let ziel else { return }
        if getauscht.contains(ziel) { getauscht.removeAll { $0 == ziel } } else { getauscht.append(ziel) }
        zeigeAusgaben()
        if uebertragung != nil { schalte(an: true) }
    }

    func zeigeAusgaben() {
        ausgabeEintrag.title = "Ausgabe: " + (ziel ?? "nicht gewählt")
        ausgabeMenue.removeAllItems()
        ausgabeMenue.autoenablesItems = false
        for a in ausgaben {
            let e = NSMenuItem(title: a.name + (a.paar ? " (Stereopaar)" : ""),
                               action: #selector(ausgabeGewaehlt(_:)), keyEquivalent: "")
            e.target = self
            e.representedObject = a.name
            e.state = a.name == ziel ? .on : .off
            ausgabeMenue.addItem(e)
        }
        func hinweis(_ text: String) {
            let e = NSMenuItem(title: text, action: nil, keyEquivalent: "")
            e.isEnabled = false
            ausgabeMenue.addItem(e)
        }
        if let ziel, !sucht, !ausgaben.contains(where: { $0.name == ziel }) { hinweis("\(ziel) (nicht gefunden)") }
        if sucht { hinweis("Suche …") } else if ausgaben.isEmpty { hinweis("Keine Ausgabe gefunden") }
        ausgabeMenue.addItem(.separator())
        let t = NSMenuItem(title: "Links und rechts tauschen", action: #selector(seitenTauschen), keyEquivalent: "")
        t.target = self
        t.isEnabled = ausgaben.contains { $0.name == ziel && $0.paar }
        t.state = ziel.map(getauscht.contains) == true ? .on : .off
        ausgabeMenue.addItem(t)
    }

    // MARK: Anzeige

    func zeige(_ text: String, an: Bool) {
        status.stringValue = text
        schalter.state = an ? .on : .off
        eintrag.button?.image = symbol(an: an)
        eintrag.button?.toolTip = "MacTon: " + text
    }

    private func lautstaerkeAnzeigen() { prozent.stringValue = "\(regler.integerValue) %" }

    func symbol(an: Bool) -> NSImage? {
        let conf = NSImage.SymbolConfiguration(pointSize: 14, weight: .regular)
        guard let box = NSImage(systemSymbolName: an ? "hifispeaker.fill" : "hifispeaker",
                                accessibilityDescription: nil)?.withSymbolConfiguration(conf) else { return nil }
        let bild = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { r in
            box.draw(at: NSPoint(x: (r.width - box.size.width) / 2, y: (r.height - box.size.height) / 2),
                     from: .zero, operation: .sourceOver, fraction: 1)
            if !an {
                let strich = NSBezierPath()
                strich.move(to: NSPoint(x: 2, y: 16))
                strich.line(to: NSPoint(x: 16, y: 2))
                strich.lineCapStyle = .round
                NSGraphicsContext.current?.compositingOperation = .destinationOut
                strich.lineWidth = 4
                strich.stroke()
                NSGraphicsContext.current?.compositingOperation = .sourceOver
                strich.lineWidth = 1.5
                strich.stroke()
            }
            return true
        }
        bild.isTemplate = true
        bild.accessibilityDescription = an ? "MacTon, ein" : "MacTon, aus"
        return bild
    }

    func baueMenue() -> NSMenu {
        let titel = NSTextField(labelWithString: "MacTon")
        titel.font = .systemFont(ofSize: 13, weight: .semibold)
        status.font = .systemFont(ofSize: 11)
        status.textColor = .secondaryLabelColor
        status.preferredMaxLayoutWidth = 190
        let beschriftung = NSTextField(labelWithString: "Lautstärke")
        beschriftung.font = .systemFont(ofSize: 11)
        beschriftung.textColor = .secondaryLabelColor
        prozent.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        prozent.alignment = .right
        schalter.target = self
        schalter.action = #selector(umgeschaltet)
        schalter.setAccessibilityLabel("Übertragung an die HomePods")
        regler.target = self
        regler.action = #selector(geregelt)
        regler.isContinuous = true
        regler.setAccessibilityLabel("Lautstärke der HomePods")

        let v = NSView(frame: NSRect(x: 0, y: 0, width: 270, height: 112))
        for x in [titel, status, schalter, beschriftung, regler, prozent] {
            x.translatesAutoresizingMaskIntoConstraints = false
            v.addSubview(x)
        }
        NSLayoutConstraint.activate([
            titel.leadingAnchor.constraint(equalTo: v.leadingAnchor, constant: 14),
            titel.topAnchor.constraint(equalTo: v.topAnchor, constant: 8),
            schalter.trailingAnchor.constraint(equalTo: v.trailingAnchor, constant: -14),
            schalter.topAnchor.constraint(equalTo: v.topAnchor, constant: 10),
            status.leadingAnchor.constraint(equalTo: titel.leadingAnchor),
            status.topAnchor.constraint(equalTo: titel.bottomAnchor, constant: 2),
            status.trailingAnchor.constraint(lessThanOrEqualTo: schalter.leadingAnchor, constant: -8),
            beschriftung.leadingAnchor.constraint(equalTo: titel.leadingAnchor),
            beschriftung.bottomAnchor.constraint(equalTo: regler.topAnchor, constant: -3),
            regler.leadingAnchor.constraint(equalTo: titel.leadingAnchor),
            regler.bottomAnchor.constraint(equalTo: v.bottomAnchor, constant: -8),
            regler.trailingAnchor.constraint(equalTo: prozent.leadingAnchor, constant: -8),
            prozent.trailingAnchor.constraint(equalTo: v.trailingAnchor, constant: -14),
            prozent.centerYAnchor.constraint(equalTo: regler.centerYAnchor),
            prozent.widthAnchor.constraint(equalToConstant: 44),
        ])
        let kopf = NSMenuItem()
        kopf.view = v
        let menue = NSMenu()
        menue.addItem(kopf)
        menue.addItem(.separator())
        ausgabeEintrag.submenu = ausgabeMenue
        menue.addItem(ausgabeEintrag)
        menue.addItem(.separator())
        menue.delegate = self
        menue.addItem(withTitle: "MacTon beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        return menue
    }
}
