// Draws the app icon: an iMac with a sound wave and two HomePods in front of it.
// Usage: swift icon.swift <folder.iconset>   (then: iconutil -c icns)
import AppKit

func color(_ hex: Int, _ a: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: a)
}
func roundedRect(_ x: CGFloat, _ y: CGFloat, _ b: CGFloat, _ h: CGFloat, _ r: CGFloat) -> NSBezierPath {
    NSBezierPath(roundedRect: NSRect(x: x, y: y, width: b, height: h), xRadius: r, yRadius: r)
}
func withShadow(_ depth: CGFloat, _ draw: () -> Void) {
    NSGraphicsContext.saveGraphicsState()
    let s = NSShadow()
    s.shadowColor = NSColor.black.withAlphaComponent(0.35)
    // Shadows are measured in pixels, not in drawing coordinates
    let f = NSGraphicsContext.current!.cgContext.ctm.a
    s.shadowOffset = NSSize(width: 0, height: -depth * f)
    s.shadowBlurRadius = depth * 2 * f
    s.set()
    draw()
    NSGraphicsContext.restoreGraphicsState()
}

func drawHomePod(centerX x: CGFloat) {
    let b: CGFloat = 236, h: CGFloat = 270, y: CGFloat = 186
    let body = roundedRect(x - b / 2, y, b, h, 100)
    withShadow(12) { color(0xE9EDF5).setFill(); body.fill() }
    NSGradient(colors: [color(0xFFFFFF), color(0xC9D1E0)])!.draw(in: body, angle: -90)
    // glowing touch surface
    let surface = NSBezierPath(ovalIn: NSRect(x: x - 72, y: y + h - 66, width: 144, height: 48))
    color(0x1B2145).setFill(); surface.fill()
    NSGradient(colors: [color(0x5CE1FF), color(0xB07CFF), color(0xFF7AC6)])!
        .draw(in: NSBezierPath(ovalIn: NSRect(x: x - 50, y: y + h - 56, width: 100, height: 28)), angle: 0)
}

func draw() {
    let background = roundedRect(100, 100, 824, 824, 186)
    withShadow(10) { color(0x3A2FB8).setFill(); background.fill() }
    NSGradient(colors: [color(0x4F8DFF), color(0x5B3FD6)])!.draw(in: background, angle: -90)

    // iMac
    withShadow(12) {
        color(0xC9D1E0).setFill()
        roundedRect(452, 380, 120, 110, 10).fill()
        color(0xF4F6FB).setFill()
        roundedRect(222, 456, 580, 380, 40).fill()
    }
    color(0x151A3A).setFill()
    roundedRect(248, 520, 528, 290, 20).fill()

    // sound wave on the screen
    color(0x6FE3FF).setFill()
    for (i, h) in [70, 130, 200, 120, 220, 150, 90].enumerated() {
        roundedRect(319 + CGFloat(i) * 58, 665 - CGFloat(h) / 2, 34, CGFloat(h), 17).fill()
    }
    drawHomePod(centerX: 302)
    drawHomePod(centerX: 722)
}

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
for (points, scale) in [(16, 1), (16, 2), (32, 1), (32, 2), (128, 1), (128, 2), (256, 1), (256, 2), (512, 1), (512, 2)] {
    let px = points * scale
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let t = NSAffineTransform()
    t.scale(by: CGFloat(px) / 1024)
    t.concat()
    draw()
    NSGraphicsContext.current?.flushGraphics()
    let name = "icon_\(points)x\(points)" + (scale == 2 ? "@2x" : "") + ".png"
    try bitmap.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent(name))
}
