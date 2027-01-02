import Foundation
import CryptoKit

/// Fehler, die die Bibliothek sichtbar meldet. Nichts davon löscht Daten.
public enum LibraryError: Error, Equatable {
    case invalidID(String)
    case damaged(documentID: String, movedTo: String)
    case notFound(String)
}

/// Speichert die Bibliothek im Dateisystem.
///
/// Aufbau:
/// ```
/// Bibliothek/
///   ordner.json
///   index.json
///   d_<id>/dokument.json, original.pdf, seiten/p_<id>.drawing, seiten/p_<id>.json
/// Papierkorb/
/// Beiseitegelegt/
/// ```
/// Jede Datei wird erst vollständig geschrieben und ersetzt dann die alte (atomares Schreiben).
public final class LibraryStore {
    public let root: URL
    private let fm = FileManager.default
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder

    public var libraryURL: URL { root.appendingPathComponent("Bibliothek", isDirectory: true) }
    public var trashURL: URL { root.appendingPathComponent("Papierkorb", isDirectory: true) }
    public var asideURL: URL { root.appendingPathComponent("Beiseitegelegt", isDirectory: true) }

    public init(root: URL) throws {
        self.root = root
        encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        for url in [libraryURL, trashURL, asideURL] {
            try fm.createDirectory(at: url, withIntermediateDirectories: true)
        }
    }

    // MARK: Pfade

    public func documentFolder(_ id: String) -> URL { libraryURL.appendingPathComponent(id, isDirectory: true) }
    public func pagesFolder(_ id: String) -> URL { documentFolder(id).appendingPathComponent("seiten", isDirectory: true) }
    public func originalPDF(_ id: String) -> URL { documentFolder(id).appendingPathComponent("original.pdf") }
    public func drawingFile(document: String, page: String) -> URL {
        pagesFolder(document).appendingPathComponent("\(page).drawing")
    }

    // MARK: Schreiben

