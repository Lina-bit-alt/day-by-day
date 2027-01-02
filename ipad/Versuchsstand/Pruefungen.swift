import UIKit
import PencilKit
import DesignSystem
import NotesUI

// MARK: - Gemeinsame Bausteine

/// Schwebende Leiste mit Knöpfen (unten rechts über der Seite).
func makeBar(_ views: [UIView]) -> UIView {
    let blur = UIVisualEffectView(effect: UIBlurEffect(style: .systemThickMaterial))
    blur.layer.cornerRadius = 22
    blur.layer.cornerCurve = .continuous
    blur.clipsToBounds = true
    let stack = UIStackView(arrangedSubviews: views)
    stack.axis = .horizontal
    stack.spacing = 6
    stack.alignment = .center
    stack.translatesAutoresizingMaskIntoConstraints = false
    blur.contentView.addSubview(stack)
    NSLayoutConstraint.activate([
        stack.leadingAnchor.constraint(equalTo: blur.contentView.leadingAnchor, constant: 8),
        stack.trailingAnchor.constraint(equalTo: blur.contentView.trailingAnchor, constant: -8),
        stack.topAnchor.constraint(equalTo: blur.contentView.topAnchor, constant: 6),
        stack.bottomAnchor.constraint(equalTo: blur.contentView.bottomAnchor, constant: -6)
    ])
    blur.translatesAutoresizingMaskIntoConstraints = false
    return blur
}

func makeButton(_ title: String, symbol: String? = nil, prominent: Bool = false, action: @escaping () -> Void) -> UIButton {
    var config: UIButton.Configuration = prominent ? .filled() : .gray()
    config.title = title
    if let symbol { config.image = UIImage(systemName: symbol) }
    config.imagePadding = 6
    config.cornerStyle = .capsule
    config.baseBackgroundColor = prominent ? DBDPalette.buttonDark : nil
    let button = UIButton(configuration: config, primaryAction: UIAction { _ in action() })
    button.heightAnchor.constraint(greaterThanOrEqualToConstant: dbdMinTouch).isActive = true
    return button
}

func makeLabel(_ text: String = "", size: CGFloat = 14, weight: UIFont.Weight = .semibold) -> UILabel {
    let label = UILabel()
    label.text = text
    label.font = .monospacedDigitSystemFont(ofSize: size, weight: weight)
    label.textColor = DBDPalette.text
    label.numberOfLines = 0
    return label
}

func loadTestPage(_ index: Int = 1, of pages: Int = 1) -> CGPDFPage? {
    (try? TestDocuments.document(pages: pages))?.page(at: index)
}

/// Basis für die Prüfungen mit einer beschreibbaren Seite.
class PageTestViewController: UIViewController {
    let pageView = PageCanvasView()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = DBDPalette.desk
        pageView.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(pageView)
        NSLayoutConstraint.activate([
            pageView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            pageView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            pageView.topAnchor.constraint(equalTo: view.topAnchor),
            pageView.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
        if let page = loadTestPage() { pageView.show(pdfPage: page) }
    }

    func pin(bar: UIView, trailing: Bool = true) {
        view.addSubview(bar)
        var constraints = [bar.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -16)]
        constraints.append(trailing ? bar.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16)
                                    : bar.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 16))
        NSLayoutConstraint.activate(constraints)
    }
}

// MARK: - 1 · Schärfe beim Zoomen

