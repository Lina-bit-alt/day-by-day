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

final class ZoomTestViewController: PageTestViewController {
    private let zoomLabel = makeLabel("Zoom 100 %")
    private var timer: Timer?

    override func viewDidLoad() {
        super.viewDidLoad()
        pageView.canvas.tool = PenKind.ballpoint.tool(color: UIColor(rgb: 0x252422), width: 2)
        let bar = makeBar([
            zoomLabel,
            makeButton("100 %") { [weak self] in self?.pageView.setRelativeZoom(1) },
            makeButton("200 %") { [weak self] in self?.pageView.setRelativeZoom(2) },
            makeButton("400 %", prominent: true) { [weak self] in self?.pageView.setRelativeZoom(4) }
        ])
        pin(bar: bar)
        timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            guard let self else { return }
            self.zoomLabel.text = "Zoom \(Int((self.pageView.relativeZoom * 100).rounded())) %"
        }
    }

    deinit { timer?.invalidate() }
}

// MARK: - 2 · Zoomfenster

final class ZoomWindowTestViewController: UIViewController, PKCanvasViewDelegate {
    private let pageView = PageCanvasView()
    private let frameView = UIView()
    private let windowArea = UIView()
    private let windowBackground = UIImageView()
    private let windowCanvas = PKCanvasView()
    private let info = makeLabel("Schreibe unten im Zoomfenster.", size: 13, weight: .regular)
    private var pdfPage: CGPDFPage?
    /// Ausschnitt auf der Seite (Seitenkoordinaten). Die Höhe ergibt sich aus dem Seitenverhältnis des Fensters.
    private var target = CGRect(x: 56, y: 596, width: 230, height: 40)
    private var lineStart: CGFloat = 56
    private var ignoreWindowChanges = false
    private let windowHeight: CGFloat = 250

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
            makeButton("", symbol: "minus.magnifyingglass") { [weak self] in self?.resize(1.2) },
            makeButton("", symbol: "plus.magnifyingglass") { [weak self] in self?.resize(1 / 1.2) }
        ])
        controls.axis = .vertical
        controls.spacing = 4
        controls.distribution = .fillEqually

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
            bottom.heightAnchor.constraint(equalToConstant: windowHeight + 30),
            controls.leadingAnchor.constraint(equalTo: bottom.leadingAnchor, constant: 10),
            controls.topAnchor.constraint(equalTo: bottom.topAnchor, constant: 8),
            controls.widthAnchor.constraint(equalToConstant: 56),
            controls.heightAnchor.constraint(equalToConstant: windowHeight - 8),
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
        updateTargetHeight()
        updateFrame()
        refreshWindow()
    }

    private func updateTargetHeight() {
        let size = windowArea.bounds.size
        guard size.width > 0 else { return }
        target.size.height = target.width * size.height / size.width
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

        let s = target.width / max(width, 1)
        let w0 = last.path.first?.size.width ?? 0
        let sameTime = moved.last?.path.creationDate == last.path.creationDate
        info.text = String(format: "Letzter Strich: %.1f pt im Zoomfenster → %.2f pt auf der Seite (Faktor %.2f) · Uhrzeit erhalten: %@",
                           w0, w0 * s, s, sameTime ? "ja" : "nein")

        ignoreWindowChanges = true
        windowCanvas.drawing = PKDrawing()
        ignoreWindowChanges = false

        if last.renderBounds.maxX > width * 0.75 { next() } else { refreshWindow() }
    }

    private func next() {
        let pageWidth = pageView.pageSize.width
        if target.maxX >= pageWidth - 20 { newLine(); return }
        target.origin.x = min(pageWidth - target.width, target.minX + target.width * 0.6)
        moved()
    }

    private func previous() {
        target.origin.x = max(0, target.minX - target.width * 0.6)
        moved()
    }

    private func newLine() {
        target.origin.x = lineStart
        let maxY = pageView.pageSize.height - target.height
        if target.minY + target.height * 0.9 > maxY {
            info.text = "Seitenende erreicht."
            return
        }
        target.origin.y += target.height * 0.9
        moved()
    }

    private func resize(_ factor: CGFloat) {
        target.size.width = min(pageView.pageSize.width - target.minX, max(60, target.width * factor))
        updateTargetHeight()
        moved()
    }

    private func moved() {
        updateFrame()
        refreshWindow()
        let visible = pageView.canvas.bounds
        let frame = frameView.frame
        if !visible.insetBy(dx: 0, dy: 40).contains(frame) {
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
            lineStart = target.minX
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
    private var document: CGPDFDocument?
    private var drawings: [Int: PKDrawing] = [:]
    private let cache = NSCache<NSNumber, UIImage>()
    private let renderQueue = DispatchQueue(label: "de.daybyday.seiten", qos: .userInitiated)
    private let memoryLabel = makeLabel("Speicher: –")
    private let status = makeLabel("Test-PDF mit 300 Seiten wird erzeugt …", size: 17)
    private var peak: Double = 0
    private var timer: Timer?
    private var link: CADisplayLink?
    private lazy var autoButton = makeButton("Automatisch blättern", symbol: "play.fill", prominent: true) { [weak self] in self?.toggleAuto() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = DBDPalette.desk
        cache.countLimit = 10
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
        NSLayoutConstraint.activate([
            table.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            table.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            table.topAnchor.constraint(equalTo: view.topAnchor),
            table.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            status.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            status.centerYAnchor.constraint(equalTo: view.centerYAnchor)
        ])
        let bar = makeBar([memoryLabel, autoButton])
        view.addSubview(bar)
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 12),
            bar.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -16)
        ])
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.updateMemory() }

        let count = pageCount
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let started = Date()
            let doc = try? TestDocuments.document(pages: count)
            let seconds = Date().timeIntervalSince(started)
            DispatchQueue.main.async {
                guard let self else { return }
                self.document = doc
                self.status.isHidden = doc != nil
                if doc == nil { self.status.text = "Das Test-PDF ließ sich nicht erzeugen." }
                self.table.reloadData()
                self.onPeak?(String(format: "Erzeugen des 300-Seiten-PDFs: %.1f s", seconds))
            }
        }
    }

    deinit {
        timer?.invalidate()
        link?.invalidate()
    }

    private func updateMemory() {
        let now = MemoryMeter.footprintMB()
        if now > peak {
            peak = now
            onPeak?(String(format: "höchster Speicher %.0f MB", peak))
        }
        memoryLabel.text = String(format: "Speicher: %.0f MB · höchster Wert: %.0f MB", now, peak)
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
        let maxY = max(0, table.contentSize.height - table.bounds.height)
        var y = table.contentOffset.y + 2400 * CGFloat(link.targetTimestamp - link.timestamp)
        if y >= maxY { y = 0 }
        table.contentOffset.y = y
    }

    private var pageHeight: CGFloat {
        let width = max(100, table.bounds.width - 48)
        return width * 842 / 595 + 28
    }

    func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
        document == nil ? 0 : pageCount
    }

    func tableView(_ tableView: UITableView, heightForRowAt indexPath: IndexPath) -> CGFloat { pageHeight }

    func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "seite", for: indexPath) as! ScriptPageCell
        let index = indexPath.row
        cell.index = index
        cell.setDrawing(drawings[index] ?? PKDrawing())
        cell.onChange = { [weak self] drawing in self?.drawings[index] = drawing }
        if let image = cache.object(forKey: NSNumber(value: index)) {
            cell.pageImage.image = image
        } else {
            cell.pageImage.image = nil
            render(index, width: tableView.bounds.width - 48)
        }
        return cell
    }

    private func render(_ index: Int, width: CGFloat) {
        guard let doc = document else { return }
        let scale = traitCollection.displayScale
        renderQueue.async { [weak self] in
            guard let page = doc.page(at: index + 1) else { return }
            let image = TestDocuments.image(of: page, width: width, scale: scale)
            DispatchQueue.main.async {
                guard let self else { return }
                self.cache.setObject(image, forKey: NSNumber(value: index))
                for case let cell as ScriptPageCell in self.table.visibleCells where cell.index == index {
                    cell.pageImage.image = image
                }
            }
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
