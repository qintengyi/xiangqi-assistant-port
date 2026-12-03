// swift-tools-version: 5.9
// 本地 ONNX Runtime SPM 包：
//  - objectivec/ 为 Microsoft onnxruntime 的 Objective-C 绑定源码（MIT）
//  - 二进制 xcframework 使用 GitHub 镜像（download.onnxruntime.ai 存在 TLS 证书缺陷）
import PackageDescription

let package = Package(
    name: "OnnxRuntimeLocal",
    platforms: [.iOS(.v15)],
    products: [
        .library(name: "onnxruntime", targets: ["OnnxRuntimeBindings"])
    ],
    dependencies: [],
    targets: [
        .binaryTarget(
            name: "onnxruntime",
            url: "https://github.com/memrynote/memry/releases/download/ort-pod-1.30.0/pod-archive-onnxruntime-c-1.30.0.zip",
            checksum: "2646b471b99948da6b7f81f81f2514b3bc4c5a56466931a2ac4b9ffef462e34d"
        ),
        .target(
            name: "OnnxRuntimeBindings",
            dependencies: ["onnxruntime"],
            path: "objectivec",
            exclude: [
                "ReadMe.md"
            ],
            publicHeadersPath: "include",
            cxxSettings: [
                .define("SPM_BUILD")
            ],
            linkerSettings: [
                .linkedFramework("CoreML"),
                .linkedFramework("CoreFoundation"),
                .linkedFramework("Foundation"),
                .linkedFramework("Network"),
                .linkedFramework("Security"),
                .linkedFramework("SystemConfiguration"),
                .linkedFramework("UIKit"),
                .linkedLibrary("c++")
            ]
        )
    ],
    cxxLanguageStandard: .cxx17
)