final class ZoomTestViewController: UIViewController {
    var onMeasure: ((String) -> Void)?
    private let own = PageCanvasView()
    private lazy var kit = PDFKitPagesView(pages: 1)
    private let variant = UISegmentedControl(items: ["Variante A", "Variante B"])
    private let zoomLabel = makeLabel("Zoom 100 %")
    private let hitchLabel = makeLabel("Ruckler A: 0 · B: 0", size: 13)
    private let meter = HitchMeter()
    private var hitches = [0, 0]
    private var timer: Timer?

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = DBDPalette.desk
        if let page = loadTestPage() { own.show(pdfPage: page) }
        own.canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 2)
        for v in [own] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(v)
            pinFull(v)
        }
        variant.selectedSegmentIndex = 0
        variant.addAction(UIAction { [weak self] _ in self?.showVariant() }, for: .valueChanged)
        let bar = makeBar([
            variant,
            zoomLabel,
            makeButton("100 %") { [weak self] in self?.setZoom(1) },
            makeButton("400 %", prominent: true) { [weak self] in self?.setZoom(4) },
            hitchLabel,
            makeButton("", symbol: "arrow.counterclockwise") { [weak self] in self?.resetHitches() }
        ])
        view.addSubview(bar)
        NSLayoutConstraint.activate([
            bar.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -16),
            bar.centerXAnchor.constraint(equalTo: view.centerXAnchor)
        ])
        meter.onHitch = { [weak self] in
            guard let self else { return }
            self.hitches[self.variant.selectedSegmentIndex] += 1
            self.updateHitches()
        }
        timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            guard let self else { return }
            let z = self.variant.selectedSegmentIndex == 0 ? self.own.relativeZoom : self.kit.relativeZoom
            self.zoomLabel.text = "Zoom \(Int((z * 100).rounded())) %"
        }
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        meter.start()
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        meter.stop()
        timer?.invalidate()
    }

    private func pinFull(_ v: UIView) {
        NSLayoutConstraint.activate([
            v.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            v.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            v.topAnchor.constraint(equalTo: view.topAnchor),
            v.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
    }

    private func showVariant() {
        let b = variant.selectedSegmentIndex == 1
        if b && kit.superview == nil {
            kit.translatesAutoresizingMaskIntoConstraints = false
            view.insertSubview(kit, aboveSubview: own)
            pinFull(kit)
        }
        kit.isHidden = !b
        own.isHidden = b
    }

    private func setZoom(_ value: CGFloat) {
        if variant.selectedSegmentIndex == 0 { own.setRelativeZoom(value) } else { kit.setRelativeZoom(value) }
    }

    private func resetHitches() {
        hitches = [0, 0]
        updateHitches()
    }

    private func updateHitches() {
        hitchLabel.text = "Ruckler A: \(hitches[0]) · B: \(hitches[1])"
        onMeasure?("Ruckler Variante A: \(hitches[0]), Variante B: \(hitches[1])")
    }
}

// MARK: - 2 · Zoomfenster

final class ZoomWindowTestViewController: UIViewController, PKCanvasViewDelegate, UIGestureRecognizerDelegate {
    private let pageView = PageCanvasView()
    private let frameView = UIView()
    private let windowArea = UIView()
    private let windowBackground = UIImageView()
    private let windowCanvas = PKCanvasView()
    private let zoomLabel = makeLabel("200 %", size: 13)
    private let info = makeLabel("Schreibe unten im Zoomfenster. Mit zwei Fingern im Zoomfenster änderst du die Vergrößerung.", size: 13, weight: .regular)
    private var pdfPage: CGPDFPage?
    /// Vergrößerung: so viel größer schreibst du im Zoomfenster als es auf der Seite erscheint.
    private var factor: CGFloat = 2
    private var pinchStartFactor: CGFloat = 2
    /// Ausschnitt auf der Seite (Seitenkoordinaten). Breite und Höhe ergeben sich aus Fenstergröße und Vergrößerung.
    private var target = CGRect(x: 56, y: 590, width: 300, height: 90)
    /// Linker Seitenrand, an dem jede neue Zeile beginnt (bei A4 etwa 2 cm). Verschieben ändert ihn nicht.
    private var leftMargin: CGFloat { (pageView.pageSize.width * 0.094).rounded() }
    /// Bereich, den die Schrift in der aktuellen Zeile einnimmt (für den Sprung in die nächste Zeile).
    private var lineInk = CGRect.null
    private var ignoreWindowChanges = false
    private let windowHeight: CGFloat = 200
    /// Stiftstärke auf der Seite. Im Zoomfenster wird sie mit der Vergrößerung multipliziert,
    /// damit die Schrift auf der Seite immer gleich kräftig ist.
    private let penWidthOnPage: CGFloat = 1.6
    private var panOffset = CGPoint.zero

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = DBDPalette.desk
        pdfPage = loadTestPage()
        if let page = pdfPage { pageView.show(pdfPage: page) }
        pageView.canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 1.6)
        pageView.onLayout = { [weak self] in self?.updateFrame() }

        frameView.layer.borderColor = UIColor(rgb: 0x936087).cgColor
        frameView.layer.borderWidth = 2
        frameView.layer.cornerRadius = 4
        frameView.backgroundColor = UIColor(rgb: 0x936087, alpha: 0.08)
        let framePan = UIPanGestureRecognizer(target: self, action: #selector(moveFrame(_:)))
        framePan.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.direct.rawValue)]
        frameView.addGestureRecognizer(framePan)
        pageView.canvas.addSubview(frameView)

        let controls = UIStackView(arrangedSubviews: [
            makeButton("", symbol: "chevron.left") { [weak self] in self?.previous() },
            makeButton("", symbol: "chevron.right") { [weak self] in self?.next() },
            makeButton("", symbol: "return") { [weak self] in self?.newLine() },
            zoomLabel
        ])
        controls.axis = .vertical
        controls.spacing = 4
        controls.alignment = .center
        zoomLabel.textAlignment = .center

        windowBackground.contentMode = .scaleToFill
        windowCanvas.backgroundColor = .clear
        windowCanvas.isOpaque = false
        windowCanvas.isScrollEnabled = false
        windowCanvas.drawingPolicy = .pencilOnly
        windowCanvas.overrideUserInterfaceStyle = .light
        windowCanvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 1.6)
        windowCanvas.delegate = self
        let zone = UIView()
        zone.backgroundColor = UIColor(rgb: 0x936087, alpha: 0.07)
        zone.isUserInteractionEnabled = false
        let pinch = UIPinchGestureRecognizer(target: self, action: #selector(pinchWindow(_:)))
        pinch.delegate = self
        windowArea.addGestureRecognizer(pinch)
        let pan = UIPanGestureRecognizer(target: self, action: #selector(panWindow(_:)))
        pan.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.direct.rawValue)]
        pan.maximumNumberOfTouches = 2
        pan.delegate = self
        windowArea.addGestureRecognizer(pan)

        let bottom = UIView()
        bottom.backgroundColor = DBDPalette.surface
        for v in [pageView, bottom, controls, windowArea, windowBackground, windowCanvas, zone, info] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
        }
        view.addSubview(pageView)
        view.addSubview(bottom)
        bottom.addSubview(controls)
        bottom.addSubview(windowArea)
        bottom.addSubview(info)
        windowArea.addSubview(windowBackground)
        windowArea.addSubview(zone)
        windowArea.addSubview(windowCanvas)
        windowArea.clipsToBounds = true
        windowArea.backgroundColor = .white

        NSLayoutConstraint.activate([
            pageView.topAnchor.constraint(equalTo: view.topAnchor),
            pageView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            pageView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            pageView.bottomAnchor.constraint(equalTo: bottom.topAnchor),
            bottom.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            bottom.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            bottom.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            bottom.heightAnchor.constraint(equalToConstant: windowHeight + 34),
            controls.leadingAnchor.constraint(equalTo: bottom.leadingAnchor, constant: 10),
            controls.topAnchor.constraint(equalTo: bottom.topAnchor, constant: 4),
            controls.widthAnchor.constraint(equalToConstant: 60),
            windowArea.leadingAnchor.constraint(equalTo: controls.trailingAnchor, constant: 10),
            windowArea.trailingAnchor.constraint(equalTo: bottom.trailingAnchor),
            windowArea.topAnchor.constraint(equalTo: bottom.topAnchor),
            windowArea.heightAnchor.constraint(equalToConstant: windowHeight),
            info.leadingAnchor.constraint(equalTo: windowArea.leadingAnchor, constant: 8),
            info.trailingAnchor.constraint(equalTo: bottom.trailingAnchor, constant: -8),
            info.topAnchor.constraint(equalTo: windowArea.bottomAnchor, constant: 4),
            windowBackground.leadingAnchor.constraint(equalTo: windowArea.leadingAnchor),
            windowBackground.trailingAnchor.constraint(equalTo: windowArea.trailingAnchor),
            windowBackground.topAnchor.constraint(equalTo: windowArea.topAnchor),
            windowBackground.bottomAnchor.constraint(equalTo: windowArea.bottomAnchor),
            windowCanvas.leadingAnchor.constraint(equalTo: windowArea.leadingAnchor),
            windowCanvas.trailingAnchor.constraint(equalTo: windowArea.trailingAnchor),
            windowCanvas.topAnchor.constraint(equalTo: windowArea.topAnchor),
            windowCanvas.bottomAnchor.constraint(equalTo: windowArea.bottomAnchor),
            zone.trailingAnchor.constraint(equalTo: windowArea.trailingAnchor),
            zone.topAnchor.constraint(equalTo: windowArea.topAnchor),
            zone.bottomAnchor.constraint(equalTo: windowArea.bottomAnchor),
            zone.widthAnchor.constraint(equalTo: windowArea.widthAnchor, multiplier: 0.25)
        ])
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        updateTargetSize()
        updateFrame()
        refreshWindow()
    }

    /// Breite und Höhe des Ausschnitts aus Fenstergröße und Vergrößerung.
    private func updateTargetSize() {
        let size = windowArea.bounds.size
        guard size.width > 0 else { return }
        target.size = CGSize(width: size.width / factor, height: size.height / factor)
        target.origin.x = min(max(0, target.minX), pageView.pageSize.width - target.width)
        target.origin.y = min(max(0, target.minY), pageView.pageSize.height - target.height)
        zoomLabel.text = "\(Int((factor * 100).rounded())) %"
        windowCanvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: penWidthOnPage * factor)
    }

    func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer,
                           shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        gestureRecognizer.view === windowArea && other.view === windowArea
    }

    /// Mit einem oder zwei Fingern im Zoomfenster den Ausschnitt verschieben (wie ein Blatt unter der Lupe).
    @objc private func panWindow(_ gesture: UIPanGestureRecognizer) {
        let t = gesture.translation(in: windowArea)
        gesture.setTranslation(.zero, in: windowArea)
        let oldOrigin = target.origin
        target.origin.x = min(max(0, target.minX - t.x / factor), pageView.pageSize.width - target.width)
        target.origin.y = min(max(0, target.minY - t.y / factor), pageView.pageSize.height - target.height)
        // Bild während der Bewegung nur verschieben, neu gezeichnet wird am Ende.
        panOffset.x += (oldOrigin.x - target.minX) * factor
        panOffset.y += (oldOrigin.y - target.minY) * factor
        windowBackground.transform = CGAffineTransform(translationX: panOffset.x, y: panOffset.y)
        updateFrame()
        if gesture.state == .ended || gesture.state == .cancelled {
            panOffset = .zero
            windowBackground.transform = .identity
            lineInk = .null
            refreshWindow()
        }
    }

    private func updateFrame() {
        frameView.frame = pageView.canvasRect(forPageRect: target)
    }

    /// Zeigt im Zoomfenster den Ausschnitt der Seite: PDF plus vorhandene Handschrift.
    private func refreshWindow() {
        guard let page = pdfPage else { return }
        let size = windowArea.bounds.size
        guard size.width > 0, size.height > 0 else { return }
        let scale = traitCollection.displayScale
        let base = TestDocuments.image(of: page, width: size.width, region: target, scale: scale)
        let k = size.width / target.width
        var ink = UIImage()
        UITraitCollection(userInterfaceStyle: .light).performAsCurrent {
            ink = pageView.canvas.drawing.image(from: target, scale: k * scale)
        }
        let format = UIGraphicsImageRendererFormat()
        format.scale = scale
        windowBackground.image = UIGraphicsImageRenderer(size: size, format: format).image { _ in
            base.draw(in: CGRect(origin: .zero, size: size))
            ink.draw(in: CGRect(origin: .zero, size: size))
        }
    }

    func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        guard canvasView === windowCanvas, !ignoreWindowChanges else { return }
        let strokes = windowCanvas.drawing.strokes
        guard let last = strokes.last else { return }
        let width = windowArea.bounds.width
        let moved = StrokeTransfer.transfer(strokes, windowWidth: width, into: target)
        var drawing = pageView.canvas.drawing
        drawing.strokes.append(contentsOf: moved)
        pageView.setDrawingSilently(drawing)
        for stroke in moved { lineInk = lineInk.union(stroke.renderBounds) }

        let s = target.width / max(width, 1)
        let w0 = last.path.first?.size.width ?? 0
        let sameTime = moved.last?.path.creationDate == last.path.creationDate
        info.text = String(format: "Vergrößerung %d %% · Stiftstärke auf der Seite %.2f pt (soll %.1f pt) · Uhrzeit erhalten: %@",
                           Int((factor * 100).rounded()), w0 * s, penWidthOnPage, sameTime ? "ja" : "nein")

        ignoreWindowChanges = true
        windowCanvas.drawing = PKDrawing()
        ignoreWindowChanges = false

        if last.renderBounds.maxX > width * 0.75 { followInk() } else { refreshWindow() }
    }

    /// Rückt nur so weit vor, dass das zuletzt Geschriebene am linken Rand sichtbar bleibt.
    /// Erst wenn der Rahmen schon am rechten Seitenrand steht, geht es in die nächste Zeile (wieder ganz links).
    private func followInk() {
        let pageWidth = pageView.pageSize.width
        let rightmost = pageWidth - target.width
        if target.minX >= rightmost - 1 {
            newLine()
            return
        }
        let inkRight = lineInk.isNull ? target.midX : lineInk.maxX
        target.origin.x = min(rightmost, max(target.minX, inkRight - target.width * 0.2))
        moved()
    }

    private func next() {
        let pageWidth = pageView.pageSize.width
        if target.maxX >= pageWidth - 4 { newLine(); return }
        target.origin.x = min(pageWidth - target.width, target.minX + target.width * 0.4)
        moved()
    }

    private func previous() {
        target.origin.x = max(0, target.minX - target.width * 0.4)
        moved()
    }

    /// Nächste Zeile: direkt unter die Schrift der aktuellen Zeile, am Zeilenanfang.
    private func newLine() {
        let step: CGFloat
        if lineInk.isNull {
            step = target.height * 0.5
        } else {
            step = max(8, lineInk.maxY - target.minY + 2)
        }
        let maxY = pageView.pageSize.height - target.height
        guard target.minY + step <= maxY else {
            info.text = "Seitenende erreicht."
            return
        }
        target.origin.y += step
        target.origin.x = leftMargin
        lineInk = .null
        moved()
    }

    @objc private func pinchWindow(_ gesture: UIPinchGestureRecognizer) {
        switch gesture.state {
        case .began:
            pinchStartFactor = factor
        case .changed:
            factor = min(5, max(1.2, pinchStartFactor * gesture.scale))
            updateTargetSize()
            updateFrame()
        case .ended, .cancelled:
            refreshWindow()
        default:
            break
        }
    }

    private func moved() {
        updateFrame()
        refreshWindow()
        let visible = pageView.canvas.bounds
        if !visible.insetBy(dx: 0, dy: 40).contains(frameView.frame) {
            let z = pageView.canvas.zoomScale
            pageView.canvas.scrollRectToVisible(CGRect(x: target.minX * z, y: target.minY * z - 80, width: target.width * z, height: target.height * z + 160), animated: true)
        }
    }

    @objc private func moveFrame(_ gesture: UIPanGestureRecognizer) {
        let z = max(pageView.canvas.zoomScale, 0.01)
        let t = gesture.translation(in: pageView.canvas)
        gesture.setTranslation(.zero, in: pageView.canvas)
        target.origin.x = min(max(0, target.minX + t.x / z), pageView.pageSize.width - target.width)
        target.origin.y = min(max(0, target.minY + t.y / z), pageView.pageSize.height - target.height)
        updateFrame()
        if gesture.state == .ended {
            lineInk = .null
            refreshWindow()
        }
    }
}

