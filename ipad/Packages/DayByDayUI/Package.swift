// swift-tools-version: 5.10
// DayByDayUI: DesignSystem (Farben, Schriften, Bausteine) und NotesUI (Bibliothek, Schreibansicht, Seiten).
import PackageDescription

let package = Package(
    name: "DayByDayUI",
    platforms: [.iOS("18.0")],
    products: [
        .library(name: "DesignSystem", targets: ["DesignSystem"]),
        .library(name: "NotesUI", targets: ["NotesUI"])
    ],
    dependencies: [
        .package(path: "../NotesCore")
    ],
    targets: [
        .target(name: "DesignSystem"),
        .target(name: "NotesUI", dependencies: ["DesignSystem", .product(name: "NotesCore", package: "NotesCore")])
    ]
)
