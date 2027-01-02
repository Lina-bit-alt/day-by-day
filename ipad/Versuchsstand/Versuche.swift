import SwiftUI
import UIKit
import DesignSystem

/// Die fünf Prüfungen aus Etappe 0 (technische Risiken).
enum Versuch: String, CaseIterable, Identifiable, Hashable {
    case zoom, zoomFenster, marker, grossesSkript, strichzeit

    var id: String { rawValue }

    var titel: String {
        switch self {
        case .zoom: return "1 · Schärfe beim Zoomen"
        case .zoomFenster: return "2 · Zoomfenster"
        case .marker: return "3 · Nur Marker radieren"
        case .grossesSkript: return "4 · Skript mit 300 Seiten"
        case .strichzeit: return "5 · Uhrzeit je Strich"
        }
    }

    var symbol: String {
        switch self {
        case .zoom: return "plus.magnifyingglass"
        case .zoomFenster: return "rectangle.bottomhalf.inset.filled"
        case .marker: return "highlighter"
        case .grossesSkript: return "doc.on.doc"
        case .strichzeit: return "clock"
        }
    }

    var schritte: [String] {
        switch self {
        case .zoom:
            return ["Es gibt zwei Varianten: A ist die eigene Lösung, B nutzt Apples PDF-Anzeige (PDFKit). Oben links umschalten.",
                    "In beiden: ein paar Wörter schreiben, dann mit zwei Fingern mehrmals rein- und rauszoomen (auch bis 400 %).",
                    "Der Zähler „Ruckler“ zählt spürbare Hänger je Variante. Mit ↺ setzt du ihn zurück.",
                    "Achte auf Schärfe von Text, feinen Linien und Handschrift – und schreib in die Notiz, welche Variante sich besser anfühlt."]
        case .zoomFenster:
            return ["Der violette Rahmen auf der Seite zeigt, welcher Ausschnitt unten im Zoomfenster vergrößert ist.",
                    "Schreibe im Zoomfenster mehrere Wörter. Die Stiftstärke auf der Seite bleibt jetzt gleich, egal wie stark vergrößert ist.",
                    "Zwei Finger auseinander/zusammen: Vergrößerung ändern. Ein oder zwei Finger ziehen: Ausschnitt verschieben.",
                    "Schreibst du ins rechte Viertel, rückt der Rahmen ein Stück weiter. ↵ springt in die Zeile unter deiner Schrift, immer ganz links am Seitenrand. Am Zeilenende passiert das von selbst."]
        case .marker:
            return ["Auf der Seite steht Beispielschrift mit gelben Markierungen.",
                    "Wähle „Nur Marker radieren“ und fahre mit dem Pencil über Markierungen und Schrift.",
                    "Probiere zum Vergleich die beiden normalen Radierer.",
                    "Du kannst auch selbst schreiben und markieren und es erneut versuchen."]
        case .grossesSkript:
            return ["Warte, bis das Test-PDF mit 300 Seiten erzeugt ist (einige Sekunden).",
                    "Variante A: Ziehe am Rollbalken rechts weit nach unten (z. B. auf Seite 200). Wie lange dauert es, bis die Seite scharf ist?",
                    "Dasselbe in Variante B (Apples PDF-Anzeige, oben umschalten).",
                    "In beiden auf ein paar Seiten schreiben, weiterblättern, zurückblättern: Ist die Schrift noch da? Dann „Automatisch blättern“ einmal durchlaufen lassen."]
        case .strichzeit:
            return ["Schreibe einen Strich auf die Seite und tippe auf „Prüfen“.",
                    "Wähle das Lasso, kreise den Strich ein und dupliziere oder verschiebe ihn über das Menü.",
                    "Tippe noch einmal auf „Prüfen“."]
        }
    }

    var frage: String {
        switch self {
        case .zoom: return "Welche Variante zoomt flüssiger? Bleiben Text, Linien und Handschrift bei 400 % scharf?"
        case .zoomFenster: return "Bleibt die Schrift auf der Seite gleich kräftig? Lässt sich der Ausschnitt gut verschieben und angenehm schreiben?"
        case .marker: return "Verschwinden nur die Markierungen, während die Schrift vollständig bleibt?"
        case .grossesSkript: return "Wie schnell wird eine weit entfernte Seite scharf – in A und in B? Läuft alles ohne Absturz?"
        case .strichzeit: return "Zeigt die Prüfung überall ✓ (Uhrzeit erhalten)?"
        }
    }
}