// MARK: - 3 · Nur Marker radieren

final class MarkerTestViewController: PageTestViewController {
    private lazy var eraser = MarkerOnlyEraser(canvas: pageView.canvas)
    private let counts = makeLabel("", size: 13)
    private let tools = UISegmentedControl(items: ["Kugelschreiber", "Marker", "Nur Marker radieren", "Radierer: ganze Striche", "Radierer: genau"])

    override func viewDidLoad() {
        super.viewDidLoad()
        var strokes: [PKStroke] = []
        for line in 0..<8 {
            let y = 600 + CGFloat(line) * 19.8
            strokes += DemoStrokes.handwritingLine(origin: CGPoint(x: 62, y: y), width: 420, xHeight: 6.5, seed: UInt64(line + 3))
            if line % 2 == 1 {
                strokes.append(DemoStrokes.markerLine(from: CGPoint(x: 60, y: y - 4), to: CGPoint(x: 360, y: y - 4)))
            }
        }
        pageView.setDrawingSilently(PKDrawing(strokes: strokes))
        pageView.onDrawingChanged = { [weak self] _ in self?.updateCounts() }
        eraser.onErase = { [weak self] in self?.updateCounts() }

        tools.selectedSegmentIndex = 2
        tools.addAction(UIAction { [weak self] _ in self?.applyTool() }, for: .valueChanged)
        tools.translatesAutoresizingMaskIntoConstraints = false
        let bar = makeBar([tools, counts])
        pin(bar: bar)
        applyTool()
        updateCounts()
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            let z = self.pageView.canvas.zoomScale
            self.pageView.canvas.scrollRectToVisible(CGRect(x: 0, y: 560 * z, width: 10, height: 240 * z), animated: false)
        }
    }

    private func applyTool() {
        let index = tools.selectedSegmentIndex
        eraser.isActive = index == 2
        switch index {
        case 0: pageView.canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 1.6)
        case 1: pageView.canvas.tool = PenKind.marker.tool(color: UIColor(rgb: 0xF6E27A), width: 14)
        case 3: pageView.canvas.tool = PKEraserTool(.vector)
        case 4: pageView.canvas.tool = PKEraserTool(.bitmap)
        default: break
        }
    }

    private func updateCounts() {
        let strokes = pageView.canvas.drawing.strokes
        let markers = strokes.filter { $0.ink.inkType == .marker }.count
        counts.text = "Schrift: \(strokes.count - markers) · Marker: \(markers)"
    }
}

