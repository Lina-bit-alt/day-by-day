import UIKit
import PDFKit
import PencilKit
import DesignSystem

/// Schreibfläche mit eigener Rückgängig-Liste, damit PencilKit dort nichts in die gemeinsame Liste schreibt.
/// Rückgängig für das Zoomfenster läuft über die Seite (siehe EditorViewController.registerPageUndo).
final class IsolatedCanvasView: PKCanvasView {
    private let ownUndo = UndoManager()
    override var undoManager: UndoManager? { ownUndo }
    func clearUndo() { ownUndo.removeAllActions() }
}

/// Das Zoomfenster unten: Ein Ausschnitt der Seite wird vergrößert gezeigt; man schreibt groß,
/// auf der Seite erscheint es klein. Es zeigt die echte Handschrift der Seite, deshalb funktionieren
/// alle Werkzeuge (Stifte, Marker, Radierer, Lasso) auch hier.
final class ZoomWindowView: UIView, PKCanvasViewDelegate, UIGestureRecognizerDelegate {
    weak var editor: EditorViewController?
    private(set) var page: PDFPage?
    private(set) var pageID: String?
    /// Ausschnitt auf der Seite in Seitenkoordinaten (Punkte, Ursprung oben links).
    private(set) var target = CGRect(x: 56, y: 60, width: 300, height: 100)
    /// Vergrößerung: so viel größer schreibst du im Zoomfenster als es auf der Seite erscheint.
    private(set) var factor: CGFloat = UserDefaults.standard.object(forKey: "zoomfenster.faktor") as? CGFloat ?? 2
    private var pinchStart: CGFloat = 2
    private var panOffset = CGPoint.zero
    private var lineInk = CGRect.null
    private var ignoreChanges = false
    private var lastStrokeCount = 0

    private let windowArea = UIView()
    private let background = UIImageView()
    let canvas = IsolatedCanvasView()
    private let zone = UIView()
    private let zoomLabel = UILabel()
    private let info = UILabel()
    static let windowHeight: CGFloat = 190

    private var pageSize: CGSize { page?.displaySize ?? CGSize(width: 595, height: 842) }
    private var leftMargin: CGFloat { (pageSize.width * 0.094).rounded() }

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = DBDPalette.surface
        layer.shadowColor = UIColor.black.cgColor
        layer.shadowOpacity = 0.12
        layer.shadowRadius = 12

        background.contentMode = .scaleToFill
        canvas.backgroundColor = .clear
        canvas.isOpaque = false
        canvas.isScrollEnabled = false
        canvas.overrideUserInterfaceStyle = .light
        canvas.delegate = self
        zone.backgroundColor = UIColor(rgb: 0x936087, alpha: 0.07)
        zone.isUserInteractionEnabled = false
        windowArea.backgroundColor = .white
        windowArea.clipsToBounds = true

        let pinch = UIPinchGestureRecognizer(target: self, action: #selector(pinched(_:)))
        pinch.delegate = self
        windowArea.addGestureRecognizer(pinch)
        let pan = UIPanGestureRecognizer(target: self, action: #selector(panned(_:)))
        pan.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.direct.rawValue)]
        pan.maximumNumberOfTouches = 2
        pan.delegate = self
        windowArea.addGestureRecognizer(pan)

        zoomLabel.font = .monospacedDigitSystemFont(ofSize: 13, weight: .semibold)
        zoomLabel.textColor = DBDPalette.text
        zoomLabel.textAlignment = .center
        info.font = .systemFont(ofSize: 12)
        info.textColor = DBDPalette.muted
        info.text = "Groß schreiben, auf der Seite erscheint es klein. Zwei Finger: Vergrößerung · Ziehen: Ausschnitt verschieben"

        func button(_ symbol: String, _ label: String, _ action: @escaping () -> Void) -> UIButton {
            var c = UIButton.Configuration.gray()
            c.image = UIImage(systemName: symbol)
            c.cornerStyle = .capsule
            let b = UIButton(configuration: c, primaryAction: UIAction { _ in action() })
            b.accessibilityLabel = label
            b.widthAnchor.constraint(equalToConstant: 48).isActive = true
            b.heightAnchor.constraint(equalToConstant: 40).isActive = true
            return b
        }
        let controls = UIStackView(arrangedSubviews: [
            button("chevron.left", "Zurück") { [weak self] in self?.step(-1) },
            button("chevron.right", "Weiter") { [weak self] in self?.step(1) },
            button("return", "Nächste Zeile") { [weak self] in self?.newLine() },
            zoomLabel
        ])
        controls.axis = .vertical
        controls.spacing = 4
        controls.alignment = .center

