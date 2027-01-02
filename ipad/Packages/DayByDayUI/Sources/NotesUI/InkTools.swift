import UIKit
import PencilKit
import Darwin
import DesignSystem

/// Die fünf Stiftarten der App, abgebildet auf PencilKits Tintenarten.
public enum PenKind: String, CaseIterable, Identifiable {
    case ballpoint, fountain, fineliner, pencil, marker
    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .ballpoint: return "Kugelschreiber"
        case .fountain: return "Füller"
        case .fineliner: return "Fineliner"
        case .pencil: return "Bleistift"
        case .marker: return "Marker"
        }
    }

    public var inkType: PKInk.InkType {
        switch self {
        case .ballpoint: return .pen
        case .fountain: return .fountainPen
        case .fineliner: return .monoline
        case .pencil: return .pencil
        case .marker: return .marker
        }
    }

    public func tool(color: UIColor, width: CGFloat) -> PKInkingTool {
        PKInkingTool(inkType, color: color, width: width)
    }
}

/// Radierer, der nur Marker-Striche trifft. PencilKits eigener Radierer unterscheidet nicht nach Stiftart,
/// deshalb wertet dieser Radierer die Stiftbewegung selbst aus.
public final class MarkerOnlyEraser: NSObject {
    private weak var canvas: PKCanvasView?
    private let pan = UIPanGestureRecognizer()
    /// Radius auf dem Bildschirm in Punkten.
    public var radius: CGFloat = 12
    public var onErase: (() -> Void)?
    private var drawingBefore: PKDrawing?

    public var isActive = false {
        didSet {
            pan.isEnabled = isActive
            canvas?.drawingGestureRecognizer.isEnabled = !isActive
        }
    }

    public init(canvas: PKCanvasView) {
        self.canvas = canvas
        super.init()
        pan.addTarget(self, action: #selector(handle(_:)))
        pan.maximumNumberOfTouches = 1
        pan.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.pencil.rawValue)]
        pan.isEnabled = false
        canvas.addGestureRecognizer(pan)
    }

    /// Auch mit dem Finger radieren (wenn „Nur Pencil schreibt“ aus ist).
    public func allowFinger(_ allow: Bool) {
        var types = [NSNumber(value: UITouch.TouchType.pencil.rawValue)]
        if allow { types.append(NSNumber(value: UITouch.TouchType.direct.rawValue)) }
        pan.allowedTouchTypes = types
    }

    @objc private func handle(_ gesture: UIPanGestureRecognizer) {
        guard let canvas else { return }
        if gesture.state == .began { drawingBefore = canvas.drawing }
        let location = gesture.location(in: canvas)
        let zoom = max(canvas.zoomScale, 0.01)
        let point = CGPoint(x: location.x / zoom, y: location.y / zoom)
        let reach = radius / zoom
        var drawing = canvas.drawing
        let before = drawing.strokes.count
        drawing.strokes.removeAll { stroke in
            Self.markerStroke(stroke, isHitAt: point, reach: reach)
        }
        if drawing.strokes.count != before {
            canvas.drawing = drawing
            onErase?()
        }
        if gesture.state == .ended || gesture.state == .cancelled, let old = drawingBefore, old != canvas.drawing {
            canvas.undoManager?.registerUndo(withTarget: canvas) { target in
                target.drawing = old
            }
        }
    }

    static func markerStroke(_ stroke: PKStroke, isHitAt point: CGPoint, reach: CGFloat) -> Bool {
        guard stroke.ink.inkType == .marker else { return false }
        guard stroke.renderBounds.insetBy(dx: -reach, dy: -reach).contains(point) else { return false }
        let t = stroke.transform
        let scale = sqrt(abs(t.a * t.d - t.b * t.c))
        for sample in stroke.path.interpolatedPoints(by: .distance(3)) {
            let p = sample.location.applying(t)
            let half = max(sample.size.width, sample.size.height) * scale / 2
            if hypot(p.x - point.x, p.y - point.y) <= reach + half { return true }
        }
        return false
    }
}