// MARK: - 4 · Skript mit 300 Seiten

final class BigScriptTestViewController: UIViewController, UITableViewDataSource, UITableViewDelegate {
    var onPeak: ((String) -> Void)?
    private let pageCount = 300
    private let table = UITableView(frame: .zero, style: .plain)
    private lazy var kit = PDFKitPagesView(pages: 300)
    private let variant = UISegmentedControl(items: ["Variante A", "Variante B"])
    private var document: CGPDFDocument?
    private var drawings: [Int: PKDrawing] = [:]
    /// Scharfe Seitenbilder (begrenzt) und kleine Vorschauen (billig, viele).
    private let sharp = NSCache<NSNumber, UIImage>()
    private let quick = NSCache<NSNumber, UIImage>()
    /// Seiten, die gerade gezeichnet werden, und wie viele Zeichner laufen (höchstens zwei).
    private var inFlight = Set<Int>()
    private var running = 0
    private var visibleRange = 0..<0
    private let memoryLabel = makeLabel("Speicher: –")
    private let status = makeLabel("Test-PDF mit 300 Seiten wird erzeugt …", size: 17)
    private var peak: Double = 0
    private var renderTimes: [Double] = []
    private var timer: Timer?
    private var link: CADisplayLink?
    private lazy var autoButton = makeButton("Automatisch blättern", symbol: "play.fill", prominent: true) { [weak self] in self?.toggleAuto() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = DBDPalette.desk
        sharp.countLimit = 10
        quick.countLimit = 300
        table.backgroundColor = DBDPalette.desk
        table.separatorStyle = .none
        table.dataSource = self
        table.delegate = self
        table.register(ScriptPageCell.self, forCellReuseIdentifier: "seite")
        table.translatesAutoresizingMaskIntoConstraints = false
        status.textAlignment = .center
        status.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(table)
        view.addSubview(status)
        pinFull(table)
        NSLayoutConstraint.activate([
            status.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            status.centerYAnchor.constraint(equalTo: view.centerYAnchor)
        ])
        variant.selectedSegmentIndex = 0
        variant.addAction(UIAction { [weak self] _ in self?.showVariant() }, for: .valueChanged)
        let bar = makeBar([variant, memoryLabel, autoButton])
        view.addSubview(bar)
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 12),
            bar.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16)
        ])
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.updateMemory() }

        let count = pageCount
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let doc = try? TestDocuments.document(pages: count)
            DispatchQueue.main.async {
                guard let self else { return }
                self.document = doc
                self.status.isHidden = doc != nil
                if doc == nil { self.status.text = "Das Test-PDF ließ sich nicht erzeugen." }
                self.table.reloadData()
                DispatchQueue.main.async { self.pump() }
            }
        }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        timer?.invalidate()
        link?.invalidate()
        link = nil
    }

    private func pinFull(_ v: UIView) {
        NSLayoutConstraint.activate([
            v.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            v.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            v.topAnchor.constraint(equalTo: view.topAnchor),
            v.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
    }

    private func showVariant() {
        let b = variant.selectedSegmentIndex == 1
        if b && kit.superview == nil {
            kit.translatesAutoresizingMaskIntoConstraints = false
            view.insertSubview(kit, aboveSubview: table)
            pinFull(kit)
        }
        kit.isHidden = !b
        table.isHidden = b
    }

    private func updateMemory() {
        let now = MemoryMeter.footprintMB()
        peak = max(peak, now)
        var text = String(format: "Speicher: %.0f MB · höchster Wert: %.0f MB", now, peak)
        var result = String(format: "höchster Speicher %.0f MB", peak)
        if !renderTimes.isEmpty {
            let recent = renderTimes.suffix(30)
            let avg = recent.reduce(0, +) / Double(recent.count)
            text += String(format: " · A: Seite scharf in Ø %.0f ms", avg * 1000)
            result += String(format: ", Variante A: Seite scharf in Ø %.0f ms", avg * 1000)
        }
        memoryLabel.text = text
        onPeak?(result)
    }

    private func toggleAuto() {
        if let link {
            link.invalidate()
            self.link = nil
            autoButton.configuration?.title = "Automatisch blättern"
            return
        }
        let l = CADisplayLink(target: self, selector: #selector(step(_:)))
        l.add(to: .main, forMode: .common)
        link = l
        autoButton.configuration?.title = "Anhalten"
    }

    @objc private func step(_ link: CADisplayLink) {
        let current: UIScrollView? = variant.selectedSegmentIndex == 0 ? (table as UIScrollView) : kit.scrollView
        guard let scroll = current else { return }
        let maxY = max(0, scroll.contentSize.height - scroll.bounds.height)
        var y = scroll.contentOffset.y + 2400 * CGFloat(link.targetTimestamp - link.timestamp)
        if y >= maxY { y = 0 }
        scroll.contentOffset.y = y
    }

    private var pageWidth: CGFloat { max(100, table.bounds.width - 48) }

    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
        document == nil ? 0 : pageCount
    }

    func tableView(_ tableView: UITableView, heightForRowAt indexPath: IndexPath) -> CGFloat {
        pageWidth * 842 / 595 + 28
    }

    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "seite", for: indexPath) as! ScriptPageCell
        let index = indexPath.row
        cell.index = index
        cell.setDrawing(drawings[index] ?? PKDrawing())
        cell.onChange = { [weak self] drawing in self?.drawings[index] = drawing }
        let key = NSNumber(value: index)
        cell.pageImage.image = sharp.object(forKey: key) ?? quick.object(forKey: key)
        DispatchQueue.main.async { [weak self] in self?.pump() }
        return cell
    }

    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        pump()
    }

    /// Sucht die Seiten, die gerade zu sehen sind (plus eine davor, zwei danach), und zeichnet sie:
    /// zuerst überall eine schnelle Vorschau, dann scharf – immer die Seite zuerst, die der Bildmitte am nächsten ist.
    /// Seiten, an denen man nur vorbeigeblättert ist, werden gar nicht erst gezeichnet.
    private func pump() {
        guard document != nil, !table.isHidden else { return }
        if let rows = table.indexPathsForVisibleRows, let first = rows.first?.row, let last = rows.last?.row {
            visibleRange = max(0, first - 1)..<min(pageCount, last + 3)
        }
        let center = (visibleRange.lowerBound + visibleRange.upperBound - 1) / 2
        // Je Seite der nächste Schritt (Vorschau oder scharf), die Seite in der Bildmitte zuerst.
        var jobs: [(index: Int, sharp: Bool)] = []
        for i in visibleRange where !inFlight.contains(i) {
            let key = NSNumber(value: i)
            if sharp.object(forKey: key) != nil { continue }
            jobs.append((i, quick.object(forKey: key) != nil))
        }
        jobs.sort { abs($0.index - center) < abs($1.index - center) }
        for job in jobs where running < 2 {
            start(job.index, sharp: job.sharp)
        }
    }

    private func start(_ index: Int, sharp isSharp: Bool) {
        guard let doc = document else { return }
        running += 1
        inFlight.insert(index)
        let width = pageWidth
        let scale = isSharp ? traitCollection.displayScale : 0.5
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let started = CFAbsoluteTimeGetCurrent()
            let image = doc.page(at: index + 1).map { TestDocuments.image(of: $0, width: width, scale: scale) }
            let seconds = CFAbsoluteTimeGetCurrent() - started
            DispatchQueue.main.async {
                guard let self else { return }
                self.running -= 1
                self.inFlight.remove(index)
                if let image {
                    if isSharp { self.renderTimes.append(seconds) }
                    self.deliver(image, index: index, sharp: isSharp)
                }
                self.pump()
            }
        }
    }

    private func deliver(_ image: UIImage, index: Int, sharp isSharp: Bool) {
        let key = NSNumber(value: index)
        if isSharp { sharp.setObject(image, forKey: key) } else { quick.setObject(image, forKey: key) }
        for case let cell as ScriptPageCell in table.visibleCells where cell.index == index {
            if isSharp || sharp.object(forKey: key) == nil { cell.pageImage.image = image }
        }
    }
}

