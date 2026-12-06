// Draws the PhoneDeck app icon (a 3x3 grid of deck buttons) as a 1024px PNG.
// Usage: swift make_icon.swift out.png
import AppKit

let size: CGFloat = 1024
let image = NSImage(size: NSSize(width: size, height: size))
image.lockFocus()
let tile = NSRect(x: 100, y: 100, width: 824, height: 824)  // Apple's icon grid leaves a margin
let bg = NSBezierPath(roundedRect: tile, xRadius: 185, yRadius: 185)
NSGradient(colors: [NSColor(red: 0.25, green: 0.43, blue: 1, alpha: 1),
                    NSColor(red: 0.62, green: 0.27, blue: 1, alpha: 1)])!.draw(in: bg, angle: -60)
let gap: CGFloat = 44, cell = (tile.width - 2 * 110 - 2 * gap) / 3
for row in 0..<3 {
    for col in 0..<3 {
        let r = NSRect(x: tile.minX + 110 + CGFloat(col) * (cell + gap),
                       y: tile.minY + 110 + CGFloat(row) * (cell + gap), width: cell, height: cell)
        NSColor.white.withAlphaComponent(row == 2 && col == 0 ? 1 : 0.78).setFill()
        NSBezierPath(roundedRect: r, xRadius: 38, yRadius: 38).fill()
    }
}
image.unlockFocus()
let rep = NSBitmapImageRep(data: image.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
