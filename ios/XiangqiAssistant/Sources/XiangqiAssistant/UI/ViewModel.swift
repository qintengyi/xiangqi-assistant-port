import SwiftUI
import Combine
import UIKit
import PhotosUI

/// 推荐着法箭头（归一化 0-1 坐标，映射到预览图上绘制）
struct ArrowInfo {
    let fromNorm: CGPoint   // 归一化棋盘内坐标（0-1，相对整个截图）
    let toNorm: CGPoint
    let label: String       // 中文记谱
    /// 预览图的原始像素尺寸（用于 aspectFit 换算）
    let imageSize: CGSize
}

/// 主视图模型
final class ViewModel: ObservableObject {
    @Published var previewImage: UIImage?
    @Published var status: String = "就绪"
    @Published var bestMoveUci: String = "--"
    @Published var bestMoveCn: String = "--"
    @Published var score: String = "--"
    @Published var depth: String = "--"
    @Published var pv: String = "--"
    @Published var log: String = ""
    @Published var monitoring: Bool = false
    @Published var confidence: Double = 0
    @Published var broadcastLive: Bool = false
    @Published var appGroupAvailable: Bool = false
    /// 预览图上绘制的推荐箭头（nil 清除）
    @Published var arrow: ArrowInfo?

    let capture = ScreenCaptureManager()
    private let cloud = CloudEngineClient()
    private var recognizer: BoardRecognizer?
    private var monitorTask: Task<Void, Never>?
    private var rootVC: UIViewController? {
        UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .first?.windows.first?.rootViewController
    }

    init() {
        loadModels()
        capture.onStateChange = { [weak self] running in
            DispatchQueue.main.async {
                self?.broadcastLive = running
                if running {
                    self?.appendLog("系统录屏已启动")
                }
            }
        }
        appGroupAvailable = BroadcastBridge.isAvailable()
        if !appGroupAvailable {
            appendLog("App Group 不可用：跨 App 录屏取帧将降级，可改用相册导入截图")
        }
    }

    private func loadModels() {
        guard let poseURL = Bundle.main.url(forResource: "pose", withExtension: "onnx"),
              let layoutURL = Bundle.main.url(forResource: "layout_recognition", withExtension: "onnx") else {
            appendLog("ONNX 模型未找到")
            return
        }
        recognizer = BoardRecognizer(poseModelURL: poseURL, layoutModelURL: layoutURL)
        appendLog("ONNX 模型已加载")
    }

    func requestBroadcast() {
        guard let vc = rootVC else { return }
        capture.requestStartBroadcast(from: vc)
    }

    /// 从剪贴板读取截图并识别。
    ///
    /// 这是未签名 IPA 重签后最可靠的路径：重签证书通常没有 App Group 能力，
    /// Broadcast Extension 写不了共享容器；而剪贴板不需要任何 entitlement。
    /// 流程：在象棋 App 里 截图(电源键+音量上) → 切回本 App → 点「从剪贴板识别」。
    func importFromPasteboard() {
        guard UIPasteboard.general.hasImages,
              let uiImage = UIPasteboard.general.image else {
            appendLog("剪贴板没有图片：请先在象棋 App 里同时按「电源键+音量上」截图")
            status = "剪贴板无图片"
            return
        }
        appendLog("已从剪贴板取图")
        importImage(uiImage)
    }

    func stopBroadcast() {
        capture.stopBroadcast()
    }

    func captureOnce() {
        Task { await captureAndRecognize() }
    }

    func startMonitorLoop() {
        monitorTask?.cancel()
        monitorTask = Task {
            while !Task.isCancelled && monitoring {
                await captureAndRecognize()
                try? await Task.sleep(nanoseconds: 600_000_000)
            }
        }
    }

    func stopMonitorLoop() {
        monitorTask?.cancel()
    }

    @MainActor
    private func captureAndRecognize() async {
        guard let rec = recognizer else { appendLog("识别器未初始化"); return }

        let frame = capture.currentFrame()
        guard let image = frame, let cgImage = image.cgImage else {
            appendLog("无可用画面")
            return
        }

        let result = rec.recognize(image: cgImage)
        previewImage = image

        if let result = result {
            status = result.isValid ? "识别成功" : "识别结果无效"
            confidence = result.confidence
            if result.isValid {
                appendLog("识别: \(result.boardState.pieceCount) 子 \(broadcastLive ? "(录屏帧)" : "(本App/相册)")")
            }
        } else {
            status = "未检测到棋盘"
        }
    }

    @MainActor
    func analyze() {
        Task {
            guard let rec = recognizer,
                  let frame = capture.currentFrame(),
                  let cgImage = frame.cgImage,
                  let result = rec.recognize(image: cgImage),
                  result.isValid else {
                await captureAndRecognize()
                appendLog("棋盘无效，无法分析")
                return
            }
            let fen = result.boardState.toFEN()
            appendLog("分析中... FEN: \(fen)")
            do {
                let move = try await cloud.bestMove(fen: fen, movetime: 1000)
                bestMoveUci = move.uci
                bestMoveCn = ChineseNotation.convert(uci: move.uci, state: result.boardState)
                score = move.scoreMate.map { "杀\($0)" } ?? "\(move.scoreCp ?? 0)cp"
                depth = "\(move.depth ?? 0)"
                pv = move.pv?.joined(separator: " ") ?? ""
                status = "来源: \(move.source ?? "cloud")"
                let img = frame
                arrow = Self.makeArrow(move: move.uci, result: result, image: img)
                appendLog("分析完成: \(move.uci) (\(bestMoveCn))")
            } catch {
                appendLog("分析失败: \(error.localizedDescription)")
            }
        }
    }

