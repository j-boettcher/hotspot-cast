// Zeichnet das App-Icon: iMac mit Tonwelle, davor zwei HomePods.
// Aufruf: swift icon.swift <Zielordner.iconset>   (danach iconutil -c icns)
import AppKit

func farbe(_ hex: Int, _ a: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: a)
}
func rund(_ x: CGFloat, _ y: CGFloat, _ b: CGFloat, _ h: CGFloat, _ r: CGFloat) -> NSBezierPath {
    NSBezierPath(roundedRect: NSRect(x: x, y: y, width: b, height: h), xRadius: r, yRadius: r)
}
func schatten(_ tiefe: CGFloat, _ zeichne: () -> Void) {
    NSGraphicsContext.saveGraphicsState()
    let s = NSShadow()
    s.shadowColor = NSColor.black.withAlphaComponent(0.35)
    // Schatten rechnen in Pixeln, nicht in Zeichenkoordinaten
    let f = NSGraphicsContext.current!.cgContext.ctm.a
    s.shadowOffset = NSSize(width: 0, height: -tiefe * f)
    s.shadowBlurRadius = tiefe * 2 * f
    s.set()
    zeichne()
    NSGraphicsContext.restoreGraphicsState()
}

func homepod(mitte x: CGFloat) {
    let b: CGFloat = 236, h: CGFloat = 270, y: CGFloat = 186
    let koerper = rund(x - b / 2, y, b, h, 100)
    schatten(12) { farbe(0xE9EDF5).setFill(); koerper.fill() }
    NSGradient(colors: [farbe(0xFFFFFF), farbe(0xC9D1E0)])!.draw(in: koerper, angle: -90)
    // leuchtende Touch-Fläche
    let flaeche = NSBezierPath(ovalIn: NSRect(x: x - 72, y: y + h - 66, width: 144, height: 48))
    farbe(0x1B2145).setFill(); flaeche.fill()
    NSGradient(colors: [farbe(0x5CE1FF), farbe(0xB07CFF), farbe(0xFF7AC6)])!
        .draw(in: NSBezierPath(ovalIn: NSRect(x: x - 50, y: y + h - 56, width: 100, height: 28)), angle: 0)
}

func zeichne() {
    let grund = rund(100, 100, 824, 824, 186)
    schatten(10) { farbe(0x3A2FB8).setFill(); grund.fill() }
    NSGradient(colors: [farbe(0x4F8DFF), farbe(0x5B3FD6)])!.draw(in: grund, angle: -90)

    // iMac
    schatten(12) {
        farbe(0xC9D1E0).setFill()
        rund(452, 380, 120, 110, 10).fill()
        farbe(0xF4F6FB).setFill()
        rund(222, 456, 580, 380, 40).fill()
    }
    farbe(0x151A3A).setFill()
    rund(248, 520, 528, 290, 20).fill()

    // Tonwelle auf dem Bildschirm
    farbe(0x6FE3FF).setFill()
    for (i, h) in [70, 130, 200, 120, 220, 150, 90].enumerated() {
        rund(319 + CGFloat(i) * 58, 665 - CGFloat(h) / 2, 34, CGFloat(h), 17).fill()
    }
    homepod(mitte: 302)
    homepod(mitte: 722)
}

let ziel = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: ziel, withIntermediateDirectories: true)
for (punkte, faktor) in [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)] {
    let px = punkte * faktor
    let bild = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bild)
    let t = NSAffineTransform()
    t.scale(by: CGFloat(px) / 1024)
    t.concat()
    zeichne()
    NSGraphicsContext.current?.flushGraphics()
    let name = "icon_\(punkte)x\(punkte)" + (faktor == 2 ? "@2x" : "") + ".png"
    try bild.representation(using: .png, properties: [:])!.write(to: ziel.appendingPathComponent(name))
}
