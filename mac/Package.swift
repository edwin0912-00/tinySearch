// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "tinySearch",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "tinySearch", targets: ["TinySearch"])],
    targets: [
        .executableTarget(
            name: "TinySearch",
            path: ".",
            exclude: ["build.sh"],
            sources: ["TinySearch.swift"]
        )
    ]
)
