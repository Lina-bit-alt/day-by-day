import UIKit
import PencilKit
import DesignSystem

enum ToolKind: String, CaseIterable {
    case ballpoint, fountain, fineliner, pencil, marker, eraser, lasso

    var title: String {
        switch self {
        case .ballpoint: return "Kugelschreiber"
        case .fountain: return "Füller"
        case .fineliner: return "Fineliner"
        case .pencil: return "Bleistift"
        case .marker: return "Marker"
        case .eraser: return "Radierer"
        case .lasso: return "Lasso"
        }
    }

    var symbol: String {
        switch self {
        case .ballpoint: return "pencil.tip"
        case .fountain: return "paintbrush.pointed"
        case .fineliner: return "pencil.line"
        case .pencil: return "pencil"
        case .marker: return "highlighter"
        case .eraser: return "eraser"
        case .lasso: return "lasso"
        }
    }

    var pen: PenKind? {
        switch self {
        case .ballpoint: return .ballpoint
        case .fountain: return .fountain
        case .fineliner: return .fineliner
        case .pencil: return .pencil
        case .marker: return .marker
        case .eraser, .lasso: return nil
        }
    }

    /// Drei Stärken je Stift, in Seitenpunkten.
    var widths: [CGFloat] {
        switch self {
        case .ballpoint: return [1.0, 1.8, 3.0]
        case .fountain: return [1.4, 2.4, 3.8]
        case .fineliner: return [0.9, 1.5, 2.4]
        case .pencil: return [2.4, 3.4, 5.0]
        case .marker: return [10, 16, 24]
        case .eraser: return [8, 16, 30]
        case .lasso: return []
        }
    }
}

enum EraserMode: String, CaseIterable {
    case stroke, precise, markerOnly

    var title: String {
        switch self {
        case .stroke: return "Ganze Striche"
        case .precise: return "Genau (nur was du berührst)"
        case .markerOnly: return "Nur Marker"
        }
    }
}

struct InkColor {
    let name: String
    let rgb: UInt32
    var color: UIColor { UIColor(rgb: rgb) }

    static let pens: [InkColor] = [
        InkColor(name: "Schwarz", rgb: 0x252422), InkColor(name: "Blau", rgb: 0x2F5D9E),
        InkColor(name: "Rot", rgb: 0xC0392B), InkColor(name: "Grün", rgb: 0x2E7D4F),
        InkColor(name: "Lila", rgb: 0x7B4B94), InkColor(name: "Orange", rgb: 0xD9822B),
        InkColor(name: "Grau", rgb: 0x8A8580)
    ]
    static let markers: [InkColor] = [
        InkColor(name: "Gelb", rgb: 0xF6E27A), InkColor(name: "Grün", rgb: 0xB8E0A0),
        InkColor(name: "Rosa", rgb: 0xF4B6C8), InkColor(name: "Blau", rgb: 0xA8D4F0),
        InkColor(name: "Orange", rgb: 0xF8C891), InkColor(name: "Lila", rgb: 0xD7C2EC)
    ]
}

/// Das gewählte Werkzeug mit Farbe und Stärke je Stift. Wird auf dem iPad gemerkt.
final class ToolState {
    private let defaults = UserDefaults.standard
    private(set) var kind: ToolKind
    private(set) var lastInkKind: ToolKind
    private var colors: [String: UInt32]
    private var widthIndex: [String: Int]
    var eraserMode: EraserMode { didSet { save() } }

    init() {
        kind = ToolKind(rawValue: defaults.string(forKey: "werkzeug.art") ?? "") ?? .ballpoint
        lastInkKind = ToolKind(rawValue: defaults.string(forKey: "werkzeug.letzterStift") ?? "") ?? .ballpoint
        colors = (defaults.dictionary(forKey: "werkzeug.farben") as? [String: UInt32]) ?? [:]
        widthIndex = (defaults.dictionary(forKey: "werkzeug.staerken") as? [String: Int]) ?? [:]
        eraserMode = EraserMode(rawValue: defaults.string(forKey: "werkzeug.radierer") ?? "") ?? .stroke
    }

    func select(_ new: ToolKind) {
        if new.pen != nil { lastInkKind = new }
        kind = new
        save()
    }

    func color(for tool: ToolKind) -> UInt32 {
        if let c = colors[tool.rawValue] { return c }
        return tool == .marker ? InkColor.markers[0].rgb : InkColor.pens[0].rgb
    }

    func setColor(_ rgb: UInt32, for tool: ToolKind) {
        colors[tool.rawValue] = rgb
        save()
    }

    func widthIndex(for tool: ToolKind) -> Int { min(2, max(0, widthIndex[tool.rawValue] ?? 1)) }

    func setWidthIndex(_ i: Int, for tool: ToolKind) {
        widthIndex[tool.rawValue] = i
        save()
    }

    func width(for tool: ToolKind) -> CGFloat {
        let w = tool.widths
        return w.isEmpty ? 0 : w[widthIndex(for: tool)]
    }

    /// Das PencilKit-Werkzeug. `scale` vergrößert Stift und Radierer (für das Zoomfenster),
    /// damit der Strich auf der Seite immer gleich kräftig ist.
    func pkTool(scale: CGFloat = 1) -> PKTool {
        switch kind {
        case .eraser:
            switch eraserMode {
            case .stroke: return PKEraserTool(.vector)
            case .precise: return PKEraserTool(.bitmap, width: width(for: .eraser) * scale)
            case .markerOnly: return PKEraserTool(.vector)
            }
        case .lasso:
            return PKLassoTool()
        default:
            let pen = kind.pen ?? .ballpoint
            return pen.tool(color: UIColor(rgb: color(for: kind)), width: width(for: kind) * scale)
        }
    }

    var isMarkerOnlyEraser: Bool { kind == .eraser && eraserMode == .markerOnly }
    var isInking: Bool { kind.pen != nil }

    private func save() {
        defaults.set(kind.rawValue, forKey: "werkzeug.art")
        defaults.set(lastInkKind.rawValue, forKey: "werkzeug.letzterStift")
        defaults.set(colors, forKey: "werkzeug.farben")
        defaults.set(widthIndex, forKey: "werkzeug.staerken")
        defaults.set(eraserMode.rawValue, forKey: "werkzeug.radierer")
    }
}