final class ScriptPageCell: UITableViewCell, PKCanvasViewDelegate {
    let pageImage = UIImageView()
    let canvas = PKCanvasView()
    var index = -1
    var onChange: ((PKDrawing) -> Void)?
    private var ignore = false

    override init(style: UITableViewCell.CellStyle, reuseIdentifier: String?) {
        super.init(style: style, reuseIdentifier: reuseIdentifier)
        selectionStyle = .none
        backgroundColor = .clear
        contentView.backgroundColor = DBDPalette.desk
        pageImage.backgroundColor = .white
        pageImage.contentMode = .scaleToFill
        pageImage.layer.shadowColor = UIColor.black.cgColor
        pageImage.layer.shadowOpacity = 0.12
        pageImage.layer.shadowRadius = 8
        pageImage.layer.shadowOffset = CGSize(width: 0, height: 2)
        canvas.backgroundColor = .clear
        canvas.isOpaque = false
        canvas.isScrollEnabled = false
        canvas.drawingPolicy = .pencilOnly
        canvas.overrideUserInterfaceStyle = .light
        canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x2F5D9E), width: 1.6)
        canvas.delegate = self
        contentView.addSubview(pageImage)
        contentView.addSubview(canvas)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    override func layoutSubviews() {
        super.layoutSubviews()
        let rect = contentView.bounds.insetBy(dx: 24, dy: 14)
        pageImage.frame = rect
        canvas.frame = rect
    }

    func setDrawing(_ drawing: PKDrawing) {
        ignore = true
        canvas.drawing = drawing
        ignore = false
    }

    override func prepareForReuse() {
        super.prepareForReuse()
        setDrawing(PKDrawing())
        pageImage.image = nil
        onChange = nil
    }

    func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        if !ignore { onChange?(canvasView.drawing) }
    }
}

