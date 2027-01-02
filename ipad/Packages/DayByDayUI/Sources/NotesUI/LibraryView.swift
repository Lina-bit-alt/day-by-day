import SwiftUI
import PDFKit
import PencilKit
import UniformTypeIdentifiers
import DesignSystem
import NotesCore

/// Die Bibliothek: alle Dokumente als Karten, PDF importieren, neues Notizbuch, öffnen.
public struct LibraryView: View {
    private let store: LibraryStore
    @State private var documents: [NoteDocument] = []
    @State private var importing = false
    @State private var opened: NoteDocument?
    @State private var renaming: NoteDocument?
    @State private var newTitle = ""
    @State private var message: String?
    @State private var busy = false

    public init(store: LibraryStore) {
        self.store = store
    }

    private let columns = [GridItem(.adaptive(minimum: 170, maximum: 230), spacing: 24)]

    public var body: some View {
        ScrollView {
            LazyVGrid(columns: columns, spacing: 28) {
                ForEach(documents) { doc in
                    Button { opened = doc } label: {
                        DocumentCard(document: doc, store: store)
                    }
                    .buttonStyle(.plain)
                    .contextMenu {
                        Button {
                            newTitle = doc.title
                            renaming = doc
                        } label: { Label("Umbenennen", systemImage: "pencil") }
                        Button(role: .destructive) {
                            moveToTrash(doc)
                        } label: { Label("In den Papierkorb", systemImage: "trash") }
                    }
                }
            }
            .padding(28)
        }
        .background(Color.dbdBackground)
        .overlay {
            if documents.isEmpty && !busy {
                ContentUnavailableView {
                    Label("Noch keine Notizen", systemImage: "doc.richtext")
                } description: {
                    Text("Importiere ein PDF (zum Beispiel Vorlesungsfolien) oder lege ein Notizbuch an.")
                } actions: {
                    Button("PDF importieren") { importing = true }
                        .buttonStyle(DBDButtonStyle(.primary))
                }
            }
            if busy { ProgressView("Wird importiert …") }
        }
        .navigationTitle("Notizen")
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                Menu {
                    ForEach([TemplateKind.lined, .grid, .dotted, .blank], id: \.self) { kind in
                        Button(kind.title) { newNotebook(kind) }
                    }
                } label: {
                    Label("Neues Notizbuch", systemImage: "book.closed")
                }
                Button { importing = true } label: {
                    Label("PDF importieren", systemImage: "square.and.arrow.down")
                }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.pdf], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): importPDFs(urls)
            case .failure(let error): message = "Import abgebrochen: \(error.localizedDescription)"
            }
        }
        .fullScreenCover(item: $opened, onDismiss: reload) { doc in
            EditorScreen(store: store, documentID: doc.id)
                .ignoresSafeArea()
        }
        .alert("Umbenennen", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField("Titel", text: $newTitle)
            Button("Abbrechen", role: .cancel) { renaming = nil }
            Button("Sichern") { rename() }
        }
        .alert("Hinweis", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK") { message = nil }
        } message: {
            Text(message ?? "")
        }
        .onAppear(perform: reload)
    }

    private func reload() {
        let result = store.loadAll()
        documents = result.documents
        let damaged = result.problems.compactMap { problem -> String? in
            if case .damaged(_, let movedTo) = problem { return movedTo }
            return nil
        }
        if !damaged.isEmpty {
            message = "Ein Dokument war beschädigt und wurde in den Ordner „Beiseitegelegt“ verschoben (nicht gelöscht): \(damaged.joined(separator: ", "))"
        }
    }

    private func newNotebook(_ kind: TemplateKind) {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.dateFormat = "d. MMMM"
        var doc = NoteDocument(title: "Notizbuch \(formatter.string(from: Date()))", kind: .notebook)
        doc.pages = [NoteDocument.templatePage(PageTemplate(kind: kind))]
        do {
            try store.save(doc)
            reload()
            opened = doc
        } catch {
            message = "Das Notizbuch ließ sich nicht anlegen: \(error.localizedDescription)"
        }
    }

    private func importPDFs(_ urls: [URL]) {
        busy = true
        var failures: [String] = []
        var last: NoteDocument?
        for url in urls {
            let access = url.startAccessingSecurityScopedResource()
            defer { if access { url.stopAccessingSecurityScopedResource() } }
            let name = url.deletingPathExtension().lastPathComponent
            guard let source = PDFDocument(url: url), source.pageCount > 0 else {
                failures.append("„\(name)“ ließ sich nicht als PDF öffnen.")
                continue
            }
            if source.isLocked {
                failures.append("„\(name)“ ist mit einem Passwort geschützt. Das geht in dieser Version noch nicht.")
                continue
            }
            let id = NoteID.make("d")
            do {
                let checksum = try store.importOriginal(from: url, documentID: id)
                var pages: [Page] = []
                for i in 0..<source.pageCount {
                    let size = source.page(at: i)?.displaySize ?? PaperSize.a4.points
                    pages.append(Page(source: .pdf(index: i), size: size))
                }
                var doc = NoteDocument(id: id, title: name, kind: .pdf, pages: pages, originalChecksum: checksum)
                doc.category = .vorlesungsfolien
                try store.save(doc)
                last = doc
            } catch {
                failures.append("„\(name)“ konnte nicht importiert werden: \(error.localizedDescription)")
            }
        }
        busy = false
        reload()
        if !failures.isEmpty {
            message = failures.joined(separator: "\n")
        } else if urls.count == 1, let last {
            opened = last
        }
    }

    private func rename() {
        guard var doc = renaming else { return }
        let title = newTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        renaming = nil
        guard !title.isEmpty, let current = try? store.load(doc.id) else { return }
        doc = current
        doc.title = title
        doc.modified = Date()
        do {
            try store.save(doc)
            reload()
        } catch {
            message = "Umbenennen fehlgeschlagen: \(error.localizedDescription)"
        }
    }

    private func moveToTrash(_ doc: NoteDocument) {
        do {
            try store.moveToTrash(doc.id)
            reload()
        } catch {
            message = "Das Dokument ließ sich nicht in den Papierkorb legen: \(error.localizedDescription)"
        }
    }
}

