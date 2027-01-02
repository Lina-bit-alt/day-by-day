import UIKit
import PencilKit

/// Schreibfläche über einer Seite. Die Handschrift liegt immer in Seitenkoordinaten (Punkte, Ursprung oben links),
/// egal wie groß die PDF-Anzeige die Seite gerade darstellt.
final class PageOverlay: UIView {
    let pageID: String
    let pageSize: CGSize
    let canvas = PKCanvasView()
    private(set) var markerEraser: MarkerOnlyEraser!
    private var ignoreChanges = false
    private let targetFrame = UIView()
    /// Ausschnitt des Zoomfensters auf dieser Seite (Seitenkoordinaten), falls es gerade hier steht.
    var zoomTarget: CGRect? { didSet { setNeedsLayout() } }
    var isIgnoringChanges: Bool { ignoreChanges }

    init(pageID: String, pageSize: CGSize) {
        self.pageID = pageID
        self.pageSize = pageSize
        super.init(frame: CGRect(origin: .zero, size: pageSize))
        backgroundColor = .clear
        canvas.backgroundColor = .clear
        canvas.isOpaque = false
        canvas.isScrollEnabled = false
        canvas.overrideUserInterfaceStyle = .light
        canvas.bounds = CGRect(origin: .zero, size: pageSize)
        addSubview(canvas)
        markerEraser = MarkerOnlyEraser(canvas: canvas)

        targetFrame.isUserInteractionEnabled = false
        targetFrame.layer.borderColor = UIColor(red: 0.576, green: 0.376, blue: 0.529, alpha: 1).cgColor
        targetFrame.layer.borderWidth = 2
        targetFrame.layer.cornerRadius = 3
        targetFrame.backgroundColor = UIColor(red: 0.576, green: 0.376, blue: 0.529, alpha: 0.08)
        targetFrame.isHidden = true
        addSubview(targetFrame)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    /// Maßstab von Seitenpunkten zu den Punkten dieser Ansicht.
    var scale: CGFloat { bounds.width > 0 ? bounds.width / pageSize.width : 1 }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard pageSize.width > 0, bounds.width > 0 else { return }
        let s = scale
        canvas.transform = .identity
        canvas.bounds = CGRect(origin: .zero, size: pageSize)
        canvas.transform = CGAffineTransform(scaleX: s, y: s)
        canvas.center = CGPoint(x: bounds.midX, y: bounds.midY)
        if let t = zoomTarget {
            targetFrame.isHidden = false
            targetFrame.frame = CGRect(x: t.minX * s, y: t.minY * s, width: t.width * s, height: t.height * s)
            targetFrame.layer.borderWidth = max(1, 2 / max(s, 0.01) * s)
        } else {
            targetFrame.isHidden = true
        }
    }

    /// Setzt die Zeichnung, ohne dass es als Änderung durch die Nutzerin zählt.
    func setDrawingSilently(_ drawing: PKDrawing) {
        ignoreChanges = true
        canvas.drawing = drawing
        ignoreChanges = false
    }
}
