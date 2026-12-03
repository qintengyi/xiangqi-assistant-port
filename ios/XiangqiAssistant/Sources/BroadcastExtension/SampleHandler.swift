import ReplayKit
import UIKit
import os.log

/// ReplayKit Broadcast Upload Extension。
///
/// 系统录屏时该扩展运行在独立进程，持续收到整屏 CMSampleBuffer。
/// 策略：节流（默认 400ms 一帧）→ 缩放到最长边 1280 → JPEG(0.7) 写 App Group，
/// 供主 App 轮询识别。不在扩展中跑 ONNX（扩展内存上限 ~50MB，且会拖慢 UI）。
final class SampleHandler: RPBroadcastSampleHandler {

    private let log = OSLog(subsystem: "com.xiangqi.assistant.broadcast", category: "SampleHandler")

    /// 节流间隔（秒）
    private let minInterval: TimeInterval = 0.4
    /// 缩放后最长边
    private let maxDimension: CGFloat = 1280
    /// JPEG 压缩质量
    private let jpegQuality: CGFloat = 0.7

    private var lastWriteTime: TimeInterval = 0
    private let ciContext = CIContext(options: [.useSoftwareRenderer: false])

    // MARK: - 生命周期

    override func broadcastStarted(withSetupInfo setupInfo: [String: NSObject]?) {
        os_log("broadcast started", log: log, type: .info)
        writeState("running")
        BroadcastWriter.clearFrame()
    }

    override func broadcastPaused() {
        os_log("broadcast paused", log: log, type: .info)
        writeState("paused")
    }

    override func broadcastResumed() {
        os_log("broadcast resumed", log: log, type: .info)
        writeState("running")
    }

    override func broadcastFinished() {
        os_log("broadcast finished", log: log, type: .info)
        writeState("stopped")
    }

    // MARK: - 视频帧

    override func processSampleBuffer(_ sampleBuffer: CMSampleBuffer,
                                       with sampleBufferType: RPSampleBufferType) {
        guard sampleBufferType == .video else { return }

        let now = Date().timeIntervalSince1970
        guard now - lastWriteTime >= minInterval else { return }
        lastWriteTime = now

        guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }

        let ciImage = CIImage(cvPixelBuffer: pixelBuffer)
        let extent = ciImage.extent
        guard extent.width > 0, extent.height > 0 else { return }

        // 等比缩放到最长边 <= maxDimension
        let scale = min(1.0, maxDimension / max(extent.width, extent.height))
        let scaled = scale < 1.0
            ? ciImage.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
            : ciImage

        guard let cgImage = ciContext.createCGImage(scaled, from: scaled.extent) else { return }
        let uiImage = UIImage(cgImage: cgImage)
        guard let data = uiImage.jpegData(compressionQuality: jpegQuality) else { return }

        BroadcastWriter.writeFrame(data)
    }

    // MARK: - 状态写入

    private func writeState(_ state: String) {
        BroadcastWriter.writeState(state)
    }
}