    /// Schreibt vollständig in eine temporäre Datei und ersetzt dann die alte.
    public func writeAtomically(_ data: Data, to url: URL) throws {
        try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: [.atomic])
    }

    public func save(_ document: NoteDocument) throws {
        guard NoteID.isValid(document.id) else { throw LibraryError.invalidID(document.id) }
        for page in document.pages where !NoteID.isValid(page.id) { throw LibraryError.invalidID(page.id) }
        try fm.createDirectory(at: pagesFolder(document.id), withIntermediateDirectories: true)
        let data = try encoder.encode(document)
        try writeAtomically(data, to: documentFolder(document.id).appendingPathComponent("dokument.json"))
        try writeIndex()
    }

    public func saveFolders(_ folders: [Folder]) throws {
        try writeAtomically(try encoder.encode(folders), to: libraryURL.appendingPathComponent("ordner.json"))
    }

    public func loadFolders() -> [Folder] {
        let url = libraryURL.appendingPathComponent("ordner.json")
        guard let data = try? Data(contentsOf: url) else { return [] }
        return (try? decoder.decode([Folder].self, from: data)) ?? []
    }

    /// Handschrift einer Seite speichern (die Daten liefert PencilKit).
    public func saveDrawing(_ data: Data, document: String, page: String) throws {
        try writeAtomically(data, to: drawingFile(document: document, page: page))
    }

    public func loadDrawing(document: String, page: String) -> Data? {
        try? Data(contentsOf: drawingFile(document: document, page: page))
    }

    // MARK: Lesen

    /// Lädt ein Dokument. Ist die Beschreibungsdatei beschädigt, wird der ganze Ordner beiseitegelegt – nie gelöscht.
    public func load(_ id: String) throws -> NoteDocument {
        let url = documentFolder(id).appendingPathComponent("dokument.json")
        guard let data = try? Data(contentsOf: url) else { throw LibraryError.notFound(id) }
        do {
            return try decoder.decode(NoteDocument.self, from: data)
        } catch {
            let target = try moveAside(folder: documentFolder(id), name: id)
            throw LibraryError.damaged(documentID: id, movedTo: target.lastPathComponent)
        }
    }

    /// Alle Dokumente, aus den Ordnern gelesen. Beschädigte werden beiseitegelegt und gemeldet.
    public func loadAll() -> (documents: [NoteDocument], problems: [LibraryError]) {
        var docs: [NoteDocument] = []
        var problems: [LibraryError] = []
        let items = (try? fm.contentsOfDirectory(at: libraryURL, includingPropertiesForKeys: [.isDirectoryKey])) ?? []
        for url in items where (try? url.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true {
            do { docs.append(try load(url.lastPathComponent)) }
            catch let e as LibraryError { problems.append(e) }
            catch { }
        }
        return (docs.sorted { $0.opened > $1.opened }, problems)
    }

    // MARK: Verzeichnis

    /// Baut index.json aus den Dokumentordnern neu auf. Der Index ist nur eine Abkürzung, nie die einzige Quelle.
    @discardableResult
    public func writeIndex() throws -> [LibraryIndexEntry] {
        let docs = loadAll().documents
        let entries = docs.map {
            LibraryIndexEntry(id: $0.id, title: $0.title, kind: $0.kind, folder: $0.folder,
                              pageCount: $0.pages.count, opened: $0.opened, modified: $0.modified)
        }
        try writeAtomically(try encoder.encode(entries), to: libraryURL.appendingPathComponent("index.json"))
        return entries
    }

    public func readIndex() -> [LibraryIndexEntry]? {
        guard let data = try? Data(contentsOf: libraryURL.appendingPathComponent("index.json")) else { return nil }
        return try? decoder.decode([LibraryIndexEntry].self, from: data)
    }

    // MARK: Beschädigte Dateien

    @discardableResult
    public func moveAside(folder: URL, name: String) throws -> URL {
        let stamp = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "-")
        let target = asideURL.appendingPathComponent("\(name)_\(stamp)", isDirectory: true)
        try fm.moveItem(at: folder, to: target)
        return target
    }

    /// Legt eine einzelne beschädigte Datei beiseite (z. B. eine Handschrift-Datei, die sich nicht lesen lässt).
    @discardableResult
    public func moveFileAside(_ file: URL, documentID: String) throws -> URL {
        let stamp = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "-")
        let folder = asideURL.appendingPathComponent("\(documentID)_dateien", isDirectory: true)
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let target = folder.appendingPathComponent("\(stamp)_\(file.lastPathComponent)")
        try fm.moveItem(at: file, to: target)
        return target
    }

    // MARK: Papierkorb

    /// Verschiebt ein Dokument in den Papierkorb. Der Papierkorb leert sich nie von selbst.
    public func moveToTrash(_ id: String) throws {
        guard NoteID.isValid(id) else { throw LibraryError.invalidID(id) }
        let source = documentFolder(id)
        guard fm.fileExists(atPath: source.path) else { throw LibraryError.notFound(id) }
        var target = trashURL.appendingPathComponent(id, isDirectory: true)
        if fm.fileExists(atPath: target.path) {
            let stamp = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "-")
            target = trashURL.appendingPathComponent("\(id)_\(stamp)", isDirectory: true)
        }
        try fm.moveItem(at: source, to: target)
        try writeIndex()
    }

    /// Dokumente im Papierkorb (nur lesen).
    public func trashedDocuments() -> [NoteDocument] {
        let items = (try? fm.contentsOfDirectory(at: trashURL, includingPropertiesForKeys: nil)) ?? []
        return items.compactMap { url in
            guard let data = try? Data(contentsOf: url.appendingPathComponent("dokument.json")) else { return nil }
            return try? decoder.decode(NoteDocument.self, from: data)
        }
    }

    // MARK: Original-PDF

    /// Kopiert ein PDF unverändert in den Dokumentordner und gibt seine Prüfsumme zurück.
    public func importOriginal(from source: URL, documentID: String) throws -> String {
        try fm.createDirectory(at: documentFolder(documentID), withIntermediateDirectories: true)
        let target = originalPDF(documentID)
        if fm.fileExists(atPath: target.path) { try fm.removeItem(at: target) }
        try fm.copyItem(at: source, to: target)
        return try Checksum.sha256(of: target)
    }

    /// true, wenn das Original noch genau so ist wie beim Import.
    public func originalIsUnchanged(_ document: NoteDocument) -> Bool {
        guard let expected = document.originalChecksum else { return true }
        return (try? Checksum.sha256(of: originalPDF(document.id))) == expected
    }
}

public enum Checksum {
    public static func sha256(of url: URL) throws -> String {
        let data = try Data(contentsOf: url, options: [.mappedIfSafe])
        return sha256(data)
    }

    public static func sha256(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
