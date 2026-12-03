import SwiftUI
import Combine
import UIKit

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

    private let capture = ScreenCaptureManager()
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
        appendLog("请求屏幕录制")
    }

    func captureOnce() {
        Task { await captureAndRecognize() }
    }

    func startMonitorLoop() {
        monitorTask?.cancel()
        monitorTask = Task {
            while !Task.isCancelled && monitoring {
                await captureAndRecognize()
                try? await Task.sleep(nanoseconds: 500_000_000)
            }
        }
    }

    func stopMonitorLoop() {
        monitorTask?.cancel()
    }

    @MainActor
    private func captureAndRecognize() async {
        // iOS 无法直接截全屏（安全限制），这里截当前 App 窗口。
        // 实际使用时，用户通过系统屏幕录制将棋局投到本 App 或用画中画。
        guard let cgImage = ScreenCaptureManager.captureCurrentScreen() else {
            appendLog("截图失败")
            return
        }
        guard let rec = recognizer else { appendLog("识别器未初始化"); return }

        let result = rec.recognize(image: cgImage)
        if let result = result {
            previewImage = UIImage(cgImage: cgImage)
            status = result.isValid ? "识别成功" : "识别结果无效"
            confidence = result.confidence
            if result.isValid {
                appendLog("识别: \(result.boardState.pieceCount) 子")
            }
        } else {
            previewImage = UIImage(cgImage: cgImage)
            status = "未检测到棋盘"
        }
    }

    @MainActor
    func analyze() {
        Task {
            await captureAndRecognize()
            // 用最近识别（简化：重新识别一次取状态）
            guard let cgImage = ScreenCaptureManager.captureCurrentScreen(),
                  let rec = recognizer,
                  let result = rec.recognize(image: cgImage),
                  result.isValid else {
                appendLog("棋盘无效"); return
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
                appendLog("分析完成: \(move.uci)")
            } catch {
                appendLog("分析失败: \(error.localizedDescription)")
            }
        }
    }

    @MainActor
    func appendLog(_ msg: String) {
        let ts = DateFormatter.localizedString(from: Date(), dateStyle: .none, timeStyle: .medium)
        log += "[\(ts)] \(msg)\n"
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
                    Text("端点 1: http://47.106.203.46:8018")
                    Text("端点 2: http://192.168.1.9:8017")
                    Text("公网端点始终可用（chessdb 兜底）")
                        .font(.caption).foregroundColor(.secondary)
                }
                Section("说明") {
                    Text("iOS 版只接云引擎，不跑本地 Pikafish")
                    Text("屏幕识别用系统屏幕录制（ReplayKit）")
                    Text("本 IPA 未签名，需自签或用全能签等工具安装")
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
