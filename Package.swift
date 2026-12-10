// swift-tools-version:5.3
import PackageDescription

let package = Package(
    name: "WebRTC",
    platforms: [.iOS(.v10), .macOS(.v10_11)],
    products: [
        .library(
            name: "WebRTC",
            targets: ["WebRTC"]),
    ],
    dependencies: [ ],
    targets: [
        .binaryTarget(
            name: "WebRTC",
            url: "https://github.com/alanchen/WebRTC/releases/download/159.0.0/WebRTC-M159.xcframework.zip",
            checksum: "de5f80bc0d720a0baf8b702017e765433bae4a259ed1bf163d2b2384a8adf8f7"
        ),
    ]
)
