// swift-tools-version: 5.10
// NotesCore: Datenmodell, Speicherung, Prüfsummen – ohne Oberfläche, mit `swift test` auf dem Mac testbar.
import PackageDescription

let package = Package(
    name: "NotesCore",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [
        .library(name: "NotesCore", targets: ["NotesCore"])
    ],
    targets: [
        .target(name: "NotesCore"),
        .testTarget(name: "NotesCoreTests", dependencies: ["NotesCore"])
    ]
)
