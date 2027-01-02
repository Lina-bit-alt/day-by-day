import UIKit
import PDFKit
import PencilKit
import DesignSystem
import NotesUI

// MARK: - Ruckler-Zähler

/// Zählt Bilder, die zu spät kamen (Ruckler). Läuft nur, solange die Prüfung offen ist.
final class HitchMeter: NSObject {
    private var link: CADisplayLink?
    private var last: CFTimeInterval = 0
    var onHitch: (() -> Void)?

    func start() {
        guard link == nil else { return }
        last = 0
        let l = CADisplayLink(target: self, selector: #selector(tick(_:)))
        l.add(to: .main, forMode: .common)
        link = l
    }

    func stop() {
        link?.invalidate()
        link = nil
    }

    @objc private func tick(_ l: CADisplayLink) {
        let expected = max(l.targetTimestamp - l.timestamp, 1.0 / 120)
        if last > 0, l.timestamp - last > expected * 1.8 { onHitch?() }
        last = l.timestamp
    }
}

// MARK: - Variante B: Apples PDFKit mit Schreibfläche je Seite

/// Seiten über Apples PDF-Anzeige (PDFKit). Über jede Seite legt sie eine eigene Schreibfläche.
/// Zum Vergleich mit der eigenen Lösung (Variante A): Was ist auf diesem iPad flüssiger und schärfer?
final class PDFKitPagesView: UIView, PDFPageOverlayViewProvider {
    let pdfView = PDFView()
    private var drawings: [Int: PKDrawing] = [:]
    private let status = makeLabel("PDF wird vorbereitet …", size: 17)

    init(pages: Int) {
        super.init(frame: .zero)
        backgroundColor = DBDPalette.desk
        pdfView.frame = bounds
        pdfView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        pdfView.backgroundColor = DBDPalette.desk
        pdfView.displayMode = .singlePageContinuous
        pdfView.displayDirection = .vertical
        pdfView.pageShadowsEnabled = true
        pdfView.autoScales = true
        pdfView.pageOverlayViewProvider = self
        pdfView.isInMarkupMode = true
        addSubview(pdfView)
        status.textAlignment = .center
        status.translatesAutoresizingMaskIntoConstraints = false
        addSubview(status)
        NSLayoutConstraint.activate([
            status.centerXAnchor.constraint(equalTo: centerXAnchor),
            status.centerYAnchor.constraint(equalTo: centerYAnchor)
        ])
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let url = try? TestDocuments.pdf(pages: pages)
            DispatchQueue.main.async {
                guard let self else { return }
                guard let url, let doc = PDFDocument(url: url) else {
                    self.status.text = "Das Test-PDF ließ sich nicht öffnen."
                    return
                }
                self.status.isHidden = true
                self.pdfView.document = doc
                self.setNeedsLayout()
            }
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard pdfView.document != nil, bounds.width > 0 else { return }
        let fit = pdfView.scaleFactorForSizeToFit
        guard fit > 0 else { return }
        pdfView.minScaleFactor = fit
        pdfView.maxScaleFactor = fit * 4
        if pdfView.scaleFactor < fit { pdfView.scaleFactor = fit }
    }

    var relativeZoom: CGFloat {
        let fit = pdfView.scaleFactorForSizeToFit
        return fit > 0 ? pdfView.scaleFactor / fit : 1
    }

    func setRelativeZoom(_ value: CGFloat) {
        let fit = pdfView.scaleFactorForSizeToFit
        guard fit > 0 else { return }
        pdfView.scaleFactor = fit * min(4, max(1, value))
    }

    /// Die innere Scroll-Ansicht von PDFKit (für automatisches Blättern).
    var scrollView: UIScrollView? {
        func find(_ view: UIView) -> UIScrollView? {
            for sub in view.subviews {
                if let s = sub as? UIScrollView { return s }
                if let s = find(sub) { return s }
            }
            return nil
        }
        return find(pdfView)
    }

    func pdfView(_ view: PDFView, overlayViewFor page: PDFPage) -> UIView? {
        let canvas = PKCanvasView()
        canvas.backgroundColor = .clear
        canvas.isOpaque = false
        canvas.drawingPolicy = .pencilOnly
        canvas.isScrollEnabled = false
        canvas.overrideUserInterfaceStyle = .light
        canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x2F5D9E), width: 1.6)
        let index = view.document?.index(for: page) ?? 0
        canvas.drawing = drawings[index] ?? PKDrawing()
        return canvas
    }

    func pdfView(_ pdfView: PDFView, willEndDisplayingOverlayView overlayView: UIView, for page: PDFPage) {
        guard let canvas = overlayView as? PKCanvasView, let index = pdfView.document?.index(for: page) else { return }
        drawings[index] = canvas.drawing
    }
}
