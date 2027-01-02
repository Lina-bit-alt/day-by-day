import UIKit
import PDFKit
import PencilKit
import DesignSystem
import NotesCore

/// Die Schreibansicht: PDF-Seiten (Apples PDF-Anzeige) mit je einer Schreibfläche, eigene Werkzeugleiste,
/// Zoomfenster, Rückgängig per Fingertipp und automatisches Speichern.
final class EditorViewController: UIViewController, PDFPageOverlayViewProvider, PKCanvasViewDelegate, UIPencilInteractionDelegate {
    private(set) var session: NoteSession?
    private let loadError: String?
    let tools = ToolState()
    var pencilOnly: Bool { UserDefaults.standard.object(forKey: "nurPencil") as? Bool ?? true }
    var onClose: (() -> Void)?

    private let pdfView = PDFView()
    private var overlays: [String: PageOverlay] = [:]
    private var markerErasers: [ObjectIdentifier: MarkerOnlyEraser] = [:]
    private let zoomWindow = ZoomWindowView()
    private var zoomWindowHeight: NSLayoutConstraint!
    private var zoomWindowOn = false

    private let toolbar = UIStackView()
    private var toolButtons: [ToolKind: UIButton] = [:]
    private let colorButton = UIButton(type: .system)
    private let widthButton = UIButton(type: .system)
    private let zoomButton = UIButton(type: .system)
    private let pageLabel = UILabel()
    private var didShowProblems = false

