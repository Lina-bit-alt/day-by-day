import SwiftUI
import DesignSystem
import NotesCore

/// AppShell: Start, Navigation, Einstellungen.
/// In diesem Stand enthält der Bereich „Notizen“ nur den Versuchsstand; die Bibliothek folgt mit Etappe 1.
@main
struct DayByDayApp: App {
    @StateObject private var model = AppModel()
    @StateObject private var ergebnisse = Ergebnisse()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .environmentObject(ergebnisse)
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
            status = "Bibliothek angelegt unter „Auf meinem iPad › Day by Day“."
        } catch {
            store = nil
            status = "Die Bibliothek ließ sich nicht anlegen: \(error.localizedDescription)"
        }
    }
}

enum Bereich: Hashable {
    case versuchsstand, einstellungen
}

struct RootView: View {
    @State private var auswahl: Bereich? = .versuchsstand

    var body: some View {
        NavigationSplitView {
            List(selection: $auswahl) {
                Section("Notizen") {
                    NavigationLink(value: Bereich.versuchsstand) {
                        Label("Versuchsstand", systemImage: "testtube.2")
                    }
                }
                Section {
                    NavigationLink(value: Bereich.einstellungen) {
                        Label("Einstellungen", systemImage: "gearshape")
                    }
                }
            }
            .navigationTitle("Day by Day")
        } detail: {
            switch auswahl {
            case .einstellungen:
                NavigationStack { EinstellungenView() }
            default:
                NavigationStack { VersuchsstandView() }
            }
        }
    }
}

struct EinstellungenView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Form {
            Section("Speicherort") {
                Text(model.status)
            }
            Section("Über diesen Stand") {
                LabeledContent("Version", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "–")
                Text("Gerüst der iPad-App mit Versuchsstand. Noch nicht für echte Mitschriften gedacht: Die Bibliothek, das Speichern von Notizen und die Sicherung kommen mit den nächsten Etappen.")
                    .foregroundStyle(Color.dbdMuted)
            }
            Section("Wichtig beim Aktualisieren") {
                Text("Neue Stände immer über die vorhandene App installieren. Wer die App löscht, löscht alle Daten darin.")
            }
        }
        .navigationTitle("Einstellungen")
    }
}
