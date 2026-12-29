import AppKit
import WebKit
import Foundation
import EventKit
import Quartz

// Native macOS shell; the V14 UI and Python/Anki engine stay unchanged.
final class DesktopApp: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var web: WKWebView!
    private var demoWindow: NSWindow?
    private var demoWeb: WKWebView?
    private var demoURL: URL?
    // Eigenes Fenster nur mit dem Karten-Editor (Split View neben Folien/PDF).
    private var editorWindow: NSWindow?
    private var editorWeb: WKWebView?
    private var engine: Process?
    private var engineURL: URL?
    private var outputPipe: Pipe?
    private var partial = ""
    private var log = ""
    private var quitting = false
    private var checkingQuit = false
    private var restoreBusy = false
    private var restoreAfterStop: (() -> Void)?
    private var restoreSuccess: String?
    private var activated = false
    private var downloads = [ObjectIdentifier: WKDownload]()
    private var statusLabel: NSTextField?
    private var retryButton: NSButton?
    // Bundled runtime (download edition) first; the older locally built venv stays as fallback.
    private lazy var runtime: URL = {
        #if arch(arm64)
        let arch = "arm64"
        #else
        let arch = "x86_64"
        #endif
        if let res = Bundle.main.resourceURL {
            let bundled = res.appendingPathComponent("runtime/\(arch)/python/bin/python3")
            if FileManager.default.isExecutableFile(atPath: bundled.path) { return bundled }
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Day by Day Neustart/AnkiEngine-runtime/venv/bin/python")
    }()

    // A downloaded copy keeps the macOS download mark on its inner files. After the
    // user has approved the app once, clear it so the bundled Python can start.
    private func prepareBundledRuntime() -> Bool {
        let bundlePath = Bundle.main.bundlePath
        if bundlePath.contains("/AppTranslocation/") || bundlePath.hasPrefix("/Volumes/") { return false }
        guard let res = Bundle.main.resourceURL else { return true }
        let dir = res.appendingPathComponent("runtime")
        guard FileManager.default.fileExists(atPath: dir.path) else { return true }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/xattr")
        p.arguments = ["-dr", "com.apple.quarantine", bundlePath]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
        p.waitUntilExit()
        return true
    }
    private let dataDirectory = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Day by Day Neustart/AnkiEngine", isDirectory: true)

    // One WebView, one collection, one learning session; its host window changes.
    // The main NSWindow keeps its frame and fullscreen state throughout.
    private var reviewWindow: NSWindow?
    private var mainFrameBeforeReview: NSRect?
    private var reviewRequested = false
    private var reviewFullscreenDesired = false
    private var reviewFullscreenTransition: Bool? = nil
    // Closed study windows stay alive until AppKit has finished delivering the
    // click or notification that closed them; releasing them earlier crashes.
    private var retiredReviewWindows: [NSWindow] = []

    private func reviewPlaceholder() -> NSView {
        let root = NSView()
        let title = NSTextField(labelWithString: "Dein Lernfenster ist geöffnet")
        title.font = NSFont(name: "Baskerville", size: 29) ?? NSFont.systemFont(ofSize: 26, weight: .medium)
        title.alignment = .center
        let label = NSTextField(wrappingLabelWithString: "Deine Lernrunde läuft in einem eigenen Fenster. Nach dem Pausieren oder Abschließen kehrst du hier zur Stapelübersicht zurück.")
        label.alignment = .center
        label.textColor = .secondaryLabelColor
        label.preferredMaxLayoutWidth = 390
        let button = NSButton(title: "Zum Lernfenster", target: self, action: #selector(showReviewWindow))
        button.bezelStyle = .rounded
        let stack = NSStackView(views: [title, label, button])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        root.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: root.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: root.centerYAnchor),
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: root.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: root.trailingAnchor, constant: -24),
            label.widthAnchor.constraint(lessThanOrEqualToConstant: 390)
        ])
        return root
    }

    @objc private func showReviewWindow() {
        reviewWindow?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func openReviewWindow() {
        guard reviewWindow == nil, !quitting, window.contentView === web else { return }
        let bounds = (window.screen ?? NSScreen.main)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1240, height: 820)
        let width = min(max(window.frame.width, 840), max(500, bounds.width - 36))
        let height = min(max(window.frame.height - 30, 620), max(400, bounds.height - 64))
        let rect = NSRect(x: bounds.midX - width / 2, y: bounds.midY - height / 2, width: width, height: height)
        let study = NSWindow(contentRect: rect, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                             backing: .buffered, defer: false)
        study.title = "Day by Day · Lernfenster"
        study.collectionBehavior.insert(.fullScreenPrimary)
        study.minSize = NSSize(width: 520, height: 400)
        study.isReleasedWhenClosed = false
        study.delegate = self
        mainFrameBeforeReview = window.styleMask.contains(.fullScreen) ? nil : window.frame
        reviewWindow = study
        window.contentView = reviewPlaceholder()
        study.contentView = web
        study.makeKeyAndOrderFront(nil)
        study.makeFirstResponder(web)
    }

    private func releaseReviewWindow(restore: Bool) {
        guard let study = reviewWindow else { return }
        reviewWindow = nil
        reviewFullscreenTransition = nil
        study.delegate = nil
        if study.contentView === web { study.contentView = NSView() }
        study.orderOut(nil)
        retiredReviewWindows.append(study)
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { [weak self] in
            study.close()
            self?.retiredReviewWindows.removeAll { $0 === study }
        }
        if restore {
            window.contentView = web
            if let original = mainFrameBeforeReview, !window.styleMask.contains(.fullScreen), window.frame != original { window.setFrame(original, display: true) }
            mainFrameBeforeReview = nil
            window.makeKeyAndOrderFront(nil)
            window.makeFirstResponder(web)
        }
    }

    private func reconcileReviewFullscreen() {
        guard window != nil, reviewFullscreenTransition == nil, !quitting else { return }
        if reviewRequested && reviewWindow == nil { openReviewWindow() }
        guard let study = reviewWindow else { return }
        let fullscreen = study.styleMask.contains(.fullScreen)
        if !reviewRequested {
            if fullscreen {
                reviewFullscreenTransition = false
                study.toggleFullScreen(nil)
            } else {
                releaseReviewWindow(restore: true)
            }
        } else if reviewFullscreenDesired != fullscreen {
            reviewFullscreenTransition = reviewFullscreenDesired
            study.toggleFullScreen(nil)
        }
    }

    private func reviewFullscreenChanged(_ full: Bool) {
        guard let web = web, let url = web.url, isLocal(url) else { return }
        let callback = full ? "dayByDayReviewFullscreenEntered" : "dayByDayReviewFullscreenExited"
        web.evaluateJavaScript("if(window.\(callback)) window.\(callback)();", completionHandler: nil)
    }

    func windowDidEnterFullScreen(_ notification: Notification) {
        guard let study = reviewWindow, (notification.object as? NSWindow) === study else { return }
        let initiated = reviewFullscreenTransition == true
        reviewFullscreenTransition = nil
        if !initiated && reviewRequested {
            reviewFullscreenDesired = true
            reviewFullscreenChanged(true)
        }
        DispatchQueue.main.async { [weak self] in self?.reconcileReviewFullscreen() }
    }

    func windowDidExitFullScreen(_ notification: Notification) {
        guard let study = reviewWindow, (notification.object as? NSWindow) === study else { return }
        let initiated = reviewFullscreenTransition == false
        reviewFullscreenTransition = nil
        if !initiated && reviewRequested {
            reviewFullscreenDesired = false
            reviewFullscreenChanged(false)
        }
        DispatchQueue.main.async { [weak self] in self?.reconcileReviewFullscreen() }
    }

    func windowDidFailToEnterFullScreen(_ sender: NSWindow) {
        guard sender === reviewWindow else { return }
        reviewFullscreenTransition = nil
        reviewFullscreenDesired = false
        if reviewRequested { reviewFullscreenChanged(false) }
        DispatchQueue.main.async { [weak self] in self?.reconcileReviewFullscreen() }
    }

    func windowDidFailToExitFullScreen(_ sender: NSWindow) {
        guard sender === reviewWindow else { return }
        reviewFullscreenTransition = nil
        if !reviewRequested {
            DispatchQueue.main.async { [weak self] in self?.releaseReviewWindow(restore: true) }
        } else {
            reviewFullscreenDesired = sender.styleMask.contains(.fullScreen)
            reviewFullscreenChanged(reviewFullscreenDesired)
        }
    }

    // Apple Calendar is read-only. The Python process never receives these data.
    private let calendarStore = EKEventStore()
    private var calendarOccurrenceKeys: [String: EKEvent] = [:]
    private var calendarRange: (start: Date, end: Date, startKey: String, endKey: String)?
    private var calendarRequesting = false
    private var calendarObserver: NSObjectProtocol?
    private let calendarEnabledKey = "dayByDay.calendar.enabled"
    private let calendarSelectedKey = "dayByDay.calendar.selected"
    private var calendarEnabled: Bool { UserDefaults.standard.bool(forKey: calendarEnabledKey) }
    private func calendarAccess() -> Bool {
        if #available(macOS 14.0, *) { return EKEventStore.authorizationStatus(for: .event) == .fullAccess }
        return EKEventStore.authorizationStatus(for: .event) == .authorized
    }
    private func calendarDate(_ value: String) -> Date? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = Calendar(identifier: .gregorian)
        f.timeZone = .current
        f.dateFormat = "yyyy-MM-dd"
        guard let d = f.date(from: value), f.string(from: d) == value else { return nil }
        return d
    }
    private func calendarReply(_ payload: [String: Any]) {
        guard let web = web, let url = web.url, isLocal(url), let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else { return }
        let safe = json.replacingOccurrences(of: "\u{2028}", with: "\\u2028").replacingOccurrences(of: "\u{2029}", with: "\\u2029")
        web.evaluateJavaScript("if(window.dayByDayCalendarReceive) window.dayByDayCalendarReceive(\(safe));", completionHandler: nil)
    }
    private func refreshNativeCalendar(forceSources: Bool = false) {
        guard let range = calendarRange else { return }
        if calendarRequesting { calendarReply(["status":"loading"]); return }
        guard calendarEnabled else { calendarReply(["status":"off"]); return }
        guard calendarAccess() else {
            calendarReply(["status":"denied","message":"Erlaube den Kalenderzugriff unter Systemeinstellungen → Datenschutz & Sicherheit → Kalender (voller Zugriff), und verbinde ihn erneut."]); return
        }
        if forceSources { calendarStore.refreshSourcesIfNecessary() }
        let calendars = calendarStore.calendars(for: .event).sorted { $0.title.localizedCaseInsensitiveCompare($1.title) == .orderedAscending }
        let saved = UserDefaults.standard.stringArray(forKey: calendarSelectedKey)
        let chosen = calendars.filter { saved?.contains($0.calendarIdentifier) ?? true }
        let lists = calendars.map { ["id": $0.calendarIdentifier, "title": $0.title] }
        let selected = chosen.map { $0.calendarIdentifier }
        let events: [EKEvent]
        if chosen.isEmpty { events = [] }
        else {
            let predicate = calendarStore.predicateForEvents(withStart: range.start, end: range.end, calendars: chosen)
            events = calendarStore.events(matching: predicate).sorted { $0.startDate < $1.startDate }
        }
        calendarOccurrenceKeys.removeAll()
        let rows: [[String: Any]] = events.prefix(1000).compactMap { event in
            guard let start = event.startDate, let end = event.endDate else { return nil }
            let key = [event.calendar.calendarIdentifier, event.calendarItemIdentifier, String(Int64(start.timeIntervalSince1970 * 1000))].joined(separator: "|")
            calendarOccurrenceKeys[key] = event
            return ["id":key, "calendarId":event.calendar.calendarIdentifier, "editable":event.calendar.allowsContentModifications, "title": event.title ?? "Ohne Titel", "calendar": event.calendar.title,
                    "start": start.timeIntervalSince1970 * 1000, "end": end.timeIntervalSince1970 * 1000,
                    "allDay": event.isAllDay]
        }
        calendarReply(["status":"connected", "calendars":lists, "selected":selected, "events":rows,
                       "start":range.startKey, "end":range.endKey,
                       "message":calendars.isEmpty ? "Keine Kalender gefunden. Prüfe, ob in Apple Kalender ein Konto eingerichtet ist." : chosen.isEmpty ? "Wähle mindestens einen Kalender aus." : events.count > 1000 ? "Es werden die ersten 1.000 Termine des Zeitraums angezeigt." : ""])
    }
    // Explicit, local-only clipboard access for the image occlusion editor.
    private func imagePasteReply(_ payload: [String: Any], to target: WKWebView? = nil) {
        guard let web = target ?? web, let url = web.url, isLocal(url),
              let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else { return }
        web.evaluateJavaScript("if(window.dayByDayImagePasteReceive) window.dayByDayImagePasteReceive(\(json));", completionHandler: nil)
    }

    private func pasteOcclusionImage(request: String, target: WKWebView? = nil) {
        let board = NSPasteboard.general
        var png = board.data(forType: .png)
        if png == nil, let image = NSImage(pasteboard: board),
           let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff) {
            png = rep.representation(using: .png, properties: [:])
        }
        guard let data = png, !data.isEmpty else {
            imagePasteReply(["request": request, "error": "In der Zwischenablage befindet sich kein Bild."], to: target)
            return
        }
        guard data.count <= 20 * 1024 * 1024 else {
            imagePasteReply(["request": request, "error": "Das Bild ist größer als 20 MB. Bitte als kleinere PNG- oder JPEG-Datei auswählen."], to: target)
            return
        }
        imagePasteReply(["request": request, "name": "Screenshot-\(Int(Date().timeIntervalSince1970 * 1000)).png", "data": data.base64EncodedString()], to: target)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        if restoreBusy { return }
        if message.name == "dayByDayDemo" {
            guard message.frameInfo.isMainFrame, let url = message.frameInfo.request.url ?? web?.url,
                  isLocal(url), let body = message.body as? [String: Any], body["action"] as? String == "open" else { return }
            showDemo()
            return
        }
        if message.name == "dayByDayBackup" {
            guard message.frameInfo.isMainFrame, let url = message.frameInfo.request.url ?? web?.url, isLocal(url),
                  let body = message.body as? [String: Any], let action = body["action"] as? String else { return }
            if action == "restore" {
                beginRestore(preferredFolder: body["path"] as? String)
                return
            }
            guard !restoreBusy else { return }
            if action == "choose" {
                let panel = NSOpenPanel()
                panel.canChooseDirectories = true; panel.canChooseFiles = false
                panel.canCreateDirectories = true; panel.allowsMultipleSelection = false
                panel.prompt = "Sicherungsordner wählen"
                if let path = body["path"] as? String { panel.directoryURL = URL(fileURLWithPath:path, isDirectory:true) }
                panel.beginSheetModal(for: web.window ?? window) { result in
                    guard result == .OK, let url = panel.url,
                          let data = try? JSONSerialization.data(withJSONObject: [url.path]),
                          let json = String(data:data,encoding:.utf8) else { return }
                    self.web.evaluateJavaScript("window.dayByDayBackupFolder && window.dayByDayBackupFolder(\(json)[0]);", completionHandler:nil)
                }
            } else if action == "reveal", let path = body["path"] as? String, FileManager.default.fileExists(atPath:path) {
                NSWorkspace.shared.selectFile(nil, inFileViewerRootedAtPath:path)
            }
            return
        }
        if message.name == "dayByDayTimer" {
            guard message.frameInfo.isMainFrame,
                  let url = message.frameInfo.request.url ?? web?.url, isLocal(url),
                  let body = message.body as? [String: Any], let command = body["command"] as? String else { return }
            if command == "state" {
                miniRunning = (body["running"] as? Bool) ?? false
                miniEndAt = (body["endAt"] as? NSNumber)?.doubleValue ?? 0
                miniOvertime = (body["overtime"] as? Bool) ?? false
                miniPhaseText = String(((body["label"] as? String) ?? "").prefix(40))
                refreshMiniTimer()
            } else if command == "activate" {
                // Spotify wurde im Hintergrund gestartet: Day by Day bleibt vorne
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
                    NSApp.activate(ignoringOtherApps: true)
                    self.window.makeKeyAndOrderFront(nil)
                }
            }
            return
        }
        if message.name == "dayByDayPreview" {
            guard message.frameInfo.isMainFrame,
                  let url = message.frameInfo.request.url ?? web?.url, isLocal(url),
                  let body = message.body as? [String: Any], body["action"] as? String == "open",
                  let path = body["path"] as? String else { return }
            showDocumentPreview(path: path, title: (body["title"] as? String) ?? "")
            return
        }
        if message.name == "dayByDayImagePaste" {
            guard message.frameInfo.isMainFrame,
                  let url = message.frameInfo.request.url, isLocal(url),
                  let body = message.body as? [String: Any],
                  let request = body["request"] as? String, request.count <= 128 else { return }
            pasteOcclusionImage(request: request, target: message.webView)
            return
        }
        if message.name == "dayByDayEditorWindow" {
            guard message.frameInfo.isMainFrame,
                  let url = message.frameInfo.request.url ?? message.webView?.url, isLocal(url),
                  let body = message.body as? [String: Any], let action = body["action"] as? String else { return }
            let fromEditor = message.webView != nil && message.webView === editorWeb
            DispatchQueue.main.async { [weak self] in
                guard let self = self, !self.restoreBusy, !self.quitting else { return }
                if action == "open" && !fromEditor {
                    let deck = String((body["deck"] as? String ?? "").filter { $0.isNumber }.prefix(20))
                    self.openEditorWindow(deck: deck)
                } else if action == "added" && fromEditor {
                    if let main = self.web, let current = main.url, self.isLocal(current) {
                        main.evaluateJavaScript("if(window.dayByDayCardsAdded) window.dayByDayCardsAdded();", completionHandler: nil)
                    }
                } else if action == "close" && fromEditor {
                    self.closeEditorWindow()
                }
            }
            return
        }
        if message.name == "dayByDayReview" {
            guard message.frameInfo.isMainFrame,
                  let url = message.frameInfo.request.url ?? web?.url, isLocal(url),
                  let body = message.body as? [String: Any],
                  let active = body["active"] as? Bool,
                  let fullscreen = body["fullscreen"] as? Bool else { return }
            DispatchQueue.main.async { [weak self] in
                guard let self = self else { return }
                self.reviewRequested = active
                self.reviewFullscreenDesired = active && fullscreen
                self.reconcileReviewFullscreen()
            }
            return
        }
        guard message.name == "dayByDayCalendar", message.frameInfo.isMainFrame,
              let url = message.frameInfo.request.url ?? web?.url, isLocal(url),
              let body = message.body as? [String: Any], let action = body["action"] as? String,
              let startKey = body["start"] as? String, let endKey = body["end"] as? String,
              let start = calendarDate(startKey), let end = calendarDate(endKey),
              end > start, end.timeIntervalSince(start) <= 43 * 86400 else { return }
        calendarRange = (start, end, startKey, endKey)
        switch action {
        case "connect":
            guard !calendarRequesting else { return }
            UserDefaults.standard.set(true, forKey: calendarEnabledKey)
            if calendarAccess() { calendarStore.reset(); refreshNativeCalendar(forceSources: true); return }
            let status = EKEventStore.authorizationStatus(for: .event)
            var canAsk = status == .notDetermined
            if #available(macOS 14.0, *) { canAsk = canAsk || status == .writeOnly }
            guard canAsk else { refreshNativeCalendar(); return }
            calendarRequesting = true
            calendarReply(["status":"loading"])
            let completion: (Bool, Error?) -> Void = { [weak self] granted, error in
                DispatchQueue.main.async {
                    guard let self = self else { return }
                    self.calendarRequesting = false
                    if let error = error { self.calendarReply(["status":"error","message":error.localizedDescription]); return }
                    if granted { self.calendarStore.reset() }
                    self.refreshNativeCalendar(forceSources: granted)
                }
            }
            if #available(macOS 14.0, *) { calendarStore.requestFullAccessToEvents(completion: completion) }
            else { calendarStore.requestAccess(to: .event, completion: completion) }
        case "disconnect":
            UserDefaults.standard.set(false, forKey: calendarEnabledKey)
            calendarReply(["status":"off"])
        case "select":
            guard calendarEnabled, calendarAccess(), let ids = body["selected"] as? [String] else { refreshNativeCalendar(); return }
            let permitted = Set(calendarStore.calendars(for: .event).map { $0.calendarIdentifier })
            UserDefaults.standard.set(ids.filter { permitted.contains($0) }, forKey: calendarSelectedKey)
            refreshNativeCalendar()
        case "edit-event", "delete-event":
            let requestId = body["requestId"] as? String ?? ""
            guard calendarEnabled, calendarAccess(), let id = body["id"] as? String,
                  let event = calendarOccurrenceKeys[id], event.calendar.allowsContentModifications else {
                calendarReply(["mutationError":"Dieser Termin ist nicht mehr verfügbar oder der Kalender ist schreibgeschützt.", "requestId": requestId]); return
            }
            do {
                if action == "delete-event" {
                    guard body["confirmed"] as? Bool == true else { return }
                    try calendarStore.remove(event, span: .thisEvent, commit: true)
                } else {
                    guard let title = body["title"] as? String, !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                          title.count <= 1000, let startMs = body["eventStart"] as? Double, let endMs = body["eventEnd"] as? Double,
                          startMs.isFinite, endMs.isFinite, endMs > startMs,
                          let allDay = body["allDay"] as? Bool else {
                        calendarReply(["mutationError":"Bitte gültigen Titel und Zeitraum eingeben.", "requestId": requestId]); return
                    }
                    event.title = title
                    event.isAllDay = allDay
                    event.startDate = Date(timeIntervalSince1970: startMs / 1000)
                    event.endDate = Date(timeIntervalSince1970: endMs / 1000)
                    try calendarStore.save(event, span: .thisEvent, commit: true)
                }
                calendarReply(["mutationOK":true, "requestId": requestId])
                refreshNativeCalendar()
            } catch {
                calendarReply(["mutationError":error.localizedDescription, "requestId": requestId])
                refreshNativeCalendar()
            }
        case "refresh": refreshNativeCalendar(forceSources: true)
        default: break
        }
    }
    func applicationDidBecomeActive(_ notification: Notification) {
        if calendarEnabled && web != nil { refreshNativeCalendar() }
        refreshMiniTimer()
    }

    func applicationDidResignActive(_ notification: Notification) {
        refreshMiniTimer()
    }

    // MARK: Kleine Timer-Anzeige über anderen Apps (V38.1)
    // Läuft der Fokus-Timer und Day by Day ist nicht im Vordergrund, schwebt eine kleine Uhr über allen Fenstern.
    // Klick darauf holt die App zurück; die Anzeige lässt sich verschieben und merkt sich ihre Position.
    private var miniPanel: NSPanel?
    private var miniTimeLabel: NSTextField?
    private var miniPhaseLabel: NSTextField?
    private var miniTicker: Timer?
    private var miniRunning = false
    private var miniEndAt: Double = 0
    private var miniOvertime = false
    private var miniPhaseText = ""

    private func refreshMiniTimer() {
        let show = miniRunning && miniEndAt > 0 && !NSApp.isActive && !restoreBusy
        guard show else {
            miniTicker?.invalidate(); miniTicker = nil
            miniPanel?.orderOut(nil)
            return
        }
        if miniPanel == nil { buildMiniTimer() }
        renderMiniTimer()
        miniPanel?.orderFrontRegardless()
        if miniTicker == nil {
            let t = Timer(timeInterval: 0.5, repeats: true) { [weak self] _ in self?.renderMiniTimer() }
            RunLoop.main.add(t, forMode: .common)
            miniTicker = t
        }
    }

    private func buildMiniTimer() {
        let size = NSSize(width: 132, height: 56)
        let panel = NSPanel(contentRect: NSRect(origin: .zero, size: size),
                            styleMask: [.nonactivatingPanel, .borderless],
                            backing: .buffered, defer: false)
        panel.level = .floating
        panel.isFloatingPanel = true
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.isMovableByWindowBackground = true
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isReleasedWhenClosed = false
        let effect = NSVisualEffectView(frame: NSRect(origin: .zero, size: size))
        effect.material = .hudWindow
        effect.blendingMode = .behindWindow
        effect.state = .active
        effect.wantsLayer = true
        effect.layer?.cornerRadius = 16
        effect.layer?.masksToBounds = true
        effect.autoresizingMask = [.width, .height]
        let phase = NSTextField(labelWithString: "")
        phase.font = NSFont.systemFont(ofSize: 10.5, weight: .medium)
        phase.textColor = .secondaryLabelColor
        phase.alignment = .center
        phase.frame = NSRect(x: 6, y: 34, width: size.width - 12, height: 14)
        let time = NSTextField(labelWithString: "00:00")
        time.font = NSFont.monospacedDigitSystemFont(ofSize: 22, weight: .semibold)
        time.textColor = .labelColor
        time.alignment = .center
        time.frame = NSRect(x: 6, y: 7, width: size.width - 12, height: 28)
        effect.addSubview(phase)
        effect.addSubview(time)
        effect.toolTip = "Zurück zu Day by Day"
        effect.addGestureRecognizer(NSClickGestureRecognizer(target: self, action: #selector(miniTimerClicked)))
        panel.contentView = effect
        if !panel.setFrameUsingName("DayByDayMiniTimer") {
            let visible = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
            panel.setFrameOrigin(NSPoint(x: visible.maxX - size.width - 18, y: visible.maxY - size.height - 18))
        }
        panel.setFrameAutosaveName("DayByDayMiniTimer")
        miniPanel = panel; miniTimeLabel = time; miniPhaseLabel = phase
    }

    private func renderMiniTimer() {
        guard let time = miniTimeLabel else { return }
        let rest = miniEndAt - Date().timeIntervalSince1970 * 1000
        let text: String
        if rest > 0 {
            let secs = Int(ceil(rest / 1000))
            text = String(format: "%02d:%02d", secs / 60, secs % 60)
        } else if miniOvertime {
            let secs = Int(ceil(-rest / 1000))
            text = String(format: "+%02d:%02d", secs / 60, secs % 60)
        } else {
            text = "00:00"
        }
        if time.stringValue != text { time.stringValue = text }
        let phase = rest <= 0 && miniOvertime ? "Stoppuhr" : miniPhaseText
        if miniPhaseLabel?.stringValue != phase { miniPhaseLabel?.stringValue = phase }
    }

    @objc private func miniTimerClicked() {
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        web?.evaluateJavaScript("window.dayByDayOpenTimer && window.dayByDayOpenTimer();", completionHandler: nil)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        makeMenu()
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        config.userContentController.add(self, name: "dayByDayCalendar")
        config.userContentController.add(self, name: "dayByDayBackup")
        config.userContentController.add(self, name: "dayByDayDemo")
        config.userContentController.add(self, name: "dayByDayReview")
        // Lernen bleibt im Hauptfenster (Fokusansicht der Oberfläche). Das frühere separate
        // Lernfenster hat Vollbild und Tastatureingaben gestört und ist deshalb abgeschaltet.
        config.userContentController.add(self, name: "dayByDayImagePaste")
        config.userContentController.add(self, name: "dayByDayEditorWindow")
        config.userContentController.add(self, name: "dayByDayPreview")
        config.userContentController.add(self, name: "dayByDayTimer")
        calendarObserver = NotificationCenter.default.addObserver(forName: .EKEventStoreChanged, object: nil, queue: .main) { [weak self] _ in
            self?.refreshNativeCalendar()
        }
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1240, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Day by Day"
        window.collectionBehavior.insert(.fullScreenPrimary)
        window.minSize = NSSize(width: 720, height: 520)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.setFrameAutosaveName("DayByDayNeustartWindow")
        window.center()
        showStatus("Dein Uni-Workspace startet …", detail: "Die lokale Anki-Engine und deine gespeicherten Planerdaten werden geladen.", retry: false)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        startEngine()
    }

    @objc private func plannerUndo() { performPlannerUndo(false) }
    @objc private func plannerRedo() { performPlannerUndo(true) }
    private func performPlannerUndo(_ redo: Bool) {
        guard !restoreBusy else { return }
        guard let activeWeb = (NSApp.keyWindow === demoWindow ? demoWeb : web),
              let url = activeWeb.url, (activeWeb === demoWeb ? url.isFileURL : isLocal(url)) else { return }
        activeWeb.evaluateJavaScript("window.dayByDayUndoAction ? window.dayByDayUndoAction(\(redo ? "true" : "false")) : false") { result, _ in
            if (result as? Bool) != true { NSApp.sendAction(Selector(redo ? "redo:" : "undo:"), to:nil, from:self) }
        }
    }

    private func makeMenu() {
        let bar = NSMenu()
        NSApp.mainMenu = bar
        func menu(_ title: String) -> NSMenu {
            let item = NSMenuItem()
            let submenu = NSMenu(title: title)
            item.submenu = submenu
            bar.addItem(item)
            return submenu
        }
        let appMenu = menu("Day by Day")
        appMenu.addItem(withTitle: "Über Day by Day", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        let demo = appMenu.addItem(withTitle: "Demo ausprobieren …", action: #selector(showDemo), keyEquivalent: "")
        demo.target = self
        let guide = appMenu.addItem(withTitle: "Kurzanleitung …", action: #selector(showGuide), keyEquivalent: "")
        guide.target = self
        let recover = appMenu.addItem(withTitle: "Daten wiederherstellen …", action: #selector(restoreFromMenu), keyEquivalent: "")
        recover.target = self
        let previous = appMenu.addItem(withTitle: "Vorherigen Datenstand zurückholen …", action: #selector(restorePreviousFromMenu), keyEquivalent: "")
        previous.target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Day by Day ausblenden", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Day by Day beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = menu("Bearbeiten")
        let undo = edit.addItem(withTitle: "Widerrufen", action: #selector(plannerUndo), keyEquivalent: "z"); undo.target = self
        let redo = edit.addItem(withTitle: "Wiederholen", action: #selector(plannerRedo), keyEquivalent: "Z"); redo.target = self
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Ausschneiden", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Kopieren", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Einsetzen", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Alles auswählen", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        let view = menu("Ansicht")
        let refresh = view.addItem(withTitle: "Neu laden", action: #selector(reloadPage), keyEquivalent: "r")
        refresh.target = self
        let folder = view.addItem(withTitle: "Lokalen Datenordner anzeigen", action: #selector(showDataFolder), keyEquivalent: "")
        folder.target = self
        let win = menu("Fenster")
        win.addItem(withTitle: "Minimieren", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        NSApp.windowsMenu = win
    }

    // Karten-Editor als eigenes, Split-View-fähiges Fenster. Es lädt dieselbe lokale Seite
    // im Editor-Modus (#karten-hinzufuegen); diese speichert keine Planerdaten.
    private func openEditorWindow(deck: String) {
        guard let main = web, let base = main.url, isLocal(base),
              var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return }
        parts.fragment = "karten-hinzufuegen" + (deck.isEmpty ? "" : "&deck=" + deck)
        guard let target = parts.url else { return }
        if let existing = editorWindow, let editor = editorWeb {
            if !deck.isEmpty {
                editor.evaluateJavaScript("if(window.dayByDayEditorDeck) window.dayByDayEditorDeck('\(deck)');", completionHandler: nil)
            }
            existing.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = main.configuration.websiteDataStore
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        config.userContentController.add(self, name: "dayByDayEditorWindow")
        config.userContentController.add(self, name: "dayByDayImagePaste")
        let editor = WKWebView(frame: .zero, configuration: config)
        editor.navigationDelegate = self
        editor.uiDelegate = self
        editor.allowsBackForwardNavigationGestures = false
        let bounds = (window.screen ?? NSScreen.main)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1240, height: 820)
        let width = min(max(bounds.width / 2, 640), bounds.width)
        let rect = NSRect(x: bounds.maxX - width, y: bounds.minY, width: width, height: bounds.height)
        let panel = NSWindow(contentRect: rect, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                             backing: .buffered, defer: false)
        panel.title = "Day by Day · Karten hinzufügen"
        panel.collectionBehavior.insert(.fullScreenPrimary)
        panel.minSize = NSSize(width: 520, height: 460)
        panel.isReleasedWhenClosed = false
        panel.delegate = self
        panel.contentView = editor
        editorWindow = panel
        editorWeb = editor
        editor.load(URLRequest(url: target))
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func closeEditorWindow() {
        guard let panel = editorWindow else { return }
        let editor = editorWeb
        editorWindow = nil
        editorWeb = nil
        editor?.stopLoading()
        editor?.configuration.userContentController.removeScriptMessageHandler(forName: "dayByDayEditorWindow")
        editor?.configuration.userContentController.removeScriptMessageHandler(forName: "dayByDayImagePaste")
        panel.delegate = nil
        panel.contentView = NSView()
        panel.orderOut(nil)
        panel.close()
        if let main = web, let current = main.url, isLocal(current) {
            main.evaluateJavaScript("if(window.dayByDayCardsAdded) window.dayByDayCardsAdded();", completionHandler: nil)
        }
    }

    // The demo has no engine credentials, no persistent website store,
    // no Calendar/backup/Anki bridge and no shared editing context.
    @objc private func showDemo() {
        guard !restoreBusy, !quitting else { return }
        if let existing = demoWindow { existing.makeKeyAndOrderFront(nil); return }
        guard let file = Bundle.main.resourceURL?.appendingPathComponent("Day-by-Day-Demo.html"),
              FileManager.default.fileExists(atPath: file.path) else {
            notice("Demo nicht verfügbar", "Öffne alternativ Day-by-Day-Demo.html aus dem Installationsordner.")
            return
        }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let browser = WKWebView(frame: .zero, configuration: config)
        browser.navigationDelegate = self
        browser.uiDelegate = self
        let bounds = (window.screen ?? NSScreen.main)?.visibleFrame ?? NSRect(x:0,y:0,width:1160,height:800)
        let rect = NSRect(x:bounds.midX-min(1160,bounds.width-40)/2,
                          y:bounds.midY-min(800,bounds.height-60)/2,
                          width:min(1160,bounds.width-40),height:min(800,bounds.height-60))
        let demo = NSWindow(contentRect:rect,styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        demo.title = "Day by Day · Demo — Beispieldaten"
        demo.minSize = NSSize(width:650,height:480)
        demo.isReleasedWhenClosed = false
        demo.delegate = self
        demo.contentView = browser
        demoWindow = demo; demoWeb = browser; demoURL = file
        browser.loadFileURL(file, allowingReadAccessTo: file)
        demo.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func showGuide() {
        guard !restoreBusy, !quitting else { return }
        if let demo = demoWeb, NSApp.keyWindow === demoWindow {
            demo.evaluateJavaScript("if(typeof tutorialOpen === 'function') tutorialOpen();",completionHandler:nil)
        } else if let url = web.url, isLocal(url) {
            web.evaluateJavaScript("if(typeof tutorialOpen === 'function') tutorialOpen();",completionHandler:nil)
        }
    }

    private func showStatus(_ title: String, detail: String, retry: Bool) {
        reviewRequested = false
        reviewFullscreenDesired = false
        releaseReviewWindow(restore: false)
        closeEditorWindow()
        let root = NSView()
        root.wantsLayer = true
        root.layer?.backgroundColor = NSColor(red: 0.969, green: 0.941, blue: 0.937, alpha: 1).cgColor
        let heading = NSTextField(labelWithString: title)
        heading.font = NSFont(name: "Baskerville", size: 33) ?? NSFont.systemFont(ofSize: 31, weight: .medium)
        heading.textColor = .labelColor
        heading.alignment = .center
        let label = NSTextField(wrappingLabelWithString: detail)
        label.font = .systemFont(ofSize: 14)
        label.alignment = .center
        label.textColor = .secondaryLabelColor
        label.maximumNumberOfLines = 12
        statusLabel = label
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.addArrangedSubview(heading)
        stack.addArrangedSubview(label)
        heading.widthAnchor.constraint(lessThanOrEqualToConstant: 650).isActive = true
        label.widthAnchor.constraint(lessThanOrEqualToConstant: 610).isActive = true
        if retry {
            let button = NSButton(title: "Erneut versuchen", target: self, action: #selector(retryStart))
            button.bezelStyle = .rounded
            stack.addArrangedSubview(button)
            retryButton = button
            let recover = NSButton(title: "Sicherung wiederherstellen …", target: self, action: #selector(restoreFromMenu))
            recover.bezelStyle = .rounded
            stack.addArrangedSubview(recover)
        }
        root.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: root.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: root.centerYAnchor),
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: root.leadingAnchor, constant: 25),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: root.trailingAnchor, constant: -25)
        ])
        window.contentView = root
    }

    @objc private func retryStart() { if !restoreBusy && engine == nil { startEngine() } }
    @objc private func showDataFolder() {
        if let demo = demoWindow, NSApp.keyWindow === demo {
            notice("Demo", "Die Demo hat keinen persönlichen Datenordner.")
            return
        }
        NSWorkspace.shared.open(dataDirectory)
    }

    private func startEngine() {
        guard !restoreBusy, engine == nil else { return }
        guard prepareBundledRuntime() else {
            showStatus("Bitte zuerst in den Programme-Ordner ziehen", detail: "Day by Day läuft gerade direkt aus dem Download. Schließe die App, ziehe „Day by Day“ in den Ordner „Programme“ und öffne sie dort.", retry: false)
            return
        }
        guard FileManager.default.isExecutableFile(atPath: runtime.path),
              let resources = Bundle.main.resourceURL else {
            showStatus("App unvollständig", detail: "Bitte Day by Day neu herunterladen und in den Ordner „Programme“ ziehen. Deine Daten wurden nicht verändert.", retry: false)
            return
        }
        let script = resources.appendingPathComponent("engine/server.py")
        guard FileManager.default.fileExists(atPath: script.path) else {
            showStatus("App unvollständig", detail: "Bitte die vollständige Mac-Version erneut installieren.", retry: false)
            return
        }
        engineURL = nil
        activated = false
        partial = ""
        log = ""
        showStatus("Dein Uni-Workspace startet …", detail: "Deine lokale Sammlung wird geöffnet.", retry: false)
        let child = Process()
        // Use the venv executable itself rather than its symlink target.
        child.executableURL = runtime
        child.currentDirectoryURL = script.deletingLastPathComponent()
        child.arguments = [script.path, "--data", dataDirectory.path, "--no-seed", "--no-browser", "--port", "0", "--parent-pid", String(ProcessInfo.processInfo.processIdentifier)]
        var env = ProcessInfo.processInfo.environment
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        child.environment = env
        let pipe = Pipe()
        child.standardOutput = pipe
        child.standardError = pipe
        outputPipe = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let bytes = handle.availableData
            if bytes.isEmpty { handle.readabilityHandler = nil; return }
            let str = String(decoding: bytes, as: UTF8.self)
            DispatchQueue.main.async { [weak child] in
                guard let self = self, let child = child, self.engine === child else { return }
                self.consume(str)
            }
        }
        child.terminationHandler = { [weak self] stopped in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                guard let self = self, self.engine === stopped else { return }
                self.engineStopped()
            }
        }
        engine = child
        do {
            try child.run()
            DispatchQueue.main.asyncAfter(deadline: .now() + 45) { [weak self, weak child] in
                guard let self = self, let child = child, self.engine === child, child.isRunning, !self.activated, !self.quitting else { return }
                self.statusLabel?.stringValue = "Der Start dauert länger. Bitte warte noch etwas. Falls der Vorgang hängen bleibt, beende Day by Day und starte es erneut."
            }
        } catch {
            pipe.fileHandleForReading.readabilityHandler = nil
            engine = nil
            showStatus("Day by Day konnte nicht starten", detail: error.localizedDescription, retry: true)
        }
    }

    private func consume(_ str: String) {
        log = String((log + str).suffix(5000))
        partial += str
        while let newline = partial.firstIndex(of: "\n") {
            let line = String(partial[..<newline]).trimmingCharacters(in: .whitespacesAndNewlines)
            partial = String(partial[partial.index(after: newline)...])
            if !activated, let url = URL(string: line),
               url.scheme == "http", url.host == "127.0.0.1",
               let port = url.port, (1...65535).contains(port),
               url.path.isEmpty, url.query == nil, url.fragment == nil, url.user == nil {
                engineURL = url
                activated = true
                if !restoreBusy {
                    window.contentView = web
                    web.load(URLRequest(url: url))
                    window.makeFirstResponder(web)
                }
                if let success = restoreSuccess {
                    restoreSuccess = nil
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
                        self?.notice("Daten wiederhergestellt", success)
                    }
                }
            }
        }
        if partial.count > 5000 { partial = String(partial.suffix(5000)) }
    }

    private func engineStopped() {
        outputPipe?.fileHandleForReading.readabilityHandler = nil
        outputPipe = nil
        engine = nil
        engineURL = nil
        if quitting { NSApp.reply(toApplicationShouldTerminate: true); return }
        activated = false
        if restoreBusy {
            let continuation = restoreAfterStop
            restoreAfterStop = nil
            continuation?()
            return
        }
        web.stopLoading()
        let message: String
        if log.contains("läuft bereits") {
            message = "Die bisherige Day-by-Day-Version läuft noch. Beende sie im zugehörigen Terminal mit Ctrl+C und klicke dann hier auf „Erneut versuchen“. Die lokale Datenbank ist geschützt."
        } else {
            message = "Die lokale Engine wurde beendet.\n\n" + String(log.suffix(850))
        }
        showStatus("Day by Day ist nicht verbunden", detail: message, retry: true)
    }

    // Recovery is native, so it remains accessible even if the web view or
    // the original database cannot be opened. No ZIP extraction by the user.
    @objc private func restoreFromMenu() {
        if let demo = demoWindow, NSApp.keyWindow === demo {
            notice("Nur im persönlichen Workspace", "Schließe die Demo oder wechsle ins Hauptfenster, bevor du persönliche Daten wiederherstellst.")
            return
        }
        beginRestore(preferredFolder: nil)
    }

    @objc private func restorePreviousFromMenu() {
        if let demo = demoWindow, NSApp.keyWindow === demo {
            notice("Nur im persönlichen Workspace", "Wechsle ins Hauptfenster, um persönliche Daten wiederherzustellen.")
            return
        }
        let parent = dataDirectory.deletingLastPathComponent()
        let files = (try? FileManager.default.contentsOfDirectory(at: parent, includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey], options: [.skipsHiddenFiles])) ?? []
        let previous = files.filter { url in
            guard url.lastPathComponent.hasPrefix("AnkiEngine-vor-Wiederherstellung-"),
                  let values = try? url.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey]) else { return false }
            return values.isDirectory == true && values.isSymbolicLink != true
        }.sorted { $0.lastPathComponent > $1.lastPathComponent }.first
        guard let previous = previous else {
            notice("Kein vorheriger Datenstand", "Es wurde noch keine Wiederherstellung durchgeführt, bei der ein älterer Stand aufgehoben wurde.")
            return
        }
        beginRestore(preferredFolder: nil, previous: previous)
    }

    private func beginRestore(preferredFolder: String?, previous: URL? = nil) {
        guard !restoreBusy, !quitting, !checkingQuit else { return }
        guard !reviewRequested, reviewWindow == nil else {
            notice("Bitte Lernrunde pausieren", "Beende oder pausiere die Karteikarten-Abfrage, bevor du Daten wiederherstellst.")
            return
        }
        let choose = { [weak self] in
            guard let self = self else { return }
            self.restoreBusy = true
            if let previous = previous {
                self.inspectAndConfirm(previous, previous: true)
                return
            }
            let panel = NSOpenPanel()
            panel.title = "Day-by-Day-Sicherung auswählen"
            panel.message = "Wähle die Sicherungs-ZIP aus. Du musst sie nicht entpacken."
            panel.prompt = "Sicherung prüfen"
            panel.canChooseFiles = true
            panel.canChooseDirectories = false
            panel.allowsMultipleSelection = false
            panel.allowedFileTypes = ["zip"]
            let config = self.dataDirectory.deletingLastPathComponent().appendingPathComponent("Day-by-Day-Sicherungseinstellungen.json")
            var path = preferredFolder
            if path == nil || path == "" {
                if let data = try? Data(contentsOf: config),
                   let cfg = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] {
                    path = cfg["folder"] as? String
                }
            }
            let folder: URL = path.flatMap { $0.isEmpty ? nil : URL(fileURLWithPath: $0, isDirectory: true) }
                ?? self.dataDirectory.deletingLastPathComponent().appendingPathComponent("Day-by-Day-Sicherungen", isDirectory: true)
            if FileManager.default.fileExists(atPath: folder.path) { panel.directoryURL = folder }
            panel.beginSheetModal(for: self.window) { response in
                guard response == .OK, let archive = panel.url else {
                    self.cancelRecovery()
                    return
                }
                self.inspectAndConfirm(archive, previous: false)
            }
        }
        if activated && window.contentView === web {
            // Refuse rather than discard drafts. The user can retry after saving.
            web.evaluateJavaScript("Boolean((typeof dayByDayHasUnsavedChanges === 'function' && dayByDayHasUnsavedChanges()) || (typeof nativeState !== 'undefined' && nativeState.session))") { value, error in
                guard !self.restoreBusy, !self.quitting, !self.checkingQuit else { return }
                guard error == nil, value as? Bool == false else {
                    self.notice("Bitte zuerst speichern", "Schließe offene Bearbeitungen ab und pausiere laufende Lernrunden. Versuche die Wiederherstellung danach erneut.")
                    return
                }
                choose()
            }
        } else { choose() }
    }

    private func inspectAndConfirm(_ archive: URL, previous: Bool) {
        self.showStatus("Sicherung wird geprüft …", detail: "Deine aktuellen Daten bleiben unverändert. Bei großen Sicherungen kann das einen Moment dauern.", retry: false)
        self.runRecovery(archive: archive, inspect: true, previous: previous) { result in
            guard result["ok"] as? Bool == true else {
                self.cancelRecovery()
                self.notice("Sicherung konnte nicht geöffnet werden", (result["error"] as? String ?? "Bitte eine andere ZIP auswählen.") + "\n\nDeine aktuellen Daten wurden nicht ersetzt.")
                return
            }
            let alert = NSAlert()
            alert.messageText = previous ? "Vorherigen Datenstand zurückholen?" : "Diesen Datenstand wiederherstellen?"
            let raw = result["created"] as? String ?? ""
            let formatter = ISO8601DateFormatter()
            formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            let date = formatter.date(from: raw) ?? ISO8601DateFormatter().date(from: raw)
            let dateText = date.map { DateFormatter.localizedString(from: $0, dateStyle: .medium, timeStyle: .short) } ?? (raw.isEmpty ? "Nicht angegeben" : raw)
            alert.informativeText = previous ? "Der zuletzt vor einer Wiederherstellung aufgehobene Stand wird wieder aktiv. Dein jetzt aktiver Stand wird erneut separat erhalten." : "Sicherung: \(archive.lastPathComponent)\nErstellt: \(dateText)\n\nDein bisheriger Datenstand bleibt als separate Kopie erhalten. Änderungen nach dem Sicherungszeitpunkt sind anschließend nicht im aktiven Datenstand enthalten. Externe Dienste werden nicht zurückgesetzt."
            alert.alertStyle = .warning
            alert.addButton(withTitle: "Abbrechen")
            alert.addButton(withTitle: "Wiederherstellen")
            guard alert.runModal() == .alertSecondButtonReturn else { self.cancelRecovery(); return }
            self.performRestore(archive, previous: previous)
        }
    }

    private func cancelRecovery() {
        restoreBusy = false
        if activated && engine?.isRunning == true {
            window.contentView = web
            window.makeFirstResponder(web)
            if let url = engineURL, web.url != url { web.load(URLRequest(url: url)) }
        } else if engine == nil { startEngine() }
    }

    private func runRecovery(archive: URL, inspect: Bool, previous: Bool = false, completion: @escaping ([String: Any]) -> Void) {
        guard let resources = Bundle.main.resourceURL,
              FileManager.default.isExecutableFile(atPath: runtime.path) else {
            completion(["ok":false, "error":"Die lokale Python-Umgebung fehlt. Bitte Day by Day erneut installieren."])
            return
        }
        let script = resources.appendingPathComponent("engine/restore_backup.py")
        let executable = runtime
        let root = dataDirectory.path
        DispatchQueue.global(qos: .userInitiated).async {
            let helper = Process()
            helper.executableURL = executable
            helper.arguments = [script.path, archive.path, "--root", root, "--json"] + (inspect ? ["--inspect"] : []) + (previous ? ["--previous"] : [])
            let output = Pipe()
            helper.standardOutput = output
            helper.standardError = FileHandle.nullDevice
            var result: [String: Any]
            do {
                try helper.run()
                let bytes = output.fileHandleForReading.readDataToEndOfFile()
                helper.waitUntilExit()
                result = ((try? JSONSerialization.jsonObject(with: bytes)) as? [String: Any]) ?? ["ok":false,"error":"Die Sicherung konnte nicht verarbeitet werden."]
                if helper.terminationStatus != 0 { result["ok"] = false }
            } catch {
                result = ["ok":false,"error":error.localizedDescription]
            }
            let response = result
            DispatchQueue.main.async { completion(response) }
        }
    }

    private func performRestore(_ archive: URL, previous: Bool) {
        showStatus("Deine Daten werden wiederhergestellt …", detail: "Bitte die App geöffnet lassen. Der bisherige Datenordner bleibt als Kopie erhalten.", retry: false)
        web.stopLoading()
        let apply = { [weak self] in
            guard let self = self else { return }
            self.runRecovery(archive: archive, inspect: false, previous: previous) { result in
                self.restoreBusy = false
                if result["ok"] as? Bool == true {
                    self.restoreSuccess = "Deine gesicherten Inhalte sind wieder aktiv. " + ((result["previous"] as? String ?? "").isEmpty ? "" : "Der vorherige Datenstand wurde separat aufbewahrt. Du kannst ihn im Menü Day by Day → Vorherigen Datenstand zurückholen wieder aktivieren.")
                    self.startEngine()
                } else {
                    self.startEngine()
                    self.notice("Wiederherstellung nicht abgeschlossen", (result["error"] as? String ?? "Bitte versuche es mit einer anderen Sicherung.") + "\n\nDer ursprüngliche Datenstand wurde nicht absichtlich gelöscht.")
                }
            }
        }
        if let child = engine {
            // The termination callback is the only continuation: never restore
            // while the engine still holds the collection lock.
            restoreAfterStop = apply
            if child.isRunning { child.interrupt() }
        } else { apply() }
    }

    private func isLocal(_ url: URL) -> Bool {
        guard let base = engineURL else { return false }
        return url.scheme == base.scheme && url.host == base.host && url.port == base.port && url.user == nil
    }
    private func isLocalBlob(_ url: URL) -> Bool {
        guard let base = engineURL else { return false }
        return url.absoluteString.hasPrefix("blob:" + base.absoluteString + "/")
    }
    // MARK: Dokumentvorschau (Quick Look im eigenen Fenster der App)
    private var previewWindow: NSWindow?
    private var previewView: QLPreviewView?
    private func showDocumentPreview(path: String, title: String) {
        // Nur Arbeitskopien aus dem temporären Ordner „Day by Day Dokumente“ anzeigen, die die Engine angelegt hat.
        let file = URL(fileURLWithPath: path).resolvingSymlinksInPath().standardizedFileURL
        let tempRoots = [NSTemporaryDirectory(), "/private/var/folders/", "/var/folders/", "/private/tmp/", "/tmp/"].map {
            URL(fileURLWithPath: $0, isDirectory: true).resolvingSymlinksInPath().standardizedFileURL.path
        }
        guard file.deletingLastPathComponent().lastPathComponent == "Day by Day Dokumente",
              tempRoots.contains(where: { file.path.hasPrefix($0 + "/") }),
              FileManager.default.fileExists(atPath: file.path) else { return }
        if previewWindow == nil {
            let panel = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 860, height: 980),
                                 styleMask: [.titled, .closable, .resizable, .miniaturizable],
                                 backing: .buffered, defer: false)
            panel.isReleasedWhenClosed = false
            panel.minSize = NSSize(width: 420, height: 360)
            panel.collectionBehavior.insert(.fullScreenPrimary)
            guard let view = QLPreviewView(frame: NSRect(x: 0, y: 0, width: 860, height: 980), style: .normal) else { return }
            view.autoresizingMask = [.width, .height]
            view.autostarts = true
            panel.contentView = view
            previewView = view
            previewWindow = panel
            if let main = window, main.isVisible {
                let f = main.frame
                panel.setFrameOrigin(NSPoint(x: f.midX - 430, y: max(f.minY, f.midY - 490)))
            } else { panel.center() }
        }
        previewView?.previewItem = file as NSURL
        previewWindow?.title = title.isEmpty ? file.lastPathComponent : title
        previewWindow?.makeKeyAndOrderFront(nil)
    }

    /// Die App-Seite selbst (auch mit #Anker). Dateien, Blob-URLs und API-Antworten gehören nie ins Hauptfenster.
    private func isAppPage(_ url: URL) -> Bool { return isLocal(url) && (url.path.isEmpty || url.path == "/") }
    private func isExternalWeb(_ url: URL) -> Bool { return url.scheme == "https" || url.scheme == "http" }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if webView === demoWeb {
            let allowed = (url.isFileURL && url.standardizedFileURL == demoURL?.standardizedFileURL) ||
                (url.scheme == "about" && action.targetFrame?.isMainFrame == false)
            decisionHandler(allowed && !action.shouldPerformDownload ? .allow : .cancel)
            return
        }
        if isLocal(url) || isLocalBlob(url) {
            if action.shouldPerformDownload { decisionHandler(.download) }
            else if action.targetFrame == nil {
                // Neue Fenster (z. B. "Im Browser öffnen") nie im Hauptfenster laden:
                // sonst ersetzt ein Dokument die App und es gibt keinen Weg zurück.
                decisionHandler(.cancel)
                if action.sourceFrame.isMainFrame && isAppPage(url) { webView.load(action.request) }
            } else if action.targetFrame?.isMainFrame == true && !isAppPage(url) {
                decisionHandler(.cancel)
            } else { decisionHandler(.allow) }
            return
        }
        if url.scheme == "about" && action.targetFrame?.isMainFrame == false { decisionHandler(.allow); return }
        if action.sourceFrame.isMainFrame && isExternalWeb(url) && (action.navigationType == .linkActivated || action.targetFrame == nil) { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if webView === demoWeb {
            decisionHandler(response.canShowMIMEType ? .allow : .cancel)
            return
        }
        let attachment = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().contains("attachment") ?? false
        if attachment || !response.canShowMIMEType {
            if let url = response.response.url, isLocal(url) || isLocalBlob(url) { decisionHandler(.download) } else { decisionHandler(.cancel) }
        } else { decisionHandler(.allow) }
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if webView === demoWeb { return nil }
        if action.sourceFrame.isMainFrame, let url = action.request.url {
            if isAppPage(url) { webView.load(action.request) }
            else if isExternalWeb(url) { NSWorkspace.shared.open(url) }
        }
        return nil
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard webView !== demoWeb, frame.isMainFrame, let current = webView.url, isLocal(current) else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: web.window ?? window) { answer in completionHandler(answer == .OK ? panel.urls : nil) }
    }
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        let trusted = webView !== demoWeb && frame.isMainFrame && origin.host == "127.0.0.1" &&
            origin.port == engineURL?.port && origin.protocol == "http" && type == .microphone
        decisionHandler(trusted ? .prompt : .deny)
    }
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = String(message.prefix(1000))
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: webView.window ?? window) { _ in completionHandler() }
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = String(message.prefix(1000))
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Abbrechen")
        alert.beginSheetModal(for: webView.window ?? window) { response in completionHandler(response == .alertFirstButtonReturn) }
    }

    private func track(_ download: WKDownload) { downloads[ObjectIdentifier(download)] = download; download.delegate = self }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { track(download) }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { track(download) }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = URL(fileURLWithPath: suggestedFilename).lastPathComponent
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.canCreateDirectories = true
        panel.beginSheetModal(for: web.window ?? window) { result in
            guard result == .OK, let url = panel.url else { completionHandler(nil); return }
            guard !FileManager.default.fileExists(atPath: url.path) else {
                completionHandler(nil)
                self.notice("Datei existiert bereits", "Wähle beim nächsten Download einen neuen Dateinamen, damit nichts überschrieben wird.")
                return
            }
            completionHandler(url)
        }
    }
    func downloadDidFinish(_ download: WKDownload) { downloads.removeValue(forKey: ObjectIdentifier(download)) }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloads.removeValue(forKey: ObjectIdentifier(download))
        if (error as NSError).code != NSUserCancelledError { notice("Download beendet", error.localizedDescription) }
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if webView === demoWeb { return }
        guard engine?.isRunning == true, !quitting, (error as NSError).code != NSURLErrorCancelled else { return }
        notice("Verbindung zur lokalen Ansicht fehlgeschlagen", "Versuche „Ansicht → Neu laden“.\n" + error.localizedDescription)
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if webView === demoWeb { webView.reload(); return }
        notice("Die Ansicht wurde vom System beendet", "Öffne „Ansicht → Neu laden“, um die gespeicherten Daten wieder zu sehen.")
    }

    private func notice(_ title: String, _ detail: String) {
        guard !quitting else { return }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }
    // Ask before discarding an unsaved planner edit or the current exam response.
    private func checkDraft(_ completion: @escaping (Bool) -> Void) {
        guard activated, window.contentView === web || reviewWindow?.contentView === web else { completion(true); return }
        let script = """
        typeof window.dayByDayHasUnsavedChanges === 'function' ?
        window.dayByDayHasUnsavedChanges() :
        Boolean(typeof plannerState !== 'undefined' && plannerState.ready &&
        (plannerState.pending || plannerSnapshot() !== plannerState.last))
        """
        web.evaluateJavaScript(script) { value, _ in
            guard value as? Bool == true else { completion(true); return }
            let alert = NSAlert()
            alert.messageText = "Noch nicht gespeicherte Änderungen"
            alert.informativeText = "Es gibt noch nicht gespeicherte Eingaben oder laufende Vorgänge. Kehre zur App zurück, um diese abzuschließen, oder fahre bewusst ohne diese Änderungen fort."
            alert.addButton(withTitle: "Weiterarbeiten")
            alert.addButton(withTitle: "Trotzdem fortfahren")
            completion(alert.runModal() == .alertSecondButtonReturn)
        }
    }
    @objc private func reloadPage() {
        guard !restoreBusy else { return }
        if NSApp.keyWindow === demoWindow, let demo = demoWeb {
            let alert = NSAlert(); alert.messageText = "Demo zurücksetzen?"
            alert.informativeText = "Alle Änderungen an Beispieldaten werden verworfen."
            alert.addButton(withTitle:"Abbrechen"); alert.addButton(withTitle:"Zurücksetzen")
            if alert.runModal() == .alertSecondButtonReturn { demo.reload() }
            return
        }
        if reviewRequested || reviewWindow != nil {
            if reviewRequested {
                web.evaluateJavaScript("if(typeof toast === 'function') toast('Bitte pausiere zuerst die Lernrunde.');", completionHandler: nil)
                showReviewWindow()
            }
            return
        }
        checkDraft { [weak self] allow in
            guard let self = self, allow else { return }
            if let url = self.engineURL {
                self.window.contentView = self.web
                self.web.load(URLRequest(url: url))
            } else { self.retryStart() }
        }
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if sender === editorWindow {
            guard let editor = editorWeb, let current = editor.url, isLocal(current) else {
                DispatchQueue.main.async { [weak self] in self?.closeEditorWindow() }
                return false
            }
            editor.evaluateJavaScript("window.dayByDayEditorCloseRequested ? window.dayByDayEditorCloseRequested() : 'close'") { [weak self] result, error in
                if error != nil || (result as? String) == "close" { self?.closeEditorWindow() }
            }
            return false
        }
        if sender === demoWindow {
            demoWeb?.stopLoading(); demoWeb = nil; demoURL = nil; demoWindow = nil
            return true
        }
        if sender === reviewWindow {
            if reviewRequested {
                web.evaluateJavaScript("if(window.dayByDayReviewCloseRequested) window.dayByDayReviewCloseRequested();", completionHandler: nil)
            } else {
                DispatchQueue.main.async { [weak self] in self?.reconcileReviewFullscreen() }
            }
            return false
        }
        NSApp.terminate(self)
        return false
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if restoreBusy {
            notice("Wiederherstellung läuft", "Bitte warte, bis Day by Day die Daten geprüft hat. Danach kannst du die App wieder wie gewohnt beenden.")
            return .terminateCancel
        }
        if checkingQuit || quitting { return .terminateLater }
        checkingQuit = true
        DispatchQueue.main.async { [weak self] in
          self?.checkDraft { [weak self] allow in
            guard let self = self else { sender.reply(toApplicationShouldTerminate: true); return }
            self.checkingQuit = false
            guard allow else { sender.reply(toApplicationShouldTerminate: false); return }
            self.quitting = true
            self.web.stopLoading()
            if let child = self.engine, child.isRunning {
                self.showStatus("Day by Day wird beendet …", detail: "Die lokale Datenbank wird geschlossen.", retry: false)
                child.interrupt()
            } else { sender.reply(toApplicationShouldTerminate: true) }
          }
        }
        return .terminateLater
    }
}

let app = NSApplication.shared
let delegate = DesktopApp()
app.delegate = delegate
app.run()
