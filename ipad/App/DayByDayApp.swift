import SwiftUI
import DesignSystem
import NotesCore
import NotesUI

/// AppShell: Start, Navigation, Einstellungen. Version 1 enthält den Bereich „Notizen“.
@main
struct DayByDayApp: App {
    @StateObject private var model = AppModel()

    init() {
        UserDefaults.standard.register(defaults: ["nurPencil": true])
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .tint(Color.dbdFocus)
        }
    }
}

/// Legt beim Start die Bibliothek im Dokumentordner der App an (sichtbar unter „Auf meinem iPad › Day by Day“).
final class AppModel: ObservableObject {
    let store: LibraryStore?
    let status: String

    init() {
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        do {
            store = try LibraryStore(root: documents)
            status = "Deine Notizen liegen in der Dateien-App unter „Auf meinem iPad › Day by Day“."
        } catch {
            store = nil
            status = "Die Bibliothek ließ sich nicht anlegen: \(error.localizedDescription)"
        }
    }
}

enum Bereich: Hashable {
    case notizen, einstellungen
}

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @State private var auswahl: Bereich? = .notizen

    var body: some View {
        NavigationSplitView {
            List(selection: $auswahl) {
                NavigationLink(value: Bereich.notizen) {
                    Label("Notizen", systemImage: "doc.richtext")
                }
                NavigationLink(value: Bereich.einstellungen) {
                    Label("Einstellungen", systemImage: "gearshape")
                }
            }
            .navigationTitle("Day by Day")
        } detail: {
            switch auswahl {
            case .einstellungen:
                NavigationStack { EinstellungenView() }
            default:
                NavigationStack {
                    if let store = model.store {
                        LibraryView(store: store)
                    } else {
                        ContentUnavailableView("Bibliothek nicht verfügbar", systemImage: "exclamationmark.triangle",
                                               description: Text(model.status))
                    }
                }
            }
        }
    }
}

struct EinstellungenView: View {
    @EnvironmentObject private var model: AppModel
    @AppStorage("nurPencil") private var nurPencil = true

    var body: some View {
        Form {
            Section("Schreiben") {
                Toggle("Nur der Pencil schreibt", isOn: $nurPencil)
                Text(nurPencil
                     ? "Mit dem Finger blätterst und zoomst du, mit dem Pencil schreibst du."
                     : "Auch der Finger schreibt. Blättern dann mit zwei Fingern.")
                    .font(.footnote)
                    .foregroundStyle(Color.dbdMuted)
            }
            Section("Bedienung") {
                LabeledContent("Rückgängig", value: "mit zwei Fingern tippen")
                LabeledContent("Wiederholen", value: "mit drei Fingern tippen")
                LabeledContent("Radierer an/aus", value: "Pencil zweimal antippen")
            }
            Section("Speicherort") {
                Text(model.status)
            }
            Section("Über diesen Stand") {
                LabeledContent("Version", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "–")
                Text("Etappe 1: Schreiben. Ordner, Seitenübersicht, Export und die tägliche Sicherung folgen in den nächsten Etappen.")
                    .foregroundStyle(Color.dbdMuted)
            }
            Section("Wichtig beim Aktualisieren") {
                Text("Neue Stände immer über die vorhandene App installieren. Wer die App löscht, löscht alle Notizen darin.")
            }
        }
        .navigationTitle("Einstellungen")
    }
}
