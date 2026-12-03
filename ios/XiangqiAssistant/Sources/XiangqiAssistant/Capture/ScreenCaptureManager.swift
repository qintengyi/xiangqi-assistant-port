import Foundation
import ReplayKit
import UIKit

/// 屏幕录制管理器：用 ReplayKit Broadcast Extension 录制屏幕。
/// iOS 手机端用系统自带的屏幕共享/录制方式识别棋盘（按用户要求）。
///
/// 数据链路：
///   系统录屏 → Broadcast Upload Extension（独立进程）→ 写 JPEG 到 App Group
///   → 主 App 轮询 BroadcastBridge.readLatestFrame() → 送入 ONNX 识别
///
/// 若 App Group 不可用（典型场景：未签名 IPA 被第三方证书重签且无 App Group 能力），
/// 自动降级为：本 App 窗口截图 / 相册导入棋局截图。
final class ScreenCaptureManager: NSObject, RPBroadcastActivityViewControllerDelegate, RPBroadcastControllerDelegate {

    private var broadcastController: RPBroadcastController?
    private(set) var isCapturing = false

    /// 录制状态变化回调（主线程）
    var onStateChange: ((Bool) -> Void)?

    // MARK: - 启动 / 停止

    func requestStartBroadcast(from viewController: UIViewController) {
        RPBroadcastActivityViewController.load { [weak self] controller, error in
            guard let self = self else { return }
            guard let controller = controller, error == nil else {
                NSLog("[ScreenCapture] load broadcast failed: \(error?.localizedDescription ?? "nil")")
                return
            }
            controller.delegate = self
            DispatchQueue.main.async {
                viewController.present(controller, animated: true)
            }
        }
    }

    func stopBroadcast() {
        guard let bc = broadcastController else { return }
        bc.finishBroadcast { [weak self] error in
            DispatchQueue.main.async {
                self?.isCapturing = false
                self?.broadcastController = nil
                self?.onStateChange?(false)
            }
            if let error = error {
                NSLog("[ScreenCapture] finish failed: \(error.localizedDescription)")
            }
        }
    }

    // MARK: - 取帧

    /// 取当前可识别的一帧。
    /// 优先级：Extension 写入的共享帧 → 本 App 窗口截图。
    func currentFrame() -> UIImage? {
        // 1) ReplayKit 扩展写入的最新帧（跨 App 画面）
        if let image = BroadcastBridge.readLatestFrame() {
            if let age = BroadcastBridge.frameAge(), age < 3.0 {
                return image
            }
            // 过期帧也返回一次，避免录制暂停时完全无画面
            return image
        }
        // 2) 降级：本 App 窗口
        return ScreenCaptureManager.captureCurrentScreen().map { UIImage(cgImage: $0) }
    }

    /// 共享帧是否可用（跨 App 录屏是否真的在跑）
    var hasLiveBroadcastFrames: Bool {
        guard BroadcastBridge.readLatestFrame() != nil else { return false }
        if let age = BroadcastBridge.frameAge() { return age < 3.0 }
        return true
    }

    // MARK: RPBroadcastActivityViewControllerDelegate

    func broadcastActivityViewController(_ broadcastActivityViewController: RPBroadcastActivityViewController,
                                          didFinishWith broadcastController: RPBroadcastController?,
                                          error: Error?) {
        broadcastActivityViewController.dismiss(animated: true) { [weak self] in
            guard let self = self, let bc = broadcastController else { return }
            self.broadcastController = bc
            bc.delegate = self
            bc.startBroadcast { error in
                DispatchQueue.main.async {
                    self.isCapturing = (error == nil)
                    self.onStateChange?(self.isCapturing)
                }
                if let error = error {
                    NSLog("[ScreenCapture] start failed: \(error.localizedDescription)")
                }
            }
        }
    }

    func broadcastActivityViewControllerDidFinish(_ broadcastActivityViewController: RPBroadcastActivityViewController) {
        broadcastActivityViewController.dismiss(animated: true)
    }

    // MARK: RPBroadcastControllerDelegate

    func broadcastController(_ broadcastController: RPBroadcastController,
                              didFinishWithError error: Error?) {
        DispatchQueue.main.async { [weak self] in
            self?.isCapturing = false
            self?.onStateChange?(false)
        }
        NSLog("[ScreenCapture] finished: \(error?.localizedDescription ?? "ok")")
    }

    func broadcastController(_ broadcastController: RPBroadcastController,
                              didUpdateServiceInfo serviceInfo: [String: NSObject & NSCoding]) {
        // 服务信息更新（无需处理）
    }

    // MARK: - 截图辅助

    /// 截取当前 App 窗口（无法截其他 App；跨 App 需走 Broadcast Extension）
    static func captureCurrentScreen() -> CGImage? {
        guard let window = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .first?.windows.first else { return nil }
        let renderer = UIGraphicsImageRenderer(size: window.bounds.size)
        let image = renderer.image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        return image.cgImage
    }

    /// 从相册/手动选择导入一张棋局截图
    static func loadImage(from url: URL) -> CGImage? {
        guard let data = try? Data(contentsOf: url),
              let image = UIImage(data: data) else { return nil }
        return image.cgImage
    }
}