extension TemplateKind {
    var title: String {
        switch self {
        case .lined: return "Liniert"
        case .grid: return "Kariert"
        case .dotted: return "Gepunktet"
        case .blank: return "Leer"
        }
    }
}

/// Karte in der Bibliothek: Vorschau der ersten Seite mit Handschrift, Titel, Seitenzahl.
struct DocumentCard: View {
    let document: NoteDocument
    let store: LibraryStore
    @State private var preview: UIImage?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ZStack {
                RoundedRectangle(cornerRadius: 10).fill(Color.white)
                if let preview {
                    Image(uiImage: preview)
                        .resizable()
                        .scaledToFit()
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                } else {
                    Image(systemName: document.kind == .pdf ? "doc.richtext" : "book.closed")
                        .font(.largeTitle)
                        .foregroundStyle(Color.dbdMuted)
                }
            }
            .aspectRatio(0.72, contentMode: .fit)
            .shadow(color: .black.opacity(0.12), radius: 8, y: 3)
            Text(document.title)
                .font(.headline)
                .foregroundStyle(Color.dbdText)
                .lineLimit(2)
            Text("\(document.pages.filter { !$0.deleted }.count) Seiten")
                .font(.caption)
                .foregroundStyle(Color.dbdMuted)
        }
        .task(id: document.modified) { await loadPreview() }
    }

    private func loadPreview() async {
        let doc = document
        let store = self.store
        let image: UIImage? = await Task.detached(priority: .utility) {
            guard let first = doc.pages.first(where: { !$0.deleted }) else { return nil }
            let page: PDFPage
            switch first.source {
            case .pdf(let index):
                guard let original = PDFDocument(url: store.originalPDF(doc.id)), let p = original.page(at: index) else { return nil }
                page = p
            case .template(let template):
                page = TemplatePDFPage(template: template, size: first.size)
            }
            let size = page.displaySize
            let width: CGFloat = 260
            let base = page.image(region: CGRect(origin: .zero, size: size), width: width, scale: 2)
            guard let data = store.loadDrawing(document: doc.id, page: first.id),
                  let drawing = try? PKDrawing(data: data), !drawing.strokes.isEmpty else { return base }
            var ink = UIImage()
            UITraitCollection(userInterfaceStyle: .light).performAsCurrent {
                ink = drawing.image(from: CGRect(origin: .zero, size: size), scale: width / size.width * 2)
            }
            let format = UIGraphicsImageRendererFormat()
            format.scale = 2
            return UIGraphicsImageRenderer(size: base.size, format: format).image { _ in
                base.draw(in: CGRect(origin: .zero, size: base.size))
                ink.draw(in: CGRect(origin: .zero, size: base.size))
            }
        }.value
        preview = image
    }
}

/// Die Schreibansicht als Vollbild.
struct EditorScreen: UIViewControllerRepresentable {
    let store: LibraryStore
    let documentID: String
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> EditorViewController {
        let vc = EditorViewController(store: store, documentID: documentID)
        vc.onClose = { dismiss() }
        return vc
    }

    func updateUIViewController(_ controller: EditorViewController, context: Context) {}
}