// MARK: - 5 · Uhrzeit je Strich

final class StrokeTimeTestViewController: PageTestViewController {
    private let result = makeLabel("Schreibe einen Strich und tippe auf „Prüfen“.", size: 13, weight: .regular)
    private let tools = UISegmentedControl(items: ["Kugelschreiber", "Lasso"])
    private let pasteboard = UIPasteboard(name: UIPasteboard.Name("de.daybyday.versuchsstand"), create: true)

    override func viewDidLoad() {
        super.viewDidLoad()
        pageView.canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 2)
        tools.selectedSegmentIndex = 0
        tools.addAction(UIAction { [weak self] _ in
            guard let self else { return }
            self.pageView.canvas.tool = self.tools.selectedSegmentIndex == 1
                ? PKLassoTool() as PKTool
                : PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 2) as PKTool
        }, for: .valueChanged)
        result.translatesAutoresizingMaskIntoConstraints = false
        result.widthAnchor.constraint(lessThanOrEqualToConstant: 520).isActive = true
        let bar = makeBar([tools, makeButton("Prüfen", prominent: true) { [weak self] in self?.check() }, result])
        pin(bar: bar)
    }

    private static let clock: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss.SSS"
        return f
    }()

    private func check() {
        let strokes = pageView.canvas.drawing.strokes
        guard let last = strokes.last else {
            result.text = "Bitte zuerst einen Strich schreiben."
            return
        }
        let original = last.path.creationDate
        let moved = StrokeTransfer.transfer([last], windowWidth: 2, into: CGRect(x: 20, y: 20, width: 1, height: 1)).first
        let reloaded = (try? PKDrawing(data: PKDrawing(strokes: [last]).dataRepresentation()))?.strokes.first
        var pasted: PKStroke?
        if let pb = pasteboard {
            pb.setData(PKDrawing(strokes: [last]).dataRepresentation(), forPasteboardType: "de.daybyday.striche")
            pasted = pb.data(forPasteboardType: "de.daybyday.striche").flatMap { try? PKDrawing(data: $0) }?.strokes.first
        }
        func mark(_ stroke: PKStroke?) -> String {
            guard let stroke else { return "✗ nicht prüfbar" }
            return abs(stroke.path.creationDate.timeIntervalSince(original)) < 0.001 ? "✓ gleich" : "✗ geändert (\(Self.clock.string(from: stroke.path.creationDate)))"
        }
        let dates = strokes.map { $0.path.creationDate.timeIntervalSinceReferenceDate }
        let shared = Dictionary(grouping: dates, by: { Int($0 * 1000) }).values.filter { $0.count > 1 }.map(\.count).reduce(0, +)
        result.text = """
        Strich geschrieben um \(Self.clock.string(from: original))
        Verschieben/Verkleinern (wie Zoomfenster): \(mark(moved))
        Speichern und Laden: \(mark(reloaded))
        Kopieren und Einfügen: \(mark(pasted))
        Striche auf der Seite: \(strokes.count), davon mit gleicher Uhrzeit wie ein anderer (z. B. nach Duplizieren): \(shared)
        """
    }
}
