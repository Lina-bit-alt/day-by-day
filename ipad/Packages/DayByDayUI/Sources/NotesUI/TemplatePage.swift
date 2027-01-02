import UIKit
import PDFKit
import NotesCore

/// Eine Vorlagenseite (leer, liniert, kariert, gepunktet) als PDF-Seite, damit sie in der PDF-Anzeige
/// genau wie eine Folie erscheint. Sie wird beim Anzeigen gezeichnet und nirgends als PDF gespeichert.
final class TemplatePDFPage: PDFPage {
    let template: PageTemplate
    let size: CGSize

    init(template: PageTemplate, size: CGSize) {
        self.template = template
        self.size = size
        super.init()
        setBounds(CGRect(origin: .zero, size: size), for: .mediaBox)
        setBounds(CGRect(origin: .zero, size: size), for: .cropBox)
    }

    override func draw(with box: PDFDisplayBox, to context: CGContext) {
        // Koordinaten wie im PDF: Ursprung unten links.
        context.saveGState()
        context.setFillColor(UIColor.white.cgColor)
        context.fill(CGRect(origin: .zero, size: size))
        TemplateDrawing.draw(template.kind, spacingMM: template.spacingMM, size: size, in: context, flipped: true)
        context.restoreGState()
    }
}

enum TemplateDrawing {
    static let lineColor = UIColor(red: 0.78, green: 0.80, blue: 0.86, alpha: 1).cgColor
    static let dotColor = UIColor(red: 0.62, green: 0.64, blue: 0.70, alpha: 1).cgColor

    /// Zeichnet Linien, Karos oder Punkte. `flipped` = PDF-Koordinaten (Ursprung unten links).
    static func draw(_ kind: TemplateKind, spacingMM: Double, size: CGSize, in cg: CGContext, flipped: Bool) {
        let step = CGFloat(max(3, spacingMM)) * 72 / 25.4
        let top: CGFloat = 60
        let bottom: CGFloat = 40
        let side: CGFloat = 36
        func y(_ fromTop: CGFloat) -> CGFloat { flipped ? size.height - fromTop : fromTop }
        cg.setLineWidth(0.6)
        switch kind {
        case .blank:
            break
        case .lined:
            cg.setStrokeColor(lineColor)
            var t = top
            while t <= size.height - bottom {
                cg.move(to: CGPoint(x: side, y: y(t)))
                cg.addLine(to: CGPoint(x: size.width - side, y: y(t)))
                t += step
            }
            cg.strokePath()
        case .grid:
            cg.setStrokeColor(lineColor)
            var t = top
            while t <= size.height - bottom {
                cg.move(to: CGPoint(x: side, y: y(t)))
                cg.addLine(to: CGPoint(x: size.width - side, y: y(t)))
                t += step
            }
            var x = side
            while x <= size.width - side {
                cg.move(to: CGPoint(x: x, y: y(top)))
                cg.addLine(to: CGPoint(x: x, y: y(top + floor((size.height - bottom - top) / step) * step)))
                x += step
            }
            cg.strokePath()
        case .dotted:
            cg.setFillColor(dotColor)
            var t = top
            while t <= size.height - bottom {
                var x = side
                while x <= size.width - side {
                    cg.fillEllipse(in: CGRect(x: x - 0.9, y: y(t) - 0.9, width: 1.8, height: 1.8))
                    x += step
                }
                t += step
            }
        }
    }
}

extension PDFPage {
    /// Größe, wie die Seite angezeigt wird (gedrehte Seiten mit vertauschten Seiten).
    var displaySize: CGSize {
        let box = bounds(for: .mediaBox).size
        return rotation % 180 == 0 ? box : CGSize(width: box.height, height: box.width)
    }

    /// Zeichnet einen Ausschnitt der Seite (in Seitenkoordinaten, Ursprung oben links) als Bild.
    func image(region: CGRect, width: CGFloat, scale: CGFloat) -> UIImage {
        let size = CGSize(width: width, height: width * region.height / max(region.width, 1))
        let format = UIGraphicsImageRendererFormat()
        format.scale = scale
        format.opaque = true
        let pageHeight = displaySize.height
        return UIGraphicsImageRenderer(size: size, format: format).image { ctx in
            let cg = ctx.cgContext
            UIColor.white.setFill()
            cg.fill(CGRect(origin: .zero, size: size))
            let k = size.width / max(region.width, 1)
            cg.scaleBy(x: k, y: k)
            cg.translateBy(x: -region.minX, y: -region.minY)
            cg.translateBy(x: 0, y: pageHeight)
            cg.scaleBy(x: 1, y: -1)
            cg.concatenate(transform(for: .mediaBox))
            draw(with: .mediaBox, to: cg)
        }
    }
}