/// Überträgt Striche aus dem Zoomfenster verkleinert auf die Seite. Die Strichstärke schrumpft mit,
/// die Erstellungszeit jedes Strichs bleibt erhalten (sie gehört zum Pfad, nicht zur Lage).
public enum StrokeTransfer {
    public static func transfer(_ strokes: [PKStroke], windowWidth: CGFloat, into target: CGRect) -> [PKStroke] {
        let s = target.width / max(windowWidth, 1)
        let t = CGAffineTransform(scaleX: s, y: s).concatenating(CGAffineTransform(translationX: target.minX, y: target.minY))
        return strokes.map { stroke in
            var copy = stroke
            copy.transform = stroke.transform.concatenating(t)
            return copy
        }
    }
}

/// Erzeugt Beispielstriche (Schreibschrift-Schleifen und Markierungen) für den Versuchsstand.
public enum DemoStrokes {
    public static func point(_ p: CGPoint, width: CGFloat, t: TimeInterval) -> PKStrokePoint {
        PKStrokePoint(location: p, timeOffset: t, size: CGSize(width: width, height: width),
                      opacity: 1, force: 1, azimuth: 0, altitude: .pi / 2)
    }

    /// Eine Zeile „Handschrift“ aus Schleifen, Wort für Wort ein Strich.
    public static func handwritingLine(origin: CGPoint, width: CGFloat, xHeight: CGFloat = 7,
                                       color: UIColor = UIColor(rgb: 0x252422), lineWidth: CGFloat = 1.6,
                                       seed: UInt64 = 1) -> [PKStroke] {
        var rng = SeededRandom(seed: seed)
        var strokes: [PKStroke] = []
        var x = origin.x
        while x < origin.x + width - xHeight * 2 {
            let wordWidth = min(xHeight * CGFloat(1.5 + rng.next() * 3.5), origin.x + width - x)
            let letters = max(2, Int(wordWidth / (xHeight * 0.66)))
            let adv = wordWidth / CGFloat(letters)
            var pts: [PKStrokePoint] = []
            var t: TimeInterval = 0
            for i in 0..<letters {
                let tall = rng.next() < 0.15
                let height = xHeight * (tall ? 2 : CGFloat(0.7 + rng.next() * 0.35))
                let loop = CGFloat([0.0, 0.05, 0.1, 0.16][Int(rng.next() * 3.99)])
                for k in 1...10 {
                    let a = CGFloat(k) / 10 * .pi * 2
                    let px = x + CGFloat(i) * adv + adv * a / (.pi * 2) - loop * adv * 2 * sin(a)
                    let py = origin.y - height * (1 - cos(a)) / 2
                    pts.append(point(CGPoint(x: px + (origin.y - py) * 0.28, y: py), width: lineWidth, t: t))
                    t += 0.01
                }
            }
            let ink = PKInk(.pen, color: color)
            strokes.append(PKStroke(ink: ink, path: PKStrokePath(controlPoints: pts, creationDate: Date())))
            x += wordWidth + xHeight * 0.8
        }
        return strokes
    }

    public static func markerLine(from a: CGPoint, to b: CGPoint, color: UIColor = UIColor(rgb: 0xF6E27A),
                                  width: CGFloat = 14) -> PKStroke {
        let pts = (0...20).map { i -> PKStrokePoint in
            let f = CGFloat(i) / 20
            return point(CGPoint(x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f), width: width, t: Double(i) * 0.01)
        }
        return PKStroke(ink: PKInk(.marker, color: color), path: PKStrokePath(controlPoints: pts, creationDate: Date()))
    }
}

/// Kleiner Zufallsgenerator mit festem Startwert, damit Beispielstriche immer gleich aussehen.
public struct SeededRandom {
    private var state: UInt64
    public init(seed: UInt64) { state = seed &* 6364136223846793005 &+ 1442695040888963407 }
    public mutating func next() -> CGFloat {
        state = state &* 6364136223846793005 &+ 1442695040888963407
        return CGFloat((state >> 33) % 1_000_000) / 1_000_000
    }
}

/// Speicherverbrauch der App (wie ihn iPadOS für Abstürze wegen Speichermangels zählt).
public enum MemoryMeter {
    public static func footprintMB() -> Double {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let result = withUnsafeMutablePointer(to: &info) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { raw in
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), raw, &count)
            }
        }
        guard result == KERN_SUCCESS else { return 0 }
        return Double(info.phys_footprint) / 1_048_576
    }
}
