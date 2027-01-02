import UIKit
import DesignSystem

/// Erzeugt Test-PDFs für den Versuchsstand direkt auf dem iPad – es werden keine echten Unterlagen gebraucht.
public enum TestDocuments {
    private static let lock = NSLock()

    public static func pdf(pages: Int) throws -> URL {
        // Nacheinander erzeugen, damit zwei Prüfungen nicht gleichzeitig dieselbe Datei schreiben.
        lock.lock()
        defer { lock.unlock() }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("Versuchsstand-\(pages)-Seiten.pdf")
        if FileManager.default.fileExists(atPath: url.path) { return url }
        let bounds = CGRect(x: 0, y: 0, width: 595, height: 842)
        let renderer = UIGraphicsPDFRenderer(bounds: bounds)
        let temp = url.deletingLastPathComponent().appendingPathComponent(UUID().uuidString + ".pdf")
        try renderer.writePDF(to: temp) { context in
            for index in 1...max(1, pages) {
                context.beginPage()
                drawPage(index, of: pages, bounds: bounds, cg: context.cgContext)
            }
        }
        try FileManager.default.moveItem(at: temp, to: url)
        return url
    }

    public static func document(pages: Int) throws -> CGPDFDocument {
        let url = try pdf(pages: pages)
        guard let doc = CGPDFDocument(url as CFURL) else {
            throw NSError(domain: "Versuchsstand", code: 1, userInfo: [NSLocalizedDescriptionKey: "Test-PDF ließ sich nicht öffnen"])
        }
        return doc
    }

    private static let sample = "Die einfache lineare Regression beschreibt, wie sich ein Kriterium aus einem Prädiktor vorhersagen lässt. Die Gerade wird so gelegt, dass die Summe der quadrierten Abstände zwischen Beobachtung und Vorhersage möglichst klein ist. Das Bestimmtheitsmaß gibt an, welcher Anteil der Streuung erklärt wird."

    static func drawPage(_ index: Int, of total: Int, bounds: CGRect, cg: CGContext) {
        let ink = UIColor(rgb: 0x2A2526)
        let muted = UIColor(rgb: 0x8A7D79)
        let accent = UIColor(rgb: 0x936087)
        accent.setFill()
        UIRectFill(CGRect(x: 0, y: 0, width: bounds.width, height: 5))
        let head: [NSAttributedString.Key: Any] = [.font: DBDFont.uiDisplay(24), .foregroundColor: ink]
        NSString(string: "Versuchsstand – Seite \(index) von \(total)").draw(at: CGPoint(x: 56, y: 44), withAttributes: head)
        let body: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 10.5), .foregroundColor: ink]
        var y: CGFloat = 96
        for _ in 0..<4 {
            let rect = CGRect(x: 56, y: y, width: bounds.width - 112, height: 90)
            NSString(string: sample).draw(in: rect, withAttributes: body)
            y += 96
        }
        // Sehr kleine Schrift und Haarlinien: daran sieht man beim Zoomen auf 400 %, ob alles scharf bleibt.
        let tiny: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 4), .foregroundColor: ink]
        NSString(string: "Winzige Schrift (4 pt) zum Prüfen der Schärfe bei 400 %: ŷ = b₀ + b₁ · x, R² = SQ Regression / SQ Total")
            .draw(at: CGPoint(x: 56, y: y + 6), withAttributes: tiny)
        cg.setStrokeColor(ink.cgColor)
        cg.setLineWidth(0.25)
        for i in 0..<12 {
            let lx = 56 + CGFloat(i) * 6
            cg.move(to: CGPoint(x: lx, y: y + 24))
            cg.addLine(to: CGPoint(x: lx, y: y + 84))
        }
        cg.strokePath()
        // Linien wie auf liniertem Papier für die Handschrift
        cg.setStrokeColor(UIColor(rgb: 0xC9D4DF).cgColor)
        cg.setLineWidth(0.6)
        var ly = y + 120
        while ly < bounds.height - 60 {
            cg.move(to: CGPoint(x: 56, y: ly))
            cg.addLine(to: CGPoint(x: bounds.width - 56, y: ly))
            ly += 19.8
        }
        cg.strokePath()
        let foot: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 8), .foregroundColor: muted]
        NSString(string: "Erfundener Beispieltext · Day by Day Versuchsstand").draw(at: CGPoint(x: 56, y: bounds.height - 34), withAttributes: foot)
    }

    /// Rendert eine PDF-Seite als Bild (für Seitenlisten und das Zoomfenster).
    public static func image(of page: CGPDFPage, width: CGFloat, region: CGRect? = nil, scale: CGFloat = 2) -> UIImage {
        let box = page.getBoxRect(.mediaBox)
        let source = region ?? CGRect(origin: .zero, size: box.size)
        let size = CGSize(width: width, height: width * source.height / max(source.width, 1))
        let format = UIGraphicsImageRendererFormat()
        format.scale = scale
        format.opaque = true
        return UIGraphicsImageRenderer(size: size, format: format).image { ctx in
            let cg = ctx.cgContext
            UIColor.white.setFill()
            cg.fill(CGRect(origin: .zero, size: size))
            let k = size.width / source.width
            cg.saveGState()
            cg.scaleBy(x: k, y: k)
            cg.translateBy(x: -source.minX, y: -source.minY)
            cg.translateBy(x: 0, y: box.height)
            cg.scaleBy(x: 1, y: -1)
            cg.translateBy(x: -box.minX, y: -box.minY)
            cg.drawPDFPage(page)
            cg.restoreGState()
        }
    }
}