    /// 从相册导入棋局截图识别（App Group 不可用时的可靠降级路径）
    /// 由识别结果 + 着法构造预览图箭头（归一化坐标）
    static func makeArrow(move uci: String, result: BoardRecognizer.Result, image: UIImage) -> ArrowInfo? {
        guard let mv = UCIMove(uci: uci) else { return nil }
        let r = result.boardRect
        // 交点 → 整图归一化坐标：boardRect 是归一化 CGRect
        func pt(_ pos: BoardPosition) -> CGPoint {
            CGPoint(
                x: r.origin.x + r.width * CGFloat(pos.col) / 8.0,
                y: r.origin.y + r.height * CGFloat(pos.row) / 9.0
            )
        }
        let label = ChineseNotation.convert(uci: uci, state: result.boardState)
        let size = image.size.width > 0 && image.size.height > 0
            ? image.size
            : CGSize(width: 1, height: 1)
        return ArrowInfo(fromNorm: pt(mv.from), toNorm: pt(mv.to), label: label, imageSize: size)
    }

    /// 从相册导入棋局截图识别（App Group 不可用时的可靠降级路径）
    func importImage(_ uiImage: UIImage) {
        Task { @MainActor in
            guard let cgImage = uiImage.cgImage else { return }
            guard let rec = recognizer else { appendLog("识别器未初始化"); return }
            previewImage = uiImage
            let result = rec.recognize(image: cgImage)
            if let result = result, result.isValid {
                status = "导入识别成功"
                confidence = result.confidence
                appendLog("导入识别: \(result.boardState.pieceCount) 子")
                let fen = result.boardState.toFEN()
                appendLog("分析中... FEN: \(fen)")
                do {
                    let move = try await cloud.bestMove(fen: fen, movetime: 1000)
                    bestMoveUci = move.uci
                    bestMoveCn = ChineseNotation.convert(uci: move.uci, state: result.boardState)
                    score = move.scoreMate.map { "杀\($0)" } ?? "\(move.scoreCp ?? 0)cp"
                    depth = "\(move.depth ?? 0)"
                    pv = move.pv?.joined(separator: " ") ?? ""
                    status = "来源: \(move.source ?? "cloud")"
                    arrow = Self.makeArrow(move: move.uci, result: result, image: uiImage)
                    appendLog("分析完成: \(move.uci) (\(bestMoveCn))")
                } catch {
                    appendLog("分析失败: \(error.localizedDescription)")
                }
            } else {
                status = result == nil ? "未检测到棋盘" : "识别结果无效"
            }
        }
    }

    /// 追加日志（非隔离：内部派发到主线程，可从任意上下文调用）
    nonisolated func appendLog(_ msg: String) {
        let ts = DateFormatter.localizedString(from: Date(), dateStyle: .none, timeStyle: .medium)
        let line = "[\(ts)] \(msg)\n"
        DispatchQueue.main.async { [weak self] in
            self?.log += line
        }
    }
}

/// 相册导入视图（PHPicker）
struct PhotoPickerSheet: UIViewControllerRepresentable {
    var onPick: (UIImage) -> Void

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration()
        config.filter = .images
        config.selectionLimit = 1
        let picker = PHPickerViewController(configuration: config)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: PHPickerViewController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(onPick: onPick) }

    final class Coordinator: NSObject, PHPickerViewControllerDelegate {
        let onPick: (UIImage) -> Void
        init(onPick: @escaping (UIImage) -> Void) { self.onPick = onPick }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            picker.dismiss(animated: true)
            guard let item = results.first else { return }
            item.itemProvider.loadObject(ofClass: UIImage.self) { obj, _ in
                if let image = obj as? UIImage {
                    DispatchQueue.main.async { self.onPick(image) }
                }
            }
        }
    }
}

/// 设置视图
struct SettingsView: View {
    @ObservedObject var vm: ViewModel
    @Environment(\.dismiss) var dismiss

    var body: some View {
        NavigationView {
            Form {
                Section("云引擎") {
                    Text("端点 1: http://47.106.203.46:8018 (公网)")
                    Text("端点 2: http://192.168.1.9:8017 (内网)")
                    Text("公网端点始终可用（chessdb 兜底）")
                        .font(.caption).foregroundColor(.secondary)
                }
                Section("屏幕识别方式") {
                    Text("主路径：系统录屏 + Broadcast 扩展")
                        .font(.subheadline)
                    Text("降级路径：相册导入棋局截图")
                        .font(.subheadline)
                    HStack {
                        Text("App Group")
                        Spacer()
                        Text(vm.appGroupAvailable ? "可用 ✓" : "不可用 ✗")
                            .foregroundColor(vm.appGroupAvailable ? .green : .orange)
                    }
                }
                Section("说明") {
                    Text("iOS 版只接云引擎，不跑本地 Pikafish")
                    Text("本 IPA 未签名，需自签或用全能签等工具安装")
                    Text("App Group 需要签名时携带 entitlement")
                }
            }
            .navigationTitle("设置")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }
}