        for v in [windowArea, background, zone, canvas, controls, info] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
        }
        addSubview(controls)
        addSubview(windowArea)
        addSubview(info)
        windowArea.addSubview(background)
        windowArea.addSubview(zone)
        windowArea.addSubview(canvas)
        NSLayoutConstraint.activate([
            controls.leadingAnchor.constraint(equalTo: safeAreaLayoutGuide.leadingAnchor, constant: 8),
            controls.topAnchor.constraint(equalTo: topAnchor, constant: 6),
            controls.widthAnchor.constraint(equalToConstant: 56),
            windowArea.leadingAnchor.constraint(equalTo: controls.trailingAnchor, constant: 8),
            windowArea.trailingAnchor.constraint(equalTo: trailingAnchor),
            windowArea.topAnchor.constraint(equalTo: topAnchor),
            windowArea.heightAnchor.constraint(equalToConstant: Self.windowHeight),
            info.leadingAnchor.constraint(equalTo: windowArea.leadingAnchor, constant: 8),
            info.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            info.topAnchor.constraint(equalTo: windowArea.bottomAnchor, constant: 4),
            background.leadingAnchor.constraint(equalTo: windowArea.leadingAnchor),
            background.trailingAnchor.constraint(equalTo: windowArea.trailingAnchor),
            background.topAnchor.constraint(equalTo: windowArea.topAnchor),
            background.bottomAnchor.constraint(equalTo: windowArea.bottomAnchor),
            canvas.leadingAnchor.constraint(equalTo: windowArea.leadingAnchor),
            canvas.trailingAnchor.constraint(equalTo: windowArea.trailingAnchor),
            canvas.topAnchor.constraint(equalTo: windowArea.topAnchor),
            canvas.bottomAnchor.constraint(equalTo: windowArea.bottomAnchor),
            zone.trailingAnchor.constraint(equalTo: windowArea.trailingAnchor),
            zone.topAnchor.constraint(equalTo: windowArea.topAnchor),
            zone.bottomAnchor.constraint(equalTo: windowArea.bottomAnchor),
            zone.widthAnchor.constraint(equalTo: windowArea.widthAnchor, multiplier: 0.25)
        ])
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    private var lastWindowSize = CGSize.zero

    override func layoutSubviews() {
        super.layoutSubviews()
        if windowArea.bounds.size != lastWindowSize, windowArea.bounds.width > 0 {
            lastWindowSize = windowArea.bounds.size
            updateTargetSize()
            refresh()
        }
    }

    // MARK: Öffnen und Aktualisieren

    /// Stellt das Zoomfenster an den Anfang einer Zeile auf einer Seite.
    func start(on page: PDFPage, pageID: String, nearY y: CGFloat) {
        self.page = page
        self.pageID = pageID
        updateTargetSize()
        target.origin = CGPoint(x: leftMargin, y: min(max(0, y), pageSize.height - target.height))
        lineInk = .null
        moved()
    }

    private func updateTargetSize() {
        let size = windowArea.bounds.size
        guard size.width > 0 else { return }
        target.size = CGSize(width: size.width / factor, height: size.height / factor)
        clampTarget()
        zoomLabel.text = "\(Int((factor * 100).rounded())) %"
        applyTool()
    }

    private func clampTarget() {
        target.origin.x = min(max(0, target.minX), max(0, pageSize.width - target.width))
        target.origin.y = min(max(0, target.minY), max(0, pageSize.height - target.height))
    }

    /// Übergang von Seitenkoordinaten zu Zoomfenster-Koordinaten.
    private var toWindow: CGAffineTransform {
        CGAffineTransform(translationX: -target.minX, y: -target.minY)
            .concatenating(CGAffineTransform(scaleX: factor, y: factor))
    }

    func applyTool() {
        guard let editor else { return }
        canvas.tool = editor.tools.pkTool(scale: factor)
        canvas.drawingPolicy = editor.pencilOnly ? .pencilOnly : .anyInput
        editor.attachMarkerEraser(to: canvas, active: editor.tools.isMarkerOnlyEraser)
    }

    /// Hintergrund (Seite) und Handschrift neu aufbauen, z. B. nach dem Verschieben.
    func refresh() {
        guard let page, windowArea.bounds.width > 0 else { return }
        background.image = page.image(region: target, width: windowArea.bounds.width, scale: traitCollection.displayScale)
        refreshInk()
    }

    /// Nur die Handschrift neu übernehmen (wenn auf der Seite selbst geschrieben wurde).
    func refreshInk() {
        guard let pageID, let editor else { return }
        let drawing = editor.session?.drawing(for: pageID) ?? PKDrawing()
        ignoreChanges = true
        canvas.drawing = drawing.transformed(using: toWindow)
        ignoreChanges = false
        canvas.clearUndo()
        lastStrokeCount = canvas.drawing.strokes.count
    }

    private func moved() {
        clampTarget()
        editor?.zoomWindowMoved(self)
        refresh()
    }

    // MARK: Schreiben

    func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        guard !ignoreChanges else { return }
        windowDrawingChanged()
    }

    func windowDrawingChanged() {
        guard let pageID, let editor else { return }
        let windowDrawing = canvas.drawing
        let pageDrawing = windowDrawing.transformed(using: toWindow.inverted())
        editor.zoomWindowChangedDrawing(pageDrawing, pageID: pageID)

        let strokes = windowDrawing.strokes
        let added = strokes.count > lastStrokeCount && editor.tools.isInking
        lastStrokeCount = strokes.count
        guard added, let last = strokes.last else { return }
        let inPage = last.renderBounds.applying(toWindow.inverted())
        lineInk = lineInk.union(inPage)
        if last.renderBounds.maxX > windowArea.bounds.width * 0.75 { followInk() }
    }

    /// Rückt nur so weit vor, dass das zuletzt Geschriebene links sichtbar bleibt.
    /// Steht der Rahmen schon am rechten Seitenrand, geht es in die nächste Zeile (ganz links).
    private func followInk() {
        let rightmost = pageSize.width - target.width
        if target.minX >= rightmost - 1 {
            newLine()
            return
        }
        let inkRight = lineInk.isNull ? target.midX : lineInk.maxX
        target.origin.x = min(rightmost, max(target.minX, inkRight - target.width * 0.2))
        moved()
    }

    private func step(_ direction: CGFloat) {
        if direction > 0 && target.maxX >= pageSize.width - 1 {
            newLine()
            return
        }
        target.origin.x += direction * target.width * 0.4
        moved()
    }

    /// Nächste Zeile: direkt unter die Schrift, am linken Seitenrand. Am Seitenende auf die nächste Seite.
    func newLine() {
        let stepY = lineInk.isNull ? target.height * 0.5 : max(8, lineInk.maxY - target.minY + 2)
        lineInk = .null
        if target.minY + stepY > pageSize.height - target.height {
            guard let page, let editor, let next = editor.session?.page(after: page),
                  let nextID = editor.session?.pageID(for: next) else {
                info.text = "Seitenende erreicht. Über „+“ oben kannst du eine neue Seite anfügen."
                return
            }
            start(on: next, pageID: nextID, nearY: 50)
            return
        }
        target.origin.y += stepY
        target.origin.x = leftMargin
        moved()
    }

    // MARK: Gesten

    func gestureRecognizer(_ g: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        g.view === windowArea && other.view === windowArea
    }

    @objc private func pinched(_ g: UIPinchGestureRecognizer) {
        switch g.state {
        case .began:
            pinchStart = factor
        case .changed:
            factor = min(5, max(1.2, pinchStart * g.scale))
            updateTargetSize()
            editor?.zoomWindowMoved(self)
        case .ended, .cancelled:
            UserDefaults.standard.set(Double(factor), forKey: "zoomfenster.faktor")
            refresh()
        default:
            break
        }
    }

    @objc private func panned(_ g: UIPanGestureRecognizer) {
        let t = g.translation(in: windowArea)
        g.setTranslation(.zero, in: windowArea)
        let old = target.origin
        target.origin.x -= t.x / factor
        target.origin.y -= t.y / factor
        clampTarget()
        panOffset.x += (old.x - target.minX) * factor
        panOffset.y += (old.y - target.minY) * factor
        let shift = CGAffineTransform(translationX: panOffset.x, y: panOffset.y)
        background.transform = shift
        canvas.transform = shift
        editor?.zoomWindowMoved(self)
        if g.state == .ended || g.state == .cancelled {
            panOffset = .zero
            background.transform = .identity
            canvas.transform = .identity
            lineInk = .null
            refresh()
        }
    }
}
