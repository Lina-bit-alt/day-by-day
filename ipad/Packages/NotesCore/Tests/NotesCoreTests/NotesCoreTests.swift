import XCTest
@testable import NotesCore

final class NotesCoreTests: XCTestCase {
    var root: URL!
    var store: LibraryStore!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("dbd-test-\(UUID().uuidString)")
        store = try LibraryStore(root: root)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: root)
    }

    private func notebook(pages: Int = 3) -> NoteDocument {
        var doc = NoteDocument(title: "Biopsychologie – Mitschrift", kind: .notebook, cover: .green, category: .notizen)
        doc.pages = (0..<pages).map { _ in NoteDocument.templatePage(PageTemplate(kind: .lined, size: .a4)) }
        return doc
    }

    func testIDsAreValidAndUnique() {
        let ids = (0..<500).map { _ in NoteID.make("p") }
        XCTAssertEqual(Set(ids).count, ids.count)
        XCTAssertTrue(ids.allSatisfy(NoteID.isValid))
        XCTAssertTrue(ids.allSatisfy { $0.count <= 80 })
        XCTAssertFalse(NoteID.isValid("mit Leerzeichen"))
        XCTAssertFalse(NoteID.isValid("ä"))
        XCTAssertFalse(NoteID.isValid(String(repeating: "a", count: 81)))
    }

    func testSaveAndLoadRoundTrip() throws {
        let doc = notebook()
        try store.save(doc)
        let loaded = try store.load(doc.id)
        XCTAssertEqual(loaded.id, doc.id)
        XCTAssertEqual(loaded.title, doc.title)
        XCTAssertEqual(loaded.pages.map(\.id), doc.pages.map(\.id))
        XCTAssertEqual(loaded.formatVersion, currentFormatVersion)
        XCTAssertEqual(loaded.category, .notizen)
    }

    func testDescriptionFileUsesMacFieldNames() throws {
        let doc = notebook()
        try store.save(doc)
        let json = try String(contentsOf: store.documentFolder(doc.id).appendingPathComponent("dokument.json"), encoding: .utf8)
        XCTAssertTrue(json.contains("\"format_version\""))
        XCTAssertTrue(json.contains("\"category\""))
    }

    func testIndexRebuildsFromDocumentFolders() throws {
        let a = notebook(pages: 2), b = notebook(pages: 5)
        try store.save(a)
        try store.save(b)
        try FileManager.default.removeItem(at: store.libraryURL.appendingPathComponent("index.json"))
        XCTAssertNil(store.readIndex())
        let entries = try store.writeIndex()
        XCTAssertEqual(Set(entries.map(\.id)), [a.id, b.id])
        XCTAssertEqual(entries.first { $0.id == b.id }?.pageCount, 5)
    }

    func testDamagedDocumentIsMovedAsideNeverDeleted() throws {
        let doc = notebook()
        try store.save(doc)
        try store.saveDrawing(Data([1, 2, 3]), document: doc.id, page: doc.pages[0].id)
        try Data("{ kaputt".utf8).write(to: store.documentFolder(doc.id).appendingPathComponent("dokument.json"))
        XCTAssertThrowsError(try store.load(doc.id)) { error in
            guard case LibraryError.damaged(let id, _) = error else { return XCTFail("falscher Fehler: \(error)") }
            XCTAssertEqual(id, doc.id)
        }
        let aside = try FileManager.default.contentsOfDirectory(atPath: store.asideURL.path)
        XCTAssertEqual(aside.count, 1)
        let moved = store.asideURL.appendingPathComponent(aside[0])
        let drawing = moved.appendingPathComponent("seiten/\(doc.pages[0].id).drawing")
        XCTAssertEqual(try Data(contentsOf: drawing), Data([1, 2, 3]), "Handschrift muss erhalten bleiben")
    }

    func testOtherDocumentsStillLoadWhenOneIsDamaged() throws {
        let good = notebook(), bad = notebook()
        try store.save(good)
        try store.save(bad)
        try Data("nicht json".utf8).write(to: store.documentFolder(bad.id).appendingPathComponent("dokument.json"))
        let result = store.loadAll()
        XCTAssertEqual(result.documents.map(\.id), [good.id])
        XCTAssertEqual(result.problems.count, 1)
    }

    func testReorderKeepsPageIDsAndDrawings() throws {
        var doc = notebook(pages: 4)
        let ids = doc.pages.map(\.id)
        for (i, id) in ids.enumerated() { try store.saveDrawing(Data([UInt8(i)]), document: doc.id, page: id) }
        doc.movePages(ids: [ids[0]], before: ids[3])
        XCTAssertEqual(doc.pages.map(\.id), [ids[1], ids[2], ids[0], ids[3]])
        doc.movePages(ids: [ids[3]], before: nil)
        XCTAssertEqual(doc.pages.last?.id, ids[3])
        try store.save(doc)
        let loaded = try store.load(doc.id)
        for (i, id) in ids.enumerated() {
            XCTAssertEqual(store.loadDrawing(document: loaded.id, page: id), Data([UInt8(i)]), "Notizen bleiben an ihrer Seite")
        }
    }

    func testOriginalPDFChecksumDetectsChanges() throws {
        let source = root.appendingPathComponent("skript.pdf")
        try Data("%PDF-1.4 Beispiel".utf8).write(to: source)
        var doc = NoteDocument(title: "Skript", kind: .pdf)
        doc.originalChecksum = try store.importOriginal(from: source, documentID: doc.id)
        try store.save(doc)
        XCTAssertTrue(store.originalIsUnchanged(doc))
        XCTAssertEqual(try Data(contentsOf: store.originalPDF(doc.id)), try Data(contentsOf: source), "Original unverändert kopiert")
        try Data("verändert".utf8).write(to: store.originalPDF(doc.id))
        XCTAssertFalse(store.originalIsUnchanged(doc))
    }

    func testTemplateSizes() {
        XCTAssertEqual(PageTemplate(kind: .grid, size: .a4, landscape: true).pageSize, CGSize(width: 842, height: 595))
        XCTAssertEqual(PageTemplate(kind: .lined, size: .slide, landscape: true).pageSize, CGSize(width: 720, height: 405))
        let page = NoteDocument.templatePage(PageTemplate())
        XCTAssertEqual(page.contentRect, page.pageRect, "ohne Notizrand sind Seiten- und Inhaltsfläche gleich")
    }

    func testInvalidIDIsRejected() {
        var doc = notebook()
        doc.id = "ungültig mit Leerzeichen"
        XCTAssertThrowsError(try store.save(doc))
    }

    func testMoveToTrashKeepsEverything() throws {
        let (store, _) = try makeStoreForTrash()
        var doc = NoteDocument(title: "Statistik", kind: .notebook)
        doc.pages = [NoteDocument.templatePage(PageTemplate())]
        try store.save(doc)
        try store.saveDrawing(Data([1, 2, 3]), document: doc.id, page: doc.pages[0].id)
        try store.moveToTrash(doc.id)
        XCTAssertTrue(store.loadAll().documents.isEmpty)
        XCTAssertEqual(store.trashedDocuments().map(\.id), [doc.id])
        let drawing = store.trashURL.appendingPathComponent(doc.id).appendingPathComponent("seiten").appendingPathComponent("\(doc.pages[0].id).drawing")
        XCTAssertEqual(try Data(contentsOf: drawing), Data([1, 2, 3]))
    }

    func testDamagedDrawingFileIsMovedAside() throws {
        let (store, _) = try makeStoreForTrash()
        let doc = NoteDocument(title: "X", kind: .notebook)
        try store.saveDrawing(Data([9]), document: doc.id, page: "p_1")
        let file = store.drawingFile(document: doc.id, page: "p_1")
        let moved = try store.moveFileAside(file, documentID: doc.id)
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
        XCTAssertEqual(try Data(contentsOf: moved), Data([9]))
    }

    private func makeStoreForTrash() throws -> (LibraryStore, URL) {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("trash-\(UUID().uuidString)")
        return (try LibraryStore(root: root), root)
    }
}