enum Bewertung: String, Codable, CaseIterable {
    case offen = "Offen"
    case klappt = "Klappt"
    case teilweise = "Teilweise"
    case klapptNicht = "Klappt nicht"
}

/// Ergebnisse der Prüfungen. Bleiben auf dem iPad gespeichert, bis du sie kopiert hast.
final class Ergebnisse: ObservableObject {
    @Published var bewertung: [String: Bewertung] = [:] { didSet { speichern() } }
    @Published var notiz: [String: String] = [:] { didSet { speichern() } }
    @Published var messwert: [String: String] = [:] { didSet { speichern() } }

    private let key = "versuchsstand.ergebnisse.v1"
    private var laden = false

    private struct Gespeichert: Codable {
        var bewertung: [String: Bewertung]
        var notiz: [String: String]
        var messwert: [String: String]
    }

    init() {
        laden = true
        if let data = UserDefaults.standard.data(forKey: key),
           let g = try? JSONDecoder().decode(Gespeichert.self, from: data) {
            bewertung = g.bewertung
            notiz = g.notiz
            messwert = g.messwert
        }
        laden = false
    }

    private func speichern() {
        guard !laden else { return }
        let g = Gespeichert(bewertung: bewertung, notiz: notiz, messwert: messwert)
        if let data = try? JSONEncoder().encode(g) { UserDefaults.standard.set(data, forKey: key) }
    }

    func zusammenfassung() -> String {
        var system = utsname()
        uname(&system)
        let modell = withUnsafePointer(to: &system.machine) { ptr in
            ptr.withMemoryRebound(to: CChar.self, capacity: 1) { String(cString: $0) }
        }
        var zeilen = ["Day by Day iPad – Versuchsstand",
                      "Gerät: \(modell), iPadOS \(UIDevice.current.systemVersion)",
                      "App-Stand: \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?")",
                      ""]
        for v in Versuch.allCases {
            zeilen.append("\(v.titel): \((bewertung[v.rawValue] ?? .offen).rawValue)")
            if let m = messwert[v.rawValue], !m.isEmpty { zeilen.append("   Messwert: \(m)") }
            if let n = notiz[v.rawValue], !n.isEmpty { zeilen.append("   Notiz: \(n)") }
        }
        return zeilen.joined(separator: "\n")
    }
}

struct VersuchsstandView: View {
    @EnvironmentObject private var ergebnisse: Ergebnisse

    var body: some View {
        List {
            Section {
                Text("Hier prüfst du auf deinem iPad die fünf technischen Risiken aus dem Plan. Jede Prüfung hat eine kurze Anleitung. Am Ende kopierst du das Ergebnis und schickst es mir.")
                    .foregroundStyle(Color.dbdMuted)
            }
            Section("Prüfungen") {
                ForEach(Versuch.allCases) { v in
                    NavigationLink(value: v) {
                        HStack(spacing: 14) {
                            Image(systemName: v.symbol)
                                .frame(width: 30)
                                .foregroundStyle(Color.dbdFocus)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(v.titel).font(.headline)
                                Text(v.frage).font(.subheadline).foregroundStyle(Color.dbdMuted).lineLimit(2)
                            }
                            Spacer()
                            Text((ergebnisse.bewertung[v.rawValue] ?? .offen).rawValue)
                                .font(.caption.weight(.semibold))
                                .padding(.horizontal, 10).padding(.vertical, 4)
                                .background(Color.dbdSoft, in: Capsule())
                        }
                        .frame(minHeight: dbdMinTouch)
                    }
                }
            }
            Section {
                NavigationLink {
                    ErgebnisView()
                } label: {
                    Label("Ergebnis zusammenstellen und kopieren", systemImage: "doc.on.clipboard")
                }
            }
        }
        .navigationTitle("Versuchsstand")
        .navigationDestination(for: Versuch.self) { v in
            VersuchDetailView(versuch: v)
        }
    }
}

