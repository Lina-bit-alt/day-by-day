import UIKit
import PencilKit
import DesignSystem

/// CATiledLayer ohne Einblenden, damit beim Zoomen nichts flackert.
final class NoFadeTiledLayer: CATiledLayer {
    override class func fadeDuration() -> CFTimeInterval { 0 }
}

/// Zeichnet eine PDF-Seite in Kacheln. Nach jedem Zoomen werden die Kacheln in der neuen Größe neu gezeichnet,
/// deshalb bleibt Text auch bei 400 % scharf. Das Original-PDF wird dabei nur gelesen.
public final class TiledPDFPageView: UIView {
    public let page: CGPDFPage

    public override class var layerClass: AnyClass { NoFadeTiledLayer.self }

    public init(page: CGPDFPage) {
        self.page = page
        super.init(frame: .zero)
        // Durchsichtig, damit bis zum Neuzeichnen die Vorschau darunter zu sehen ist (kein weißes Aufblitzen).
        isOpaque = false
        backgroundColor = .clear
        isUserInteractionEnabled = false
        if let tiled = layer as? CATiledLayer {
            tiled.levelsOfDetail = 1
            tiled.levelsOfDetailBias = 0
            tiled.tileSize = CGSize(width: 512, height: 512)
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    public override func draw(_ layer: CALayer, in ctx: CGContext) {
        let bounds = layer.bounds
        ctx.setFillColor(UIColor.white.cgColor)
        ctx.fill(ctx.boundingBoxOfClipPath)
        let box = page.getBoxRect(.mediaBox)
        guard box.width > 0, box.height > 0, bounds.width > 0 else { return }
        ctx.saveGState()
        ctx.translateBy(x: 0, y: bounds.height)
        ctx.scaleBy(x: bounds.width / box.width, y: -bounds.height / box.height)
        ctx.translateBy(x: -box.minX, y: -box.minY)
        ctx.interpolationQuality = .high
        ctx.drawPDFPage(page)
        ctx.restoreGState()
    }
}

/// Untergrund einer Seite: eine einmal gerenderte Vorschau und darüber die scharfen Kacheln.
/// Während des Zoomens wird der Untergrund nur skaliert (flüssig); erst am Ende werden die Kacheln neu gezeichnet.
final class PageUnderlayView: UIView {
    let preview = UIImageView()
    let tiles: TiledPDFPageView

    init(page: CGPDFPage) {
        tiles = TiledPDFPageView(page: page)
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        backgroundColor = .white
        layer.shadowColor = UIColor.black.cgColor
        layer.shadowOpacity = 0.12
        layer.shadowRadius = 10
        layer.shadowOffset = CGSize(width: 0, height: 2)
        preview.contentMode = .scaleToFill
        for v in [preview, tiles] as [UIView] {
            v.frame = bounds
            v.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            addSubview(v)
        }
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    override func layoutSubviews() {
        super.layoutSubviews()
        layer.shadowPath = UIBezierPath(rect: bounds).cgPath
    }
}

/// Eine Seite zum Beschreiben: unten das PDF, oben die Handschrift (PencilKit).
/// PencilKit zoomt selbst; die Handschrift ist als Linie gespeichert und bleibt beim Zoomen scharf.
public final class PageCanvasView: UIView, PKCanvasViewDelegate {
    public let canvas = PKCanvasView()
    public private(set) var pageSize = CGSize(width: 595, height: 842)
    public var onDrawingChanged: ((PKDrawing) -> Void)?
    /// Wird nach jeder Größen- oder Zoomänderung aufgerufen (z. B. um einen Rahmen mitzuführen).
    public var onLayout: (() -> Void)?
    private var pageView: PageUnderlayView?
    private var didFit = false
    /// Zoomstufe, in der der Untergrund zuletzt scharf gezeichnet wurde.
    private var sharpZoom: CGFloat = 0
    private var isZooming = false
    public var ignoreDrawingChanges = false

    public override init(frame: CGRect) {
        super.init(frame: frame)
        setup()
    }

    required init?(coder: NSCoder) {
        super.init(coder: coder)
        setup()
    }

    private func setup() {
        backgroundColor = DBDPalette.desk
        canvas.frame = bounds
        canvas.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        canvas.backgroundColor = .clear
        canvas.isOpaque = false
        canvas.drawingPolicy = .pencilOnly
        canvas.alwaysBounceVertical = true
        canvas.showsHorizontalScrollIndicator = false
        canvas.tool = PKInkingTool(.pen, color: UIColor(rgb: 0x252422), width: 2)
        canvas.delegate = self
        addSubview(canvas)
    }

    /// Zeigt eine PDF-Seite als Untergrund.
    public func show(pdfPage: CGPDFPage) {
        pageSize = pdfPage.getBoxRect(.mediaBox).size
        pageView?.removeFromSuperview()
        let view = PageUnderlayView(page: pdfPage)
        canvas.insertSubview(view, at: 0)
        pageView = view
        didFit = false
        sharpZoom = 0
        setNeedsLayout()
        // Vorschau einmal im Hintergrund rendern (reicht für die Zeit, in der die Kacheln neu entstehen).
        let width = max(300, UIScreen.main.bounds.width)
        DispatchQueue.global(qos: .userInitiated).async { [weak view] in
            let image = TestDocuments.image(of: pdfPage, width: width, scale: 1)
            DispatchQueue.main.async { view?.preview.image = image }
        }
    }

    public var fitScale: CGFloat { max(0.1, (bounds.width - 32) / max(pageSize.width, 1)) }

    public override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.width > 0 else { return }
        let fit = fitScale
        canvas.minimumZoomScale = fit
        canvas.maximumZoomScale = fit * 4
        if !didFit || canvas.zoomScale < fit {
            canvas.zoomScale = fit
            didFit = true
        }
        updateForZoom()
    }

    private func updateForZoom(final: Bool = true) {
        let z = canvas.zoomScale
        let size = CGSize(width: pageSize.width * z, height: pageSize.height * z)
        canvas.contentSize = size
        if let pageView {
            if final || sharpZoom <= 0 {
                // Scharf neu zeichnen: echte Größe setzen, Kacheln entstehen in der neuen Auflösung.
                pageView.transform = .identity
                pageView.frame = CGRect(origin: .zero, size: size)
                if abs(z - sharpZoom) > 0.001 { pageView.tiles.setNeedsDisplay() }
                sharpZoom = z
            } else {
                // Während des Zoomens nur skalieren – das kostet fast nichts und ruckelt nicht.
                let s = z / sharpZoom
                pageView.transform = CGAffineTransform(scaleX: s, y: s)
                pageView.center = CGPoint(x: size.width / 2, y: size.height / 2)
            }
        }
        if final {
            // Ränder nur außerhalb des Zoomens anpassen; Änderungen mitten in der Geste lassen die Seite springen.
            let side = max(0, (canvas.bounds.width - size.width) / 2)
            let inset = UIEdgeInsets(top: 16, left: side, bottom: 24, right: side)
            if canvas.contentInset != inset { canvas.contentInset = inset }
        }
        onLayout?()
    }

    /// Zoom relativ zur Seitenbreite: 1 = passt in die Breite, 4 = 400 %.
    public var relativeZoom: CGFloat { canvas.zoomScale / fitScale }

    public func setRelativeZoom(_ value: CGFloat, animated: Bool = true) {
        guard animated else {
            canvas.setZoomScale(fitScale * min(4, max(1, value)), animated: false)
            updateForZoom(final: true)
            return
        }
        isZooming = true
        canvas.setZoomScale(fitScale * min(4, max(1, value)), animated: true)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            guard let self, self.isZooming else { return }
            self.isZooming = false
            self.updateForZoom(final: true)
        }
    }

    public func scrollViewWillBeginZooming(_ scrollView: UIScrollView, with view: UIView?) { isZooming = true }

    public func scrollViewDidZoom(_ scrollView: UIScrollView) { updateForZoom(final: !isZooming) }

    public func scrollViewDidScroll(_ scrollView: UIScrollView) { onLayout?() }

    public func scrollViewDidEndZooming(_ scrollView: UIScrollView, with view: UIView?, atScale scale: CGFloat) {
        isZooming = false
        updateForZoom(final: true)
    }

    public func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        guard !ignoreDrawingChanges else { return }
        onDrawingChanged?(canvasView.drawing)
    }

    /// Setzt die Zeichnung, ohne `onDrawingChanged` auszulösen.
    public func setDrawingSilently(_ drawing: PKDrawing) {
        ignoreDrawingChanges = true
        canvas.drawing = drawing
        ignoreDrawingChanges = false
    }

    /// Rechteck in Seitenkoordinaten → Rechteck in den Koordinaten der Leinwand (für Rahmen und Markierungen).
    public func canvasRect(forPageRect rect: CGRect) -> CGRect {
        let z = canvas.zoomScale
        return CGRect(x: rect.minX * z, y: rect.minY * z, width: rect.width * z, height: rect.height * z)
    }
}
