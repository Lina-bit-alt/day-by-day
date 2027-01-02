import Foundation
import CoreGraphics

/// Aktuelle Formatversion der Beschreibungsdateien. Vor jeder Erhöhung legt die App eine Sicherheitskopie an.
public let currentFormatVersion = 1

/// IDs bestehen nur aus a–z, A–Z, 0–9, _ und -, höchstens 80 Zeichen (wie in der Mac-App).
public enum NoteID {
    public static func make(_ prefix: String) -> String {
        let alphabet = Array("abcdefghijklmnopqrstuvwxyz0123456789")
        var rnd = SystemRandomNumberGenerator()
        let tail = String((0..<12).map { _ in alphabet[Int(rnd.next() % UInt64(alphabet.count))] })
        let stamp = String(Int(Date().timeIntervalSince1970 * 1000), radix: 36)
        return "\(prefix)_\(stamp)\(tail)"
    }

    public static func isValid(_ id: String) -> Bool {
        guard !id.isEmpty, id.count <= 80 else { return false }
        return id.unicodeScalars.allSatisfy { scalar in
            switch scalar {
            case "a"..."z", "A"..."Z", "0"..."9", "_", "-": return true
            default: return false
            }
        }
    }
}

/// Farben für Ordner und Notizbuch-Einbände – dieselben Namen wie in der Vorschau.
public enum NoteColor: String, Codable, CaseIterable, Sendable {
    case rose, lilac, yellow, blue, green, peach, stone
}

/// Kategorien wie auf dem Mac.
public enum NoteCategory: String, Codable, CaseIterable, Sendable {
    case vorlesungsfolien = "Vorlesungsfolien"
    case skripte = "Skripte"
    case notizen = "Notizen"
    case literatur = "Literatur"
    case sonstiges = "Sonstiges"
}

public struct Folder: Codable, Equatable, Identifiable, Sendable {
    public var id: String
    public var name: String
    public var parent: String?
    public var color: NoteColor
    public var modified: Date
    public var deleted: Bool

    public init(id: String = NoteID.make("f"), name: String, parent: String? = nil, color: NoteColor = .lilac,
                modified: Date = Date(), deleted: Bool = false) {
        self.id = id; self.name = name; self.parent = parent; self.color = color
        self.modified = modified; self.deleted = deleted
    }
}

public enum TemplateKind: String, Codable, CaseIterable, Sendable {
    case blank, lined, grid, dotted
}

public enum PaperSize: String, Codable, CaseIterable, Sendable {
    case a4, a5, slide

    /// Größe in PDF-Punkten (1/72 Zoll), hochkant bzw. beim Folienformat quer.
    public var points: CGSize {
        switch self {
        case .a4: return CGSize(width: 595, height: 842)
        case .a5: return CGSize(width: 420, height: 595)
        case .slide: return CGSize(width: 720, height: 405)
        }
    }
}

public struct PageTemplate: Codable, Equatable, Sendable {
    public var kind: TemplateKind
    public var size: PaperSize
    public var landscape: Bool
    public var spacingMM: Double

    public init(kind: TemplateKind = .lined, size: PaperSize = .a4, landscape: Bool = false, spacingMM: Double = 7) {
        self.kind = kind; self.size = size; self.landscape = landscape; self.spacingMM = spacingMM
    }

    public var pageSize: CGSize {
        let p = size.points
        if size == .slide { return p }
        return landscape ? CGSize(width: p.height, height: p.width) : p
    }
}

/// Eine Seite ist entweder eine Seite des Original-PDFs oder eine Vorlagenseite.
public enum PageSource: Codable, Equatable, Sendable {
    case pdf(index: Int)
    case template(PageTemplate)
}

public struct Page: Codable, Equatable, Identifiable, Sendable {
    public var id: String
    public var source: PageSource
    /// Seitenfläche in Punkten, ungedreht.
    public var size: CGSize
    /// 0, 90, 180 oder 270 Grad. Drehen ändert nie das PDF.
    public var rotation: Int
    /// Vorbereitet für den Notizrand: zusätzliche Schreibfläche rechts neben dem Inhalt (in Punkten).
    public var marginRight: Double
    public var modified: Date
    public var deleted: Bool

    public init(id: String = NoteID.make("p"), source: PageSource, size: CGSize, rotation: Int = 0,
                marginRight: Double = 0, modified: Date = Date(), deleted: Bool = false) {
        self.id = id; self.source = source; self.size = size; self.rotation = rotation
        self.marginRight = marginRight; self.modified = modified; self.deleted = deleted
    }

    /// Inhaltsfläche (Folie oder Vorlage) – bleibt gleich, auch wenn später ein Notizrand dazukommt.
    public var contentRect: CGRect { CGRect(origin: .zero, size: size) }
    /// Gesamte Seitenfläche inklusive eines späteren Notizrands.
    public var pageRect: CGRect { CGRect(x: 0, y: 0, width: size.width + marginRight, height: size.height) }
}

public enum DocumentKind: String, Codable, Sendable {
    case pdf, notebook
}

public struct NoteDocument: Codable, Equatable, Identifiable, Sendable {
    public var formatVersion: Int
    public var id: String
    public var title: String
    public var kind: DocumentKind
    public var folder: String?
    public var cover: NoteColor?
    public var pages: [Page]
    /// SHA-256 des Original-PDFs, beim Import berechnet und bei jedem Öffnen verglichen.
    public var originalChecksum: String?
    // Vorbereitet für die spätere Modulzuordnung (wie in der Mac-App)
    public var moduleId: String?
    public var courseId: String?
    public var category: NoteCategory?
    public var created: Date
    public var modified: Date
    public var opened: Date
    public var deleted: Bool

    enum CodingKeys: String, CodingKey {
        case formatVersion = "format_version", id, title, kind, folder, cover, pages
        case originalChecksum = "original_checksum", moduleId = "module_id", courseId = "course_id"
        case category, created, modified, opened, deleted
    }

    public init(id: String = NoteID.make("d"), title: String, kind: DocumentKind, folder: String? = nil,
                cover: NoteColor? = nil, pages: [Page] = [], originalChecksum: String? = nil,
                category: NoteCategory? = nil, now: Date = Date()) {
        self.formatVersion = currentFormatVersion
        self.id = id; self.title = title; self.kind = kind; self.folder = folder; self.cover = cover
        self.pages = pages; self.originalChecksum = originalChecksum
        self.moduleId = nil; self.courseId = nil; self.category = category
        self.created = now; self.modified = now; self.opened = now; self.deleted = false
    }

    /// Neue Notizbuchseite nach einer Vorlage.
    public static func templatePage(_ template: PageTemplate) -> Page {
        Page(source: .template(template), size: template.pageSize)
    }

    /// Seiten umsortieren: die IDs bleiben, nur die Reihenfolge ändert sich.
    public mutating func movePages(ids: [String], before targetID: String?) {
        let moving = pages.filter { ids.contains($0.id) }
        pages.removeAll { ids.contains($0.id) }
        let index = targetID.flatMap { id in pages.firstIndex { $0.id == id } } ?? pages.count
        pages.insert(contentsOf: moving, at: index)
        modified = Date()
    }
}

/// Ein Eintrag im Bibliotheksverzeichnis (index.json). Lässt sich jederzeit aus den Dokumentordnern neu aufbauen.
public struct LibraryIndexEntry: Codable, Equatable, Sendable {
    public var id: String
    public var title: String
    public var kind: DocumentKind
    public var folder: String?
    public var pageCount: Int
    public var opened: Date
    public var modified: Date
}