struct VersuchDetailView: View {
    let versuch: Versuch
    @EnvironmentObject private var ergebnisse: Ergebnisse
    @State private var anleitungOffen = true

    var body: some View {
        VStack(spacing: 0) {
            DisclosureGroup(isExpanded: $anleitungOffen) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(versuch.schritte.enumerated()), id: \.offset) { item in
                        Text("\(item.offset + 1). \(item.element)")
                    }
                    Text("Worauf achten: \(versuch.frage)")
                        .foregroundStyle(Color.dbdMuted)
                        .padding(.top, 4)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 6)
            } label: {
                Text("Anleitung").font(.headline)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
            .background(Color.dbdSurface)

            testView
                .frame(maxWidth: .infinity, maxHeight: .infinity)

            HStack(spacing: 14) {
                Picker("Bewertung", selection: Binding(
                    get: { ergebnisse.bewertung[versuch.rawValue] ?? .offen },
                    set: { ergebnisse.bewertung[versuch.rawValue] = $0 })) {
                    ForEach(Bewertung.allCases, id: \.self) { b in Text(b.rawValue).tag(b) }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 460)
                TextField("Notiz (optional)", text: Binding(
                    get: { ergebnisse.notiz[versuch.rawValue] ?? "" },
                    set: { ergebnisse.notiz[versuch.rawValue] = $0 }))
                    .textFieldStyle(.roundedBorder)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
            .background(Color.dbdSurface)
        }
        .navigationTitle(versuch.titel)
        .navigationBarTitleDisplayMode(.inline)
    }

    @ViewBuilder private var testView: some View {
        switch versuch {
        case .zoom:
            ControllerView { () -> ZoomTestViewController in
                let vc = ZoomTestViewController()
                let speicher = ergebnisse
                vc.onMeasure = { [weak speicher] wert in speicher?.messwert[Versuch.zoom.rawValue] = wert }
                return vc
            }
        case .zoomFenster:
            ControllerView { ZoomWindowTestViewController() }
        case .marker:
            ControllerView { MarkerTestViewController() }
        case .grossesSkript:
            ControllerView { () -> BigScriptTestViewController in
                let vc = BigScriptTestViewController()
                let speicher = ergebnisse
                vc.onPeak = { [weak speicher] wert in speicher?.messwert[Versuch.grossesSkript.rawValue] = wert }
                return vc
            }
        case .strichzeit:
            ControllerView { StrokeTimeTestViewController() }
        }
    }
}

/// Bettet einen UIKit-Bildschirm in SwiftUI ein.
struct ControllerView<C: UIViewController>: UIViewControllerRepresentable {
    let make: () -> C
    init(_ make: @escaping () -> C) { self.make = make }
    func makeUIViewController(context: Context) -> C { make() }
    func updateUIViewController(_ controller: C, context: Context) {}
}

struct ErgebnisView: View {
    @EnvironmentObject private var ergebnisse: Ergebnisse
    @State private var kopiert = false

    var body: some View {
        let text = ergebnisse.zusammenfassung()
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Kopiere diesen Text und füge ihn im Chat ein. Er enthält keine persönlichen Daten außer dem iPad-Modell.")
                    .foregroundStyle(Color.dbdMuted)
                Text(text)
                    .font(.system(.body, design: .monospaced))
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(16)
                    .background(Color.dbdSurface, in: RoundedRectangle(cornerRadius: DBDRadius.panel))
                HStack(spacing: 12) {
                    Button {
                        UIPasteboard.general.string = text
                        kopiert = true
                    } label: {
                        Label(kopiert ? "Kopiert" : "Kopieren", systemImage: kopiert ? "checkmark" : "doc.on.doc")
                    }
                    .buttonStyle(DBDButtonStyle(.primary))
                    ShareLink(item: text) {
                        Label("Teilen", systemImage: "square.and.arrow.up")
                    }
                    .buttonStyle(DBDButtonStyle(.light))
                }
            }
            .padding(24)
        }
        .background(Color.dbdBackground)
        .navigationTitle("Ergebnis")
    }
}