    init(store: LibraryStore, documentID: String) {
        do {
            session = try NoteSession(store: store, documentID: documentID)
            loadError = nil
        } catch {
            session = nil
            loadError = "Das Dokument ließ sich nicht öffnen. Es wurde nichts gelöscht. (\(error.localizedDescription))"
        }
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    // MARK: Aufbau

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = DBDPalette.desk

        pdfView.translatesAutoresizingMaskIntoConstraints = false
        pdfView.backgroundColor = DBDPalette.desk
        pdfView.displayMode = .singlePageContinuous
        pdfView.displayDirection = .vertical
        pdfView.pageShadowsEnabled = true
        pdfView.autoScales = true
        pdfView.pageOverlayViewProvider = self
        pdfView.isInMarkupMode = true
        pdfView.document = session?.pdf
        view.addSubview(pdfView)

        zoomWindow.translatesAutoresizingMaskIntoConstraints = false
        zoomWindow.editor = self
        zoomWindow.isHidden = true
        view.addSubview(zoomWindow)
        zoomWindowHeight = zoomWindow.heightAnchor.constraint(equalToConstant: 0)

        NSLayoutConstraint.activate([
            pdfView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            pdfView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            pdfView.topAnchor.constraint(equalTo: view.topAnchor),
            pdfView.bottomAnchor.constraint(equalTo: zoomWindow.topAnchor),
            zoomWindow.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            zoomWindow.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            zoomWindow.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            zoomWindowHeight
        ])

        buildToolbar()
        updateToolbar()

        // Rückgängig: zwei Finger tippen · Wiederholen: drei Finger tippen
        let undoTap = UITapGestureRecognizer(target: self, action: #selector(undo))
        undoTap.numberOfTouchesRequired = 2
        undoTap.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.direct.rawValue)]
        undoTap.cancelsTouchesInView = false
        view.addGestureRecognizer(undoTap)
        let redoTap = UITapGestureRecognizer(target: self, action: #selector(redo))
        redoTap.numberOfTouchesRequired = 3
        redoTap.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.direct.rawValue)]
        redoTap.cancelsTouchesInView = false
        view.addGestureRecognizer(redoTap)

        // Pencil: zweimal antippen = Radierer an/aus
        let pencil = UIPencilInteraction()
        pencil.delegate = self
        view.addInteraction(pencil)

        NotificationCenter.default.addObserver(self, selector: #selector(pageChanged), name: .PDFViewPageChanged, object: pdfView)
        NotificationCenter.default.addObserver(self, selector: #selector(saveNow), name: UIApplication.willResignActiveNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(saveNow), name: UIApplication.didEnterBackgroundNotification, object: nil)

        session?.onProblem = { [weak self] message in self?.showMessage(message) }
        pageChanged()
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        guard pdfView.document != nil, pdfView.bounds.width > 0 else { return }
        let fit = pdfView.scaleFactorForSizeToFit
        guard fit > 0 else { return }
        pdfView.minScaleFactor = fit
        pdfView.maxScaleFactor = fit * 5
        if pdfView.scaleFactor < fit { pdfView.scaleFactor = fit }
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        guard !didShowProblems else { return }
        didShowProblems = true
        if let loadError {
            showMessage(loadError)
        } else if let first = session?.problems.first {
            showMessage(first)
        }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        saveNow()
    }

    @objc private func saveNow() {
        session?.flush()
        session?.saveDocument()
    }

    private func close() {
        saveNow()
        onClose?()
    }

    // MARK: Werkzeugleiste

    private func buildToolbar() {
        let bar = UIVisualEffectView(effect: UIBlurEffect(style: .systemThickMaterial))
        bar.layer.cornerRadius = 26
        bar.layer.cornerCurve = .continuous
        bar.clipsToBounds = true
        bar.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(bar)

        toolbar.axis = .horizontal
        toolbar.spacing = 2
        toolbar.alignment = .center
        toolbar.translatesAutoresizingMaskIntoConstraints = false
        bar.contentView.addSubview(toolbar)
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 8),
            bar.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            bar.leadingAnchor.constraint(greaterThanOrEqualTo: view.leadingAnchor, constant: 8),
            toolbar.leadingAnchor.constraint(equalTo: bar.contentView.leadingAnchor, constant: 8),
            toolbar.trailingAnchor.constraint(equalTo: bar.contentView.trailingAnchor, constant: -8),
            toolbar.topAnchor.constraint(equalTo: bar.contentView.topAnchor, constant: 4),
            toolbar.bottomAnchor.constraint(equalTo: bar.contentView.bottomAnchor, constant: -4)
        ])

        toolbar.addArrangedSubview(iconButton("chevron.backward", "Zur Bibliothek") { [weak self] in self?.close() })
        toolbar.addArrangedSubview(separator())
        for kind in ToolKind.allCases {
            let b = iconButton(kind.symbol, kind.title) { [weak self] in self?.select(kind) }
            toolButtons[kind] = b
            toolbar.addArrangedSubview(b)
        }
        toolbar.addArrangedSubview(separator())
        for b in [colorButton, widthButton] {
            b.showsMenuAsPrimaryAction = true
            b.widthAnchor.constraint(equalToConstant: 42).isActive = true
            b.heightAnchor.constraint(equalToConstant: 42).isActive = true
            toolbar.addArrangedSubview(b)
        }
        colorButton.accessibilityLabel = "Farbe"
        widthButton.accessibilityLabel = "Stärke"
        toolbar.addArrangedSubview(separator())
        toolbar.addArrangedSubview(iconButton("arrow.uturn.backward", "Rückgängig") { [weak self] in self?.undo() })
        toolbar.addArrangedSubview(iconButton("arrow.uturn.forward", "Wiederholen") { [weak self] in self?.redo() })
        toolbar.addArrangedSubview(separator())

        zoomButton.setImage(UIImage(systemName: "rectangle.bottomhalf.inset.filled"), for: .normal)
        zoomButton.accessibilityLabel = "Zoomfenster"
        zoomButton.addAction(UIAction { [weak self] _ in self?.toggleZoomWindow() }, for: .primaryActionTriggered)
        zoomButton.widthAnchor.constraint(equalToConstant: 42).isActive = true
        zoomButton.heightAnchor.constraint(equalToConstant: 42).isActive = true
        toolbar.addArrangedSubview(zoomButton)

        let addPage = UIButton(type: .system)
        addPage.setImage(UIImage(systemName: "plus.rectangle.on.rectangle"), for: .normal)
        addPage.accessibilityLabel = "Seite einfügen"
        addPage.showsMenuAsPrimaryAction = true
        addPage.menu = UIMenu(title: "Neue Seite hinter dieser", children: [
            UIAction(title: "Liniert", image: UIImage(systemName: "line.3.horizontal")) { [weak self] _ in self?.insertPage(.lined) },
            UIAction(title: "Kariert", image: UIImage(systemName: "grid")) { [weak self] _ in self?.insertPage(.grid) },
            UIAction(title: "Gepunktet", image: UIImage(systemName: "circle.grid.3x3")) { [weak self] _ in self?.insertPage(.dotted) },
            UIAction(title: "Leer", image: UIImage(systemName: "rectangle")) { [weak self] _ in self?.insertPage(.blank) }
        ])
        addPage.widthAnchor.constraint(equalToConstant: 42).isActive = true
        addPage.heightAnchor.constraint(equalToConstant: 42).isActive = true
        toolbar.addArrangedSubview(addPage)

        pageLabel.font = .monospacedDigitSystemFont(ofSize: 12, weight: .semibold)
        pageLabel.textColor = DBDPalette.muted
        pageLabel.setContentHuggingPriority(.required, for: .horizontal)
        toolbar.addArrangedSubview(pageLabel)
    }

    private func iconButton(_ symbol: String, _ label: String, _ action: @escaping () -> Void) -> UIButton {
        var c = UIButton.Configuration.plain()
        c.image = UIImage(systemName: symbol)
        c.baseForegroundColor = DBDPalette.text
        c.cornerStyle = .capsule
        let b = UIButton(configuration: c, primaryAction: UIAction { _ in action() })
        b.accessibilityLabel = label
        b.widthAnchor.constraint(equalToConstant: 42).isActive = true
        b.heightAnchor.constraint(equalToConstant: 42).isActive = true
        return b
    }

    private func separator() -> UIView {
        let v = UIView()
        v.backgroundColor = DBDPalette.line
        v.widthAnchor.constraint(equalToConstant: 1).isActive = true
        v.heightAnchor.constraint(equalToConstant: 24).isActive = true
        return v
    }

    private func updateToolbar() {
        for (kind, button) in toolButtons {
            var c = button.configuration ?? .plain()
            let on = kind == tools.kind
            c.background.backgroundColor = on ? DBDPalette.focus.withAlphaComponent(0.18) : .clear
            c.baseForegroundColor = on ? DBDPalette.focus : DBDPalette.text
            button.configuration = c
        }
        let kind = tools.kind
        // Farbe
        colorButton.isHidden = !tools.isInking
        if tools.isInking {
            let rgb = tools.color(for: kind)
            colorButton.setImage(UIImage(systemName: "circle.fill")?.withTintColor(UIColor(rgb: rgb), renderingMode: .alwaysOriginal), for: .normal)
            let palette = kind == .marker ? InkColor.markers : InkColor.pens
            colorButton.menu = UIMenu(title: "Farbe", children: palette.map { ink in
                UIAction(title: ink.name,
                         image: UIImage(systemName: "circle.fill")?.withTintColor(ink.color, renderingMode: .alwaysOriginal),
                         state: ink.rgb == rgb ? .on : .off) { [weak self] _ in
                    self?.tools.setColor(ink.rgb, for: kind)
                    self?.toolChanged()
                }
            })
        }
        // Stärke bzw. Radierer-Art
        widthButton.isHidden = kind == .lasso
        if kind == .eraser {
            widthButton.setImage(UIImage(systemName: "slider.horizontal.3"), for: .normal)
            widthButton.menu = UIMenu(title: "Radierer", children: EraserMode.allCases.map { mode in
                UIAction(title: mode.title, state: mode == tools.eraserMode ? .on : .off) { [weak self] _ in
                    self?.tools.eraserMode = mode
                    self?.toolChanged()
                }
            })
        } else if tools.isInking {
            let names = ["Fein", "Mittel", "Kräftig"]
            let current = tools.widthIndex(for: kind)
            widthButton.setImage(UIImage(systemName: ["line.3.horizontal.decrease", "line.3.horizontal", "equal"][current]), for: .normal)
            widthButton.menu = UIMenu(title: "Stärke", children: names.enumerated().map { i, name in
                UIAction(title: name, state: i == current ? .on : .off) { [weak self] _ in
                    self?.tools.setWidthIndex(i, for: kind)
                    self?.toolChanged()
                }
            })
        }
        var zc = UIButton.Configuration.plain()
        zc.image = UIImage(systemName: "rectangle.bottomhalf.inset.filled")
        zc.baseForegroundColor = zoomWindowOn ? DBDPalette.focus : DBDPalette.text
        zc.background.backgroundColor = zoomWindowOn ? DBDPalette.focus.withAlphaComponent(0.18) : .clear
        zc.cornerStyle = .capsule
        zoomButton.configuration = zc
    }

    private func select(_ kind: ToolKind) {
        tools.select(kind)
        toolChanged()
    }

    private func toolChanged() {
        for overlay in overlays.values { configure(overlay.canvas) }
        zoomWindow.applyTool()
        updateToolbar()
    }

    private func configure(_ canvas: PKCanvasView) {
        canvas.tool = tools.pkTool()
        canvas.drawingPolicy = pencilOnly ? .pencilOnly : .anyInput
        attachMarkerEraser(to: canvas, active: tools.isMarkerOnlyEraser)
    }

    /// Der Radierer „Nur Marker“ entfernt nur Markierungen, die Schrift darunter bleibt.
    func attachMarkerEraser(to canvas: PKCanvasView, active: Bool) {
        let key = ObjectIdentifier(canvas)
        let eraser = markerErasers[key] ?? MarkerOnlyEraser(canvas: canvas)
        markerErasers[key] = eraser
        eraser.allowFinger(!pencilOnly)
        eraser.isActive = active
    }

    func pencilInteraction(_ interaction: UIPencilInteraction, didReceiveTap tap: UIPencilInteraction.Tap) {
        select(tools.kind == .eraser ? tools.lastInkKind : .eraser)
    }

    // MARK: Seiten und Schreibflächen

    func pdfView(_ view: PDFView, overlayViewFor page: PDFPage) -> UIView? {
        guard let session, let id = session.pageID(for: page) else { return nil }
        let overlay = overlays[id] ?? PageOverlay(pageID: id, pageSize: page.displaySize)
        overlay.canvas.delegate = self
        configure(overlay.canvas)
        overlay.setDrawingSilently(session.drawing(for: id))
        overlay.zoomTarget = (zoomWindowOn && zoomWindow.pageID == id) ? zoomWindow.target : nil
        overlays[id] = overlay
        return overlay
    }

    func pdfView(_ pdfView: PDFView, willEndDisplayingOverlayView overlayView: UIView, for page: PDFPage) {
        guard let overlay = overlayView as? PageOverlay else { return }
        overlays[overlay.pageID] = nil
        markerErasers[ObjectIdentifier(overlay.canvas)] = nil
    }

    func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
        guard let overlay = canvasView.superview as? PageOverlay, !overlay.isIgnoringChanges else { return }
        session?.update(canvasView.drawing, pageID: overlay.pageID)
        if zoomWindowOn && zoomWindow.pageID == overlay.pageID { zoomWindow.refreshInk() }
    }

    @objc private func pageChanged() {
        guard let doc = pdfView.document, let page = pdfView.currentPage else {
            pageLabel.text = ""
            return
        }
        pageLabel.text = "\(doc.index(for: page) + 1)/\(doc.pageCount)"
    }

    private func insertPage(_ kind: TemplateKind) {
        guard let session else { return }
        let page = session.insertTemplatePage(kind, after: pdfView.currentPage)
        pdfView.layoutDocumentView()
        pdfView.go(to: page)
        pageChanged()
    }

    // MARK: Rückgängig

    /// Dieselbe Rückgängig-Liste, die auch PencilKit auf den Seiten benutzt.
    private var editingUndoManager: UndoManager? {
        overlays.values.first?.canvas.undoManager ?? view.undoManager
    }

    @objc private func undo() {
        editingUndoManager?.undo()
    }

    @objc private func redo() {
        editingUndoManager?.redo()
    }

    /// Änderungen aus dem Zoomfenster als ein Schritt auf der Seite rückgängig machen.
    private func registerPageUndo(pageID: String, restoring old: PKDrawing) {
        editingUndoManager?.registerUndo(withTarget: self) { editor in
            guard let current = editor.session?.drawing(for: pageID) else { return }
            editor.registerPageUndo(pageID: pageID, restoring: current)
            editor.applyPageDrawing(old, pageID: pageID)
        }
    }

    private func applyPageDrawing(_ drawing: PKDrawing, pageID: String) {
        session?.update(drawing, pageID: pageID)
        overlays[pageID]?.setDrawingSilently(drawing)
        if zoomWindowOn && zoomWindow.pageID == pageID { zoomWindow.refreshInk() }
    }

    // MARK: Zoomfenster

    private func toggleZoomWindow() {
        zoomWindowOn.toggle()
        if zoomWindowOn, let page = pdfView.currentPage, let id = session?.pageID(for: page) {
            zoomWindow.isHidden = false
            zoomWindowHeight.constant = ZoomWindowView.windowHeight + 28 + view.safeAreaInsets.bottom
            view.layoutIfNeeded()
            // Am oberen Rand des sichtbaren Teils der Seite beginnen.
            let visible = pdfView.convert(pdfView.bounds, to: page)
            let topFromTop = page.displaySize.height - visible.maxY
            zoomWindow.start(on: page, pageID: id, nearY: max(50, topFromTop + 40))
        } else {
            zoomWindowOn = false
            zoomWindow.isHidden = true
            zoomWindowHeight.constant = 0
            for overlay in overlays.values { overlay.zoomTarget = nil }
        }
        updateToolbar()
    }

    /// Das Zoomfenster hat sich bewegt: Rahmen auf der Seite nachführen und die Stelle sichtbar halten.
    func zoomWindowMoved(_ window: ZoomWindowView) {
        for overlay in overlays.values {
            overlay.zoomTarget = overlay.pageID == window.pageID ? window.target : nil
        }
        guard let page = window.page else { return }
        let t = window.target
        let h = page.displaySize.height
        let pdfRect = CGRect(x: t.minX, y: h - t.maxY, width: t.width, height: t.height)
        let visible = pdfView.convert(pdfView.bounds, to: page)
        if pdfView.currentPage !== page || !visible.insetBy(dx: 0, dy: 30).contains(pdfRect) {
            pdfView.go(to: pdfRect.insetBy(dx: -20, dy: -120), on: page)
        }
    }

    /// Im Zoomfenster wurde geschrieben oder radiert.
    func zoomWindowChangedDrawing(_ drawing: PKDrawing, pageID: String) {
        guard let session else { return }
        let old = session.drawing(for: pageID)
        registerPageUndo(pageID: pageID, restoring: old)
        session.update(drawing, pageID: pageID)
        overlays[pageID]?.setDrawingSilently(drawing)
    }

    // MARK: Meldungen

    private func showMessage(_ text: String) {
        let alert = UIAlertController(title: nil, message: text, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "OK", style: .default))
        if presentedViewController == nil { present(alert, animated: true) }
    }
}
