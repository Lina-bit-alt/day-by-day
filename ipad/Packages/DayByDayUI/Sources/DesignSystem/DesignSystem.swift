import SwiftUI
import UIKit

/// Farbwelt „Rosé“ aus der Mac-App. Alle Werte liegen hier zentral, damit später die Stile
/// Mist, Editorial und Schlicht dazukommen können. Papier und PDFs bleiben im dunklen Modus hell.
public enum DBDPalette {
    public static let background = dynamic(0xF7F0EF, 0x19171C)
    public static let surface = dynamic(0xFFFAF7, 0x242128)
    public static let text = dynamic(0x252422, 0xF1EAF1)
    public static let muted = dynamic(0x776865, 0xBCB0C0)
    public static let line = dynamic(0xE9DFDC, 0x403946)
    public static let soft = dynamic(0xEEE2E0, 0x302A34)
    public static let focus = dynamic(0x936087, 0xCE9FBD)
    public static let buttonDark = dynamic(0x272624, 0x80516F)
    public static let rose = dynamic(0xF0D2D8, 0x513645)
    public static let lilac = dynamic(0xE7D4EE, 0x463654)
    public static let yellow = dynamic(0xF4E3A8, 0x504525)
    public static let blue = dynamic(0xD8E6E9, 0x284556)
    public static let green = dynamic(0xDCE7CA, 0x324B3F)
    public static let peach = dynamic(0xF6DCC9, 0x573D2F)
    public static let stone = dynamic(0xE3DED9, 0x3B373E)
    /// Hintergrund hinter dem Papier in der Schreibansicht.
    public static let desk = dynamic(0xECE3E1, 0x131115)
    /// Papier bleibt immer hell.
    public static let paper = UIColor.white

    public static func dynamic(_ light: UInt32, _ dark: UInt32) -> UIColor {
        UIColor { traits in
            traits.userInterfaceStyle == .dark ? UIColor(rgb: dark) : UIColor(rgb: light)
        }
    }
}

public extension UIColor {
    convenience init(rgb: UInt32, alpha: CGFloat = 1) {
        self.init(red: CGFloat((rgb >> 16) & 0xFF) / 255,
                  green: CGFloat((rgb >> 8) & 0xFF) / 255,
                  blue: CGFloat(rgb & 0xFF) / 255,
                  alpha: alpha)
    }
}

public extension Color {
    static let dbdBackground = Color(uiColor: DBDPalette.background)
    static let dbdSurface = Color(uiColor: DBDPalette.surface)
    static let dbdText = Color(uiColor: DBDPalette.text)
    static let dbdMuted = Color(uiColor: DBDPalette.muted)
    static let dbdLine = Color(uiColor: DBDPalette.line)
    static let dbdSoft = Color(uiColor: DBDPalette.soft)
    static let dbdFocus = Color(uiColor: DBDPalette.focus)
    static let dbdButtonDark = Color(uiColor: DBDPalette.buttonDark)
    static let dbdRose = Color(uiColor: DBDPalette.rose)
    static let dbdDesk = Color(uiColor: DBDPalette.desk)
}

/// Schriften: Baskerville für Überschriften, Systemschrift für alles andere.
public enum DBDFont {
    public static func display(_ size: CGFloat) -> Font { .custom("Baskerville", size: size) }
    public static func uiDisplay(_ size: CGFloat) -> UIFont { UIFont(name: "Baskerville", size: size) ?? .systemFont(ofSize: size) }
}

public enum DBDRadius {
    public static let card: CGFloat = 22
    public static let panel: CGFloat = 18
    public static let button: CGFloat = 14
}

/// Mindestgröße für Bedienflächen.
public let dbdMinTouch: CGFloat = 44

/// Runder Knopf im Stil von Day by Day.
public struct DBDButtonStyle: ButtonStyle {
    public enum Kind { case primary, light }
    let kind: Kind
    public init(_ kind: Kind = .light) { self.kind = kind }

    public func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 15, weight: .semibold))
            .padding(.horizontal, 18)
            .frame(minHeight: dbdMinTouch)
            .foregroundStyle(kind == .primary ? Color.white : Color.dbdText)
            .background(kind == .primary ? Color.dbdButtonDark : Color.dbdSurface, in: Capsule())
            .overlay(Capsule().stroke(kind == .primary ? Color.clear : Color.dbdLine, lineWidth: 1))
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}

/// Fläche mit weichem Schatten und Panel-Radius.
public struct DBDPanel<Content: View>: View {
    let content: Content
    public init(@ViewBuilder content: () -> Content) { self.content = content() }
    public var body: some View {
        content
            .padding(18)
            .background(Color.dbdSurface, in: RoundedRectangle(cornerRadius: DBDRadius.panel, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: DBDRadius.panel, style: .continuous).stroke(Color.dbdLine, lineWidth: 1))
            .shadow(color: Color.black.opacity(0.05), radius: 16, y: 8)
    }
}
