import Foundation
import ReplayKit
import UIKit

/// 屏幕录制管理器：用 ReplayKit Broadcast Extension 录制屏幕。
/// iOS 手机端用系统自带的屏幕共享/录制方式识别棋盘（按用户要求）。
final class ScreenCaptureManager: NSObject, RPBroadcastActivityViewControllerDelegate, RPBroadcastControllerDelegate {

    private var broadcastController: RPBroadcastController?
    private(set) var isCapturing = false
    private var latestSampleBuffer: CMSampleBuffer?

    var onFrame: ((CGImage?) -> Void)?

    func requestStartBroadcast(from viewController: UIViewController) {
        RPBroadcastActivityViewController.load { [weak self] controller, error in
            guard let controller = controller, error == nil else {
                NSLog("[ScreenCapture] load broadcast failed: \(error?.localizedDescription ?? "")")
                return
            }
            controller.delegate = self
            viewController.present(controller, animated: true)
        }
    }

    func stopBroadcast() {
        broadcastController?.finish { [weak self] error in
            self?.isCapturing = false
            if let error = error { NSLog("[ScreenCapture] stop failed: \(error)") }
        }
    }

    // MARK: RPBroadcastActivityViewControllerDelegate

    func broadcastActivityViewController(_ broadcastActivityViewController: RPBroadcastActivityViewController,
                                          didFinishWith broadcastController: RPBroadcastController?, error: Error?) {
        broadcastActivityViewController.dismiss(animated: true) { [weak self] in
            guard let bc = broadcastController else { return }
            self?.broadcastController = bc
            bc.delegate = self
            bc.start { [weak self] error in
                self?.isCapturing = (error == nil)
                if let error = error { NSLog("[ScreenCapture] start failed: \(error)") }
            }
        }
    }

    func broadcastActivityViewControllerDidFinish(_ broadcastActivityViewController: RPBroadcastActivityViewController) {
        broadcastActivityViewController.dismiss(animated: true)
    }

    // MARK: RPBroadcastControllerDelegate

    func broadcastController(_ broadcastController: RPBroadcastController,
                              didFinishWithError error: Error?) {
        isCapturing = false
        NSLog("[ScreenCapture] finished: \(error?.localizedDescription ?? "ok")")
    }

    // MARK: - 截图辅助

    /// 截取当前屏幕（用于一次识别，不依赖 broadcast）
    static func captureCurrentScreen() -> CGImage? {
        // iOS 不允许应用直接截全屏（出于安全），只能截自己的窗口
        guard let window = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .first?.windows.first else { return nil }
        let renderer = UIGraphicsImageRenderer(size: window.bounds.size)
        let image = renderer.image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
        return image.cgImage
    }
}
