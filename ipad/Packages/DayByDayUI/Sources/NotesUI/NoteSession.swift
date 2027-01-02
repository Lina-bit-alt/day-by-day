import UIKit
import PDFKit
import PencilKit
import NotesCore

/// Ein geöffnetes Dokument: Seiten für die Anzeige, Handschrift je Seite und automatisches Speichern.
///
/// Sicherheitsregeln:
/// - Das Original-PDF wird nur gelesen, nie verändert.
/// - Jede Seite hat eine eigene Handschrift-Datei; gespeichert wird höchstens 1,5 s nach dem letzten Strich,
///   jede Datei wird vollständig geschrieben und ersetzt dann die alte.
/// - Eine Handschrift-Datei, die sich nicht lesen lässt, wird beiseitegelegt, nie gelöscht.
final class NoteSession {
    let store: LibraryStore
    private(set) var document: NoteDocument
    let pdf = PDFDocument()
    private var original: PDFDocument?
    private var pageIDs: [ObjectIdentifier: String] = [:]
    private var drawings: [String: PKDrawing] = [:]
    private var dirty = Set<String>()
    private var timer: Timer?
    /// Meldungen für die Oberfläche (z. B. „Speichern fehlgeschlagen“).
    var onProblem: ((String) -> Void)?
    private(set) var problems: [String] = []

    init(store: LibraryStore, documentID: String) throws {
        self.store = store
        document = try store.load(documentID)
        if document.kind == .pdf {
            original = PDFDocument(url: store.originalPDF(document.id))
            if original == nil {
                problems.append("Das Original-PDF ließ sich nicht öffnen. Deine Notizen sind trotzdem erhalten.")
            } else if !store.originalIsUnchanged(document) {
                problems.append("Das Original-PDF hat sich seit dem Import verändert. Deine Notizen sind erhalten, können aber verrutscht sein.")
            }
        }
        for page in document.pages where !page.deleted {
            let pdfPage = makePDFPage(for: page)
            pdf.insert(pdfPage, at: pdf.pageCount)
            pageIDs[ObjectIdentifier(pdfPage)] = page.id
        }
        document.opened = Date()
        try? store.save(document)
    }

    private func makePDFPage(for page: Page) -> PDFPage {
        switch page.source {
        case .pdf(let index):
            if let source = original?.page(at: index), let copy = source.copy() as? PDFPage {
                return copy
            }
            return TemplatePDFPage(template: PageTemplate(kind: .blank), size: page.size)
        case .template(let template):
            return TemplatePDFPage(template: template, size: page.size)
        }
    }

    func pageID(for page: PDFPage) -> String? { pageIDs[ObjectIdentifier(page)] }

    func pdfPage(for id: String) -> PDFPage? {
        for i in 0..<pdf.pageCount {
            if let page = pdf.page(at: i), pageIDs[ObjectIdentifier(page)] == id { return page }
        }
        return nil
    }

    func page(after page: PDFPage) -> PDFPage? {
        let i = pdf.index(for: page)
        return i + 1 < pdf.pageCount ? pdf.page(at: i + 1) : nil
    }

    // MARK: Handschrift

    func drawing(for pageID: String) -> PKDrawing {
        if let cached = drawings[pageID] { return cached }
        var result = PKDrawing()
        if let data = store.loadDrawing(document: document.id, page: pageID) {
            if let loaded = try? PKDrawing(data: data) {
                result = loaded
            } else {
                let file = store.drawingFile(document: document.id, page: pageID)
                _ = try? store.moveFileAside(file, documentID: document.id)
                report("Die Handschrift einer Seite ließ sich nicht lesen. Die Datei wurde beiseitegelegt (Ordner „Beiseitegelegt“), nicht gelöscht.")
            }
        }
        drawings[pageID] = result
        return result
    }

    func update(_ drawing: PKDrawing, pageID: String) {
        drawings[pageID] = drawing
        dirty.insert(pageID)
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: false) { [weak self] _ in self?.flush() }
    }

    /// Schreibt alle geänderten Seiten sofort.
    func flush() {
        timer?.invalidate()
        timer = nil
        guard !dirty.isEmpty else { return }
        var failed = Set<String>()
        for id in dirty {
            guard let drawing = drawings[id] else { continue }
            do {
                try store.saveDrawing(drawing.dataRepresentation(), document: document.id, page: id)
            } catch {
                failed.insert(id)
            }
        }
        dirty = failed
        if failed.isEmpty {
            markModified(saveDocument: false)
        } else {
            report("Speichern fehlgeschlagen. Die App versucht es beim nächsten Strich erneut. Ist das iPad voll?")
        }
    }

    private var lastDocumentSave = Date.distantPast

    private func markModified(saveDocument force: Bool) {
        document.modified = Date()
        // Die Beschreibungsdatei nicht bei jedem Strich neu schreiben, höchstens alle 30 Sekunden.
        if force || Date().timeIntervalSince(lastDocumentSave) > 30 {
            saveDocument()
        }
    }

    func saveDocument() {
        do {
            try store.save(document)
            lastDocumentSave = Date()
        } catch {
            report("Das Dokument ließ sich nicht speichern: \(error.localizedDescription)")
        }
    }

    // MARK: Seiten

    /// Fügt hinter einer Seite eine Vorlagenseite in derselben Größe ein und gibt sie zurück.
    @discardableResult
    func insertTemplatePage(_ kind: TemplateKind, after current: PDFPage?) -> PDFPage {
        let size = current?.displaySize ?? PaperSize.a4.points
        let template = PageTemplate(kind: kind, size: .a4)
        let page = Page(source: .template(template), size: size)
        let pdfPage = TemplatePDFPage(template: template, size: size)
        let displayIndex = current.map { pdf.index(for: $0) + 1 } ?? pdf.pageCount
        if let current, let currentID = pageID(for: current), let i = document.pages.firstIndex(where: { $0.id == currentID }) {
            document.pages.insert(page, at: i + 1)
        } else {
            document.pages.append(page)
        }
        pdf.insert(pdfPage, at: displayIndex)
        pageIDs[ObjectIdentifier(pdfPage)] = page.id
        markModified(saveDocument: true)
        return pdfPage
    }

    private func report(_ message: String) {
        problems.append(message)
        onProblem?(message)
    }
}
