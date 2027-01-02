// swift-tools-version:5.9
import PackageDescription
let package = Package(
    name: "demonlock",
    platforms: [.macOS(.v14)],
    dependencies: [
        .package(path: "../MacUtilsCore"),
        .package(url: "https://github.com/ml-explore/mlx-swift", exact: "0.33.1"),
    ],
    targets: [
        .target(name: "DemonlockCore", dependencies: ["MacUtilsCore"], path: "Sources/DemonlockCore",
            linkerSettings: [.linkedFramework("CoreWLAN"), .linkedFramework("CoreLocation"),
                             .linkedFramework("AppKit"), .linkedFramework("MapKit")]),
        // The model and everything that looks at the screen. Its own target, so that nothing root runs depends on it.
        .target(name: "ContentGuardEngine", dependencies: [
            "DemonlockCore", "MacUtilsCore",
            .product(name: "MLX", package: "mlx-swift"),
            .product(name: "MLXNN", package: "mlx-swift"),
        ], path: "Sources/ContentGuardEngine"),
        .executableTarget(name: "demonlock", dependencies: ["DemonlockCore", "ContentGuardEngine"], path: "Sources/demonlock"),
        .testTarget(name: "DemonlockCoreTests", dependencies: ["DemonlockCore"], path: "Tests/DemonlockCoreTests"),
    ]
)
